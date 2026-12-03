"use client";

import { use, useMemo, useState } from "react";
import Link from "next/link";
import { useMutation, useQuery } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowLeft, CheckCircle2, ChevronDown, Circle, Download, FileText, MinusCircle, Receipt, RefreshCw,
  Sparkles, XCircle,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { Audit, Policy, ProgressEvent } from "@/lib/types";
import { useAuditStream } from "@/lib/use-audit-stream";
import { cn, formatMoney } from "@/lib/utils";
import { AppShell } from "@/components/app-shell";
import { RecoveryCard } from "@/components/recovery";
import { Badge, Button, Card, CardHeader, EmptyState, Spinner, ErrorNote } from "@/components/ui";

const STEPS = [
  ["orchestrator", "Getting started"],
  ["extraction", "Reading the invoice"],
  ["math_audit", "Checking the math"],
  ["controls", "Matching orders, vendors and tax"],
  ["policy_check", "Applying your policies"],
  ["correction", "Double-checking unclear figures"],
  ["risk", "Assessing risk"],
  ["report", "Writing the report"],
] as const;

// Plain titles for arithmetic findings (control findings already carry one in `check`).
const MATH_TITLES: Record<string, string> = {
  MATH_LINE: "A line total is wrong",
  MATH_SUBTOTAL: "The subtotal doesn't add up",
  MATH_TAX: "Tax is miscalculated",
  MATH_TOTAL: "The total doesn't add up",
  DATA_NO_LINES: "No line items could be read",
  DATA_LINE_INCOMPLETE: "A line is missing its quantity or price",
  DATA_LINE_TOTAL_MISSING: "A line has no total",
  DATA_TAX_RATE_MISSING: "Tax is charged without a rate",
  DATA_TOTAL_MISSING: "No total found",
  DATA_TOTAL_UNVERIFIABLE: "The total could not be checked",
  DATA_NOT_INVOICE: "This doesn't look like an invoice",
};

const AREA_NAMES: Record<string, string> = {
  arithmetic: "Math", dates: "Dates", currency: "Currency", duplicates: "Duplicates", vendor: "Vendor details",
  three_way_match: "Purchase order and delivery", tax_rules: "Tax rate", tax_id: "Vendor tax number",
  anomalies: "Unusual patterns", policy: "Your policies",
};

type Issue = {
  title: string; detail: string; severity: string; kind: string; source: string;
  amount?: string; quote?: string; code?: string;
};

