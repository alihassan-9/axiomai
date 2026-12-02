"use client";

// Money recovery: what happened to the overcharges Axiom found. The audit page records
// it per invoice; the dashboard shows the funnel (found -> claimed -> recovered) and
// what the recovered money is worth against the plan's price.
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleDollarSign, HandCoins, Hourglass, XCircle } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { Audit, Doc, Summary } from "@/lib/types";
import { PRICING } from "@/lib/pricing";
import { useAuth } from "@/stores/auth";
import { cn, formatDate, formatMoney } from "@/lib/utils";
import { Button, Card, CardHeader, ErrorNote, Input } from "@/components/ui";

const STATUSES = [
  { value: "", label: "Not started", icon: CircleDollarSign },
  { value: "claimed", label: "Claimed from supplier", icon: Hourglass },
  { value: "recovered", label: "Recovered", icon: CheckCircle2 },
  { value: "written_off", label: "Written off", icon: XCircle },
] as const;

/** On an audit with money found: record the claim and what came back. */
export function RecoveryCard({ audit }: { audit: Audit }) {
  const queryClient = useQueryClient();
  const canEdit = useAuth((s) => s.user?.role !== "viewer");
  const currency = audit.findings_json.invoice?.currency;
  const doc = useQuery({
    queryKey: ["document", audit.doc_id],
    queryFn: async () => (await api.get<Doc>(`/documents/${audit.doc_id}`)).data,
  });
  const [draft, setDraft] = useState<{ status: string; amount: string; note: string } | null>(null);
  const current = doc.data;
  const form = draft ?? {
    status: current?.recovery_status ?? "",
    amount: current?.recovered_amount ? String(current.recovered_amount) : String(audit.savings_amount),
    note: current?.recovery_note ?? "",
  };
  const save = useMutation({
    mutationFn: async () => (await api.put<Doc>(`/documents/${audit.doc_id}/recovery`, {
      status: form.status, amount: form.status === "recovered" ? Number(form.amount) || 0 : 0, note: form.note,
    })).data,
    onSuccess: (data) => {
      queryClient.setQueryData(["document", audit.doc_id], data);
      void queryClient.invalidateQueries({ queryKey: ["summary"] });
      setDraft(null);
    },
  });
  if (audit.savings_amount <= 0) return null;
  const changed = draft !== null;

  return (
    <Card>
      <CardHeader icon={HandCoins} title="Money recovery"
        subtitle={`Axiom found ${formatMoney(audit.savings_amount, currency)} overcharged on this invoice. Record what happened to it.`} />
      <div className="space-y-4 p-6">
        <div className="grid gap-2 sm:grid-cols-2">
          {STATUSES.map(({ value, label, icon: Icon }) => (
            <button key={value} type="button" disabled={!canEdit}
              onClick={() => setDraft({ ...form, status: value })}
              className={cn("flex items-center gap-2 rounded-xl border px-3 py-2.5 text-left text-sm transition-colors",
                form.status === value ? "border-brand-900 bg-brand-950 text-white" : "border-brand-200 text-brand-700 hover:bg-brand-50",
                !canEdit && "cursor-default")}>
              <Icon className="h-4 w-4 shrink-0" /> {label}
            </button>
          ))}
        </div>
        {form.status === "recovered" && (
          <label className="block text-sm text-brand-700">
            Amount recovered{currency ? ` (${currency})` : ""}
            <Input type="number" min={0} step="0.01" value={form.amount} disabled={!canEdit} className="mt-1 w-48"
              onChange={(e) => setDraft({ ...form, amount: e.target.value })} />
          </label>
        )}
        <label className="block text-sm text-brand-700">
          Note (for example the credit note number)
          <Input value={form.note} maxLength={1000} disabled={!canEdit} className="mt-1"
            placeholder="Credit note CN-118 received on 12 Dec"
            onChange={(e) => setDraft({ ...form, note: e.target.value })} />
        </label>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-xs text-brand-500">
            {current?.recovery_updated_at ? `Last updated ${formatDate(current.recovery_updated_at)}` : "Nothing recorded yet"}
          </span>
          {canEdit && (
            <Button disabled={!changed || save.isPending} onClick={() => save.mutate()}>
              {save.isPending ? "Saving…" : "Save"}
            </Button>
          )}
        </div>
        {save.isError && <ErrorNote message={apiError(save.error)} />}
      </div>
    </Card>
  );
}

