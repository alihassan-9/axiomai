# API Reference

Base URL: `/api/v1` · Auth: `Authorization: Bearer <access_token>` · Interactive docs: `/api/docs`

Roles: **admin** (everything), **analyst** (mutations except admin), **viewer** (read-only).

## Auth: `/auth`

| Method | Path | Role | Description |
|---|---|---|---|
| POST | /auth/register | None | Create organisation + first admin user; returns token pair |
| POST | /auth/login | public | Issue access (15 min) + refresh (7 d) tokens; `password_change_required` is true for an invited user still on a temporary password |
| POST | /auth/refresh | None | Rotate refresh token (old one revoked) |
| POST | /auth/logout | any | Revoke the presented access token |
| GET | /auth/me | any | Current user profile |
| PUT | /auth/me | any | Update name / password (a new password requires `current_password` and must differ from it). Changing the password ends every other session; the response's `tokens` is the caller's new session |
| POST | /auth/2fa/verify | public | Second sign-in step: `{mfa_token, code}` (app code or recovery code) for a token pair. Login and OAuth return `mfa_required: true` and an `mfa_token` (5 min) instead of tokens when the user has two-factor sign-in on |
| POST | /auth/2fa/setup | any | Start setup: returns `secret` and `otpauth_uri` for an authenticator app |
| POST | /auth/2fa/enable | any | Confirm with a `code`; returns 8 one-time `recovery_codes` (shown once) |
| POST | /auth/2fa/disable | any | `{password, code}`; refused when the workspace requires 2FA |
| POST | /auth/2fa/recovery-codes | any | `{code}`: replace all recovery codes |
| POST | /auth/password-reset/request | public | `{email}`: emails a single-use 30-minute link; same answer for unknown addresses; 3 per address per hour |
| POST | /auth/password-reset/confirm | public | `{token, password}`: sets the password and ends every session |
| POST | /auth/logout-everywhere | any | End every session of the caller on every device |

Sign-in protection: 5 wrong passwords or codes per email address lock it for 15 minutes (HTTP 429), counted the same for unknown addresses. Every token carries the user's session version, so a password change or reset invalidates all older tokens. In a workspace that requires 2FA, members without it get 403 `Two-factor sign-in required` everywhere except `/auth/me`, `/auth/2fa/setup`, `/auth/2fa/enable` and logout.

A user with `must_change_password` (every invited user) gets 403 `"Password change required"`
from every endpoint except `GET /auth/me`, `PUT /auth/me` and `POST /auth/logout` until a new
password is set.

## Documents: `/documents`

| Method | Path | Role | Description |
|---|---|---|---|
| POST | /documents/upload | analyst | Multipart invoice upload (PDF/PNG/JPG, ≤25 MB); 402 when this month's plan limit is used (re-checking an uploaded invoice is free) |
| POST | /documents/policy/upload | analyst | Policy PDF → chunked + embedded into org RAG index |
| GET | /documents | any | List org documents (`?type=invoice\|policy`) |
| GET | /documents/{id} | any | Metadata + processing status |
| GET | /documents/{id}/preview | any | 15-min signed link, served decrypted by the API (files are encrypted at rest) |
| GET | /documents/{id}/extracted | any | Latest structured extraction JSON |
| DELETE | /documents/{id} | analyst | Soft delete (+ vector index removal for policies) |
| PUT | /documents/{id}/recovery | analyst | Record what happened to the overcharge: `{status: ""\|claimed\|recovered\|written_off, amount, note}`; logged |

## Audit: `/audit`

| Method | Path | Role | Description |
|---|---|---|---|
| POST | /audit/run | analyst | Start an audit under the agent coordinator (202; body `{doc_id}`) |
| GET | /audit | any | Paginated list (`page`, `page_size`, `status_filter`) |
| GET | /audit/{id} | any | Full report incl. violations |
| GET | /audit/{id}/stream | any | SSE progress events (`step`, `status`, `progress`) |
| POST | /audit/{id}/rerun | analyst | Re-audit same document with current policies |
| GET | /audit/{id}/export?format=csv\|pdf | any | Download report: CSV has a header block, every finding (code, kind, severity, materiality, expected/actual, citation, source) and the scope; PDF has the full report text and a findings register |

`findings_json` of a completed audit (stable keys, see docs/FINANCE_BASELINE.md):
`invoice`, `normalized`, `math_findings`, `control_findings`, `policy_findings`, `math_status`,
`verification_status` (`verified` / `incomplete` / `discrepancies_found`), `scope`, `risk`,
`review_required`, `review_reasons`, `review` (after a decision), `proposed_correction`,
`orchestration`, `extraction_method`, `extraction_confidence`, `llm_summary`, `llm_summary_status`,
`exempt_categories`. The invoice may carry `tax_treatment` (`reverse_charge`, `exempt`, `zero_rated`)
when the document states it.

