"""Per-organisation FAISS vector store for policy document RAG.

Chunks are embedded via Ollama (bge-m3). When the embedding service is down we
fall back to a deterministic hashing embedder so indexing/retrieval still works
(with reduced semantic quality) - the deterministic rule engine remains the
source of truth for hard compliance violations either way.
"""
import hashlib
import json
import math
import os
import re
import threading
from dataclasses import dataclass, field

import numpy as np
import structlog
from filelock import FileLock

from app.ai import llm
from app.core.config import settings

_DIM_FALLBACK = 512
# Two locks: the thread lock orders threads of this process, the file lock orders the
# API process and the Celery workers, which share the index directory. Reads take the
# file lock too, because the index and its chunk list are replaced as two renames.
_lock = threading.Lock()
LOCK_TIMEOUT_SECONDS = 120
log = structlog.get_logger(__name__)


@dataclass
class Chunk:
    doc_id: str
    text: str
    metadata: dict = field(default_factory=dict)


def _hash_embed(text: str, dim: int = _DIM_FALLBACK) -> list[float]:
    """Deterministic bag-of-hashed-ngrams embedding (offline fallback)."""
    vec = np.zeros(dim, dtype=np.float32)
    tokens = re.findall(r"[a-z0-9$%.]+", text.lower())
    for i, token in enumerate(tokens):
        for gram in (token, tokens[i - 1] + "_" + token if i else token):
            idx = int(hashlib.md5(gram.encode()).hexdigest(), 16) % dim
            vec[idx] += 1.0
    norm = math.sqrt(float((vec * vec).sum())) or 1.0
    return (vec / norm).tolist()


HASH_METHOD = "hash-fallback"
MODEL_METHOD = "bge-m3"


def _embed(texts: list[str], method: str | None = None) -> tuple[np.ndarray, str]:
    """Embed with the model when reachable, else the hash fallback.

    ``method=HASH_METHOD`` forces the hash embedder, so a query can always be
    embedded the same way as an index built offline."""
    if method != HASH_METHOD:
        vectors = llm.embed(texts)
        if vectors is not None:
            return np.asarray(vectors, dtype=np.float32), MODEL_METHOD
    return np.asarray([_hash_embed(t) for t in texts], dtype=np.float32), HASH_METHOD


def _index_method(chunks: list[dict]) -> str | None:
    return chunks[0].get("method") if chunks else None


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 60) -> list[str]:
    """Token-approximate recursive splitting (LangChain splitter, word-based fallback)."""
    try:
        from langchain_text_splitters import RecursiveCharacterTextSplitter
        splitter = RecursiveCharacterTextSplitter(chunk_size=chunk_size * 4, chunk_overlap=overlap * 4)
        return [c for c in splitter.split_text(text) if c.strip()]
    except ImportError:
        words = text.split()
        chunks, step = [], chunk_size - overlap
        for start in range(0, len(words), step):
            chunk = " ".join(words[start:start + chunk_size])
            if chunk.strip():
                chunks.append(chunk)
        return chunks


class OrgVectorStore:
    """FAISS index + chunk metadata persisted per organisation."""

    def __init__(self, org_id: str) -> None:
        self.org_id = org_id
        self._dir = os.path.join(settings.vector_store_dir, org_id)
        os.makedirs(self._dir, exist_ok=True)
        self._index_path = os.path.join(self._dir, "index.faiss")
        self._meta_path = os.path.join(self._dir, "chunks.json")
        self._file_lock = FileLock(os.path.join(self._dir, ".index.lock"), timeout=LOCK_TIMEOUT_SECONDS)

    def _load(self):
        import faiss
        chunks: list[dict] = []
        index = None
        if os.path.exists(self._meta_path):
            with open(self._meta_path, encoding="utf-8") as fh:
                chunks = json.load(fh)
        if os.path.exists(self._index_path):
            index = faiss.read_index(self._index_path)
        return index, chunks

    def add_document(self, doc_id: str, text: str) -> int:
        """Chunk, embed, and index a policy document. Returns chunk count."""
        import faiss
        texts = chunk_text(text)
        if not texts:
            return 0
        new_chunks = [{"doc_id": doc_id, "text": t} for t in texts]
        with _lock, self._file_lock:
            index, chunks = self._load()
            existing_method = _index_method(chunks)
            vectors, method = _embed(texts)
            if existing_method is not None and existing_method != method:
                # Embedding backend changed (e.g. Ollama came up or went down). Re-embed
                # every existing chunk with the same backend instead of dropping them.
                log.warning("vector_index_reembedding", org_id=self.org_id,
                            old_method=existing_method, new_method=method, chunks=len(chunks))
                all_chunks = [{"doc_id": c["doc_id"], "text": c["text"]} for c in chunks] + new_chunks
                vectors, method = _embed([c["text"] for c in all_chunks], method=method)
            else:
                all_chunks = [{"doc_id": c["doc_id"], "text": c["text"]} for c in chunks] + new_chunks
                if chunks:
                    old_vectors = index.reconstruct_n(0, index.ntotal)
                    faiss.normalize_L2(vectors)
                    vectors = np.vstack([old_vectors, vectors])
            self._write(vectors, [dict(c, method=method) for c in all_chunks])
        return len(texts)

    def _write(self, vectors: np.ndarray, chunks: list[dict]) -> None:
        """Write index and metadata atomically (temp file + rename), so a crash never
        leaves an index that disagrees with its chunk list."""
        import faiss
        faiss.normalize_L2(vectors)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        tmp_index, tmp_meta = self._index_path + ".tmp", self._meta_path + ".tmp"
        faiss.write_index(index, tmp_index)
        with open(tmp_meta, "w", encoding="utf-8") as fh:
            json.dump(chunks, fh)
        os.replace(tmp_index, self._index_path)
        os.replace(tmp_meta, self._meta_path)

    def remove_document(self, doc_id: str) -> None:
        """Rebuild the index without the given document's chunks (soft-delete support)."""
        with _lock, self._file_lock:
            index, chunks = self._load()
            kept = [c for c in chunks if c["doc_id"] != doc_id]
            if len(kept) == len(chunks):
                return
            if not kept:
                for path in (self._index_path, self._meta_path):
                    if os.path.exists(path):
                        os.remove(path)
                return
            keep_ids = [i for i, c in enumerate(chunks) if c["doc_id"] != doc_id]
            vectors = np.vstack([index.reconstruct(i) for i in keep_ids]).astype(np.float32)
            self._write(vectors, kept)  # stored vectors reused: no re-embedding needed

    def search(self, query: str, k: int = 5) -> list[Chunk]:
        if not os.path.exists(self._index_path):
            return []  # no policy document indexed: skip the lock, the disk and FAISS
        import faiss
        with _lock, self._file_lock:
            index, chunks = self._load()
        if index is None or not chunks:
            return []
        # Embed the query the same way the index was built.
        vector, method = _embed([query], method=_index_method(chunks))
        if vector.shape[1] != index.d:
            log.warning("vector_search_backend_unavailable", org_id=self.org_id,
                        index_method=_index_method(chunks), query_method=method)
            return []
        faiss.normalize_L2(vector)
        _, ids = index.search(vector, min(k, len(chunks)))
        return [Chunk(doc_id=chunks[i]["doc_id"], text=chunks[i]["text"]) for i in ids[0] if i >= 0]
