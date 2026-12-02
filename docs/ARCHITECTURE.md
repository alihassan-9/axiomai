# Architecture

## Tiers

```
Browser (Next.js 16 SPA/SSR)
   │  /api/v1/* proxied by Next rewrites (reverse proxy in prod)
   ▼
FastAPI (async)  ──── JWT auth · RBAC · rate limit · org scoping
   │ enqueue                                │ SSE (Redis pub/sub)
   ▼                                        ▼
Celery worker ── Google ADK 5-agent pipeline ── progress events
   │
   ├── PostgreSQL 16   (8 tables, multi-tenant via org_id)
   ├── Redis 7         (broker, cache, rate limit, pub/sub, token denylist)
   ├── MinIO           (raw PDFs, presigned 15-min URLs)
   ├── FAISS           (per-org policy vector index, disk-persisted)
   └── Ollama          (Llama 3.1 generation, bge-m3 embeddings)
```

## Repository layout

```
backend/
  app/
    core/        config (startup guard), async DB session, JWT/security, deps (auth+RBAC)
    models/      19 SQLAlchemy models: the original 8 (organisations, users, documents,
                 extractions, audits, violations, policies, audit_log) plus audit_settings,
                 vendors, purchase_orders, goods_receipts, tax_rules, fx_rates,
                 document_fingerprints, reviews, accounts, journal_entries, reconciliations
    schemas/     Pydantic request/response contracts
    api/v1/      auth, documents, audit, compliance, reports, admin, chat, reviews, finance
    agents/      orchestrator (Google ADK SequentialAgent, recorded sequential fallback)
                 + 7 agents: extraction, math_audit, controls, policy_compliance,
                 correction, risk, report. Pure functions over AuditState.
    finance/     the audit rules, pure and deterministic: codes (finding catalogue),
                 controls (duplicates, vendor, three-way match, tax, dates, currency,
                 anomalies), risk (materiality, score, review routing), dates, taxids,
                 text (matching), journal, reconciliation
    ai/          pdf_text (pdfplumber/OCR, page limit), llm (Ollama client), vector_store (FAISS)
    services/    audit_context (loads master data and history), audit_runner (worker-side
                 DB orchestration, review queue), report_queries, storage, events, audit_trail
    workers/     Celery app + tasks
  alembic/       migrations (0001_baseline)
  eval/          finance ground truth (cases.py) and the regression baseline (baseline.json)
  scripts/       init_db, evaluate_finance, sample_report, evaluate (legacy), generate_demo_data
  tests/         unit and integration tests (SQLite, no other infrastructure)
frontend/
  src/app/       14 routes: landing, auth/{login,register}, dashboard, upload, audits,
                 audit/[id], reviews, compliance, finance, accounting, reports, settings, admin
  src/components ui kit, app shell (sidebar/RBAC nav), providers
  src/lib/       axios client w/ refresh rotation, SSE hook, types
  src/stores/    zustand auth store
```

## Audit data flow

1. `POST /audit/run` validates org ownership, inserts `audits` row, commits, dispatches Celery task.
2. The worker downloads the file, extracts text (pdfplumber, Tesseract fallback; more than
   50 pages is refused), records the file's SHA-256, and builds the **audit context** from the
   database: settings, vendor master, earlier invoices, purchase orders, goods receipts, tax
   rules, FX rates and policy thresholds (`services/audit_context.py`).
3. The pipeline runs seven agents in a fixed order on Google ADK (sequential loop if ADK is
   unavailable; the engine used is recorded):
   extraction -> math_audit -> controls -> policy_check -> correction -> risk -> report.
   - **Extraction**: deterministic parser plus optional LLM, scored by grounding.
   - **Math Audit**: exact arithmetic including discounts, freight, other charges and withholding.
   - **Controls**: duplicates, vendor master, three-way match, tax rates and IDs, dates,
     currency, anomaly and fraud signals.
   - **Policy**: structured rules plus RAG findings whose quotes are verified.
   - **Correction**: an LLM re-read stored as a proposal only, never applied automatically.
   - **Risk & Review**: materiality in base currency, risk score, overall status, and the
     decision to queue for human review.
   - **Report**: the deterministic report, including scope and limitations.
4. `GET /audit/{id}/stream` (SSE) replays the last event then relays the channel live.
5. Results persist: `extractions`, `violations` (one row per finding), `audits.findings_json`,
   `narrative`, `savings_amount`, and a `reviews` row when review is required (earlier open
   reviews of the same document are marked superseded).
6. A reviewer decides in the queue (`/reviews`): confirm, accept the proposed correction (re-verified
   symbolically), or override with notes. The decision is appended to the report and the audit log.

## Key design decisions

- **Symbolic source of truth.** LLM output is never trusted for arithmetic: every relation is
  recomputed with SymPy rationals + Decimal; tolerance is 1 cent. `savings_amount` counts only
  overcharges.
- **Missing evidence is never a pass.** Every math finding has a `kind`: `discrepancy` (the
  numbers disagree) or `unverifiable` (a check could not run: no line items, no grand total,
  a line without quantity or price, tax charged with no rate). Each audit gets a
  `verification_status` of `verified`, `incomplete` or `discrepancies_found` (worst wins).