## Reviews: `/reviews`

| Method | Path | Role | Description |
|---|---|---|---|
| GET | /reviews?status_filter=pending\|decided\|superseded\|all | any | Review queue, highest risk first |
| GET | /reviews/by-audit/{audit_id} | any | Review history of one audit |
| POST | /reviews/{id}/decide | analyst | `{decision: confirm\|accept_correction\|override, notes}`; override needs notes (10+ chars); the user who ran the audit gets 403 unless admin (recorded as self-review) |

## Finance records and accounting: `/finance`

| Method | Path | Role | Description |
|---|---|---|---|
| GET / PUT | /finance/settings | any / admin | Jurisdiction, base currency, date order, materiality, approval and PO thresholds, price tolerance, duplicate window, review score |
| GET / POST | /finance/vendors | any / analyst | Vendor master (status approved, pending or blocked; tax ID; bank account; country; currency) |
| PUT / DELETE | /finance/vendors/{id} | analyst | Update (before and after logged) / delete |
| GET / POST | /finance/employees | admin | Staff register for the conflict-of-interest check (name, employee code, tax ID, bank account, active). Tax ID and bank account are encrypted at rest and returned only masked (`tax_id_masked`, `bank_account_masked`, e.g. `****6702`) |
| PUT / DELETE | /finance/employees/{id} | admin | Update (a blank or omitted `tax_id` / `bank_account` keeps the stored value; masked before and after logged) / delete |
| GET / POST | /finance/purchase-orders | any / analyst | Purchase orders with lines `{description, quantity, unit_price}` |
| DELETE | /finance/purchase-orders/{id} | analyst | Delete |
| GET / POST | /finance/receipts | any / analyst | Goods receipts against a PO, lines `{description, quantity}` |
| DELETE | /finance/receipts/{id} | analyst | Delete |
| GET / POST | /finance/tax-rules | any / admin | Allowed rate per jurisdiction and category (`rate` as a fraction, 0.18 = 18%); `treatment` is `standard`, `exempt` or `zero_rated` (rate must be 0), or `reverse_charge` (the rate the buyer self-accounts at on supplies from vendors in other countries; set it in your own jurisdiction) |
| DELETE | /finance/tax-rules/{id} | admin | Delete |
| GET / POST | /finance/fx-rates | any / admin | 1 unit of currency = rate units of base currency; latest per currency is used |
| GET / POST | /finance/accounts | any / admin | Chart of accounts |
| POST | /finance/journal-entries/validate | any | Check an entry without saving; `source_audit_id` checks the AP posting of an audited invoice |
| GET / POST | /finance/journal-entries | any / analyst | Saved entries with their validation findings |
| GET / POST | /finance/reconciliations | any / analyst | Bank vs ledger matching; returns matched, unmatched, duplicates, invalid rows, difference |

Dates in request bodies accept ISO or printed formats and are stored as ISO; an
impossible date (31/02/2026) is a 422.

## Compliance: `/compliance`

| Method | Path | Role | Description |
|---|---|---|---|
| GET | /compliance/policies | any | List structured policies |
| POST | /compliance/policies | analyst | Create policy with rules (see below) |
| PUT | /compliance/policies/{id} | analyst | Update name/rules/active flag |
| DELETE | /compliance/policies/{id} | analyst | Remove policy |
| POST | /compliance/check | any | Evaluate an invoice JSON without a full audit |
| GET | /compliance/violations | any | Historical violation log |

Rule shape (a rule states the **violation condition**):

```json
{
  "field": "line_items[].line_total",
  "operator": "gt",
  "value": 500,
  "when": {"category": "Software"},
  "severity": "high",
  "message": "Software spend cap is $500 per invoice"
}
```

Operators: `lt lte gt gte eq neq in not_in contains`. `line_items[].x` applies per line.

## Reports: `/reports`

| Method | Path | Description |
|---|---|---|
| GET | /reports/summary | Totals, compliance score, savings, document count, recovery funnel (open, claimed, recovered, written off), plan |
| GET | /reports/value?days=30&format=pdf\|json | One-page value report for management: money found and recovered, top problems, top vendors, fraud warnings |
| GET | /reports/trends?days=30 | Daily audits / violations / savings series |
| GET | /reports/savings | Top recoveries with audit links |
| GET | /reports/vendor/{name} | Per-vendor history and discrepancy stats |
| POST | /reports/export?days=30 | CSV of audits in range |

## Accuracy: `/accuracy`

| Method | Path | Role | Description |
|---|---|---|---|
| GET | /accuracy?days=90 | any | Accuracy on this workspace's invoices: flag precision (confirmed or accepted reviews over all decided reviews) and missed rate (passed audits later reported as missing a problem) |
| POST | /accuracy/audits/{id}/feedback | analyst | `{kind: missed_problem \| false_alarm, notes}` (notes at least 10 characters) |

## CSV import: `/finance/import`

