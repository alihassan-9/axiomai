# Axiom AI: Finance Completion Plan and Build Record (Phases 1 and 2)

Date: 2026-11-28. Companion documents: [FINANCE_CAPABILITY_REPORT.md](FINANCE_CAPABILITY_REPORT.md)
(Phase 0 findings), [FINANCE_VERIFICATION_REPORT.md](FINANCE_VERIFICATION_REPORT.md) (Phase 3),
[FINANCE_BASELINE.md](FINANCE_BASELINE.md) (Phase 4).

You asked for the whole plan to be built in one go, so this document records three things:
- the definition of "finance complete";
- the build order that was followed;
- the status of every criterion, with the test or evaluation case that proves it.

"Met" means an automated test or ground-truth case checks it and passes. "Partial" means part of the criterion is checked and the rest is not. "Not met" means it is not done.

---

## 1. Definition of "finance complete": acceptance criteria

Each criterion is derived from the Phase 0 checklist and is testable.

### Evidence and extraction

| # | Criterion | Status | Evidence |
|---|---|---|---|
| A1 | Extracts vendor, invoice number, invoice date, due date, PO number, currency, vendor tax ID, bank account, line items, subtotal, discount, shipping, other charges, tax rate, tax amount, withholding and grand total from well-formed text and table PDFs | Met | 209 field checks, 100% (`eval/cases.py`, `tests/test_finance_rules.py::test_extracts_finance_fields`) |
| A2 | Parses amounts in US and European formats, accounting negatives and currency marks; a date is never read as an amount | Met | `tests/test_amounts_and_currency.py` |
| A3 | Identifies the currency from ISO codes or symbols, and reports it as unknown instead of guessing when only "Rs" is shown | Met | GT27, GT33, GT41, GT46 |
| A4 | Parses dates in ISO, numeric and textual forms; flags ambiguous day/month order and impossible dates | Met | `test_parse_date` (10 cases), GT34, GT45 |
| A5 | Extraction accuracy is measured on real (not synthetic) invoices and on the LLM path | **Not met** | Only synthetic and demo documents exist; the LLM path is not evaluated (see 4.1) |
| A6 | Scanned documents are read by OCR | **Partial** | Code path exists; Tesseract was not installed in this environment, so only the "no OCR available" behaviour is verified (edge case 3) |

### Verification

| # | Criterion | Status | Evidence |
|---|---|---|---|
| B1 | Recomputes line totals, subtotal, tax and grand total exactly, 1 cent tolerance | Met | `tests/test_math_audit.py`, GT03 to GT06, GT31 |
| B2 | Handles discounts, taxable and untaxed freight, other charges and withholding without false positives | Met | GT07, GT08, GT36, `test_finance_rules.py` |
| B3 | Missing or unreadable data is reported as "cannot verify", never as verified | Met | GT28, GT29, GT44, GT45, edge case 3 |
| B4 | The LLM can never change the official result; corrections are proposals for a human | Met | `test_correction_is_only_a_proposal...`, `test_accept_correction_reverifies` |
| B5 | Tax rate is checked against the jurisdiction's allowed rates (by category and effective date) | Met | GT09, GT46, `test_tax_rate_rules` |
| B6 | Vendor tax ID format is validated (with check digits where published); a missing tax ID on a taxed invoice is flagged | Met | GT10, GT11, `test_tax_id_validation` |
| B7 | Tax rules cover exemptions, reverse charge and registration lookup | **Partial** | Exempt and zero-rated categories, tax charged on them, unsupported exemption claims and reverse charge on cross-border supplies: GT51 to GT58, `tests/test_tax_treatment_and_cumulative.py`. Registration lookup with a tax authority is not built (see 4.2) |

### Corroboration