function monthlyPrice(plan: string): number | null {
  const price = PRICING.find((p) => p.id === plan)?.price ?? "";
  const n = Number(price.replace(/[^0-9.]/g, ""));
  return n > 0 ? n : null;
}

/** Dashboard: where the money Axiom found stands. */
export function RecoveryFunnel({ summary }: { summary?: Summary }) {
  if (!summary || summary.total_savings <= 0) return null;
  const steps = [
    { label: "Found, no action yet", value: summary.open_amount, tone: "text-brand-900" },
    { label: `Claimed from suppliers (${summary.claimed_invoices})`, value: summary.claimed_amount, tone: "text-amber-700" },
    { label: `Recovered (${summary.recovered_invoices})`, value: summary.recovered_amount, tone: "text-accent-700" },
    { label: "Written off", value: summary.written_off_amount, tone: "text-brand-400" },
  ];
  const price = monthlyPrice(summary.plan_tier);
  const months = price ? summary.recovered_amount / price : null;
  return (
    <Card className="mt-4 p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-brand-950">Money recovery</h2>
          <p className="mt-1 text-sm text-brand-500">
            Overcharges found become savings only when the supplier pays them back. Record each claim on the invoice&apos;s audit page.
          </p>
        </div>
        {months !== null && summary.recovered_amount > 0 && (
          <div className="rounded-xl bg-accent-50 px-4 py-2 text-sm text-accent-800">
            Recovered money covers <b>{months >= 10 ? Math.round(months) : months.toFixed(1)} months</b> of your plan
          </div>
        )}
      </div>
      <div className="mt-5 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {steps.map((s) => (
          <div key={s.label} className="rounded-xl border border-brand-100 p-4">
            <div className="text-xs text-brand-500">{s.label}</div>
            <div className={cn("mt-1 text-2xl font-semibold tabular-nums tracking-tight", s.tone)}>{formatMoney(s.value)}</div>
          </div>
        ))}
      </div>
    </Card>
  );
}

/** Empty workspace: let an admin see Axiom working on ten sample invoices in seconds. */
export function SampleDataCard({ summary }: { summary?: Summary }) {
  const queryClient = useQueryClient();
  const isAdmin = useAuth((s) => s.user?.role === "admin");
  const load = useMutation({
    mutationFn: async () => (await api.post<{ invoices: number }>("/admin/sample-data")).data,
    onSuccess: () => {
      for (const delay of [0, 4000, 10000, 20000]) {
        setTimeout(() => void queryClient.invalidateQueries(), delay);
      }
    },
  });
  if (!isAdmin || !summary || summary.documents_processed > 0 || load.isSuccess) {
    return load.isSuccess ? (
      <Card className="mb-6 p-5 text-sm text-brand-700">
        Ten sample invoices are being checked. Results appear here and under Audits within a minute.
      </Card>
    ) : null;
  }
  return (
    <Card className="mb-6 flex flex-wrap items-center justify-between gap-4 border-accent-200 bg-accent-50/60 p-6">
      <div className="max-w-2xl">
        <div className="font-semibold text-brand-900">New here? See Axiom work in under a minute</div>
        <p className="mt-1 text-sm text-brand-600">
          Load ten sample invoices with real problems in them (an overcharge, a tax error, a policy breach, a messy
          scan and more) plus two spending rules. They are labelled &quot;Sample&quot; and you can delete them anytime.
        </p>
        {load.isError && <ErrorNote message={apiError(load.error)} />}
      </div>
      <Button onClick={() => load.mutate()} disabled={load.isPending}>
        {load.isPending ? "Loading…" : "Try it with sample invoices"}
      </Button>
    </Card>
  );
}
