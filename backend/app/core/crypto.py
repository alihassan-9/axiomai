"""Encryption at rest for documents and sensitive columns.

Fernet (AES-128-CBC with HMAC-SHA256, from the ``cryptography`` package) with a
MultiFernet key ring: the first key of DATA_ENCRYPTION_KEYS encrypts, every key
decrypts, so keys can be rotated by putting the new key first and re-saving data
(``scripts/encrypt_at_rest.py``).

Stored values carry a marker so data written before encryption was enabled stays
readable: text columns start with ``enc:v1:``, files with ``AXENC1``. Anything
without the marker is returned unchanged and is encrypted the next time it is saved.

Development without DATA_ENCRYPTION_KEYS derives a key from the JWT key so local
data is still encrypted; the production guard in ``app.core.config`` refuses to
start without an explicit key, because a derived key would change with the JWT key.
"""
import base64
import hashlib
import json
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from sqlalchemy.types import Text, TypeDecorator

from app.core.config import settings

TEXT_MARKER = "enc:v1:"
FILE_MARKER = b"AXENC1"


class DecryptionError(Exception):
    """A marked value that no configured key can decrypt (wrong or missing key)."""


def _derived_key(secret: str, purpose: str) -> bytes:
    return base64.urlsafe_b64encode(hashlib.sha256(f"axiom:{purpose}:{secret}".encode()).digest())


def _keys() -> list[bytes]:
    keys = [k.strip().encode() for k in settings.data_encryption_keys.split(",") if k.strip()]
    derived = _derived_key(settings.jwt_secret_key, "data")
    if not keys:
        return [derived]
    # Data saved before DATA_ENCRYPTION_KEYS was set was encrypted with the derived key.
    # Dropping it the moment a real key is configured would make that data unreadable,
    # so it stays as a decrypt-only fallback (MultiFernet encrypts with the first key
    # only) until scripts/encrypt_at_rest.py has re-saved everything with the real key;
    # then set DECRYPT_WITH_DERIVED_KEY=false.
    if settings.decrypt_with_derived_key and derived not in keys:
        keys.append(derived)
    return keys


@lru_cache
def _ring() -> MultiFernet:
    return MultiFernet([Fernet(k) for k in _keys()])


def reset_keys() -> None:
    """Forget cached keys (tests, or after changing settings at runtime)."""
    _ring.cache_clear()


def encrypt_bytes(data: bytes) -> bytes:
    return FILE_MARKER + _ring().encrypt(data)


def decrypt_bytes(data: bytes) -> bytes:
    if not data.startswith(FILE_MARKER):
        return data  # stored before encryption was enabled
    try:
        return _ring().decrypt(data[len(FILE_MARKER):])
    except InvalidToken as exc:
        raise DecryptionError("stored file cannot be decrypted with the configured keys") from exc


def is_encrypted_bytes(data: bytes) -> bool:
    return data.startswith(FILE_MARKER)


def encrypt_text(value: str) -> str:
    return TEXT_MARKER + _ring().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_text(value: str) -> str:
    if not value.startswith(TEXT_MARKER):
        return value
    try:
        return _ring().decrypt(value[len(TEXT_MARKER):].encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise DecryptionError("stored value cannot be decrypted with the configured keys") from exc


def audit_log_key() -> bytes:
    """Key that signs the audit log chain (fixed for the life of the log)."""
    if settings.audit_log_hmac_key:
        return settings.audit_log_hmac_key.encode()
    return hashlib.sha256(f"axiom:audit-log:{settings.jwt_secret_key}".encode()).digest()


class EncryptedText(TypeDecorator):
    """A string column stored encrypted. Empty strings stay empty (nothing to hide,
    and code tests ``if vendor.bank_account``)."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect) -> str | None:
        if value is None or value == "":
            return value
        return encrypt_text(str(value))

    def process_result_value(self, value: Any, dialect) -> str | None:
        return value if value is None else decrypt_text(value)


class EncryptedJSON(TypeDecorator):
    """A JSON value stored as encrypted text. Rows written by the earlier plain JSON
    column read back as before."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect) -> str | None:
        if value is None:
            return None
        return encrypt_text(json.dumps(value, separators=(",", ":"), default=str))

    def process_result_value(self, value: Any, dialect) -> Any:
        if value is None:
            return None
        if not isinstance(value, str):
            return value  # driver already decoded a legacy JSON value
        return json.loads(decrypt_text(value)) if value else None
