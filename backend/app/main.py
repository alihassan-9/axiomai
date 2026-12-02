"""FastAPI application entrypoint."""
import time

import structlog
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from jose import JWTError

from app.api.v1 import (accuracy, admin, audit, auth, billing, chat, compliance, documents, finance, finance_import, inbound,
                        intake, integrations, reports, reviews)
from app.core.config import settings
from app.core.security import decode_token, get_redis

log = structlog.get_logger(__name__)

app = FastAPI(
    title=settings.app_name,
    version="1.0.0",
    description="AI-Powered Financial Compliance & Invoice Audit Platform",
    # The interactive docs list every endpoint and field: useful while building, a free map
    # for attackers in production.
    docs_url=None if settings.environment == "production" else "/api/docs",
    redoc_url=None,
    openapi_url=None if settings.environment == "production" else "/api/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


def _rate_identity(request: Request) -> str:
    """Organisation from a valid access token, else client IP.

    Middleware runs before route dependencies, so the token is decoded here
    (signature and expiry checked, no database call). Behind a proxy every
    anonymous user shares the proxy IP; authenticated traffic is per org."""
    auth = request.headers.get("authorization", "")
    key = request.headers.get("x-api-key", "") or (auth[7:] if auth.lower().startswith("bearer axk_") else "")
    if key:  # system traffic: its own budget per key, so an integration cannot starve the people
        from app.services.api_keys import prefix_of
        prefix = prefix_of(key.strip())
        return f"apikey:{prefix}" if prefix else f"ip:{request.client.host if request.client else 'anon'}"
    if auth.lower().startswith("bearer "):
        try:
            org_id = decode_token(auth[7:], "access").get("org_id")
            if org_id:
                return f"org:{org_id}"
        except JWTError:
            pass
    return f"ip:{request.client.host if request.client else 'anon'}"


_SECURITY_HEADERS = {
    # Browsers only honour HSTS over HTTPS, so it is harmless on local HTTP.
    "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Hardening headers on every response; API data (invoices, findings, staff
    records) must not be kept in browser or proxy caches."""
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(name, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
        # The API returns data and files, never pages, so nothing may run script. (Not
        # applied to /docs, whose Swagger UI loads its scripts from a CDN.) Stored
        # files are shown in an <iframe> by the frontend, so only its origins may frame them.
        if response.headers.get("content-type", "").startswith("application/json"):
            response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            response.headers.setdefault("X-Frame-Options", "DENY")
        else:
            ancestors = " ".join(settings.cors_origin_list) or "'none'"
            # frame-ancestors only: a stricter policy can blank the browser's own PDF viewer.
            response.headers.setdefault("Content-Security-Policy", f"frame-ancestors {ancestors}")
    return response


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    """Fixed-window rate limit per organisation (per IP when unauthenticated)."""
    if request.url.path.startswith("/api/"):
        identity = _rate_identity(request)
        key = f"ratelimit:{identity}:{int(time.time() // 60)}"
        try:
            redis = get_redis()
            count = await redis.incr(key)
            if count == 1:
                await redis.expire(key, 90)
            if count > settings.rate_limit_per_minute:
                return JSONResponse({"detail": "Rate limit exceeded"},
                                    status_code=status.HTTP_429_TOO_MANY_REQUESTS)
        except Exception as exc:  # noqa: BLE001 - Redis outage must not take the API down
            log.warning("rate_limit_check_failed", error=str(exc))
    return await call_next(request)


if settings.inline_audit_execution:
    # Audits run inside this process: load the orchestration framework now rather than
    # inside the first user's audit, then finish any audit a restart interrupted, so it
    # does not show "Checking" forever. (A Celery worker redelivers its own tasks.)
    import threading

    def _start_background_work() -> None:
        from app.agents.orchestrator import warm_up
        from app.services.audit_runner import recover_interrupted
        warm_up()
        try:
            recover_interrupted()
        except Exception as exc:  # noqa: BLE001 - recovery is best-effort; users can press "Check again"
            log.warning("audit_recovery_failed", error=str(exc))

    threading.Thread(target=_start_background_work, name="audit-startup", daemon=True).start()


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": settings.app_name, "version": "1.0.0"}


for router in (accuracy.router, auth.router, documents.router, audit.router, compliance.router,
               reports.router, admin.router, chat.router, reviews.router, finance.router, finance_import.router,
               intake.router, billing.router, inbound.router, integrations.router):
    app.include_router(router, prefix=settings.api_v1_prefix)
