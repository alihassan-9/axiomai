"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FileText, ListChecks, Plus, ShieldCheck, Trash2, Upload } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { Doc, Policy, PolicyRule } from "@/lib/types";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorNote, Input, Label, Spinner, StatusBadge } from "@/components/ui";
import { Select } from "@/components/select";

const EMPTY_RULE: PolicyRule = {
  field: "grand_total", operator: "gt", value: 500, severity: "high",
  message: "", when: null,
};

const FIELD_OPTIONS = [
  "grand_total", "subtotal", "tax_amount", "vendor",
  "line_items[].line_total", "line_items[].quantity", "line_items[].unit_price",
];
const OPERATORS = ["gt", "gte", "lt", "lte", "eq", "neq", "contains", "in", "not_in"] as const;
const OPERATOR_LABELS: Record<string, string> = {
  gt: "is greater than", gte: "is greater than or equal", lt: "is less than",
  lte: "is less than or equal", eq: "equals", neq: "does not equal",
  contains: "contains", in: "is in list", not_in: "is not in list",
};
const SEVERITIES = ["info", "low", "medium", "high", "critical"] as const;

const FIELD_LABELS: Record<string, string> = {
  grand_total: "Invoice total", subtotal: "Subtotal", tax_amount: "Tax amount", vendor: "Vendor name",
  "line_items[].line_total": "Any line total", "line_items[].quantity": "Any line quantity",
  "line_items[].unit_price": "Any line unit price",
};
const FIELD_OPTS = FIELD_OPTIONS.map((f) => ({ value: f, label: FIELD_LABELS[f] ?? f }));

/** "Invoice total is greater than 500 (high)" rather than "grand_total gt 500 → HIGH". */
function describeRule(r: PolicyRule): string {
  const value = Array.isArray(r.value) ? r.value.join(", ") : String(r.value);
  const when = r.when ? ` when ${Object.entries(r.when).map(([k, v]) => `${FIELD_LABELS[k] ?? k} is ${String(v)}`).join(" and ")}` : "";
  return `${FIELD_LABELS[r.field] ?? r.field} ${OPERATOR_LABELS[r.operator] ?? r.operator} ${value}${when}`;
}

/** Policy PDFs (for example an expense policy): Axiom reads them and cites them in findings. */
function PolicyDocuments() {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const docs = useQuery({
    queryKey: ["documents"],
    queryFn: async () => (await api.get<Doc[]>("/documents")).data,
    refetchInterval: (q) => ((q.state.data ?? []).some((d) => d.type === "policy" && d.status === "processing") ? 3000 : false),
  });
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api.post("/documents/policy/upload", form, { headers: { "Content-Type": "multipart/form-data" } });
    },
    onSuccess: () => { setError(null); void queryClient.invalidateQueries({ queryKey: ["documents"] }); },
    onError: (e) => setError(apiError(e)),
  });
  const policyDocs = (docs.data ?? []).filter((d) => d.type === "policy");

  return (
    <Card className="h-full">
      <CardHeader title="Policy documents"
        subtitle="Upload your expense or purchasing policy as a PDF. Axiom checks invoices against it and quotes the clause it applies." />
      <div className="space-y-3 p-5">
        <label className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-brand-200 bg-white px-4 py-2.5 text-sm font-medium text-brand-900 shadow-sm transition-colors hover:bg-brand-50">
          {upload.isPending ? <Spinner className="h-4 w-4" /> : <Upload className="h-4 w-4" />}
          {upload.isPending ? "Uploading" : "Upload policy PDF"}
          <input type="file" accept="application/pdf" className="hidden" disabled={upload.isPending}
            onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
        </label>
        <ErrorNote message={error} />
        {policyDocs.length > 0 && (
          <ul className="divide-y divide-brand-100 rounded-xl border border-brand-100">
            {policyDocs.map((d) => (
              <li key={d.id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
                <span className="flex min-w-0 items-center gap-2 text-brand-900">
                  <FileText className="h-4 w-4 shrink-0 text-brand-400" /><span className="truncate">{d.filename}</span>
                </span>
                <StatusBadge status={d.status} />
              </li>
            ))}
          </ul>
        )}
      </div>
    </Card>
  );
}
const OPERATOR_OPTS = OPERATORS.map((o) => ({ value: o, label: OPERATOR_LABELS[o] }));
const SEVERITY_OPTS = SEVERITIES.map((s) => ({ value: s, label: s[0].toUpperCase() + s.slice(1) }));

