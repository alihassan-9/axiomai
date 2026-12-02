# Axiom AI: Finance Baseline (Phase 4)

Status: **proposed baseline, awaiting your confirmation.** Your brief says Phase 4 happens only after you confirm finance is complete. This document and the CI gate are ready, but the git tag has not been created: section 6 has the commands for you to run.

This is the contract of the finance module: what it guarantees, how the guarantee is checked, and what must not change without review. Future harnesses for other industries must build beside it, not through it.

## 1. What is guaranteed

On every audit, for the document and records it is given:

1. **Exact arithmetic.**
   - Lines, subtotal, discount, freight, other charges, tax and withholding are recomputed in exact decimal arithmetic.
   - Any difference over 0.01 is a discrepancy with the expected value, the stated value and the difference.
2. **Missing evidence is never a pass.**
   - A check that cannot run produces an `unverifiable` finding.
   - The overall result is then `incomplete`, never `verified`.
3. **The LLM never decides.**
   - Official findings, savings and the exported report are deterministic.
   - LLM output can only be proposed: a correction proposal, or a summary kept only if every number in it is verified.
   - A proposal becomes official only through a recorded human decision, and is re-verified when accepted.
4. **Nothing is checked silently.** Every control appears in `scope` as performed, partial or not performed, with the reason. A check with no master data is not performed; it is never passed.
5. **Every finding is traceable.** Each has a stable `code`, a `kind`, a `severity`, a `citation` naming the record or the line, and, where money is involved, `amount_at_risk` and materiality.
6. **Review routing.** An audit goes to the review queue whenever:
   - any finding is critical;
   - any discrepancy is material;
   - the result is incomplete;
   - a correction is proposed;
   - the risk score is at or above the organisation's threshold;
   - or a duplicate, blocked vendor, bank change or split-invoice signal is found.

   The person who ran an audit cannot decide its review (admins can, recorded as a self-review).
7. **Money in the right currency.** Thresholds and materiality are in the base currency. Conversion uses configured FX rates only, never a guessed rate.
8. **Accountable orchestration.** The coordinator always runs the baseline agents (reading, arithmetic, controls, policy, risk, report); agents on request (correction, investigator) can only add findings or proposals, never remove one. Every decision is stored in a hash-chained journal with its reason, and a case that skips a baseline agent fails.
9. **Tenant isolation.** Every query is scoped to the caller's organisation.

## 2. The regression suite

```bash
cd backend
pip install -r requirements-dev.txt
pytest                                       # 159 unit and integration tests
python scripts/evaluate_finance.py --check   # ground truth vs eval/baseline.json
```

`--check` exits 1 when:
- a case that passed in the baseline fails;
- finding precision, finding recall or field accuracy falls;
- overcharge exactness, review routing, accounting or edge-case counts fall.

CI (`.github/workflows/ci.yml`) runs lint, the tests, `alembic upgrade head && alembic check`, and this check on every push and pull request.

**To make it a hard merge gate:**
- In GitHub, open Settings, Branches, and add a branch protection rule for `main`.
- Require the "backend" status check to pass before merging.

This repository setting cannot be applied from code.

Baseline at the time of writing (`eval/baseline.json`):
- 71 of 71 invoice cases (90 expected findings);
- precision 1.0, recall 1.0, field accuracy 1.0 (209 fields);
- review routing 61 of 61;
- accounting 12 of 12;
- edge cases 3 of 3.

**Changing the baseline:**
- **Adding cases:** add them to `eval/cases.py`, then run `--write-baseline`. The baseline must never fall without review.
- **When a label is wrong:** fix the label in its own commit, explaining why. Never edit a label to make a failing change pass.

## 3. Public interfaces

### Finding

```json
{"code": "MATH_LINE", "category": "math", "kind": "discrepancy", "severity": "high",
 "check": "...", "citation": "...", "formula": "...",
 "expected": 240.0, "actual": 285.0, "delta": 45.0,
 "amount_at_risk": 45.0, "amount_at_risk_base": 45.0, "material": false}
```

`kind` is `discrepancy`, `unverifiable` or `signal`. `severity` is `info`, `low`, `medium`, `high` or `critical`. Low-severity `unverifiable` findings are scope limits: they do not make an audit incomplete. Policy findings keep their existing shape, with `source` set to `rule-engine` or `rag-llm`.

### Audit result (`audits.findings_json`)

`invoice`, `normalized` (ISO `invoice_date`, `due_date`), `math_findings`, `control_findings`, `policy_findings`, `math_status`, `verification_status` (`verified` / `incomplete` / `discrepancies_found`), `scope` (`[{area, status, detail}]`), `risk` (`score`, `level`, `breakdown`, `materiality`, `fx_rate`, `largest_exposure_base`), `review_required`, `review_reasons`, `review` (after a decision), `proposed_correction`, `superseded_result` (after a correction is accepted), `orchestration` (`engine`, `fallback_reason`, `steps`), `matched_vendor`, `po_overcharge`, `exempt_categories`, `extraction_method`, `extraction_confidence`, `llm_summary`, `llm_summary_status`, `rag_unverified`, `math_passed`, `corrected`.

