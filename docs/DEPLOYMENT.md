# Deployment Guide

## Production

Use `deploy/docker-compose.prod.yml`, not the root `docker-compose.yml` (which is for
local development and publishes every port).

1. Create a **new** managed PostgreSQL database for production (for example a new
   Supabase project in the region your customers need). Use the session pooler
   (port 5432): the audit queue relies on session-level locks.
2. `cp deploy/.env.production.example deploy/.env.production` and fill in every value.
   Store `DATA_ENCRYPTION_KEYS` and `AUDIT_LOG_HMAC_KEY` in a password manager as well:
   a lost encryption key means lost data.
3. Point your domain's DNS at the server.
4. `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production run --rm models`
   (downloads the AI models once).
5. `docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.production up -d --build`

What this gives you:
- Only Caddy is reachable from the internet (HTTPS with automatic certificates).
- Database, Redis, file storage and the AI model are on a private network with no
  public access; invoice text never leaves it.
- A one-off `migrate` step runs schema migrations before the API and workers start
  (and a database lock stops two migrators running at once).
- Audits run in Celery workers: `--scale worker=3` adds capacity. A workspace's audits
  take turns (so duplicates are always caught); reading documents and different
  workspaces run in parallel.
- The application refuses to start with unsafe production settings (default secrets,
  missing encryption keys, local file storage, in-memory Redis, no email, non-HTTPS
  addresses, an AI model reachable over plain HTTP on a public address).

DDoS: the app limits requests per workspace and per visitor, and Caddy cuts off slow
connections, but a large network flood can only be absorbed upstream. Put the domain behind
a DDoS-filtering proxy or CDN (for example Cloudflare, proxied DNS on the free plan) and
allow ports 80/443 on the server only from that provider's address ranges. Then tell Caddy
to trust that provider (`trusted_proxies static <provider ranges>` with
`client_ip_headers CF-Connecting-IP` in the global `servers` block of `deploy/Caddyfile`),
otherwise every visitor appears to come from the provider and per-visitor limits stop working.

Operations you must arrange: database backups (managed provider plan with
point-in-time recovery), object storage durability (or a managed bucket instead of the
bundled MinIO), uptime monitoring of `https://<domain>/api/health`, and log retention.
Plans are changed with `python scripts/set_plan.py <org_id> <plan>`.


## Local / staging: Docker Compose

```bash
# 1. Secrets (anything beyond local dev)
echo "JWT_SECRET_KEY=$(openssl rand -hex 32)" > .env
echo "AUDIT_LOG_HMAC_KEY=$(openssl rand -hex 32)" >> .env
echo "DATA_ENCRYPTION_KEYS=$(python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')" >> .env

# 2. Build & start all 7 services
docker compose up --build -d

# 3. Pull models (one-time; ~5 GB)
docker compose exec ollama ollama pull llama3.1
docker compose exec ollama ollama pull bge-m3

# 4. Verify
curl http://localhost:8000/api/health
```

Services: `postgres`, `redis`, `minio`, `ollama`, `api` (FastAPI, 4 gunicorn workers),
`worker` (Celery), `frontend` (Next.js standalone). The API container runs
`scripts/init_db.py` on boot. It is safe to run repeatedly: an empty database is
migrated to the latest revision; a database created before migrations existed gets
its missing tables and is stamped at the baseline (`0001_baseline`); a migrated
database is upgraded.

## Database migrations

Schema changes flow through Alembic (`backend/alembic/versions/`):

```bash
cd backend
alembic revision --autogenerate -m "describe change"
alembic upgrade head
alembic check          # CI fails if the models and migrations disagree
```

`alembic/env.py` reads `DATABASE_SYNC_URL` and imports all models, so autogenerate
diffs the live DB against `app/models`.

## Startup guard

With `ENVIRONMENT` set to `staging` or `production`, the API refuses to start if
`JWT_SECRET_KEY` is a known default or shorter than 32 characters, or if MinIO
storage uses the `minioadmin` credentials, or if `DATA_ENCRYPTION_KEYS` or
`AUDIT_LOG_HMAC_KEY` (32+ characters) is missing. `JWT_ALGORITHM` accepts only HS256,
HS384 or HS512.