| # | Criterion | Status | Evidence |
|---|---|---|---|
| C1 | Duplicate detection: identical file, same vendor and number, near duplicate (same vendor and amount in a window, or a similar number) | Met | GT12, GT13, GT37, GT47, `test_duplicate_detection_across_audits` |
| C2 | Vendor master checks: unknown, blocked, pending, tax ID mismatch, bank account change, currency mismatch | Met | GT11, GT14, GT15, GT16, GT40, GT41 |
| C3 | Three-way match: PO exists and is open, vendor and currency match, items ordered, price within tolerance, quantity within ordered and received; PO required above a limit | Met | GT02, GT17 to GT20, GT35, GT38, GT42, GT43, GT48, GT49 |
| C4 | Cumulative matching across several invoices against one PO | Met | Quantity, receipts and PO value to date (PO_CUMULATIVE_QTY, GRN_CUMULATIVE_SHORT, PO_VALUE_EXCEEDED); duplicates not counted twice: GT59 to GT61, `tests/test_tax_treatment_and_cumulative.py` |
| C5 | Journal entries: balanced, one-sided lines, accounts exist and are active, invoice postings follow the payables pattern | Met | JE01 to JE07, `tests/test_journal_reconciliation.py` |
| C6 | Bank reconciliation: one-to-one matching, unmatched items on both sides, duplicates, invalid rows, full difference reported | Met | RC01 to RC05 |

### Risk and judgement

| # | Criterion | Status | Evidence |
|---|---|---|---|
| D1 | Anomaly and fraud signals: round amounts, just below a threshold, split invoices, unusual for the vendor, weekend, large first invoice | Met | GT20, GT23 to GT26, demo cases |
| D2 | Thresholds and materiality are applied in the base currency using configured FX rates; without a rate the check is reported as partial, never guessed | Met | GT32, GT46, `test_thresholds_compare_in_base_currency` |
| D3 | Every finding is marked material or not; a transparent risk score with its breakdown is stored | Met | `test_risk_materiality_and_review`, `findings_json.risk` |
| D4 | Audits needing judgement go to a review queue with every reason listed | Met | Review routing 61/61 cases |
| D5 | Reviewers confirm, accept a correction or override with notes; the person who ran an audit cannot review it unless admin; decisions are logged and appear in the report | Met | `test_full_audit_against_master_data_routes_to_review` |

### Reporting and trail

| # | Criterion | Status | Evidence |
|---|---|---|---|
| E1 | Every finding carries a stable code, a citation and its source (math, controls, policy rule, verified RAG quote) | Met | `app/finance/codes.py`, `tests/test_rag_grounding.py` |
| E2 | The report states what was checked, what was not and why, plus its limitations | Met | `scope` in every audit; [sample report](evaluation/SAMPLE_AUDIT_REPORT.md) |
| E3 | Exports: CSV with every finding and the scope; PDF with the full report and a findings register; spreadsheet formulas neutralised | Met | Integration test export assertions, `test_csv_formulas_neutralised` |
| E4 | The exported report contains no unverified LLM text | Met | `test_llm_summary_with_invented_number_is_rejected` |
| E5 | Every change to master data and every review decision is in the audit log, with before and after values for vendor changes | Met | `test_vendor_bank_change_is_logged_with_before_and_after` |
| E6 | The audit log is tamper-evident (database-enforced append-only or hash chained) | Met | Keyed hash chain per organisation with a verification endpoint; alteration, deletion, truncation and a recomputed chain without the key are all detected (`tests/test_security_hardening.py`). The PostgreSQL append-only trigger (migration 0002) was verified on 2026-11-30 against a real PostgreSQL database (Supabase): UPDATE and DELETE on `audit_log` were both rejected, inside a rolled-back transaction |

### Platform

| # | Criterion | Status | Evidence |
|---|---|---|---|
| F1 | Orchestration is recorded per audit (engine, fallback reason, per-step trace); an incomplete run fails | Met | `tests/test_orchestrator.py` |
| F2 | Google ADK runs and produces results identical to the sequential engine | Met | `test_sequential_engine_gives_identical_result`; full evaluation on both engines (71/71 each) |
| F3 | Tenant isolation on every new endpoint | Met | `test_tenant_isolation_on_reviews_and_finance` |
| F4 | Startup refuses default secrets outside development; JWT limited to HMAC algorithms | Met | `test_production_refuses_*`, config validator |
| F5 | Database migrations exist and match the models | Met | `alembic/versions/0001_baseline` and `0002_controls_security` (upgrade, downgrade, re-upgrade and the legacy `init_db.py` path run on SQLite), CI `alembic check` |
| F6 | No dependency with a known exploitable vulnerability in the paths Axiom uses | Met with a caveat | pip-audit: 2 advisories remain with no fix released, neither reachable in Axiom's configuration (see the verification report, section 5) |
| F7 | A ground-truth regression suite blocks merges that reduce accuracy | Met | CI step `evaluate_finance.py --check` |
| F8 | Verified on the production stack (Docker, PostgreSQL, Redis, MinIO, Ollama, Python 3.11) | **Not met** | Verified on SQLite and Python 3.12 only (see 4.5) |