| Method | Path | Role | Description |
|---|---|---|---|
| POST | /finance/import/{vendors\|purchase-orders\|receipts\|employees}?dry_run= | analyst (employees: admin) | Multipart `file` (CSV, 5 MB, 20,000 rows). Every row is validated first; any problem returns 422 with `problems` by row number and imports nothing. Re-imports update instead of duplicating; changed vendor bank accounts are returned and logged masked. Column list in `app/api/v1/finance_import.py` |

## Admin: `/admin` (admin only)

| Method | Path | Description |
|---|---|---|
| GET | /admin/users | Org members |
| POST | /admin/users/invite | Create member with one-time temporary password (402 when the plan's user limit is reached) |
| PUT | /admin/users/{id}/role | Change RBAC role (self-demotion blocked) |
| GET | /admin/usage | Documents, audits, storage; the plan in force (an ended trial shows `free`), invoices uploaded this month and the monthly limit, users and the user limit, `require_2fa` |
| PUT | /admin/security | `{require_2fa}`: require two-factor sign-in for every member (the admin must have it on first) |
| GET | /admin/export | Zip of every record (JSON, sensitive fields readable) and every stored document; no password hashes or 2FA secrets |
| POST | /admin/sample-data | Empty workspace only: load 10 labelled sample invoices and 2 spending rules, and audit them (409 if invoices exist) |
| POST | /admin/workspace/delete | `{organisation_name, password, code?}`: permanently delete every file, record and user. Only the append-only activity log remains |
| GET | /admin/audit-log | System audit trail; each entry carries `seq`, `prev_hash` and `entry_hash` |
| GET | /admin/audit-log/verify | Recompute the organisation's hash chain: `{valid, entries_checked, legacy_unchained, head_seq, first_break}` |

## Email intake: `/intake`

Enabled only when `POSTMARK_INBOUND_ADDRESS` is set (see DEPLOYMENT.md).

| Method | Path | Description |
|---|---|---|
| GET | /intake/email | `{enabled, address, recent}`: the workspace's forwarding address (issued on first call) and the last 20 emails received |
| POST | /intake/email/rotate | Admin only. Issue a new address; mail to the old one is refused with 403 from then on |
| POST | /intake/postmark | Postmark inbound webhook, HTTP Basic auth (not a user token). Each PDF, PNG or JPEG attachment passes the upload checks, is stored, and an audit is queued. Returns `{status, accepted, rejected}` where status is `processed`, `no_invoices` or `duplicate` (same Message-ID already handled). 401 bad credentials, 403 unknown address, 404 intake disabled |

## Errors

Standard FastAPI shape `{"detail": "..."}` with 401 (unauthenticated/expired), 403 (RBAC),
404 (not found or cross-org access), 409 (conflict), 413/415/422 (upload validation: size,
type, and file content must match the declared type), 429 (rate limit: 100 requests per
minute per organisation, per IP when unauthenticated).

## Integrations and the system API

### Accounting connections (admins; credentials encrypted at rest, never returned)

| Method | Path | Purpose |
|---|---|---|
| GET | /integrations | Each provider (`odoo`, `zoho_books`): connected, status, last sync, safe settings only |
| PUT | /integrations/{provider} | Save credentials after a live test. Odoo: `{url, database, username, api_key}` (public HTTPS address only). Zoho Books: `{region, client_id, client_secret, code, organization_id?}`; the one-time code is exchanged for a refresh token |
| POST | /integrations/{provider}/sync | Pull vendors and purchase orders now; invalid source records are skipped and listed; vendor bank changes are logged |
| DELETE | /integrations/{provider} | Disconnect and erase the credentials (imported records stay) |

### API keys (admins)

| Method | Path | Purpose |
|---|---|---|
| GET | /admin/api-keys | Keys with prefix, scopes, last use, revocation (never the key) |
| POST | /admin/api-keys | `{name, scopes}`; scopes: `invoices:write`, `records:write`, `audits:read`. Returns the key once; only its SHA-256 hash is stored. Max 20 active per workspace |
| DELETE | /admin/api-keys/{id} | Revoke at once |

### System API (`X-Api-Key: axk_...` or `Authorization: Bearer axk_...`)

Keys reach only these endpoints, never user, admin or billing routes. Rate-limited per key. Every call is in the activity log with the key's prefix.

| Method | Path | Scope | Purpose |
|---|---|---|---|
| POST | /inbound/invoices?reference= | invoices:write | Multipart `file` (PDF, PNG, JPEG): stored and audited (202, returns `audit_id`). Plan limits apply |
| POST | /inbound/records/{vendors\|purchase-orders\|receipts}?dry_run= | records:write | `{"items": [...]}` (same fields as CSV import); all or nothing; up to 5,000 items |
| GET | /inbound/audits/{id} | audits:read | Status, result, overcharge, review flag, risk score and findings |