## Encryption at rest

`DATA_ENCRYPTION_KEYS` is a comma-separated list of Fernet keys. The first encrypts;
all of them decrypt. Encrypted: uploaded documents (on local storage and MinIO alike),
extraction JSON, audit findings, and vendor tax IDs and bank accounts. Documents are
always downloaded through the API, which decrypts them.

- **Enabling on an existing database:** data written before stays readable. Run
  `python scripts/encrypt_at_rest.py` (add `--dry-run` first) to encrypt it at once.
- **Rotating a key:** put the new key first (`new,old`), restart, run
  `scripts/encrypt_at_rest.py`, then remove the old key.
- **Losing every key loses the data.** Keep the keys in a secret manager, backed up
  separately from the database backups.

## Tamper-evident audit log

Each organisation's `audit_log` entries form a hash chain keyed with
`AUDIT_LOG_HMAC_KEY`. That key must never change: entries signed with an old key no
longer verify. `GET /api/v1/admin/audit-log/verify` (admin) recomputes the chain and
reports the first break. On PostgreSQL, migration `0002_controls_security` installs a
trigger that rejects UPDATE and DELETE on `audit_log`; a superuser can still disable
it, so for stronger assurance copy the latest `entry_hash` from the verify result to
an external, write-once store on a schedule.

## Online payments (Paddle)

Card payments go through Paddle Billing as Merchant of Record: Paddle takes the card,
adds sales tax or VAT, sends receipts and pays you out (wire or Payoneer). Stripe does
not accept businesses registered in Pakistan; Paddle does. Axiom never sees card data.
Until this is set up, change plans by hand with `scripts/set_plan.py`.

1. Apply for a Paddle account. Paddle reviews the website first: it must show the
   pricing page (`/pricing`), Terms, Privacy Policy and Refund Policy (`/legal/refunds`)
   under your company name, with the legal drafts finalised.
2. Start in the **sandbox** (sandbox-vendors.paddle.com). Create a product "Axiom" with
   two monthly prices matching `frontend/src/lib/pricing.ts` (Starter, Professional).
3. Developer tools → Authentication: create a **client-side token**. Developer tools →
   Notifications: add a destination `https://<domain>/api/v1/billing/paddle` for
   `subscription.created`, `subscription.updated`, `subscription.canceled`,
   `subscription.paused`, `subscription.resumed`; copy its secret key.
4. Set `PADDLE_ENVIRONMENT=sandbox`, `PADDLE_CLIENT_TOKEN`, `PADDLE_WEBHOOK_SECRET`,
   `PADDLE_PRICE_STARTER`, `PADDLE_PRICE_PROFESSIONAL` and restart. Admins now see
   "Upgrade" buttons on the Admin page. Pay with Paddle's test card and check the plan
   changes and a `billing.plan_change` entry appears in the activity log.
5. Repeat steps 2–4 in the live account with `PADDLE_ENVIRONMENT=production`.

How it stays safe: the webhook checks Paddle's HMAC signature over the raw body and
rejects signatures older than 5 minutes; a subscription is only attached to a workspace
when the payer is an admin of that workspace; replayed or out-of-order events, and an
old subscription ending after a new one started, change nothing. Customers cancel from
the link in Paddle's receipt email; the plan stays until the paid period ends, then
the workspace moves to Free with its data intact.

## Email intake (Postmark)

Each workspace gets a private forwarding address; every PDF, PNG or JPEG attached to an
email sent there is stored and audited automatically. Setup:

1. In Postmark, create a server and open its **Inbound** stream. Note the inbound
   address, for example `abc123@inbound.postmarkapp.com` (or set up your own inbound
   domain in Postmark and use an address on it).
