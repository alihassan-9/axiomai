"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, CheckCircle2, Scale, XCircle } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { AccountRecord, JournalCheckResult, ReconciliationResult } from "@/lib/types";
import { useAuth } from "@/stores/auth";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Badge, Button, Card, CardHeader, ErrorNote, Input, Label, Table } from "@/components/ui";
import { Select } from "@/components/select";

const TYPES = ["asset", "liability", "equity", "revenue", "expense"].map((t) => ({ value: t, label: t }));

/** "date,amount,reference,description" per line; a header row is skipped. */
function parseCsv(text: string) {
  return text.split("\n").map((l) => l.trim()).filter(Boolean)
    .filter((l) => !/^date\s*,/i.test(l))
    .map((l) => {
      const [date = "", amount = "", reference = "", ...rest] = l.split(",").map((p) => p.trim());
      return { date, amount, reference, description: rest.join(",") };
    });
}

function TextArea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props}
    className="w-full rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 font-mono text-xs focus:border-brand-400 focus:outline-none" />;
}

function ChartOfAccounts({ isAdmin }: { isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: async () => (await api.get<AccountRecord[]>("/finance/accounts")).data });
  const [form, setForm] = useState({ code: "", name: "", type: "expense" });
  const create = useMutation({
    mutationFn: async () => api.post("/finance/accounts", form),
    onSuccess: () => { setForm({ code: "", name: "", type: "expense" }); void queryClient.invalidateQueries({ queryKey: ["accounts"] }); },
  });
  return (
    <Card>
      <CardHeader title="Chart of accounts" icon={BookOpen} subtitle="Journal entries are validated against these accounts" />
      {isAdmin && (
        <div className="grid gap-3 p-5 sm:grid-cols-4">
          <Input placeholder="Code" value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value })} />
          <Input placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Select value={form.type} onChange={(v) => setForm({ ...form, type: v })} options={TYPES} />
          <Button disabled={!form.code || !form.name || create.isPending} onClick={() => create.mutate()}>Add account</Button>
          <div className="sm:col-span-4"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
        </div>
      )}
      <Table headers={["Code", "Name", "Type", "Active"]}>
        {(accounts.data ?? []).map((a) => (
          <tr key={a.id}>
            <td className="px-4 py-2 font-mono">{a.code}</td><td className="px-4 py-2">{a.name}</td>
            <td className="px-4 py-2 capitalize">{a.type}</td><td className="px-4 py-2">{a.is_active ? "yes" : "no"}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

function JournalChecker() {
  const [lines, setLines] = useState("5000, 100.00, 0\n2000, 0, 100.00");
  const [auditId, setAuditId] = useState("");
  const check = useMutation({
    mutationFn: async () => (await api.post<JournalCheckResult>("/finance/journal-entries/validate", {
      source_audit_id: auditId || null,
      lines: lines.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
        const [account, debit, credit] = l.split(",").map((p) => p.trim());
        return { account, debit: Number(debit || 0), credit: Number(credit || 0) };
      }),
    })).data,
  });
  const result = check.data;
  return (
    <Card>
      <CardHeader title="Journal entry check" icon={Scale}
        subtitle="One line per posting: account code, debit, credit. Link an audit to check an invoice posting." />
      <div className="space-y-3 p-5">
        <TextArea rows={5} value={lines} onChange={(e) => setLines(e.target.value)} />
        <div className="flex flex-wrap items-end gap-3">
          <div className="flex-1"><Label>Audit ID (optional)</Label>
            <Input value={auditId} onChange={(e) => setAuditId(e.target.value)} placeholder="Posts an audited invoice" /></div>
          <Button onClick={() => check.mutate()} disabled={check.isPending}>Validate</Button>
        </div>
        <ErrorNote message={check.isError ? apiError(check.error) : null} />
        {result && (
          <div className="rounded-xl border border-brand-100 p-3 text-xs">
            <div className="flex items-center gap-2 font-semibold">
              {result.valid ? <CheckCircle2 className="h-4 w-4 text-accent-600" /> : <XCircle className="h-4 w-4 text-red-500" />}
              {result.valid ? "Entry is valid" : "Entry has errors"} · debits {result.debit_total.toFixed(2)} · credits {result.credit_total.toFixed(2)}
            </div>
            <ul className="mt-2 space-y-1">
              {result.findings.map((f, i) => (
                <li key={i} className="flex items-center gap-2"><Badge severity={f.severity}>{f.severity}</Badge>{f.code}: {f.message}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </Card>
  );
}

function Reconciler() {
  const [bank, setBank] = useState("date,amount,reference,description\n2026-06-01,-500.00,INV-100,Apex payment");
  const [ledger, setLedger] = useState("date,amount,reference,description\n2026-06-02,-500.00,INV-100,AP Apex");
  const [dateWindow, setDateWindow] = useState("3");
  const run = useMutation({
    mutationFn: async () => (await api.post<{ result: ReconciliationResult }>("/finance/reconciliations", {
      bank: parseCsv(bank), ledger: parseCsv(ledger), date_tolerance_days: Number(dateWindow || 0),
    })).data.result,
  });
  const r = run.data;
  return (
    <Card>
      <CardHeader title="Bank reconciliation" icon={Scale}
        subtitle="Paste CSV rows: date, amount, reference, description. Matching is one to one; every leftover is reported." />
      <div className="grid gap-3 p-5 md:grid-cols-2">
        <div><Label>Bank statement</Label><TextArea rows={7} value={bank} onChange={(e) => setBank(e.target.value)} /></div>
        <div><Label>Ledger</Label><TextArea rows={7} value={ledger} onChange={(e) => setLedger(e.target.value)} /></div>
        <div><Label>Date window (days)</Label><Input type="number" value={dateWindow} onChange={(e) => setDateWindow(e.target.value)} /></div>
        <div className="flex items-end"><Button onClick={() => run.mutate()} disabled={run.isPending}>Reconcile</Button></div>
      </div>
      <div className="px-5 pb-5">
        <ErrorNote message={run.isError ? apiError(run.error) : null} />
        {r && (
          <div className="space-y-2 text-xs">
            <div className="flex items-center gap-2 font-semibold">
              {r.reconciled ? <CheckCircle2 className="h-4 w-4 text-accent-600" /> : <XCircle className="h-4 w-4 text-red-500" />}
              {r.reconciled ? "Reconciled" : "Not reconciled"} · bank {r.bank_total.toFixed(2)} · ledger {r.ledger_total.toFixed(2)} · difference {r.difference.toFixed(2)}
            </div>
            <div>{r.matched.length} matched · {r.unmatched_bank.length} unmatched bank · {r.unmatched_ledger.length} unmatched ledger</div>
            {[...r.unmatched_bank.map((u) => ({ ...u, side: "bank" })), ...r.unmatched_ledger.map((u) => ({ ...u, side: "ledger" }))].map((u) => (
              <div key={`${u.side}-${u.index}`} className="text-red-700">Unmatched {u.side} line {u.index + 1}: {u.date} {u.amount.toFixed(2)} {u.reference}</div>
            ))}
            {r.possible_duplicate_bank_lines.map((d) => (
              <div key={d.index} className="text-amber-700">Bank line {d.index + 1} may duplicate line {d.duplicate_of + 1} ({d.amount.toFixed(2)})</div>
            ))}
            {r.invalid_rows.map((b) => (
              <div key={`${b.side}-${b.index}`} className="text-amber-700">{b.side} line {b.index + 1}: {b.problem}</div>
            ))}
          </div>
        )}
      </div>
    </Card>
  );
}

export default function AccountingPage() {
  const isAdmin = useAuth((s) => s.user?.role === "admin");
  return (
    <AppShell>
      <PageHeader title="Accounting" accent="checks" subtitle="Check journal entries and reconcile your bank statement with the ledger." />
      <div className="space-y-4">
        <ChartOfAccounts isAdmin={isAdmin} />
        <JournalChecker />
        <Reconciler />
      </div>
    </AppShell>
  );
}