### Pipeline

Agent order is fixed: extraction, math_audit, controls, policy_check, correction, risk, report (`app/agents/orchestrator.py::_STEPS`). Each agent is `AuditState -> AuditState` (`app/agents/state.py`). The rules in `app/finance/` are pure functions over an invoice dict and the audit context documented in `app/finance/controls.py`.

### HTTP API

The existing endpoints plus `/reviews` and `/finance` are listed in [API.md](API.md).

### Finding codes

58 codes, from `app/finance/codes.py` (DATA_NOT_INVOICE added 2026-11-30):

| Code | Category | Kind | Default severity | Meaning |
|---|---|---|---|---|
| MATH_LINE | math | discrepancy | high | Line total is not quantity x unit price |
| MATH_SUBTOTAL | math | discrepancy | high | Subtotal is not the sum of line totals |
| MATH_TAX | math | discrepancy | high | Tax amount is not base x stated rate |
| MATH_TOTAL | math | discrepancy | critical | Grand total does not reconcile |
| DATA_NO_LINES | math | unverifiable | high | No line items could be read |
| DATA_LINE_INCOMPLETE | math | unverifiable | high | Line is missing quantity or unit price |
| DATA_LINE_TOTAL_MISSING | math | unverifiable | medium | Line has no stated total |
| DATA_TAX_RATE_MISSING | math | unverifiable | medium | Tax charged with no stated rate |
| DATA_TOTAL_MISSING | math | unverifiable | high | No grand total found |
| DATA_TOTAL_UNVERIFIABLE | math | unverifiable | high | No subtotal or complete lines |
| DATA_NOT_INVOICE | math | unverifiable | high | Document does not look like an invoice |
| DUP_FILE | duplicate | discrepancy | critical | Identical file already submitted |
| DUP_EXACT | duplicate | discrepancy | critical | Same vendor and invoice number already audited |
| DUP_NEAR | duplicate | signal | high | Possible duplicate: same vendor and amount |
| VENDOR_NO_MASTER | vendor | unverifiable | low | No vendor master data configured |
| VENDOR_MISSING | vendor | unverifiable | high | No vendor name found on the document |
| VENDOR_UNKNOWN | vendor | discrepancy | medium | Vendor not in vendor master |
| VENDOR_BLOCKED | vendor | discrepancy | critical | Vendor is blocked |
| VENDOR_PENDING | vendor | signal | medium | Vendor onboarding not complete |
| VENDOR_TAXID_MISMATCH | vendor | discrepancy | high | Tax ID differs from vendor master |
| VENDOR_BANK_CHANGED | vendor | discrepancy | critical | Bank account differs from vendor master |
| VENDOR_CURRENCY_MISMATCH | vendor | signal | medium | Invoice currency differs from vendor currency |
| PO_REQUIRED | matching | discrepancy | high | No PO reference although one is required |
| PO_NOT_FOUND | matching | discrepancy | high | Referenced PO does not exist |
| PO_CLOSED | matching | discrepancy | high | Referenced PO is closed or cancelled |
| PO_VENDOR_MISMATCH | matching | discrepancy | high | Invoice vendor differs from PO vendor |
| PO_CURRENCY_MISMATCH | matching | discrepancy | high | Invoice currency differs from PO currency |
| PO_LINE_NOT_ORDERED | matching | discrepancy | high | Invoiced item not on the PO |
| PO_PRICE_MISMATCH | matching | discrepancy | high | Unit price differs from the PO |
| PO_QTY_EXCEEDS_ORDER | matching | discrepancy | high | Invoiced quantity exceeds ordered |
| GRN_MISSING | matching | discrepancy | high | No goods receipt for the PO |
| GRN_QTY_SHORT | matching | discrepancy | high | Invoiced quantity exceeds quantity received |
| PO_CUMULATIVE_QTY | matching | discrepancy | high | Quantity invoiced to date exceeds ordered |
| PO_VALUE_EXCEEDED | matching | discrepancy | high | Value invoiced to date exceeds the PO value |
| GRN_CUMULATIVE_SHORT | matching | discrepancy | high | Quantity invoiced to date exceeds received |
| TAX_NO_RULES | tax | unverifiable | low | No tax rules configured for the jurisdiction |
| TAX_RATE_INVALID | tax | discrepancy | high | Tax rate not allowed for the jurisdiction |
| TAX_ID_MISSING | tax | discrepancy | medium | Tax charged but no vendor tax ID shown |
| TAX_ID_INVALID | tax | discrepancy | high | Vendor tax ID has an invalid format |
| TAX_CHARGED_ON_EXEMPT | tax | discrepancy | high | Tax charged on exempt or zero-rated items |
| TAX_EXEMPTION_UNSUPPORTED | tax | signal | medium | Exemption claimed but no rule supports it |
| TAX_REVERSE_CHARGE_CHARGED | tax | discrepancy | high | Vendor charged tax on a reverse-charge supply |
| TAX_REVERSE_CHARGE_NOTICE | tax | signal | low | Reverse-charge statement missing from invoice |
| DATE_MISSING | dates | unverifiable | medium | No invoice date found |
| DATE_UNPARSEABLE | dates | unverifiable | medium | Date could not be read |
| DATE_AMBIGUOUS | dates | signal | low | Day and month order is ambiguous |
| DATE_FUTURE | dates | discrepancy | high | Invoice date is in the future |
| DATE_DUE_BEFORE_ISSUE | dates | discrepancy | medium | Due date is before the invoice date |
| DATE_STALE | dates | signal | medium | Invoice is more than a year old |
| DATE_BEFORE_PO | dates | signal | medium | Invoice is dated before its PO |
| CURRENCY_UNKNOWN | currency | unverifiable | medium | Invoice currency not identified |
| FX_RATE_MISSING | currency | unverifiable | low | No FX rate to the base currency |
| ANOM_ROUND_AMOUNT | anomaly | signal | low | Total is a round amount |
| ANOM_BELOW_THRESHOLD | anomaly | signal | medium | Total sits just below an approval threshold |
| ANOM_SPLIT | anomaly | signal | high | Possible split invoices to avoid approval |
| ANOM_UNUSUAL_AMOUNT | anomaly | signal | medium | Amount unusual for this vendor |
| ANOM_WEEKEND | anomaly | signal | low | Invoice dated on a weekend |
| ANOM_NEW_VENDOR_LARGE | anomaly | signal | medium | First invoice from vendor is large |