2. Set these variables on the backend (and worker):
   - `POSTMARK_INBOUND_ADDRESS`: that address. Workspaces get `abc123+<token>@...`.
   - `POSTMARK_WEBHOOK_USER`: defaults to `postmark`.
   - `POSTMARK_WEBHOOK_PASSWORD`: a random value of at least 24 characters (the
     startup guard refuses less outside development).
3. Set the inbound webhook URL in Postmark to
   `https://POSTMARK_WEBHOOK_USER:POSTMARK_WEBHOOK_PASSWORD@<your-api-host>/api/v1/intake/postmark`.
   Postmark does not sign inbound webhooks; Basic auth in the URL is its documented
   protection. Postmark also publishes the IP ranges it sends webhooks from; allowing
   only those at your proxy adds a second layer.
4. Users see the address on the Upload page. Admins can issue a new one; mail to the
   old address is then answered with 403, which tells Postmark to stop retrying.

Behaviour worth knowing:
- Retries are safe: emails are recorded by Message-ID, so a redelivered email creates
  nothing new.
- Inline images in the email body (logos, signatures) are skipped; other attachments
  that are not PDF, PNG or JPEG, or whose bytes do not match their type, are skipped
  with a reason shown to the user.
- Anyone who knows a workspace's address can send invoices to it. Audits from email
  still go through review routing like any other, and the address can be rotated.
- Not built yet: a sender allow-list per workspace and spam filtering beyond what
  Postmark does. If two copies of the same email arrive at the same moment, the second
  is rejected as a duplicate, but its stored file is left behind in storage unreferenced.

## Scanned invoices in other languages

`OCR_LANGUAGES` (default `eng+ara`) lists the Tesseract language packs used for scans,
joined with `+`. The backend image installs `tesseract-ocr-ara`; for another language,
install its pack (for example `tesseract-ocr-urd` or `tesseract-ocr-deu`) in the
Dockerfile and add it here. If a listed pack is missing, OCR logs
`ocr_language_unavailable` and falls back to English. Arabic-Indic and Persian digits
are converted to ASCII before parsing, so amounts are audited the same way in any script.
Arabic OCR quality on real scans has not been measured yet: use
`scripts/evaluate_real.py` on a labelled sample before relying on it.

## Production checklist (V1)

**Secrets & config**
- [ ] `JWT_SECRET_KEY`, `DATA_ENCRYPTION_KEYS` and `AUDIT_LOG_HMAC_KEY` from the environment / a secret manager, never baked into images
- [ ] Real Postgres credentials; TLS (`?sslmode=require`)
- [ ] MinIO → S3 with IAM credentials, or harden MinIO (non-default root user, TLS)
- [ ] `ENVIRONMENT=production`, `CORS_ORIGINS` = exact frontend origin only

**Scaling**
- API is stateless - run multiple replicas behind a reverse proxy.
- Workers scale independently (`--concurrency` and replica count); audit throughput is
  worker-bound, not API-bound.
- Ollama needs a GPU for good latency, or set `LLM_ENABLED=false` (deterministic mode
  remains fully functional - extraction + math + rule engine still run).
- FAISS indexes live on the shared `vectorstore` volume - use RWX storage when running
  multiple workers. (pgvector is the documented path if you later want shared state.)
  Writers and readers of an index take a file lock (`.index.lock` in the organisation's
  folder), so the API and the workers never see a half-written index. File locks need a
  volume that supports them (a local or block volume; on NFS, check lock support).

**Monitoring**
- Structured JSON logs (structlog).
- The `audit_log` table is the compliance trail - back it up and never prune in place.

> Beyond V1 (not required to ship): Kubernetes/HPA, an API gateway, Prometheus metrics,
> and a managed Postgres/Redis. The Compose stack above is the supported V1 target.

## CI

`.github/workflows/ci.yml`: backend (ruff, pytest with unit and integration tests,
`alembic upgrade head && alembic check`, and the finance regression suite
`python scripts/evaluate_finance.py --check`), frontend (tsc + eslint + next build),
then a compose build. Install test tooling with `pip install -r requirements-dev.txt`.
