"""Unit tests: reporting queries, CSV safety, config guard, vector index persistence."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.api.v1.audit import csv_safe
from app.core.config import Settings
from app.core.database import Base
from app.models import Audit, AuditStatus, Document, DocumentType, Organisation, User
from app.services.report_queries import latest_completed_audit_ids


def test_savings_count_each_document_once():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.add_all([Organisation(id="o1", name="Org"),
                    User(id="u1", org_id="o1", email="a@b.co", password_hash="x")])
        db.flush()
        db.add_all([Document(id=d, org_id="o1", uploaded_by="u1", type=DocumentType.invoice,
                             filename="f.pdf", content_type="application/pdf", s3_key=d)
                    for d in ("d1", "d2")])
        db.flush()
        db.add_all([
            # d1 audited twice (a rerun): only the newer result counts.
            Audit(id="a1", org_id="o1", doc_id="d1", triggered_by="u1", status=AuditStatus.completed,
                  savings_amount=45.0, created_at=now - timedelta(hours=1)),
            Audit(id="a2", org_id="o1", doc_id="d1", triggered_by="u1", status=AuditStatus.completed,
                  savings_amount=45.0, created_at=now),
            Audit(id="a3", org_id="o1", doc_id="d2", triggered_by="u1", status=AuditStatus.completed,
                  savings_amount=10.0, created_at=now),
            # A newer failed run must not hide d2's completed result.
            Audit(id="a4", org_id="o1", doc_id="d2", triggered_by="u1", status=AuditStatus.failed,
                  savings_amount=0.0, created_at=now + timedelta(hours=1)),
        ])
        db.commit()
        total = db.execute(select(func.sum(Audit.savings_amount))
                           .where(Audit.id.in_(latest_completed_audit_ids("o1")))).scalar_one()
        ids = set(db.execute(latest_completed_audit_ids("o1")).scalars())
    assert total == 55.0
    assert ids == {"a2", "a3"}


@pytest.mark.parametrize("value", ['=HYPERLINK("http://x")', "+1+1", "-2+3", "@SUM(A1)", "\tx"])
def test_csv_formulas_neutralised(value):
    assert csv_safe(value) == "'" + value


def test_csv_plain_text_untouched():
    assert csv_safe("Line 1 overcharge") == "Line 1 overcharge"
    assert csv_safe(12.5) == 12.5


def test_production_refuses_default_secret():
    with pytest.raises(ValueError, match="JWT_SECRET_KEY"):
        Settings(environment="production", jwt_secret_key="dev-only-change-me")


def test_production_refuses_minio_defaults():
    with pytest.raises(ValueError, match="S3_ACCESS_KEY"):
        Settings(environment="production", jwt_secret_key="x" * 40, storage_backend="minio",
                 s3_access_key="minioadmin", s3_secret_key="minioadmin")


def test_development_allows_defaults():
    assert Settings(environment="development", jwt_secret_key="dev-only-change-me")


def test_vector_index_keeps_policies_when_embedding_backend_changes(tmp_path, monkeypatch):
    from app.ai import vector_store
    monkeypatch.setattr(vector_store.settings, "vector_store_dir", str(tmp_path))
    store = vector_store.OrgVectorStore("org")

    # Indexed while Ollama was down (512-dim hash embeddings)...
    monkeypatch.setattr(vector_store.llm, "embed", lambda texts: None)
    store.add_document("expense", "Meal and entertainment expenses are capped at $400.00 per event.")

    # ...then Ollama comes up (different dimension) and a second policy is added.
    monkeypatch.setattr(vector_store.llm, "embed", lambda texts: [[1.0] + [0.0] * 1023 for _ in texts])
    store.add_document("vendor", "Approved vendors: Northwind Office Supplies.")

    _, chunks = store._load()
    assert {c["doc_id"] for c in chunks} == {"expense", "vendor"}  # nothing silently dropped
    assert {c["method"] for c in chunks} == {"bge-m3"}

    # Ollama goes down again: the query cannot be embedded like the index, so search
    # returns no context rather than comparing incompatible vectors.
    monkeypatch.setattr(vector_store.llm, "embed", lambda texts: None)
    assert store.search("meal cap") == []


def test_vector_index_remove_document_keeps_others(tmp_path, monkeypatch):
    from app.ai import vector_store
    monkeypatch.setattr(vector_store.settings, "vector_store_dir", str(tmp_path))
    monkeypatch.setattr(vector_store.llm, "embed", lambda texts: None)
    store = vector_store.OrgVectorStore("org")
    store.add_document("expense", "Meal and entertainment expenses are capped at $400.00 per event.")
    store.add_document("vendor", "Approved vendors: Northwind Office Supplies.")
    store.remove_document("vendor")
    results = store.search("meal entertainment cap")
    assert [r.doc_id for r in results] == ["expense"]