**Score: 34 of 38 criteria met (F6 with a caveat). 4 are partial or not met (A5, A6, B7, F8), all listed in section 4.**

---

## 2. Gaps found in Phase 0 and how each was closed

Ordered by importance, with effort as estimated before the build (S, M, L).

| # | Gap (Phase 0 reference) | Effort | Risk | Resolution |
|---|---|---|---|---|
| 1 | Unreadable or partial documents reported as verified (5.1 items 1, 2) | S | Critical | `kind: unverifiable` findings and the verification status |
| 2 | Correction agent could erase real overcharges (5.1 item 3) | S | Critical | Corrections are proposals; human review required |
| 3 | Weak grounding (5.1 item 4) | S | High | Exact whole-token matching, quantities included |
| 4 | Discount, freight and withholding false positives (5.1 item 5) | M | High | Adjustments extracted and reconciled |
| 5 | Parser defects (5.1 item 6) | S | High | Amount, currency and tax-label parsing rewritten and tested |
| 6 | Unverified LLM report and RAG quotes (5.1 items 7, 8) | S | High | Deterministic report; quote verification |
| 7 | No human review (checklist 12) | M | High | Review queue, decisions, segregation of duties |
| 8 | No duplicate detection or vendor master (4, 5) | M | High | Fingerprints, history, vendor master and checks |
| 9 | No three-way match (6) | M | High | PO and goods-receipt matching |
| 10 | No tax rules or tax ID checks (3) | M | Medium | Tax rule tables and ID validation |
| 11 | No materiality, risk or fraud signals (9) | M | Medium | Risk agent, anomaly checks |
| 12 | No multi-currency handling (10) | M | Medium | Currency detection, FX rates, base-currency thresholds |
| 13 | No journal or reconciliation checks (7, 8) | M | Medium | Validation and reconciliation modules and APIs |
| 14 | ADK never ran (two bugs) and fallbacks were silent | S | Medium | Dependency pinned, sync/async session fix, orchestration record |
| 15 | Savings double counted; reruns duplicated rows; policy delete failed; vector index loss | S | Medium | Fixed with tests |
| 16 | Security: secrets, CSV injection, rate limit, password change, OAuth email, upload types, page limit, vulnerable dependencies | M | High | Fixed; 10 vulnerable packages upgraded or removed |
| 17 | No migrations | S | Medium | Alembic baseline; `init_db.py` handles fresh, legacy and migrated databases |
| 18 | Evaluation harness without ground truth or FP/FN metrics (15) | M | High | `eval/cases.py`, `scripts/evaluate_finance.py`, CI gate |
| 19 | Tax exemptions, zero rating and reverse charge (B7) | M | Medium | Rule treatment, taxable-lines tax base, four new codes |
| 20 | Cumulative PO matching (C4) | M | Medium | Earlier invoices against the PO counted; three new codes |
| 21 | Audit log not tamper-evident (E6) | M | High | Keyed hash chain, verification endpoint, PostgreSQL trigger |
| 22 | No encryption at rest; temporary passwords not forced; no cross-process index lock | M | High | Fernet encryption of files and sensitive columns with key rotation; forced password change; file lock on the FAISS index |

### Build order followed

Each step was tested before the next began, with the full suite run after each. In the final run the suite had **159 tests** passing.