function RuleEditor({ rule, onChange, onRemove }: {
  rule: PolicyRule; onChange: (r: PolicyRule) => void; onRemove: () => void;
}) {
  const [whenCategory, setWhenCategory] = useState(
    (rule.when as { category?: string } | null)?.category ?? "",
  );

  return (
    <div className="rounded-lg border border-brand-200 bg-brand-50 p-4">
      <div className="grid gap-3 md:grid-cols-4">
        <div>
          <Label>Field</Label>
          <Select value={rule.field} options={FIELD_OPTS}
            onChange={(v) => onChange({ ...rule, field: v })} />
        </div>
        <div>
          <Label>Violates when</Label>
          <Select value={rule.operator} options={OPERATOR_OPTS}
            onChange={(v) => onChange({ ...rule, operator: v as PolicyRule["operator"] })} />
        </div>
        <div>
          <Label>Value</Label>
          <Input value={String(rule.value ?? "")}
            onChange={(e) => {
              const v = e.target.value;
              const num = Number(v);
              onChange({ ...rule, value: v !== "" && !Number.isNaN(num) ? num : v });
            }} />
        </div>
        <div>
          <Label>Severity</Label>
          <Select value={rule.severity} options={SEVERITY_OPTS}
            onChange={(v) => onChange({ ...rule, severity: v as PolicyRule["severity"] })} />
        </div>
      </div>
      <div className="mt-3 grid gap-3 md:grid-cols-2">
        <div>
          <Label>Only when category equals (optional)</Label>
          <Input placeholder="e.g. Software" value={whenCategory}
            onChange={(e) => {
              setWhenCategory(e.target.value);
              onChange({ ...rule, when: e.target.value ? { category: e.target.value } : null });
            }} />
        </div>
        <div>
          <Label>Violation message</Label>
          <Input placeholder="e.g. Software spend cap is $500/month" value={rule.message}
            onChange={(e) => onChange({ ...rule, message: e.target.value })} />
        </div>
      </div>
      <button onClick={onRemove} className="mt-3 flex items-center gap-1 text-xs text-red-600 hover:underline">
        <Trash2 className="h-3 w-3" /> Remove rule
      </button>
    </div>
  );
}

