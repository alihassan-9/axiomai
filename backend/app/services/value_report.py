"""Value report: one page for the CFO on what Axiom found and recovered in a period.

Counts each invoice once (its latest completed audit) among invoices checked in the
period. Money is reported as found (overcharges Axiom proved), then what the team
did with it: claimed from the supplier, recovered, written off, or not yet acted on.
"""
from __future__ import annotations

import io
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.finance.codes import CODES
from app.models import Audit, Document, DocumentStatus, Organisation
from app.services.report_queries import latest_completed_audit_ids

_FRAUD_CATEGORIES = {"conflict", "memory", "duplicate", "vendor"}


async def build(db: AsyncSession, org_id: str, days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    days = max(1, min(days, 365))
    since = now - timedelta(days=days)
    rows = (await db.execute(
        select(Audit, Document).join(Document, Document.id == Audit.doc_id)
        .where(Audit.id.in_(latest_completed_audit_ids(org_id)), Audit.created_at >= since,
               Document.status != DocumentStatus.deleted))).all()
    org = (await db.execute(select(Organisation).where(Organisation.id == org_id))).scalar_one_or_none()

    money = {"found": 0.0, "claimed": 0.0, "recovered": 0.0, "written_off": 0.0, "open": 0.0}
    problems: Counter = Counter()
    vendors: dict[str, float] = defaultdict(float)
    fraud_signals = 0
    reviewed = 0
    with_issues = 0
    currencies: Counter = Counter()
    for audit, document in rows:
        findings = audit.findings_json or {}
        invoice = findings.get("invoice") or {}
        currencies[invoice.get("currency") or ""] += 1
        found = float(audit.savings_amount or 0.0)
        money["found"] += found
        if found > 0:
            status = document.recovery_status or ""
            if status == "recovered":
                money["recovered"] += float(document.recovered_amount or 0.0)
            elif status in ("claimed", "written_off"):
                money[status] += found
            else:
                money["open"] += found
            vendors[invoice.get("vendor") or "Unknown vendor"] += found
        codes = [f.get("code") for key in ("math_findings", "control_findings", "investigation_findings")
                 for f in findings.get(key) or [] if f.get("code") in CODES and f.get("kind") != "unverifiable"]
        problems.update(set(codes))
        if codes or findings.get("policy_findings"):
            with_issues += 1
        fraud_signals += sum(1 for c in codes if CODES[c].category in _FRAUD_CATEGORIES)
        reviewed += bool(findings.get("review_required"))
    currency = currencies.most_common(1)[0][0] if currencies else ""
    return {
        "workspace": org.name if org else "", "days": days, "since": since.date().isoformat(),
        "until": now.date().isoformat(), "invoices": len(rows), "with_issues": with_issues,
        "sent_to_review": reviewed, "fraud_signals": fraud_signals, "currency": currency,
        "mixed_currencies": len([c for c in currencies if c]) > 1,
        "money": {k: round(v, 2) for k, v in money.items()},
        "top_problems": [{"code": c, "title": CODES[c].title, "invoices": n} for c, n in problems.most_common(5)],
        "top_vendors": [{"vendor": v, "found": round(a, 2)}
                        for v, a in sorted(vendors.items(), key=lambda kv: -kv[1])[:5]],
    }


def _pdf_text(text: str) -> str:
    return str(text).encode("cp1252", "replace").decode("cp1252")


def render_pdf(report: dict[str, Any]) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas

    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    y = height - 2.2 * cm
    cur = report["currency"]

    def money(value: float) -> str:
        return f"{value:,.2f} {cur}".strip()

    def line(text: str, font: str = "Helvetica", size: int = 10, gap: float = 0.55) -> None:
        nonlocal y
        pdf.setFont(font, size)
        pdf.drawString(2 * cm, y, _pdf_text(text)[:110])
        y -= gap * cm

    line("Axiom value report", "Helvetica-Bold", 18, 0.8)
    line(f"{report['workspace']}  |  {report['since']} to {report['until']} ({report['days']} days)", size=10, gap=0.9)

    line("Money", "Helvetica-Bold", 12, 0.6)
    m = report["money"]
    for label, key in (("Overcharges found", "found"), ("Recovered from suppliers", "recovered"),
                       ("Claimed, awaiting the supplier", "claimed"), ("Found, no action recorded yet", "open"),
                       ("Written off", "written_off")):
        pdf.setFont("Helvetica", 10)
        pdf.drawString(2.4 * cm, y, label)
        pdf.drawRightString(width - 2 * cm, y, _pdf_text(money(m[key])))
        y -= 0.55 * cm
    if report["mixed_currencies"]:
        line("Note: invoices in several currencies; amounts are added as stated, without conversion.", size=8)
    y -= 0.3 * cm

    line("Activity", "Helvetica-Bold", 12, 0.6)
    for text in (f"{report['invoices']} invoices checked, {report['with_issues']} with at least one issue",
                 f"{report['sent_to_review']} sent to a person for review",
                 f"{report['fraud_signals']} fraud or conflict warnings (duplicates, vendor and bank checks, "
                 f"staff conflicts, history)"):
        line(f"- {text}")
    y -= 0.3 * cm

    if report["top_problems"]:
        line("Most common problems", "Helvetica-Bold", 12, 0.6)
        for p in report["top_problems"]:
            line(f"- {p['title']} ({p['code']}): {p['invoices']} invoice(s)")
        y -= 0.3 * cm
    if report["top_vendors"]:
        line("Vendors with the most money found", "Helvetica-Bold", 12, 0.6)
        for v in report["top_vendors"]:
            line(f"- {v['vendor']}: {money(v['found'])}")
        y -= 0.3 * cm

    pdf.setFont("Helvetica-Oblique", 8)
    pdf.drawString(2 * cm, 1.6 * cm, _pdf_text(
        "Generated by Axiom. Automated checks gather and test evidence for qualified reviewers; this is not an "
        "audit opinion."))
    pdf.save()
    return buffer.getvalue()
