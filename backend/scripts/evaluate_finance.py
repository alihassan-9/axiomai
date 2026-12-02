"""Finance ground-truth evaluation and regression gate.

Runs every case in eval/cases.py through the real pipeline (PDF -> text ->
seven agents), LLM disabled, and compares the result with hand-written labels:

  findings   precision / recall per finding code (false positives / negatives)
  fields     extraction accuracy per field
  money      detected overcharge exact to the cent
  review     routed to human review when, and only when, it should be
  accounting journal entry and reconciliation cases
  edge cases malformed, oversized and image-only (scanned) files

Usage:
  python scripts/evaluate_finance.py                  # print results, write docs/evaluation/
  python scripts/evaluate_finance.py --check          # also fail (exit 1) on regression vs eval/baseline.json
  python scripts/evaluate_finance.py --write-baseline # record the current results as the baseline
  python scripts/evaluate_finance.py --engine adk     # run on Google ADK instead of the sequential loop
"""
import argparse
import io
import json
import os
import shutil
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp(prefix="axiom-eval-")
os.environ.update({"LLM_ENABLED": "false", "REDIS_URL": "memory://", "ENVIRONMENT": "development",
                   "VECTOR_STORE_DIR": os.path.join(_TMP, "vectors"), "STORAGE_DIR": os.path.join(_TMP, "files")})

from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.units import cm  # noqa: E402
from reportlab.pdfgen import canvas  # noqa: E402

from app.agents import orchestrator  # noqa: E402
from app.ai import pdf_text  # noqa: E402
from app.finance.journal import validate_entry  # noqa: E402
from app.finance.reconciliation import reconcile  # noqa: E402
from eval import cases as gt  # noqa: E402

DEMO_DIR = os.path.join(ROOT, "demo_data")
BASELINE = os.path.join(ROOT, "eval", "baseline.json")
OUT_DIR = os.path.join(ROOT, "..", "docs", "evaluation")


