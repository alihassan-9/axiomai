"""Application configuration loaded from environment variables.

All secrets must be provided via environment (Docker secrets / Vault in
production). Defaults below are development-only conveniences.
"""
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_SECRETS = {"dev-only-change-me", "change-me", "secret", ""}


def _private_or_tls(url: str) -> bool:
    """True for https:// or a host only reachable inside a private network (a
    Docker/Kubernetes service name, localhost or a private IP address)."""
    import ipaddress
    from urllib.parse import urlparse
    parsed = urlparse(url)
    if parsed.scheme == "https":
        return True
    host = parsed.hostname or ""
    if host in ("localhost",) or (host and "." not in host):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return host.endswith((".internal", ".local", ".svc", ".cluster.local"))
    return ip.is_private or ip.is_loopback


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @field_validator("*", mode="before")
    @classmethod
    def _strip_whitespace(cls, value: object) -> object:
        # Env values often arrive with stray whitespace (e.g. cmd's
        # `set VAR=true && ...` yields "true "), which breaks bool/int parsing.
        return value.strip() if isinstance(value, str) else value

    # --- App ---
    app_name: str = "Axiom AI"
    environment: Literal["development", "staging", "production"] = "development"
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    # --- Database ---
    database_url: str = "postgresql+asyncpg://auditor:auditor@localhost:5432/auditor"
    database_sync_url: str = "postgresql+psycopg2://auditor:auditor@localhost:5432/auditor"

    # --- Redis ---
    redis_url: str = "redis://localhost:6379/0"

    # --- Auth ---
    # Supabase is used only to verify OAuth (Google) sessions; app issues its own JWTs.
    supabase_url: str = ""
    supabase_publishable_key: str = ""
    jwt_secret_key: str = "dev-only-change-me"
    # HMAC only: tokens are signed with a shared secret. Asymmetric algorithms are refused
    # because python-jose mishandles public keys used as HMAC secrets (GHSA-3qf3-8w2g-rqmx).
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7
    # Failed sign-ins per email address and client address before it is locked for
    # login_lockout_minutes (see app/core/security.py for the wider per-address and per-account limits).
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    password_reset_expire_minutes: int = 30

    # --- Outgoing email (password reset) ---
    # Any SMTP service (Postmark, Resend, SES, Mailgun, Gmail Workspace relay). Empty in
    # development: reset links are written to the server log instead of sent.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    # Public address of the web app, used in links sent by email.
    app_public_url: str = "http://localhost:3000"

    # --- Data protection ---
    # Fernet keys (urlsafe base64, 32 bytes; generate with
    # `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`).
    # Comma-separated: the first key encrypts, every key decrypts, so a key can be rotated.
    # Encrypts stored documents, vendor bank and tax details, extractions and audit findings.
    data_encryption_keys: str = ""
    # Keep reading data encrypted before DATA_ENCRYPTION_KEYS was set (key derived from
    # JWT_SECRET_KEY). Turn off once scripts/encrypt_at_rest.py has re-saved everything.
    decrypt_with_derived_key: bool = True
    # HMAC key for the tamper-evident audit log chain. It must never change (entries
    # signed with an old key would no longer verify), so it is separate from the
    # rotatable keys above. Empty is allowed only in development (derived from the JWT key).
    audit_log_hmac_key: str = ""

    # --- Email intake (Postmark inbound) ---
    # The server's Postmark inbound address, e.g. "abc123@inbound.postmarkapp.com" or an
    # address on your own inbound domain. Empty disables email intake. Each workspace gets
    # "<local>+<token>@<domain>"; Postmark passes the token back as MailboxHash.
    postmark_inbound_address: str = ""
    # Postmark does not sign inbound webhooks; its documented protection is HTTP Basic auth
    # in the webhook URL (https://user:password@host/api/v1/intake/postmark).
    postmark_webhook_user: str = "postmark"
    postmark_webhook_password: str = ""

    # --- Online payments: Paddle Billing (merchant of record) ---
    # Leave the client token blank to keep manual invoicing (scripts/set_plan.py) only.
    # Paddle takes the card payment, charges sales tax/VAT and issues the receipt;
    # Axiom never sees card details. See docs/DEPLOYMENT.md, "Online payments".
    paddle_environment: str = "sandbox"  # "sandbox" for testing, "production" when live
    paddle_client_token: str = ""  # public: used by Paddle.js in the browser
    paddle_webhook_secret: str = ""  # the notification destination's secret (pdl_ntfset_...)
    paddle_price_starter: str = ""  # Paddle price IDs (pri_...) for each paid plan
    paddle_price_professional: str = ""

    # --- Rate limiting ---
    rate_limit_per_minute: int = 100
    # New workspaces one client address may create per hour (sign-up form and Google sign-in).
    signup_limit_per_hour: int = 5
    # Chat questions per workspace per minute; each one runs the AI model.
    chat_limit_per_minute: int = 20

    # --- Object storage ---
    # "local" = filesystem (no server needed); "minio" = MinIO/S3.
    storage_backend: str = "local"
    storage_dir: str = "./storage/files"
    s3_endpoint: str = "localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket: str = "auditor-documents"
    s3_secure: bool = False

    # --- Celery ---
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"
    # Run audit pipeline inline (no worker) - useful for dev/tests.
    inline_audit_execution: bool = False

    # --- AI stack ---
    ollama_base_url: str = "http://localhost:11434"
    ollama_llm_model: str = "llama3.1"
    ollama_embedding_model: str = "bge-m3"
    llm_enabled: bool = True
    vector_store_dir: str = "./storage/vector_store"

    # --- Uploads ---
    max_upload_mb: int = 25
    allowed_upload_types: str = "application/pdf,image/png,image/jpeg"
    # Tesseract language packs for scanned invoices, joined with "+". Each pack must be
    # installed (the Dockerfile installs eng and ara); if one is missing OCR falls back to eng.
    ocr_languages: str = "eng+ara"

    @model_validator(mode="after")
    def _refuse_insecure_production(self) -> "Settings":
        """Refuse to start outside development with the published default secrets.

        The JWT key signs both login tokens and document download links, so a known
        key would expose every organisation's invoices."""
        if self.environment == "development":
            return self
        problems = []
        if self.jwt_secret_key in _DEV_SECRETS or len(self.jwt_secret_key) < 32:
            problems.append("JWT_SECRET_KEY must be a random value of at least 32 characters")
        if not self.data_encryption_keys.strip():
            problems.append("DATA_ENCRYPTION_KEYS must be set (a Fernet key) so data is encrypted at rest")
        if len(self.audit_log_hmac_key) < 32:
            problems.append("AUDIT_LOG_HMAC_KEY must be a random value of at least 32 characters")
        if self.postmark_inbound_address and len(self.postmark_webhook_password) < 24:
            problems.append("POSTMARK_WEBHOOK_PASSWORD must be at least 24 characters when email intake is on")
        if self.paddle_client_token and len(self.paddle_webhook_secret) < 16:
            problems.append("PADDLE_WEBHOOK_SECRET must be set when online payments are on, or anyone "
                            "could post a fake payment and upgrade a workspace")
        if self.paddle_client_token and self.paddle_environment not in ("sandbox", "production"):
            problems.append("PADDLE_ENVIRONMENT must be sandbox or production")
        if self.storage_backend.lower() == "minio" and "minioadmin" in (self.s3_access_key, self.s3_secret_key):
            problems.append("S3_ACCESS_KEY / S3_SECRET_KEY must not be the MinIO defaults")
        # Launch blockers that would otherwise fail quietly.
        if self.storage_backend.lower() != "minio":
            problems.append("STORAGE_BACKEND must be minio (S3-compatible): local disk is lost with the server "
                            "and cannot be shared by several API and worker instances")
        if self.redis_url.startswith("memory://"):
            problems.append("REDIS_URL must be a real Redis: memory:// is per process, so rate limits, "
                            "logout and login lockout would not hold across instances")
        if self.inline_audit_execution:
            problems.append("INLINE_AUDIT_EXECUTION must be false: audits run in Celery workers in production")
        if not self.smtp_host or not self.smtp_from:
            problems.append("SMTP_HOST and SMTP_FROM must be set so password reset emails can be sent")
        if not self.app_public_url.startswith("https://"):
            problems.append("APP_PUBLIC_URL must be an https:// address")
        if any(not o.startswith("https://") for o in self.cors_origin_list):
            problems.append("CORS_ORIGINS must all be https:// addresses")
        if not _private_or_tls(self.ollama_base_url):
            problems.append("OLLAMA_BASE_URL must be https:// or a private-network address: invoice text is "
                            "sent to the model, and Ollama has no login of its own")
        if problems:
            raise ValueError(f"Insecure configuration for ENVIRONMENT={self.environment}: "
                             + "; ".join(problems))
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_upload_type_list(self) -> list[str]:
        return [t.strip() for t in self.allowed_upload_types.split(",") if t.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