1. Correctness core: gaps 1 to 3, 5.
2. Existing-system bug batch: gaps 6, 14, 15 and part of 16.
3. Adjustments and new extraction fields: gap 4.
4. Rules package: codes, dates, tax IDs, text matching, controls, risk, journal, reconciliation (gaps 8 to 13).
5. New agents (Controls, Risk & Review) and the audit context; persistence and review queue (gap 7).
6. Finance and review APIs, exports, upload hardening, auth fixes (gap 16).
7. Integration tests on SQLite; migrations (gap 17).
8. Frontend: Reviews, Finance records, Accounting pages; audit page controls, risk and scope.
9. Ground-truth set and harness (gap 18), then dependency upgrades re-verified against it.
10. Completion of the partial items (gaps 19 to 22): tax treatment, cumulative matching, audit chain, encryption at rest, forced password change, index lock; migration 0002; 11 new ground-truth cases.

---

## 3. Ground-truth test set and how accuracy is measured

**Set** (`backend/eval/cases.py`):
- **61 synthetic invoices (GT01 to GT61):**
  - 13 are known-correct;
  - 48 carry one or more deliberate flaws;
  - each is rendered to PDF and read back through the production text extraction.
- **10 original demo PDFs**, labelled for their table layout.
- **7 journal entries** and **5 bank reconciliations**.
- **3 edge files:** malformed, oversized and scanned.

**Labels.** Each invoice case lists the complete multiset of finding codes a correct audit must produce. It also gives the key fields, the detected overcharge to the cent, and whether the case must go to review. Labels were written by hand from how each case was built and from the rules in `app/finance/codes.py`, not copied from program output.

**Measures:**
- **Finding codes:** true positives, false positives and false negatives per code, with micro precision and recall.
- **Cases:** fully correct means codes, fields, overcharge and review routing all match.
- **Fields:** accuracy over 209 field checks.
- **Overcharge:** exact match to the cent.
- **Review routing:** accuracy over the 61 cases that carry a review label.

**Harness check.** The harness was mutation-tested: three deliberately wrong labels were each detected (a missed finding, an extra finding, a wrong routing). The regression gate also exits 1 on a planted regression.

**Limit of the method.** The same author wrote the rules and the labels, so the set proves the system implements its specification. It does not prove the specification matches real-world invoices. That needs independently labelled real documents (open question 1 below).

---

## 4. What is not finished

1. **Real-world accuracy (A5).** No real invoices were available. Extraction on varied real layouts and the LLM extraction path are unmeasured. This is the most important remaining gap.
2. **Tax registration lookup (B7).** Exemptions, zero rating and reverse charge are built. Checking that a tax ID is actually registered needs an authority service (FBR, HMRC, VIES) and credentials, which were not available. Exemptions are by line category only: per-line tax codes printed on an invoice are not read.
3. **Production stack (F8).** Docker, PostgreSQL, Redis, MinIO, Ollama, Tesseract and Python 3.11 were not run. The PostgreSQL append-only trigger has since been verified on a real PostgreSQL database (2026-11-30, see E6), and migrations 0001 to 0003 applied there through `scripts/init_db.py`. The row lock that serialises concurrent audit log writers and MinIO content types are still not exercised.
4. **Other open items (not checklist criteria):**
   - the rate limit uses fixed one-minute windows;
   - cumulative matching counts each document's latest completed audit; an invoice later rejected by a reviewer still counts against its PO;
   - encryption covers documents, extractions, audit findings and vendor bank and tax details; policy text, the vector index, violations, journals and reconciliations are not encrypted by the application.

## Open questions for you

1. Can you provide 30 to 50 real, anonymised invoices (ideally Pakistani and international) with a qualified person's labels? They would become a second ground-truth set.
2. Which tax regimes must be modelled in depth first: Pakistan sales tax and withholding (FBR), GCC VAT, UK VAT?
3. Answered by building both: a keyed hash chain (portable) and, on PostgreSQL, an append-only trigger. Confirm this is acceptable.
4. Is the review threshold policy right? Today it is: any critical finding, any material discrepancy, any incomplete audit, a proposed correction, a risk score of 40 or more, and always for duplicates, blocked vendors, bank changes and split invoices.