def render_pdf(text: str, pages: int = 1) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _, height = A4
    for page in range(pages):
        obj = pdf.beginText(2 * cm, height - 2.5 * cm)
        obj.setFont("Helvetica", 10)
        for line in text.splitlines():
            obj.textLine(line)
        pdf.drawText(obj)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def image_only_pdf(text: str) -> bytes:
    """A 'scan': the invoice as a raster image with no text layer."""
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    image = Image.new("RGB", (1240, 1754), "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(text.splitlines()):
        draw.text((80, 80 + i * 28), line, fill="black")
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    pdf.drawImage(ImageReader(image), 0, 0, width, height)
    pdf.save()
    return buffer.getvalue()


def document_bytes(case: dict) -> bytes:
    if case["layout"] == "demo":
        with open(os.path.join(DEMO_DIR, case["pdf"]), "rb") as fh:
            return fh.read()
    if case["layout"] == "blank":
        return render_pdf("")
    return render_pdf(case["text"])


def run_case(case: dict, data: bytes) -> dict:
    raw_text, _ = pdf_text.extract_text(data, "application/pdf")
    state = {"audit_id": case["id"], "org_id": "eval", "doc_id": case["id"], "raw_text": raw_text,
             "pdf_bytes": data, "content_type": "application/pdf", "policies": case["policies"],
             "context": json.loads(json.dumps(case["context"])), "retries": 0}
    return orchestrator.run_pipeline(state)


def predicted_codes(final: dict) -> list[str]:
    codes = [f.get("code", "?") for f in final.get("math_findings", []) + final.get("control_findings", [])]
    codes += [f"POLICY:{f.get('message', '')}" for f in final.get("policy_findings", [])
              if f.get("source") == "rule-engine"]
    return sorted(codes)


def compare_fields(expected: dict, final: dict) -> list[dict]:
    invoice = final.get("invoice", {})
    normalized = final.get("normalized", {})
    results = []
    for field, want in expected.items():
        if field == "line_count":
            got = len(invoice.get("line_items", []))
        elif field in ("invoice_date", "due_date"):
            got = normalized.get(field, "")
        else:
            got = invoice.get(field)
        if isinstance(want, float) or isinstance(got, float):
            ok = (want is None and got is None) or (
                want is not None and got is not None and abs(float(got) - float(want)) < 0.005)
        else:
            ok = got == want
        results.append({"field": field, "expected": want, "actual": got, "ok": ok})
    return results


def evaluate_invoices() -> tuple[list[dict], dict]:
    results = []
    per_code: dict[str, Counter] = {}
    for case in gt.synthetic_cases() + gt.demo_cases():
        final = run_case(case, document_bytes(case))
        got, want = Counter(predicted_codes(final)), Counter(case["expected_codes"])
        for code in set(got) | set(want):
            c = per_code.setdefault(code, Counter())
            c["tp"] += min(got[code], want[code])
            c["fp"] += max(0, got[code] - want[code])
            c["fn"] += max(0, want[code] - got[code])
        fields = compare_fields(case["expected_fields"], final)
        savings_ok = abs(float(final.get("savings_amount", 0.0)) - case["expected_savings"]) < 0.005
        review_ok = case["expected_review"] is None or bool(final.get("review_required")) == case["expected_review"]
        results.append({
            "id": case["id"], "title": case["title"], "error": final.get("error", ""),
            "expected_codes": case["expected_codes"], "predicted_codes": sorted(got.elements()),
            "false_positives": sorted((got - want).elements()), "false_negatives": sorted((want - got).elements()),
            "codes_ok": got == want, "fields": fields, "fields_ok": all(f["ok"] for f in fields),
            "expected_savings": case["expected_savings"], "savings": final.get("savings_amount", 0.0),
            "savings_ok": savings_ok, "expected_review": case["expected_review"],
            "review": bool(final.get("review_required")), "review_ok": review_ok,
            "status": final.get("verification_status", ""), "engine": final.get("orchestration", {}).get("engine"),
        })
        results[-1]["passed"] = (results[-1]["codes_ok"] and results[-1]["fields_ok"] and savings_ok and review_ok
                                 and not results[-1]["error"])
    return results, per_code


def evaluate_accounting() -> list[dict]:
    results = []
    for title, lines, invoice, expected in gt.JOURNAL_CASES:
        got = sorted(f["code"] for f in validate_entry(lines, gt.CHART, invoice)["findings"])
        results.append({"id": title.split()[0], "title": title, "expected": sorted(expected), "actual": got,
                        "passed": got == sorted(expected)})
    for title, bank, ledger, expected in gt.RECONCILIATION_CASES:
        r = reconcile(bank, ledger)
        actual = {"reconciled": r["reconciled"], "matched": len(r["matched"]),
                  "unmatched_bank": len(r["unmatched_bank"]), "unmatched_ledger": len(r["unmatched_ledger"]),
                  "duplicates": len(r["possible_duplicate_bank_lines"])}
        ok = all(actual[k] == v for k, v in expected.items())
        results.append({"id": title.split()[0], "title": title, "expected": expected, "actual": actual, "passed": ok})
    return results


def evaluate_edge_cases() -> list[dict]:
    results = []

    def expect_error(title: str, data: bytes, error_type: type) -> None:
        try:
            pdf_text.extract_text(data, "application/pdf")
            results.append({"title": title, "passed": False, "detail": "no error raised"})
        except error_type as exc:
            results.append({"title": title, "passed": True, "detail": f"{type(exc).__name__}: {str(exc)[:80]}"})
        except Exception as exc:  # noqa: BLE001 - any other failure is reported as the wrong kind of error
            results.append({"title": title, "passed": False, "detail": f"unexpected {type(exc).__name__}: {exc}"})

    expect_error("Malformed PDF (valid header, corrupt body) is refused", b"%PDF-1.7\n" + os.urandom(4096), Exception)
    expect_error("Very large PDF (60 pages) is refused before OCR", render_pdf("page", pages=60),
                 pdf_text.DocumentTooLarge)

    scan_case = dict(gt.synthetic_cases()[0], id="EDGE-scan", layout="scan")
    final = run_case(scan_case, image_only_pdf(scan_case["text"]))
    if shutil.which("tesseract"):
        results.append({"title": "Image-only scan with OCR available", "passed": not final.get("error"),
                        "detail": f"status {final.get('verification_status')} (OCR path; accuracy not scored)"})
    else:
        ok = final.get("verification_status") == "incomplete" and final.get("review_required")
        results.append({"title": "Image-only scan without OCR is reported incomplete, never verified",
                        "passed": bool(ok), "detail": f"status {final.get('verification_status')}, "
                        f"review {final.get('review_required')} (tesseract not installed)"})
    return results


def summarise(invoices: list[dict], per_code: dict, accounting: list[dict], edges: list[dict]) -> dict:
    tp = sum(c["tp"] for c in per_code.values())
    fp = sum(c["fp"] for c in per_code.values())
    fn = sum(c["fn"] for c in per_code.values())
    fields = [f for r in invoices for f in r["fields"]]
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "invoice_cases": len(invoices), "invoice_cases_passed": sum(r["passed"] for r in invoices),
        "finding_precision": round(tp / (tp + fp), 4) if tp + fp else 1.0,
        "finding_recall": round(tp / (tp + fn), 4) if tp + fn else 1.0,
        "true_positives": tp, "false_positives": fp, "false_negatives": fn,
        "field_accuracy": round(sum(f["ok"] for f in fields) / len(fields), 4) if fields else 1.0,
        "fields_checked": len(fields),
        "savings_exact": sum(r["savings_ok"] for r in invoices),
        "review_routing_correct": sum(r["review_ok"] for r in invoices if r["expected_review"] is not None),
        "review_cases": sum(1 for r in invoices if r["expected_review"] is not None),
        "accounting_cases": len(accounting), "accounting_passed": sum(r["passed"] for r in accounting),
        "edge_cases": len(edges), "edge_passed": sum(r["passed"] for r in edges),
        "passed_ids": sorted(r["id"] for r in invoices + accounting if r["passed"]),
    }