function LiveProgress({ events }: { events: ProgressEvent[] }) {
  const stepState = useMemo(() => {
    const state = new Map<string, string>();
    for (const e of events) state.set(e.step, e.status);
    return state;
  }, [events]);
  const failed = events.some((e) => e.step === "error");
  return (
    <Card>
      <CardHeader title="Checking your invoice" subtitle="This usually takes a few seconds" />
      <ol className="space-y-1 p-4">
        {STEPS.map(([key, name]) => {
          const status = stepState.get(key);
          return (
            <li key={key} className={cn("flex items-center gap-3 rounded-xl px-3 py-2.5", status === "running" && "bg-brand-50")}>
              {status === "completed" ? <CheckCircle2 className="h-5 w-5 text-accent-600" />
                : status === "running" ? <Spinner className="h-5 w-5" />
                  : failed ? <XCircle className="h-5 w-5 text-red-400" />
                    : <Circle className="h-5 w-5 text-brand-300" />}
              <span className={cn("text-sm", status ? "font-medium text-brand-900" : "text-brand-500")}>{name}</span>
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

function SourcePanel({ audit }: { audit: Audit }) {
  const invoice = audit.findings_json.invoice;
  const preview = useQuery({
    queryKey: ["preview", audit.doc_id],
    queryFn: async () => (await api.get<{ url: string }>(`/documents/${audit.doc_id}/preview`)).data.url,
  });
  const cur = invoice?.currency;
  const [showAll, setShowAll] = useState(false);
  const items = invoice?.line_items ?? [];
  // Media schedules and fee lists print one charge per row: no quantity or price columns.
  const chargesOnly = items.length > 0 && items.every((i) => i.amount_only);
  const shown = showAll ? items : items.slice(0, 8);

  return (
    <div className="space-y-4 xl:sticky xl:top-8">
      {invoice && (
        <Card>
          <CardHeader title="Invoice details" icon={Receipt} />
          <div className="p-6">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-4 text-sm">
              {([["Vendor", invoice.vendor], ["Invoice number", invoice.invoice_number],
                ["Invoice date", audit.findings_json.normalized?.invoice_date || invoice.invoice_date],
                ["Currency", invoice.currency || "Not identified"]] as const).map(([k, v]) => (
                <div key={k}>
                  <dt className="text-brand-500">{k}</dt>
                  <dd className="mt-0.5 font-medium text-brand-900">{v || "N/A"}</dd>
                </div>
              ))}
            </dl>
            <div className="mt-6 overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b border-brand-200 text-left text-brand-500">
                    <th className="pb-2 font-medium">{chargesOnly ? `Charges (${items.length})` : "Item"}</th>
                    {!chargesOnly && <><th className="pb-2 font-medium">Qty</th><th className="pb-2 font-medium">Price</th></>}
                    <th className="pb-2 text-right font-medium">{chargesOnly ? "Amount" : "Total"}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-brand-100">
                  {shown.map((item, i) => (
                    <tr key={i}>
                      <td className="max-w-[220px] truncate py-2.5 pr-3 text-brand-900" title={item.description}>{item.description}</td>
                      {!chargesOnly && (
                        <>
                          <td className="py-2.5 pr-3">{item.quantity ?? "N/A"}</td>
                          <td className="py-2.5 pr-3">{formatMoney(item.unit_price, cur)}</td>
                        </>
                      )}
                      <td className="py-2.5 text-right">{formatMoney(item.line_total, cur)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {items.length > 8 && (
                <button type="button" onClick={() => setShowAll((v) => !v)}
                  className="mt-2 text-sm font-medium text-brand-700 hover:underline">
                  {showAll ? "Show fewer" : `Show all ${items.length} lines`}
                </button>
              )}
            </div>
            <div className="mt-4 space-y-1.5 border-t border-brand-200 pt-4 text-sm">
              <div className="flex justify-between text-brand-600">
                <span>{invoice.discount_amount ? "Gross" : "Subtotal"}</span><span>{formatMoney(invoice.subtotal, cur)}</span>
              </div>
              {!!invoice.discount_amount && (
                <div className="flex justify-between text-brand-600">
                  <span>{invoice.discount_label || "Discount"}</span><span>-{formatMoney(invoice.discount_amount, cur)}</span>
                </div>
              )}
              {(invoice.tax_amount != null || !invoice.discount_amount) && (
                <div className="flex justify-between text-brand-600"><span>Tax</span><span>{formatMoney(invoice.tax_amount, cur)}</span></div>
              )}
              <div className="flex justify-between pt-1 text-base font-semibold text-brand-900"><span>Total</span><span>{formatMoney(invoice.grand_total, cur)}</span></div>
              {invoice.previous_balance != null && (
                <>
                  <div className="flex justify-between text-brand-500">
                    <span>Previous balance (not part of this invoice)</span><span>{formatMoney(invoice.previous_balance, cur)}</span>
                  </div>
                  <div className="flex justify-between text-brand-600"><span>Amount due on the statement</span><span>{formatMoney(invoice.amount_due, cur)}</span></div>
                </>
              )}
            </div>
          </div>
        </Card>
      )}
      <Card className="overflow-hidden">
        <CardHeader title="Original document" icon={FileText} />
        {preview.data ? (
          <iframe src={preview.data} className="h-[520px] w-full" title="Invoice document" />
        ) : preview.isLoading ? (
          <div className="flex h-40 items-center justify-center"><Spinner /></div>
        ) : (
          <EmptyState title="Preview unavailable" hint="The original file could not be loaded." />
        )}
      </Card>
    </div>
  );
}

function collectIssues(audit: Audit): Issue[] {
  const f = audit.findings_json;
  const cur = f.invoice?.currency;
  const issues: Issue[] = [];
  for (const m of f.math_findings ?? []) {
    issues.push({
      title: MATH_TITLES[m.code ?? ""] ?? "Calculation issue", detail: m.citation, severity: m.severity,
      kind: m.kind ?? "discrepancy", source: "Math", code: m.code,
      amount: m.kind !== "unverifiable" && m.delta !== undefined
        ? `Should be ${formatMoney(m.expected, cur)}, invoice says ${formatMoney(m.actual, cur)}` : undefined,
    });
  }
  for (const c of f.control_findings ?? []) {
    issues.push({ title: c.check, detail: c.citation, severity: c.severity, kind: c.kind, source: "Checks", code: c.code });
  }
  for (const c of f.investigation_findings ?? []) {
    issues.push({ title: c.check, detail: c.citation, severity: c.severity, kind: c.kind, source: "History", code: c.code });
  }
  for (const p of f.policy_findings ?? []) {
    issues.push({ title: p.policy_name || "Policy rule", detail: p.message, severity: p.severity, kind: "discrepancy",
      source: "Policy", quote: p.policy_quote });
  }
  const order: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 };
  return issues.sort((a, b) => (order[a.severity] ?? 5) - (order[b.severity] ?? 5));
}

const KIND_TEXT: Record<string, string> = { discrepancy: "", unverifiable: "Could not check", signal: "Worth a look" };

function Verdict({ audit, issues }: { audit: Audit; issues: Issue[] }) {
  const f = audit.findings_json;
  const cur = f.invoice?.currency;
  const status = f.verification_status ?? (issues.length ? "discrepancies_found" : "verified");
  const problems = issues.filter((i) => i.kind === "discrepancy").length;
  const notInvoice = issues.some((i) => i.code === "DATA_NOT_INVOICE");
  const tone = notInvoice
    ? { icon: MinusCircle, wrap: "border-amber-200 bg-amber-50", ic: "bg-amber-100 text-amber-700",
      title: "This doesn't look like an invoice",
      body: "Axiom found no invoice number, amounts or line items. If it is an invoice, it may be a scan that could not be read: try a clearer copy or the original PDF." }
    : status === "verified"
    ? { icon: CheckCircle2, wrap: "border-accent-200 bg-accent-50", ic: "bg-accent-100 text-accent-700",
      title: "Everything checks out", body: "No problems were found in the checks Axiom could run." }
    : status === "incomplete"
      ? { icon: MinusCircle, wrap: "border-amber-200 bg-amber-50", ic: "bg-amber-100 text-amber-700",
        title: "Some checks could not run", body: "Information was missing, so part of this invoice could not be verified." }
      : { icon: AlertTriangle, wrap: "border-red-200 bg-red-50/70", ic: "bg-red-100 text-red-700",
        title: `${problems || issues.length} issue${(problems || issues.length) === 1 ? "" : "s"} found`,
        body: "Review the issues below before paying this invoice." };

  const risk = f.risk;
  return (
    <Card className={cn("p-6", tone.wrap)}>
      <div className="flex flex-wrap items-start gap-5">
        <span className={cn("flex h-12 w-12 shrink-0 items-center justify-center rounded-2xl", tone.ic)}>
          <tone.icon className="h-6 w-6" />
        </span>
        <div className="min-w-0 flex-1">
          <h2 className="text-xl font-semibold tracking-tight text-brand-900">{tone.title}</h2>
          <p className="mt-1 text-[15px] text-brand-700">{tone.body}</p>
          {f.review_required && !f.review && (f.review_reasons ?? []).length > 0 && (
            <ul className="mt-3 space-y-1 text-sm text-brand-700">
              {(f.review_reasons ?? []).slice(0, 4).map((r, i) => (
                <li key={i} className="flex gap-2"><span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-current opacity-50" />{r}</li>
              ))}
            </ul>
          )}
        </div>
        <dl className="grid grid-cols-3 gap-6 text-sm">
          <div>
            <dt className="text-brand-600">To recover</dt>
            <dd className="mt-1 text-xl font-semibold text-brand-900">{formatMoney(audit.savings_amount, cur)}</dd>
          </div>
          <div>
            <dt className="text-brand-600">Risk</dt>
            <dd className="mt-1 text-xl font-semibold capitalize text-brand-900">{risk ? risk.level : "N/A"}</dd>
          </div>
          <div>
            <dt className="text-brand-600">Review</dt>
            <dd className="mt-1.5 text-sm font-medium text-brand-900">
              {f.review ? `Done: ${f.review.decision.replace("_", " ")}`
                : f.review_required ? <Link href="/reviews" className="text-amber-800 underline underline-offset-2">Waiting</Link>
                  : "Not needed"}
            </dd>
          </div>
        </dl>
      </div>
      {f.proposed_correction && (
        <p className="mt-4 rounded-xl bg-white/70 px-4 py-3 text-sm text-brand-700">
          Axiom re-read some figures and proposes a correction (not applied). The results below stay official until a
          reviewer accepts it.
        </p>
      )}
    </Card>
  );
}

function IssuesCard({ issues, activePolicies }: { issues: Issue[]; activePolicies: number }) {
  return (
    <Card>
      <CardHeader title="Issues" subtitle={issues.length ? "Most serious first" : undefined} />
      <div className="space-y-3 p-5">
        {issues.length === 0 && (
          <p className="flex items-center gap-2 text-sm text-accent-700"><CheckCircle2 className="h-4 w-4" /> No issues found.</p>
        )}
        {issues.map((i, n) => (
          <div key={n} className="rounded-2xl border border-brand-200/80 p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="font-medium text-brand-900">{i.title}</div>
              <div className="flex items-center gap-1.5">
                {KIND_TEXT[i.kind] && <span className="text-xs text-brand-500">{KIND_TEXT[i.kind]}</span>}
                <Badge severity={i.severity}>{i.severity}</Badge>
              </div>
            </div>
            <p className="mt-1.5 text-sm leading-relaxed text-brand-600">{i.detail}</p>
            {i.amount && <p className="mt-2 text-sm font-medium text-red-700">{i.amount}</p>}
            {i.quote && <p className="mt-2 border-l-2 border-brand-300 pl-3 text-sm italic text-brand-600">&ldquo;{i.quote}&rdquo;</p>}
          </div>
        ))}
        {activePolicies === 0 && (
          <p className="rounded-xl bg-brand-50 px-4 py-3 text-sm text-brand-600">
            No spending policies are set up, so none were applied.{" "}
            <Link href="/compliance" className="font-medium text-brand-800 underline underline-offset-2">Add a policy</Link>
          </p>
        )}
      </div>
    </Card>
  );
}

function ChecksCard({ audit }: { audit: Audit }) {
  const scope = audit.findings_json.scope ?? [];
  if (!scope.length) return null;
  return (
    <Card>
      <CardHeader title="What was checked" />
      <ul className="divide-y divide-brand-100">
        {scope.map((s, i) => (
          <li key={i} className="flex items-start gap-3 px-6 py-3.5">
            {s.status === "performed" ? <CheckCircle2 className="mt-0.5 h-[18px] w-[18px] shrink-0 text-accent-600" />
              : s.status === "partial" ? <MinusCircle className="mt-0.5 h-[18px] w-[18px] shrink-0 text-amber-600" />
                : <Circle className="mt-0.5 h-[18px] w-[18px] shrink-0 text-brand-300" />}
            <div className="min-w-0">
              <div className="text-sm font-medium text-brand-900">
                {AREA_NAMES[s.area] ?? s.area.replace(/_/g, " ")}
                {s.status !== "performed" && (
                  <span className="ml-2 font-normal text-brand-500">{s.status === "partial" ? "Partly checked" : "Not checked"}</span>
                )}
              </div>
              <div className="text-sm text-brand-500">{s.detail}</div>
            </div>
          </li>
        ))}
      </ul>
    </Card>
  );
}

const AGENT_NAMES: Record<string, string> = {
  extraction: "Reader", math_audit: "Math", correction: "Correction", controls: "Controls",
  investigator: "Investigator", policy_check: "Policy", risk: "Risk", report: "Report",
};

/** Which agent the coordinator ran at each step, why, and what the agents asked each other. */
function AgentTimeline({ audit }: { audit: Audit }) {
  const o = audit.findings_json.orchestration;
  if (!o?.decisions?.length) return null;
  const notes = audit.findings_json.investigation?.notes ?? [];
  return (
    <div className="border-t border-brand-100 px-6 py-4">
      <div className="text-sm font-medium text-brand-900">How the agents worked on this invoice</div>
      <ol className="mt-3 space-y-2 text-sm">
        {o.decisions.map((d) => (
          <li key={d.step} className="flex gap-3">
            <span className="w-6 shrink-0 text-right text-brand-400">{d.step}.</span>
            <span className="w-24 shrink-0 font-medium text-brand-900">{AGENT_NAMES[d.agent] ?? d.agent}</span>
            <span className="min-w-0 text-brand-600">{d.reason}</span>
          </li>
        ))}
      </ol>
      {!!o.messages?.length && (
        <>
          <div className="mt-4 text-sm font-medium text-brand-900">Requests between agents</div>
          <ul className="mt-2 space-y-1.5 text-sm text-brand-600">
            {o.messages.map((m) => (
              <li key={m.id}>
                #{m.id} {AGENT_NAMES[m.sender] ?? m.sender} → {AGENT_NAMES[m.to] ?? m.to} ({m.topic}, {m.status}): {m.reason}
              </li>
            ))}
          </ul>
        </>
      )}
      {notes.map((n) => <p key={n} className="mt-3 text-sm text-amber-800">{n}</p>)}
    </div>
  );
}

function TechnicalDetails({ audit, issues }: { audit: Audit; issues: Issue[] }) {
  const f = audit.findings_json;
  const duration = audit.started_at && audit.completed_at
    ? `${((new Date(audit.completed_at).getTime() - new Date(audit.started_at).getTime()) / 1000).toFixed(1)}s` : "N/A";
  const rows: [string, string][] = [
    ["Audit ID", audit.id],
    ["Reading method", f.extraction_method || "N/A"],
    ["Reading confidence", `${Math.round((f.extraction_confidence ?? 0) * 100)}%`],
    ["Engine", f.orchestration?.engine ?? "Not recorded"],
    ["Processing time", duration],
    ["Risk score", f.risk ? `${f.risk.score}/100 (materiality ${f.risk.materiality.toLocaleString()})` : "N/A"],
    ["Finding codes", issues.map((i) => i.code).filter(Boolean).join(", ") || "None"],
  ];
  return (
    <details className="group rounded-2xl border border-brand-200/80 bg-white">
      <summary className="flex cursor-pointer list-none items-center justify-between px-6 py-4 text-sm font-medium text-brand-700 [&::-webkit-details-marker]:hidden">
        Technical details
        <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" />
      </summary>
      <AgentTimeline audit={audit} />
      <dl className="divide-y divide-brand-100 border-t border-brand-100 text-sm">
        {rows.map(([k, v]) => (
          <div key={k} className="flex gap-6 px-6 py-3">
            <dt className="w-40 shrink-0 text-brand-500">{k}</dt>
            <dd className="min-w-0 break-words text-brand-900">{v}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

function Results({ audit }: { audit: Audit }) {
  const issues = useMemo(() => collectIssues(audit), [audit]);
  const policies = useQuery({
    queryKey: ["policies"],
    queryFn: async () => (await api.get<Policy[]>("/compliance/policies")).data,
  });
  const activePolicies = policies.data?.filter((p) => p.is_active).length ?? 0;

  return (
    <div className="space-y-4">
      <Verdict audit={audit} issues={issues} />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
        <div className="space-y-4">
          <IssuesCard issues={issues} activePolicies={policies.isLoading ? 1 : activePolicies} />
          <RecoveryCard audit={audit} />
          <ChecksCard audit={audit} />
          {audit.narrative && (
            <Card>
              <CardHeader title="Audit report" />
              <p className="whitespace-pre-wrap p-6 text-sm leading-relaxed text-brand-700">{audit.narrative}</p>
            </Card>
          )}
          {audit.findings_json.llm_summary && (
            <Card>
              <CardHeader title="Summary" icon={Sparkles} subtitle="Every number checked against the report" />
              <p className="whitespace-pre-wrap p-6 text-sm leading-relaxed text-brand-700">{audit.findings_json.llm_summary}</p>
            </Card>
          )}
          <TechnicalDetails audit={audit} issues={issues} />
          <FeedbackCard audit={audit} />
        </div>
        <SourcePanel audit={audit} />
      </div>
    </div>
  );
}

/** Tell Axiom it got this one wrong: the only way misses become visible (see Reports, accuracy). */
function FeedbackCard({ audit }: { audit: Audit }) {
  const [kind, setKind] = useState<"missed_problem" | "false_alarm" | null>(null);
  const [notes, setNotes] = useState("");
  const send = useMutation({
    mutationFn: async () => api.post(`/accuracy/audits/${audit.id}/feedback`, { kind, notes }),
    onSuccess: () => { setKind(null); setNotes(""); },
  });
  const passed = !audit.findings_json.review_required;
  return (
    <Card className="p-5 text-sm">
      {send.isSuccess ? (
        <p className="text-accent-700">Thank you. This is counted in your workspace&apos;s accuracy figures.</p>
      ) : kind ? (
        <div className="space-y-2">
          <p className="font-medium text-brand-900">
            {kind === "missed_problem" ? "What did Axiom miss?" : "Why is this not a real problem?"}
          </p>
          <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={3}
            className="w-full rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 focus:border-brand-400 focus:outline-none" />
          {send.isError && <ErrorNote message={apiError(send.error)} />}
          <div className="flex gap-2">
            <Button onClick={() => send.mutate()} disabled={notes.trim().length < 10 || send.isPending}>Send</Button>
            <Button variant="secondary" onClick={() => setKind(null)}>Cancel</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 text-brand-500">
          <span>Did Axiom get this invoice wrong?</span>
          <div className="flex gap-2">
            {passed && <Button variant="secondary" className="text-xs" onClick={() => setKind("missed_problem")}>Report a missed problem</Button>}
            <Button variant="secondary" className="text-xs" onClick={() => setKind("false_alarm")}>Report a false alarm</Button>
          </div>
        </div>
      )}
    </Card>
  );
}

export default function AuditViewerPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const audit = useQuery({
    queryKey: ["audit", id],
    queryFn: async () => (await api.get<Audit>(`/audit/${id}`)).data,
    refetchInterval: (q) =>
      q.state.data && ["completed", "failed"].includes(q.state.data.status) ? false : 2500,
  });

  const running = !!audit.data && ["pending", "running"].includes(audit.data.status);
  const events = useAuditStream(id, running);

  if (audit.isLoading || !audit.data) {
    return <AppShell><div className="flex justify-center py-20"><Spinner className="h-8 w-8" /></div></AppShell>;
  }
  const a = audit.data;
  const invoice = a.findings_json.invoice;

  async function downloadExport(format: "csv" | "pdf") {
    const res = await api.get(`/audit/${a.id}/export?format=${format}`, { responseType: "blob" });
    const url = URL.createObjectURL(res.data as Blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `audit-${a.id.slice(0, 8)}.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return (
    <AppShell>
      <Link href="/audits" className="inline-flex items-center gap-1.5 text-sm text-brand-500 transition-colors hover:text-brand-900">
        <ArrowLeft className="h-4 w-4" /> All audits
      </Link>
      <div className="mb-8 mt-3 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <h1 className="display text-4xl sm:text-[2.75rem]">
            {invoice?.vendor || "Invoice audit"}
            {invoice?.invoice_number && (
              <span className="font-light text-brand-400"> {invoice.invoice_number}</span>
            )}
          </h1>
          <p className="mt-2 text-[15px] text-brand-600">
            {a.status === "completed" && a.completed_at
              ? `Checked ${new Date(a.completed_at).toLocaleString("en-US", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" })}`
              : a.status === "failed" ? "This audit could not be completed" : "Checking now"}
            {invoice?.grand_total != null && ` · Invoice total ${formatMoney(invoice.grand_total, invoice.currency)}`}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary"
            onClick={() => api.post(`/audit/${a.id}/rerun`).then((r) => { window.location.href = `/audit/${r.data.id}`; })}>
            <RefreshCw className="h-4 w-4" /> Check again
          </Button>
          {a.status === "completed" && (
            <>
              <Button variant="secondary" onClick={() => void downloadExport("csv")}><Download className="h-4 w-4" /> CSV</Button>
              <Button onClick={() => void downloadExport("pdf")}><Download className="h-4 w-4" /> Download report</Button>
            </>
          )}
        </div>
      </div>

      {running ? (
        <div className="mx-auto max-w-xl"><LiveProgress events={events} /></div>
      ) : a.status === "failed" ? (
        <Card><EmptyState title="This audit could not be completed" hint={a.error ?? "Try checking it again."} /></Card>
      ) : (
        <Results audit={a} />
      )}
    </AppShell>
  );
}
