"""Test configuration: isolate every test run from local services and the .env file.

Environment variables take precedence over .env in pydantic-settings, so these
make the suite deterministic: no Redis, no Ollama, files and indexes in a
temporary directory.
"""
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="axiom-tests-")
os.environ.update({
    "ENVIRONMENT": "development",
    "REDIS_URL": "memory://",
    "LLM_ENABLED": "false",
    "STORAGE_BACKEND": "local",
    "STORAGE_DIR": os.path.join(_TMP, "files"),
    "VECTOR_STORE_DIR": os.path.join(_TMP, "vectors"),
    "INLINE_AUDIT_EXECUTION": "false",
    "JWT_SECRET_KEY": "test-secret-key-for-unit-tests-only-0123456789",
    "RATE_LIMIT_PER_MINUTE": "100000",
    "SIGNUP_LIMIT_PER_HOUR": "100000",
    "CHAT_LIMIT_PER_MINUTE": "100000",
    "SUPABASE_URL": "",
})

# A complete, valid production configuration. Tests that check one production rule
# start from this and break only the setting under test.
PRODUCTION = {
    "environment": "production", "jwt_secret_key": "x" * 40, "audit_log_hmac_key": "y" * 40,
    "data_encryption_keys": "k", "storage_backend": "minio", "s3_access_key": "prod-access",
    "s3_secret_key": "prod-secret", "redis_url": "redis://redis:6379/0", "inline_audit_execution": False,
    "smtp_host": "smtp.example.com", "smtp_from": "no-reply@example.com",
    "app_public_url": "https://app.example.com", "cors_origins": "https://app.example.com",
    "ollama_base_url": "http://ollama:11434",
}