- **Grounding confidence.** Extraction confidence = fraction of extracted quantities and
  amounts that appear in the source text as a complete number token (exact value match, so
  45.00 is not grounded by 450.00).
- **The LLM never overrides the math.** When a re-extraction is at least as grounded and
  removes severe findings, the Correction agent stores it as `proposed_correction` and marks
  the audit `review_required`. The deterministic findings and savings stay the official result
  until a human accepts the proposal.
- **Deterministic report.** `audits.narrative` (shown in the UI and exported to PDF) is a
  template rendered from verified findings, including checks that could not run and the
  review status. An optional LLM prose summary is stored as `findings_json.llm_summary` only if
  every number in it appears in the template, and the UI labels it as AI-written.
- **RAG quotes are verified.** An LLM policy finding is reported only if its `policy_quote`
  appears (case and whitespace insensitive) in the retrieved policy text; others are kept in
  `findings_json.rag_unverified` and never counted as violations.
- **Orchestration is recorded.** Every audit stores `findings_json.orchestration`: the engine
  that ran (`google-adk` or `sequential`), the reason for any fallback, and a per-step trace. A
  run that did not complete all five steps fails.
- **Savings count once per document.** Totals use each document's latest completed audit, so
  reruns do not multiply an overcharge.
- **Hard vs. soft compliance.** Structured rules (JSON, deterministic) produce hard violations
  with exact citations. RAG+LLM findings are capped at severity `medium` and labelled
  `rag-llm` - advisory, never audit-grade on their own.
- **Graceful AI degradation.** No Ollama → deterministic extraction, template narratives,
  hash-based embeddings. The audit pipeline never hard-fails because a model is down.
- **Multi-tenancy.** Every tenant table carries `org_id`; every query in the API layer scopes
  on the authenticated user's org. Object keys and FAISS indexes are org-prefixed.
- **Token security.** 15-min access / 7-day refresh JWTs; refresh rotation with Redis jti
  denylist; logout revokes. RBAC: admin / analyst / viewer (viewer is read-only).
- **One audit at a time per organisation, in request order** (`app/services/audit_queue.py`).
  Every audit compares the invoice with earlier ones (duplicates, cumulative purchase-order
  quantity and value), so two invoices checked at the same moment could not see each other.
  A per-organisation lock (in-process, plus a PostgreSQL advisory lock across workers)
  serialises them, and an audit waits while an earlier-requested one is still pending or
  running. Organisations still run in parallel. Waits are bounded, and audits stuck for
  over 15 minutes are ignored, so one lost audit cannot block the queue.
- **Upload order decides "earlier".** History and file-duplicate checks only consider
  documents uploaded before the one being audited, so the second of two copies is the
  duplicate whatever order the audits finish in, and re-checking the original stays clean.
- **No audit is left "checking" forever.** With inline execution, audits interrupted by a
  restart are re-run at start-up (`audit_runner.recover_interrupted`); results are written
  in one commit at the end, so a re-run cannot duplicate rows. A Celery worker redelivers
  its own tasks (late acks).
- **The PDF stays out of the ADK session.** Google ADK copies session state on every step;
  carrying the document through it took 47.8 s against 3.9 s for the same stages, so the
  bytes are handed to each stage directly. ADK is imported in the background at start-up
  (it takes about 46 s on a laptop), not inside the first audit.

## Database schema (core columns)

| Table | Purpose | Notable columns |
|---|---|---|
| organisations | tenant root | plan_tier |
| users | identity + RBAC | email (unique), role, password_hash (bcrypt) |
| documents | upload registry | type (invoice/policy), s3_key, status |
| extractions | structured invoice JSON | raw_json, confidence, method |
| audits | audit runs | status, findings_json, narrative, savings_amount |
| violations | individual findings | category (math, policy, duplicate, vendor, matching, tax, dates, currency, anomaly), severity, detail_json (includes `code`) |
| policies | structured rules | rule_json {rules:[…]}, is_active |
| audit_log | append-only trail (by the API; not enforced in the database) | action, entity, ip_address, detail, timestamp |
| audit_settings | per-org audit configuration | jurisdiction, base_currency, date_order, materiality_amount, approval_threshold, po_required_above, review_risk_score |
| vendors | vendor master | name, normalized_name, tax_id, bank_account, country, currency, status |
| purchase_orders | POs for three-way match | po_number, vendor_name, currency, order_date, lines, status |
| goods_receipts | what was received | po_number, receipt_number, received_date, lines |
| tax_rules | allowed tax rates | jurisdiction, category, rate, effective_from, effective_to |
| fx_rates | conversion to base currency | currency, rate, rate_date |
| document_fingerprints | exact duplicate detection | doc_id, sha256 |
| reviews | human review queue | audit_id, status, reasons, risk_score, decision, notes, reviewer_id |
| accounts | chart of accounts | code, name, type, is_active |
| journal_entries | validated postings | lines, source_audit_id, findings, valid |
| reconciliations | bank vs ledger runs | result_json |