def write_markdown(summary: dict, invoices: list[dict], per_code: dict, accounting: list[dict],
                   edges: list[dict], engine: str) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "FINANCE_EVAL_RESULTS.md")
    lines = [
        "# Finance evaluation results", "",
        f"Generated by `backend/scripts/evaluate_finance.py` at {summary['generated_at']} "
        f"(engine: {engine}, LLM disabled). Do not edit by hand.", "",
        "| Measure | Result |", "|---|---|",
        f"| Invoice cases fully correct | {summary['invoice_cases_passed']} / {summary['invoice_cases']} |",
        f"| Finding precision | {summary['finding_precision']:.2%} ({summary['false_positives']} false positives) |",
        f"| Finding recall | {summary['finding_recall']:.2%} ({summary['false_negatives']} false negatives) |",
        f"| Extracted field accuracy | {summary['field_accuracy']:.2%} of {summary['fields_checked']} fields |",
        f"| Overcharge exact to the cent | {summary['savings_exact']} / {summary['invoice_cases']} |",
        f"| Review routing correct | {summary['review_routing_correct']} / {summary['review_cases']} |",
        f"| Journal and reconciliation cases | {summary['accounting_passed']} / {summary['accounting_cases']} |",
        f"| Edge cases | {summary['edge_passed']} / {summary['edge_cases']} |", "",
        "## Per finding code", "", "| Code | TP | FP | FN |", "|---|---|---|---|",
    ]
    for code in sorted(per_code):
        c = per_code[code]
        lines.append(f"| {code} | {c['tp']} | {c['fp']} | {c['fn']} |")
    lines += ["", "## Invoice cases", "", "| Case | Result | Expected | False positives | False negatives | Notes |",
              "|---|---|---|---|---|---|"]
    for r in invoices:
        notes = []
        if not r["fields_ok"]:
            notes.append("fields: " + ", ".join(f"{f['field']} got {f['actual']!r} want {f['expected']!r}"
                                                for f in r["fields"] if not f["ok"]))
        if not r["savings_ok"]:
            notes.append(f"overcharge {r['savings']} want {r['expected_savings']}")
        if not r["review_ok"]:
            notes.append(f"review {r['review']} want {r['expected_review']}")
        if r["error"]:
            notes.append(f"error: {r['error']}")
        lines.append(f"| {r['id']} {r['title']} | {'PASS' if r['passed'] else 'FAIL'} | "
                     f"{', '.join(r['expected_codes']) or 'none'} | {', '.join(r['false_positives']) or ''} | "
                     f"{', '.join(r['false_negatives']) or ''} | {'; '.join(notes)} |")
    lines += ["", "## Journal and reconciliation cases", "", "| Case | Result | Expected | Actual |", "|---|---|---|---|"]
    lines += [f"| {r['title']} | {'PASS' if r['passed'] else 'FAIL'} | {r['expected']} | {r['actual']} |"
              for r in accounting]
    lines += ["", "## Edge cases", "", "| Case | Result | Detail |", "|---|---|---|"]
    lines += [f"| {r['title']} | {'PASS' if r['passed'] else 'FAIL'} | {r['detail']} |" for r in edges]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


