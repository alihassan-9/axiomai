"""LLM client: local Ollama (Llama 3.1 / Phi-3) with graceful degradation.

The audit pipeline never hard-depends on the LLM: extraction falls back to the
deterministic parser and narratives fall back to a template renderer, so the
platform stays functional when no model server is reachable.
"""
import json
import re
import time
from typing import Any

import structlog

from app.core.config import settings

log = structlog.get_logger(__name__)


# When Ollama cannot be reached, later calls in the next minute skip straight to the
# deterministic path. On Windows each refused connection costs about 2 s per address,
# and one audit makes several calls.
_UNREACHABLE_FOR = 60.0
_unreachable_until = 0.0


def _available() -> bool:
    return settings.llm_enabled and time.monotonic() >= _unreachable_until


def _mark_unreachable(exc: Exception) -> None:
    import httpx  # loaded on first use: about 0.2 s off every process start-up
    global _unreachable_until
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
        _unreachable_until = time.monotonic() + _UNREACHABLE_FOR


def generate(prompt: str, system: str = "", json_mode: bool = False, timeout: float = 120.0) -> str | None:
    """Single-shot completion against Ollama. Returns None when unavailable."""
    if not _available():
        return None
    import httpx
    body: dict[str, Any] = {
        "model": settings.ollama_llm_model,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "options": {"temperature": 0.0},
    }
    if json_mode:
        body["format"] = "json"
    try:
        response = httpx.post(f"{settings.ollama_base_url}/api/generate", json=body, timeout=timeout)
        response.raise_for_status()
        return response.json().get("response", "")
    except Exception as exc:  # noqa: BLE001 - any LLM failure degrades to the deterministic path
        _mark_unreachable(exc)
        log.warning("llm_unavailable", error=str(exc))
        return None


def generate_json(prompt: str, system: str = "") -> dict[str, Any] | None:
    """Completion that must return a JSON object; tolerates fenced output."""
    raw = generate(prompt, system=system, json_mode=True)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                return None
        return None


def embed(texts: list[str]) -> list[list[float]] | None:
    """Embed texts via Ollama (bge-m3). Returns None when unavailable."""
    import httpx
    if not _available() or not texts:
        return None
    vectors: list[list[float]] = []
    try:
        with httpx.Client(timeout=60.0) as client:
            for text in texts:
                response = client.post(
                    f"{settings.ollama_base_url}/api/embeddings",
                    json={"model": settings.ollama_embedding_model, "prompt": text},
                )
                response.raise_for_status()
                vectors.append(response.json()["embedding"])
        return vectors
    except Exception as exc:  # noqa: BLE001 - embeddings are optional; RAG is skipped on failure
        _mark_unreachable(exc)
        log.warning("embeddings_unavailable", error=str(exc))
        return None