export default function CompliancePage() {
  const queryClient = useQueryClient();
  const policies = useQuery({
    queryKey: ["policies"],
    queryFn: async () => (await api.get<Policy[]>("/compliance/policies")).data,
  });

  const [draftName, setDraftName] = useState("");
  const [draftDescription, setDraftDescription] = useState("");
  const [rules, setRules] = useState<PolicyRule[]>([{ ...EMPTY_RULE }]);

  const docs = useQuery({
    queryKey: ["documents"],
    queryFn: async () => (await api.get<Doc[]>("/documents")).data,
  });
  const all = policies.data ?? [];
  const stats = [
    { label: "Policies", value: all.length, icon: ShieldCheck },
    { label: "Active", value: all.filter((p) => p.is_active).length, icon: CheckCircle2 },
    { label: "Rules in force", value: all.filter((p) => p.is_active).reduce((n, p) => n + (p.rule_json.rules?.length ?? 0), 0), icon: ListChecks },
    { label: "Policy documents", value: (docs.data ?? []).filter((d) => d.type === "policy").length, icon: FileText },
  ];

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ["policies"] });

  const create = useMutation({
    mutationFn: async () => api.post("/compliance/policies", {
      name: draftName, description: draftDescription, rules, is_active: true,
    }),
    onSuccess: () => {
      setDraftName(""); setDraftDescription(""); setRules([{ ...EMPTY_RULE }]);
      invalidate();
    },
  });

  const toggle = useMutation({
    mutationFn: async (p: Policy) =>
      api.put(`/compliance/policies/${p.id}`, { is_active: !p.is_active }),
    onSuccess: invalidate,
  });

  const remove = useMutation({
    mutationFn: async (id: string) => api.delete(`/compliance/policies/${id}`),
    onSuccess: invalidate,
  });

  return (
    <AppShell>
      <PageHeader title="Spending" accent="policies" subtitle="Rules Axiom applies to every invoice it checks." />

      <div className="mb-6 grid grid-cols-2 gap-4 lg:grid-cols-4">
        {stats.map(({ label, value, icon: Icon }) => (
          <Card key={label} className="flex items-center gap-4 p-5">
            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-50 text-accent-700">
              <Icon className="h-5 w-5" />
            </span>
            <div className="min-w-0">
              <div className="text-2xl font-semibold tracking-tight text-brand-900">
                {policies.isLoading ? "–" : value}
              </div>
              <div className="truncate text-xs text-brand-500">{label}</div>
            </div>
          </Card>
        ))}
      </div>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)]">
      <Card>
        <CardHeader title="Create policy" subtitle="Rules describe the violation condition" />
        <div className="space-y-4 p-5">
          <div className="grid gap-3 md:grid-cols-2">
            <div>
              <Label>Policy name</Label>
              <Input value={draftName} onChange={(e) => setDraftName(e.target.value)}
                placeholder="Monthly software spend cap" />
            </div>
            <div>
              <Label>Description</Label>
              <Input value={draftDescription} onChange={(e) => setDraftDescription(e.target.value)}
                placeholder="Limits per-invoice software purchases" />
            </div>
          </div>
          {rules.map((rule, i) => (
            <RuleEditor key={i} rule={rule}
              onChange={(r) => setRules(rules.map((x, j) => (j === i ? r : x)))}
              onRemove={() => setRules(rules.filter((_, j) => j !== i))} />
          ))}
          <div className="flex items-center gap-3">
            <Button variant="secondary" onClick={() => setRules([...rules, { ...EMPTY_RULE }])}>
              <Plus className="h-4 w-4" /> Add rule
            </Button>
            <Button disabled={!draftName || rules.length === 0 || create.isPending}
              onClick={() => create.mutate()}>
              {create.isPending ? "Saving…" : "Save policy"}
            </Button>
          </div>
          {create.isError && <ErrorNote message={apiError(create.error)} />}
        </div>
      </Card>

      <PolicyDocuments />
      </div>

      <h2 className="mb-4 mt-10 text-lg font-semibold tracking-tight text-brand-900">Saved policies</h2>
      <div className="grid gap-4 lg:grid-cols-2">
        {policies.isLoading ? (
          <div className="flex justify-center py-10 lg:col-span-2"><Spinner /></div>
        ) : all.length ? (
          all.map((p) => (
            <Card key={p.id}>
              <div className="flex items-start justify-between gap-4 p-5">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold">{p.name}</h3>
                    <Badge className={p.is_active
                      ? "bg-accent-100 text-accent-700 border-accent-200"
                      : "bg-brand-100 text-brand-500 border-brand-200"}>
                      {p.is_active ? "active" : "inactive"}
                    </Badge>
                  </div>
                  {p.description && <p className="mt-1 text-xs text-brand-500">{p.description}</p>}
                  <div className="mt-3 space-y-1">
                    {p.rule_json.rules?.map((r, i) => (
                      <div key={i} className="text-sm text-brand-600">
                        {describeRule(r)} <span className="text-brand-400">({r.severity})</span>
                      </div>
                    ))}
                  </div>
                </div>
                <div className="flex gap-2">
                  <Button variant="secondary" className="px-3 py-1.5 text-xs" onClick={() => toggle.mutate(p)}>
                    {p.is_active ? "Deactivate" : "Activate"}
                  </Button>
                  <Button variant="danger" className="px-3 py-1.5 text-xs" onClick={() => remove.mutate(p.id)}>
                    Delete
                  </Button>
                </div>
              </div>
            </Card>
          ))
        ) : (
          <Card className="lg:col-span-2"><EmptyState title="No spending rules yet" hint="Create a rule above, or upload your policy document." /></Card>
        )}
      </div>
    </AppShell>
  );
}
