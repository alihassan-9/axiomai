"""Measure Axiom's accuracy on REAL invoices labelled by a person.

The synthetic suite (evaluate_finance.py) proves the logic; this script measures what
customers will see. It reads every invoice file in a folder next to a JSON label of the
same name, runs the same text reading, extraction and math audit the product runs, and
reports how often each field and each verdict matches the label.

Workflow
  1. Put invoices in backend/real_invoices/ (git-ignored: they are confidential).
  2. python scripts/evaluate_real.py --template
     Writes <name>.json next to each invoice, pre-filled with what Axiom read and
     "verified": false. Pre-filling saves typing; it is NOT ground truth.
  3. Open each JSON, correct every field against the paper invoice, set
     "has_math_error" (true/false) and then "verified": true.
  4. python scripts/evaluate_real.py
     Scores only verified labels and writes real_invoices/RESULTS.md.

Use --llm to include the local LLM extractor (needs Ollama running); the default is
the deterministic extractor only, so results are reproducible.
"""
import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.agents import extraction  # noqa: E402
from app.agents.math_audit import audit_invoice  # noqa: E402
from app.ai.pdf_text import extract_text  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.finance.text import normalize_name, normalize_reference  # noqa: E402

DEFAULT_DIR = Path(__file__).resolve().parent.parent / "real_invoices"
TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
TEXT_FIELDS = ("vendor", "invoice_number", "invoice_date", "currency")
MONEY_FIELDS = ("subtotal", "tax_amount", "grand_total")


def read_invoice(path: Path) -> tuple[dict, list[dict], str]:
    """(invoice, math discrepancy findings, text method), exactly as the pipeline reads it."""
    data = path.read_bytes()
    content_type = TYPES[path.suffix.lower()]
    text, method = extract_text(data, content_type)
    state = {"raw_text": text, "pdf_bytes": data if content_type == "application/pdf" else None,
             "content_type": content_type}
    state = extraction.run(state)
    findings, _ = audit_invoice(state["invoice"])
    return state["invoice"], [f for f in findings if f.get("kind") == "discrepancy"], method


def same(field: str, expected, actual) -> bool:
    if field in MONEY_FIELDS:
        if expected is None or actual is None:
            return expected is None and actual is None
        return abs(float(expected) - float(actual)) < 0.005
    if field == "line_count":
        return int(expected) == int(actual or 0)
    if field == "vendor":
        return normalize_name(str(expected)) == normalize_name(str(actual or ""))
    if field == "invoice_number":
        return normalize_reference(str(expected)) == normalize_reference(str(actual or ""))
    if field == "invoice_date":
        return str(expected)[:10] == str(actual or "")[:10]
    return str(expected).strip().upper() == str(actual or "").strip().upper()


def write_templates(folder: Path, files: list[Path]) -> None:
    written = 0
    for path in files:
        label = path.with_suffix(".json")
        if label.exists():
            continue
        invoice, findings, _ = read_invoice(path)
        draft = {f: invoice.get(f) for f in TEXT_FIELDS + MONEY_FIELDS}
        draft["line_count"] = len(invoice.get("line_items") or [])
        draft["has_math_error"] = bool(findings)
        draft["verified"] = False
        draft["notes"] = "Pre-filled by Axiom. Correct every field against the invoice, then set verified to true."
        label.write_text(json.dumps(draft, indent=2, ensure_ascii=False), encoding="utf-8")
        written += 1
    print(f"Wrote {written} label template(s) in {folder}. Skipped files that already had a label.")


def evaluate(folder: Path, files: list[Path]) -> int:
    fields = TEXT_FIELDS + MONEY_FIELDS + ("line_count",)
    hits = dict.fromkeys(fields, 0)
    totals = dict.fromkeys(fields, 0)
    tp = fp = fn = tn = 0
    rows, unverified, unlabelled = [], 0, 0
    for path in files:
        label_path = path.with_suffix(".json")
        if not label_path.exists():
            unlabelled += 1
            continue
        label = json.loads(label_path.read_text(encoding="utf-8"))
        if not label.get("verified"):
            unverified += 1
            continue
        invoice, findings, method = read_invoice(path)
        actual = dict(invoice, line_count=len(invoice.get("line_items") or []))
        wrong = []
        for f in fields:
            if f not in label:
                continue
            totals[f] += 1
            if same(f, label[f], actual.get(f)):
                hits[f] += 1
            else:
                wrong.append(f"{f}: expected {label[f]!r}, read {actual.get(f)!r}")
        if "has_math_error" in label:
            flagged, truth = bool(findings), bool(label["has_math_error"])
            tp += flagged and truth
            fp += flagged and not truth
            fn += truth and not flagged
            tn += not flagged and not truth
            if flagged != truth:
                wrong.append(f"math verdict: expected {'error' if truth else 'clean'}, "
                             f"Axiom said {'error' if flagged else 'clean'}")
        rows.append((path.name, method, wrong))

    scored = len(rows)
    lines = [f"# Real-invoice accuracy ({date.today().isoformat()})", "",
             f"Scored invoices: **{scored}**. Not yet verified: {unverified}. No label: {unlabelled}.",
             f"Extractor: {'deterministic + local LLM' if settings.llm_enabled else 'deterministic only'}.", ""]
    if not scored:
        lines.append("Nothing to score yet: label and verify some invoices first (see the script's docstring).")
    else:
        lines += ["## Field accuracy", "", "| Field | Correct | Labelled | Accuracy |", "|---|---|---|---|"]
        for f in fields:
            if totals[f]:
                lines.append(f"| {f} | {hits[f]} | {totals[f]} | {100 * hits[f] / totals[f]:.1f}% |")
        labelled = tp + fp + fn + tn
        if labelled:
            precision = f"{100 * tp / (tp + fp):.1f}%" if tp + fp else "n/a (nothing flagged)"
            recall = f"{100 * tp / (tp + fn):.1f}%" if tp + fn else "n/a (no labelled errors)"
            lines += ["", "## Math error detection", "",
                      f"Invoices with a labelled verdict: {labelled}. Caught {tp}, missed {fn}, "
                      f"false alarms {fp}, correctly clean {tn}.", "",
                      f"Precision {precision}. Recall {recall}."]
        if scored < 100:
            lines += ["", f"Note: {scored} invoices is a small sample. Treat these numbers as indicative, "
                          "not as a claim, until at least a few hundred are labelled."]
        lines += ["", "## Per invoice", ""]
        for name, method, wrong in rows:
            lines.append(f"- {name} ({method}): " + ("all correct" if not wrong else "; ".join(wrong)))
    report = "\n".join(lines) + "\n"
    (folder / "RESULTS.md").write_text(report, encoding="utf-8")
    print(report)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", nargs="?", default=str(DEFAULT_DIR))
    parser.add_argument("--template", action="store_true", help="write pre-filled, unverified label files")
    parser.add_argument("--llm", action="store_true", help="also use the local LLM extractor (Ollama)")
    args = parser.parse_args()
    settings.llm_enabled = args.llm
    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"Folder not found: {folder}. Create it and add invoices (PDF, PNG or JPEG).")
        return 1
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in TYPES)
    if not files:
        print(f"No invoices in {folder}.")
        return 1
    if args.template:
        write_templates(folder, files)
        return 0
    return evaluate(folder, files)


if __name__ == "__main__":
    sys.exit(main())
