<div align="center">

# Axiom AI

**The invoice auditor that shows its math.** Axiom checks every vendor invoice before you pay it and proves each finding with the calculation behind it.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![Agents](https://img.shields.io/badge/Multi--agent-coordinator_%2B_8_agents-4285F4)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-green)

</div>

---

> Upload an invoice. Seconds later: "$45.00 overcharge on line 1: 8 × $30.00 = $240.00,
> invoice states $285.00", with the purchase order or policy clause that applies.

## What it catches

- **Overcharges:** wrong line totals, subtotals, tax and grand totals, and prices above the purchase order.
- **Billing past what was ordered or received:** quantities and value are matched against purchase
  orders and goods receipts across *all* earlier invoices, so a split bill cannot slip past the order.
- **Duplicates:** the same invoice sent twice, including with a changed number.
- **Tax errors:** wrong rates, tax charged on exempt or reverse-charge supplies, and malformed tax IDs
  (PK, GB, US, IN, AE, SA, DE, FR).
- **Vendor risk:** unknown or blocked vendors and changed bank details.
- **Policy breaches:** your spending rules, written as rules or as policy documents.

## Why finance teams can trust it

- **Every number is calculated, never guessed.** Arithmetic and matching are deterministic code with
  exact decimals. AI is used to read messy documents and to write summaries, and a summary that
  contains a figure the engine did not verify is rejected.
- **It says what it could not check.** Every audit lists each control as performed, partial or not
  performed, so missing data is never reported as a clean invoice.
- **People decide.** Risky invoices go to a review queue; nothing is approved automatically.
- **Tamper-evident history.** Every sensitive action is written to a keyed hash chain that admins can verify.
- **Your data stays yours.** Invoices and sensitive vendor fields are encrypted at rest, and the AI
  can run locally (Ollama), so documents never have to leave your servers.

## Status, stated plainly

Accuracy is measured on 71 test cases we built (61 synthetic records and 10 demo PDFs; all pass,
see [Evaluation](#evaluation)).
Accuracy on real customer invoices has **not** been measured yet; `scripts/evaluate_real.py`
exists to do that. Invoices arrive by upload or by email (a private forwarding address per
workspace, through Postmark; see [DEPLOYMENT.md](docs/DEPLOYMENT.md)). Billing and
accounting-system connections (QuickBooks, Xero and others) are not built yet.

## How it works (technical)

Neural extraction (OCR + LLM) reads the document, exact math (rational/Decimal) recomputes every
figure, finance controls match it against your vendors, orders and tax rules, and RAG over your
policy documents flags compliance issues, all with line-level citations.

## Stack

| Tier | Technology |
|---|---|
| Frontend | Next.js 16 (App Router, React 19, Tailwind v4), TanStack Query, Zustand, Recharts |
| API | FastAPI (Python 3.11, async SQLAlchemy 2.0), JWT + RBAC, SSE streaming |
| Workers | Celery + Redis (audit pipeline, policy indexing) |
| AI | Multi-agent coordinator (8 agents, shared case board, memory), Ollama (Llama 3.1 + bge-m3), exact rational arithmetic, FAISS, Tesseract |
| Data | PostgreSQL 16, Redis 7, MinIO (S3), per-org FAISS vector indexes |
| Ops | Docker Compose, GitHub Actions CI, structured logging |

## Quick start (Docker)

```bash
docker compose up --build -d
# optional but recommended enables LLM extraction, RAG evaluation, narratives:
docker compose exec ollama ollama pull llama3.1
docker compose exec ollama ollama pull bge-m3
```

- App: http://localhost:3000 register an organisation (first user becomes admin)
- API docs (OpenAPI): http://localhost:8000/api/docs
- MinIO console: http://localhost:9001 (minioadmin / minioadmin)

The platform degrades gracefully without Ollama: deterministic extraction, exact math audit,
and the structured rule engine all still work; only LLM re-extraction, RAG evaluation, and
prose narratives are skipped.

## Local development

```bash
# Backend
cd backend
python -m venv .venv && .venv/Scripts/activate   # Windows
pip install -r requirements.txt pytest
copy .env.example .env                            # adjust as needed
python scripts/init_db.py
uvicorn app.main:app --reload                     # http://localhost:8000

# Worker (or set INLINE_AUDIT_EXECUTION=true to skip)
celery -A app.workers.celery_app:celery_app worker --loglevel=INFO --pool=solo

# Frontend
cd frontend
npm install
npm run dev                                       # http://localhost:3000 (proxies /api/v1 to :8000)
```

Infrastructure for local dev: `docker compose up postgres redis minio -d`.

## Demo dataset

```bash
cd backend && python scripts/generate_demo_data.py
```

Creates `backend/demo_data/` with 10 mock invoices (clean, overcharge, tax error, policy
violations, messy layout, subtotal and grand total errors) and 2 policy PDFs. Upload the policies first, create the
"$500 software cap" rule in the Policy Manager, then audit each invoice.

Offline pipeline check without any services: `python scripts/smoke_pipeline.py`.

## Evaluation

```bash
cd backend && python scripts/evaluate_finance.py           # finance ground truth, offline, no LLM/DB
cd backend && python scripts/evaluate_finance.py --check   # also fail on regression (run in CI)
```

Runs 71 ground-truth invoice cases (61 synthetic records, known-correct and deliberately
flawed, plus the 10 demo PDFs), 12 journal and reconciliation cases and 3 edge cases through
the real pipeline, and scores every finding code (precision, recall, false positives and false
negatives), extracted fields, detected overcharge and review routing. Results are written to
[`docs/evaluation/FINANCE_EVAL_RESULTS.md`](docs/evaluation/FINANCE_EVAL_RESULTS.md); the
baseline that CI enforces is `backend/eval/baseline.json`. See
[`docs/FINANCE_VERIFICATION_REPORT.md`](docs/FINANCE_VERIFICATION_REPORT.md) and
[`docs/FINANCE_BASELINE.md`](docs/FINANCE_BASELINE.md).

### Accuracy on your own invoices

```bash
cd backend
python scripts/evaluate_real.py --template   # pre-fill a label JSON next to each invoice in real_invoices/
# correct every label against the paper invoice, then set "verified": true
python scripts/evaluate_real.py              # score verified labels, writes real_invoices/RESULTS.md
```

`real_invoices/` is git-ignored because customer invoices are confidential. Only labels marked
verified by a person are scored, so Axiom never grades its own unchecked output.

The original capstone harness (`python scripts/evaluate.py`, 10 cases, writes to
`submission/05_Prompts_and_Evaluation/`) is kept unchanged.

## Tests

```bash
cd backend && pip install -r requirements-dev.txt && pytest   # unit + integration (SQLite), no services
cd frontend && npx tsc --noEmit && npm run lint
```

## Project structure

```
GenAI Project/
├── backend/                 # FastAPI service (Python 3.11)
│   ├── app/
│   │   ├── agents/          # 5-agent pipeline: extraction, math_audit, policy_compliance,
│   │   │                    #   correction, report (+ orchestrator, state)
│   │   ├── ai/              # llm.py (Ollama), vector_store.py (FAISS RAG), pdf_text.py
│   │   ├── api/v1/          # auth, documents, audit, compliance, reports, admin
│   │   ├── core/            # config, database, security, deps, redis_client
│   │   ├── models/          # SQLAlchemy ORM (8 multi-tenant tables)
│   │   ├── schemas/         # Pydantic request/response models
│   │   └── services/        # events (SSE), audit_trail, storage
│   ├── scripts/             # init_db, generate_demo_data, smoke_pipeline, evaluate
│   ├── demo_data/           # 5 demo invoices + 2 policy PDFs
│   └── .env.example
├── frontend/                # Next.js 16 app (React 19, Tailwind v4)
│   └── src/{app,components,lib,stores,utils}/
├── docs/                    # ARCHITECTURE.md, API.md, DEPLOYMENT.md
├── submission/              # Capstone deliverables (report, slides, prompts, evaluation)
└── docker-compose.yml
```

## Configuration

All settings come from environment variables see [`backend/.env.example`](backend/.env.example)
(backend) and [`frontend/.env.local.example`](frontend/.env.local.example) (browser Supabase
keys for Google sign-in). **No real secrets are committed**; copy the examples and fill in your
own. Key choices: `REDIS_URL=memory://` for zero-infra dev; `DATABASE_URL` for local Docker
Postgres or a Supabase pooler; leave `SUPABASE_URL` blank to disable Google sign-in.

## Known issues & troubleshooting

| Symptom | Cause / fix |
|---------|-------------|
| `Connect call failed … :5432` | Postgres not reachable. Start `docker compose up postgres -d`, or use a Supabase **session pooler** URL (the direct `db.<ref>.supabase.co` host is IPv6-only and fails on many networks). |
| `… asyncpg … Invalid` on Supabase | URL-encode `@` in the password as `%40` and keep the `+asyncpg` driver + `?ssl=require`. |
| `revocation_check_skipped_redis_down` spam | Redis isn't running. Set `REDIS_URL=memory://` (in-process) or start `docker compose up redis -d`. |
| `error reading bcrypt version` | Harmless with `bcrypt==4.0.1` (pinned); older 4.1+ breaks passlib 1.7.4's version probe. |
| Google sign-in returns to login | In Supabase → Auth → URL Configuration add `http://localhost:3000/auth/callback` and set Site URL `http://localhost:3000`. |
| Messy invoice extracts 0 line items | Expected offline start Ollama (`ollama pull llama3.1`) so the LLM extraction path runs. |

## The agents

There is no fixed line from input to output. A **coordinator** looks at the case after every
step and decides which agent works next: baseline checks first, then whichever agent another
agent has asked for help, then risk and the report. Agents work on a shared **case board** but
see only the facts they declared and may change only the facts they own; they talk through
**messages** the board checks and stamps. Every decision is kept in a hash-chained journal,
shown on the audit page under "How the agents worked". Progress streams via Redis to SSE.

1. **Extraction**: pdfplumber/Tesseract + optional LLM, scored by grounding against the source text
2. **Math Audit**: exact Decimal/rational recomputation of lines, subtotal, discount, freight, tax and
   withholding; missing data is reported as "cannot verify", never as a pass
3. **Controls**: duplicates, vendor master, three-way match (PO and goods receipt), tax rates and
   tax IDs, dates, currency, anomaly and fraud signals
4. **Policy Compliance**: deterministic rule engine + FAISS RAG; RAG findings must quote real policy text
5. **Correction** (on request from Math): an LLM re-read when math fails on low-confidence data,
   stored as a proposal only
6. **Investigator** (on request from Controls): compares the invoice with long-term memory:
   an account confirmed as fraud or shared with another vendor, a new account for this vendor,
   a price above every earlier one or creeping up in small steps, a vendor back after a year of
   silence, a vendor with confirmed problems
7. **Risk & Review**: materiality in base currency, transparent risk score, routing to the human review queue
8. **Report**: deterministic report with findings, scope (what was not checked) and limitations;
   an optional LLM summary is kept only if every number in it is verified

## Documentation

- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) system design, data flows, schema
- [docs/API.md](docs/API.md) all ~34 REST endpoints
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) production deployment, scaling, security checklist
- [docs/FINANCE_BASELINE.md](docs/FINANCE_BASELINE.md) what the finance module guarantees and must not change
- [docs/FINANCE_VERIFICATION_REPORT.md](docs/FINANCE_VERIFICATION_REPORT.md) accuracy, edge cases, security review
- [docs/FINANCE_COMPLETION_PLAN.md](docs/FINANCE_COMPLETION_PLAN.md) acceptance criteria and build record

## License

Distributed under the MIT License. See [`LICENSE`](LICENSE) for details.

## Author

**Ali Hassan** · [LinkedIn](https://www.linkedin.com/in/ali-hassan-70bb9323b) · [GitHub](https://github.com/alihassan-9)