Policy findings use their rule's `message` and severity (`source: rule-engine`), or are RAG findings capped at medium (`source: rag-llm`, reported only when the quote is verified).

### Scoring constants (`app/finance/risk.py`, `app/finance/controls.py`)

- **Severity points:** critical 40, high 20, medium 8, low 3. Signals score half. A material finding adds 10. The score is capped at 100.
- **Levels:** high is 60 or more, medium is 25 or more.
- **Always reviewed:** DUP_FILE, DUP_EXACT, DUP_NEAR, VENDOR_BLOCKED, VENDOR_BANK_CHANGED, ANOM_SPLIT.
- **Matching:** vendor name similarity 0.85; line description similarity 0.6.
- **Time windows:** an invoice is stale after 365 days; the split-invoice window is 7 days; "just below a threshold" means within 5% under it.
- **Arithmetic:** the tolerance is 0.01.

## 4. What must never change without review

A change to any of these is a change to audit conclusions. It needs a reviewer who understands the audit impact, an explicit note in the pull request, and an updated baseline if the expected results legitimately change:

1. The meaning, kind or default severity of an existing finding code, or removing or renaming a code (add new codes instead).
2. The arithmetic tolerance, the taxable-base candidates, or the rounding mode (ROUND_HALF_UP to the cent).
3. Anything that lets LLM output reach the official findings, savings or exported report without a human decision.
4. The rule that missing data yields `unverifiable`, and the definition of `verification_status`.
5. Review routing rules, the always-review list, scoring constants, matching thresholds and time windows.
6. Segregation of duties in review decisions.
7. The `findings_json` keys and the finding shape above (add keys; do not rename or remove).
8. Agent order and the "incomplete run fails" rule.
9. Tenant scoping of any query.
10. `eval/cases.py` labels and `eval/baseline.json`, except as described in section 2.

## 5. Known limits of this baseline

The baseline guarantees behaviour on the ground-truth set. It does not cover:
- **Accuracy on real-world invoices:** unmeasured.
- **The LLM and OCR paths:** unevaluated.
- **Tax registration lookup:** a tax ID's format is checked, its registration with the authority is not.
- **The production stack:** MinIO, Redis and Python 3.11 were not run. PostgreSQL was used once, on 2026-11-30: migrations 0001 to 0003 applied and the audit log trigger rejected UPDATE and DELETE.

See [FINANCE_VERIFICATION_REPORT.md](FINANCE_VERIFICATION_REPORT.md), section 7.

## 6. Freezing the baseline (for you to run)

Nothing has been committed. After you review the changes:

```bash
cd "D:/Axiom AI"
git checkout -b finance/baseline-v1
git add -A
git status                      # review: .env files must NOT be listed
git commit -m "Finance module v1: complete controls, review queue, ground-truth regression suite"
git push -u origin finance/baseline-v1
# open a pull request, let CI pass, merge to main, then tag the merge commit:
git checkout main && git pull
git tag -a finance-v1.0.0 -m "Finance baseline v1.0.0: 71/71 ground-truth cases, see docs/FINANCE_BASELINE.md"
git push origin finance-v1.0.0
```

The tag `finance-v1.0.0` marks the stable finance baseline. Phase 5 work (other harnesses) should branch from it and keep `python scripts/evaluate_finance.py --check` green.