def check_regression(summary: dict) -> list[str]:
    if not os.path.exists(BASELINE):
        return ["no baseline recorded (run with --write-baseline)"]
    with open(BASELINE, encoding="utf-8") as fh:
        base = json.load(fh)
    problems = [f"case {cid} passed in the baseline and now fails"
                for cid in base["passed_ids"] if cid not in summary["passed_ids"]]
    for metric in ("finding_precision", "finding_recall", "field_accuracy"):
        if summary[metric] + 1e-9 < base[metric]:
            problems.append(f"{metric} fell from {base[metric]} to {summary[metric]}")
    for metric in ("review_routing_correct", "savings_exact", "accounting_passed", "edge_passed"):
        if summary[metric] < base[metric]:
            problems.append(f"{metric} fell from {base[metric]} to {summary[metric]}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--engine", choices=("sequential", "adk"), default="sequential")
    args = parser.parse_args()
    orchestrator.publish_progress = lambda *a, **k: None  # no event stream during evaluation
    if args.engine == "sequential":
        def _no_adk(_state):  # identical results (tests/test_orchestrator.py), much faster
            raise ImportError("sequential engine selected for evaluation")
        orchestrator._run_adk = _no_adk

    invoices, per_code = evaluate_invoices()
    accounting = evaluate_accounting()
    edges = evaluate_edge_cases()
    summary = summarise(invoices, per_code, accounting, edges)
    path = write_markdown(summary, invoices, per_code, accounting, edges, args.engine)

    print(f"Invoice cases fully correct: {summary['invoice_cases_passed']}/{summary['invoice_cases']}")
    print(f"Finding precision {summary['finding_precision']:.2%} | recall {summary['finding_recall']:.2%} | "
          f"FP {summary['false_positives']} | FN {summary['false_negatives']}")
    print(f"Field accuracy {summary['field_accuracy']:.2%} | overcharge exact {summary['savings_exact']}/"
          f"{summary['invoice_cases']} | review routing {summary['review_routing_correct']}/{summary['review_cases']}")
    print(f"Accounting {summary['accounting_passed']}/{summary['accounting_cases']} | "
          f"edge cases {summary['edge_passed']}/{summary['edge_cases']}")
    for r in invoices:
        if not r["passed"]:
            print(f"  FAIL {r['id']}: FP {r['false_positives']} FN {r['false_negatives']} "
                  f"fields {[f for f in r['fields'] if not f['ok']]} savings {r['savings']} review {r['review']} "
                  f"{r['error']}")
    for r in accounting + edges:
        if not r["passed"]:
            print(f"  FAIL {r.get('id', '')} {r['title']}: {r.get('actual', r.get('detail'))}")
    print(f"Wrote {os.path.normpath(path)}")

    if args.write_baseline:
        with open(BASELINE, "w", encoding="utf-8") as fh:
            json.dump({k: v for k, v in summary.items() if k != "generated_at"}, fh, indent=2)
        print(f"Baseline written to {os.path.normpath(BASELINE)}")
    if args.check:
        problems = check_regression(summary)
        for p in problems:
            print(f"REGRESSION: {p}")
        return 1 if problems else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
