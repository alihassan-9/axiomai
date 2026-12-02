"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Landmark, Trash2 } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type {
  AuditSettingsData, EmployeeRecord, FxRateRecord, PurchaseOrderRecord, ReceiptRecord, TaxRuleRecord, VendorRecord,
} from "@/lib/types";
import { useAuth } from "@/stores/auth";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorNote, Input, Label, Table } from "@/components/ui";
import { Select } from "@/components/select";

const TABS = ["Vendors", "Staff register", "Purchase orders", "Goods receipts", "Tax rules", "FX rates", "Audit settings"] as const;
const ADMIN_ONLY_TABS: readonly Tab[] = ["Staff register"];
type Tab = (typeof TABS)[number];

/** Shared list + create + delete wiring for one finance collection. */
function useCollection<T>(path: string) {
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: ["finance", path], queryFn: async () => (await api.get<T[]>(`/finance/${path}`)).data });
  const create = useMutation({
    mutationFn: async (body: unknown) => (await api.post<T>(`/finance/${path}`, body)).data,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["finance", path] }),
  });
  const remove = useMutation({
    mutationFn: async (id: string) => api.delete(`/finance/${path}/${id}`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["finance", path] }),
  });
  return { list, create, remove };
}

interface ImportResult {
  created: number; updated: number; skipped: number; checked: number; dry_run: boolean;
  vendor_bank_changes?: { vendor: string; before: string; after: string }[];
}

/** Import a CSV exported from any accounting system. The file is checked first; it is
 *  imported only when every row is valid, and changed vendor bank accounts are shown. */
function CsvImport({ kind, columns }: { kind: string; columns: string }) {
  const queryClient = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [problems, setProblems] = useState<string[]>([]);
  const send = useMutation({
    mutationFn: async ({ f, dryRun }: { f: File; dryRun: boolean }) => {
      const form = new FormData();
      form.append("file", f);
      return (await api.post<ImportResult>(`/finance/import/${kind}?dry_run=${dryRun}`, form)).data;
    },
    onSuccess: (data) => {
      setResult(data);
      setProblems([]);
      if (!data.dry_run) {
        setFile(null);
        void queryClient.invalidateQueries({ queryKey: ["finance"] });
      }
    },
    onError: (error) => {
      const detail = (error as { response?: { data?: { detail?: { problems?: string[] } } } }).response?.data?.detail;
      setProblems(detail?.problems ?? [apiError(error)]);
      setResult(null);
    },
  });
  return (
    <div className="flex max-w-sm flex-col items-end gap-2 text-right">
      <label className="cursor-pointer rounded-xl border border-brand-200 px-3 py-1.5 text-xs font-medium text-brand-700 hover:bg-brand-50"
        title={`Columns: ${columns}`}>
        Import CSV
        <input type="file" accept=".csv,text/csv" className="hidden" onChange={(e) => {
          const f = e.target.files?.[0] ?? null;
          e.target.value = "";
          setFile(f);
          if (f) send.mutate({ f, dryRun: true });
        }} />
      </label>
      {result?.dry_run && file && (
        <div className="text-xs text-brand-600">
          {result.checked} record(s) in {file.name} look right.{" "}
          <button className="font-semibold text-brand-700 hover:underline" disabled={send.isPending}
            onClick={() => send.mutate({ f: file, dryRun: false })}>Import them</button>
        </div>
      )}
      {result && !result.dry_run && (
        <div className="text-xs text-accent-700">
          Imported: {result.created} new, {result.updated} updated{result.skipped ? `, ${result.skipped} already recorded` : ""}.
          {(result.vendor_bank_changes ?? []).length > 0 && (
            <div className="mt-1 text-amber-700">
              Bank account changed for {result.vendor_bank_changes!.map((c) => `${c.vendor} (${c.before || "none"} to ${c.after})`).join(", ")}.
              Confirm with each vendor through a known contact.
            </div>
          )}
        </div>
      )}
      {problems.length > 0 && (
        <div className="max-h-40 overflow-auto rounded-lg bg-red-50 p-2 text-left text-xs text-red-700">
          Nothing was imported. Fix these and try again:
          <ul className="mt-1 list-disc pl-4">{problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}
    </div>
  );
}

/** "description | quantity | unit price" per line, as typed into a textarea. */
function parseLines(text: string, withPrice: boolean) {
  return text.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
    const [description, quantity, unit_price] = l.split("|").map((p) => p.trim());
    return withPrice
      ? { description, quantity: Number(quantity), unit_price: Number(unit_price) }
      : { description, quantity: Number(quantity) };
  });
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return <div className="space-y-1"><Label>{label}</Label>{children}</div>;
}

function TextArea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...props}
    className="w-full rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 font-mono text-xs focus:border-brand-400 focus:outline-none" />;
}

function SettingsTab({ isAdmin }: { isAdmin: boolean }) {
  const queryClient = useQueryClient();
  const current = useQuery({
    queryKey: ["finance", "settings"],
    queryFn: async () => (await api.get<AuditSettingsData>("/finance/settings")).data,
  });
  // Only the user's unsaved edits live in state; the server copy stays the source of truth.
  const [edits, setEdits] = useState<Partial<AuditSettingsData>>({});
  const form: AuditSettingsData | null = current.data ? { ...current.data, ...edits } : null;
  const save = useMutation({
    mutationFn: async (body: AuditSettingsData) => (await api.put<AuditSettingsData>("/finance/settings", body)).data,
    onSuccess: () => { setEdits({}); void queryClient.invalidateQueries({ queryKey: ["finance", "settings"] }); },
  });
  if (!form) return null;
  const num = (v: string) => (v === "" ? null : Number(v));
  const set = (patch: Partial<AuditSettingsData>) => setEdits({ ...edits, ...patch });
  return (
    <Card>
      <CardHeader title="Audit settings" subtitle="Jurisdiction, materiality and thresholds used by every audit" />
      <div className="grid gap-4 p-5 sm:grid-cols-3">
        <Field label="Jurisdiction (ISO country, e.g. PK, GB, US)">
          <Input value={form.jurisdiction} onChange={(e) => set({ jurisdiction: e.target.value })} />
        </Field>
        <Field label="Base currency">
          <Input value={form.base_currency} maxLength={3} onChange={(e) => set({ base_currency: e.target.value })} />
        </Field>
        <Field label="Date order for ambiguous dates">
          <Select value={form.date_order} onChange={(v) => set({ date_order: v as "DMY" | "MDY" })}
            options={[{ value: "DMY", label: "Day / month (03/04 = 3 April)" }, { value: "MDY", label: "Month / day (03/04 = 4 March)" }]} />
        </Field>
        <Field label="Materiality (base currency)">
          <Input type="number" value={form.materiality_amount} onChange={(e) => set({ materiality_amount: Number(e.target.value) })} />
        </Field>
        <Field label="Approval threshold (optional)">
          <Input type="number" value={form.approval_threshold ?? ""} onChange={(e) => set({ approval_threshold: num(e.target.value) })} />
        </Field>
        <Field label="PO required above (optional)">
          <Input type="number" value={form.po_required_above ?? ""} onChange={(e) => set({ po_required_above: num(e.target.value) })} />
        </Field>
        <Field label="PO price tolerance %">
          <Input type="number" value={form.price_tolerance_pct} onChange={(e) => set({ price_tolerance_pct: Number(e.target.value) })} />
        </Field>
        <Field label="Duplicate window (days)">
          <Input type="number" value={form.duplicate_window_days} onChange={(e) => set({ duplicate_window_days: Number(e.target.value) })} />
        </Field>
        <Field label="Send to review at risk score">
          <Input type="number" value={form.review_risk_score} onChange={(e) => set({ review_risk_score: Number(e.target.value) })} />
        </Field>
      </div>
      <div className="flex items-center justify-between gap-3 border-t border-brand-100 px-5 py-4">
        <ErrorNote message={save.isError ? apiError(save.error) : null} />
        {isAdmin ? <Button onClick={() => save.mutate(form)} disabled={save.isPending}>Save settings</Button>
          : <span className="text-xs text-brand-500">Only admins can change audit settings.</span>}
      </div>
    </Card>
  );
}

function VendorsTab() {
  const { list, create, remove } = useCollection<VendorRecord>("vendors");
  const empty = { name: "", tax_id: "", bank_account: "", country: "", currency: "", status: "approved" };
  const [form, setForm] = useState(empty);
  return (
    <Card>
      <CardHeader title="Vendor master" subtitle="Invoices are checked against these records: status, tax ID, bank account, currency"
        action={<CsvImport kind="vendors" columns="name, tax_id, bank_account, country, currency, status" />} />
      <div className="grid gap-3 p-5 sm:grid-cols-6">
        <Input placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="sm:col-span-2" />
        <Input placeholder="Tax ID" value={form.tax_id} onChange={(e) => setForm({ ...form, tax_id: e.target.value })} />
        <Input placeholder="Bank account / IBAN" value={form.bank_account} onChange={(e) => setForm({ ...form, bank_account: e.target.value })} />
        <Input placeholder="Country" value={form.country} onChange={(e) => setForm({ ...form, country: e.target.value })} />
        <Input placeholder="Currency" value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })} />
        <Select value={form.status} onChange={(v) => setForm({ ...form, status: v })}
          options={[{ value: "approved", label: "Approved" }, { value: "pending", label: "Pending" }, { value: "blocked", label: "Blocked" }]} />
        <Button disabled={!form.name || create.isPending} onClick={() => create.mutate(form, { onSuccess: () => setForm(empty) })}>Add vendor</Button>
        <div className="sm:col-span-4"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
      </div>
      {(list.data ?? []).length === 0 ? <EmptyState title="No vendors yet" hint="Without a vendor master, vendor checks are reported as not performed." /> : (
        <Table headers={["Name", "Status", "Tax ID", "Bank account", "Country", "Currency", ""]}>
          {list.data!.map((v) => (
            <tr key={v.id}>
              <td className="px-4 py-2">{v.name}</td>
              <td className="px-4 py-2"><Badge severity={v.status === "blocked" ? "critical" : v.status === "pending" ? "medium" : "low"}>{v.status}</Badge></td>
              <td className="px-4 py-2 font-mono text-xs">{v.tax_id}</td>
              <td className="px-4 py-2 font-mono text-xs">{v.bank_account}</td>
              <td className="px-4 py-2">{v.country}</td>
              <td className="px-4 py-2">{v.currency}</td>
              <td className="px-4 py-2 text-right"><button aria-label="Delete vendor" onClick={() => remove.mutate(v.id)}><Trash2 className="h-4 w-4 text-brand-400 hover:text-red-600" /></button></td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

/** Staff register for the conflict-of-interest check. Admins only; identifiers are
 *  sent once and only ever shown back masked. */
function EmployeesTab() {
  const queryClient = useQueryClient();
  const { list, create, remove } = useCollection<EmployeeRecord>("employees");
  const setActive = useMutation({
    mutationFn: async (e: EmployeeRecord) => api.put(`/finance/employees/${e.id}`,
      { name: e.name, employee_code: e.employee_code, active: !e.active }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["finance", "employees"] }),
  });
  const empty = { name: "", employee_code: "", tax_id: "", bank_account: "" };
  const [form, setForm] = useState(empty);
  return (
    <Card>
      <CardHeader title="Staff register"
        action={<CsvImport kind="employees" columns="name, employee_code, tax_id, bank_account, active" />}
        subtitle="Every invoice is checked against these people. A vendor paid into a staff member's bank account, or sharing their tax ID or full name, is always sent to review. Bank accounts and IDs are encrypted and never shown again in full." />
      <div className="grid gap-3 p-5 sm:grid-cols-6">
        <Input placeholder="Full name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} className="sm:col-span-2" />
        <Input placeholder="Employee code" value={form.employee_code} onChange={(e) => setForm({ ...form, employee_code: e.target.value })} />
        <Input placeholder="National / tax ID" value={form.tax_id} onChange={(e) => setForm({ ...form, tax_id: e.target.value })} />
        <Input placeholder="Salary account / IBAN" value={form.bank_account} onChange={(e) => setForm({ ...form, bank_account: e.target.value })} />
        <Button disabled={!form.name || create.isPending} onClick={() => create.mutate(form, { onSuccess: () => setForm(empty) })}>Add person</Button>
        <div className="sm:col-span-6"><ErrorNote message={create.isError ? apiError(create.error) : setActive.isError ? apiError(setActive.error) : null} /></div>
      </div>
      {(list.data ?? []).length === 0 ? <EmptyState title="No staff recorded" hint="Without a staff register, conflict-of-interest checks are reported as not performed." /> : (
        <Table headers={["Name", "Code", "Status", "Tax ID", "Bank account", ""]}>
          {list.data!.map((e) => (
            <tr key={e.id}>
              <td className="px-4 py-2">{e.name}</td>
              <td className="px-4 py-2 font-mono text-xs">{e.employee_code}</td>
              <td className="px-4 py-2">
                <button onClick={() => setActive.mutate(e)} title="Former staff are still checked">
                  <Badge severity={e.active ? "low" : "medium"}>{e.active ? "current" : "former"}</Badge>
                </button>
              </td>
              <td className="px-4 py-2 font-mono text-xs">{e.tax_id_masked}</td>
              <td className="px-4 py-2 font-mono text-xs">{e.bank_account_masked}</td>
              <td className="px-4 py-2 text-right"><button aria-label="Delete person" onClick={() => remove.mutate(e.id)}><Trash2 className="h-4 w-4 text-brand-400 hover:text-red-600" /></button></td>
            </tr>
          ))}
        </Table>
      )}
    </Card>
  );
}

function PurchaseOrdersTab() {
  const { list, create, remove } = useCollection<PurchaseOrderRecord>("purchase-orders");
  const [form, setForm] = useState({ po_number: "", vendor_name: "", currency: "", order_date: "", status: "open", lines: "" });
  return (
    <Card>
      <CardHeader title="Purchase orders" subtitle="Lines as: description | quantity | unit price (one per line)"
        action={<CsvImport kind="purchase-orders"
          columns="po_number, vendor_name, currency, order_date, status, description, quantity, unit_price (one row per line)" />} />
      <div className="grid gap-3 p-5 sm:grid-cols-5">
        <Input placeholder="PO number" value={form.po_number} onChange={(e) => setForm({ ...form, po_number: e.target.value })} />
        <Input placeholder="Vendor" value={form.vendor_name} onChange={(e) => setForm({ ...form, vendor_name: e.target.value })} />
        <Input placeholder="Currency" value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })} />
        <Input placeholder="Order date" value={form.order_date} onChange={(e) => setForm({ ...form, order_date: e.target.value })} />
        <Select value={form.status} onChange={(v) => setForm({ ...form, status: v })}
          options={[{ value: "open", label: "Open" }, { value: "closed", label: "Closed" }, { value: "cancelled", label: "Cancelled" }]} />
        <div className="sm:col-span-5"><TextArea rows={3} value={form.lines} placeholder="Steel brackets | 10 | 45.00"
          onChange={(e) => setForm({ ...form, lines: e.target.value })} /></div>
        <Button disabled={!form.po_number || create.isPending}
          onClick={() => create.mutate({ ...form, lines: parseLines(form.lines, true) })}>Add PO</Button>
        <div className="sm:col-span-4"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
      </div>
      <Table headers={["PO", "Vendor", "Date", "Status", "Lines", ""]}>
        {(list.data ?? []).map((po) => (
          <tr key={po.id}>
            <td className="px-4 py-2 font-medium">{po.po_number}</td>
            <td className="px-4 py-2">{po.vendor_name}</td>
            <td className="px-4 py-2">{po.order_date}</td>
            <td className="px-4 py-2">{po.status}</td>
            <td className="px-4 py-2 text-xs">{po.lines.map((l) => `${l.quantity} x ${l.description} @ ${l.unit_price}`).join("; ")}</td>
            <td className="px-4 py-2 text-right"><button aria-label="Delete PO" onClick={() => remove.mutate(po.id)}><Trash2 className="h-4 w-4 text-brand-400 hover:text-red-600" /></button></td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

function ReceiptsTab() {
  const { list, create, remove } = useCollection<ReceiptRecord>("receipts");
  const [form, setForm] = useState({ po_number: "", receipt_number: "", received_date: "", lines: "" });
  return (
    <Card>
      <CardHeader title="Goods receipts" subtitle="What was actually received against each PO. Lines as: description | quantity"
        action={<CsvImport kind="receipts" columns="po_number, receipt_number, received_date, description, quantity (one row per line)" />} />
      <div className="grid gap-3 p-5 sm:grid-cols-4">
        <Input placeholder="PO number" value={form.po_number} onChange={(e) => setForm({ ...form, po_number: e.target.value })} />
        <Input placeholder="Receipt number" value={form.receipt_number} onChange={(e) => setForm({ ...form, receipt_number: e.target.value })} />
        <Input placeholder="Received date" value={form.received_date} onChange={(e) => setForm({ ...form, received_date: e.target.value })} />
        <Button disabled={!form.po_number || create.isPending}
          onClick={() => create.mutate({ ...form, lines: parseLines(form.lines, false) })}>Add receipt</Button>
        <div className="sm:col-span-4"><TextArea rows={3} value={form.lines} placeholder="Steel brackets | 8"
          onChange={(e) => setForm({ ...form, lines: e.target.value })} /></div>
        <div className="sm:col-span-4"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
      </div>
      <Table headers={["PO", "Receipt", "Date", "Lines", ""]}>
        {(list.data ?? []).map((r) => (
          <tr key={r.id}>
            <td className="px-4 py-2 font-medium">{r.po_number}</td>
            <td className="px-4 py-2">{r.receipt_number}</td>
            <td className="px-4 py-2">{r.received_date}</td>
            <td className="px-4 py-2 text-xs">{r.lines.map((l) => `${l.quantity} x ${l.description}`).join("; ")}</td>
            <td className="px-4 py-2 text-right"><button aria-label="Delete receipt" onClick={() => remove.mutate(r.id)}><Trash2 className="h-4 w-4 text-brand-400 hover:text-red-600" /></button></td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

function TaxRulesTab({ isAdmin }: { isAdmin: boolean }) {
  const { list, create, remove } = useCollection<TaxRuleRecord>("tax-rules");
  const [form, setForm] = useState({ jurisdiction: "", category: "*", rate: "", treatment: "standard", name: "", effective_from: "", effective_to: "" });
  const nil = form.treatment === "exempt" || form.treatment === "zero_rated";
  return (
    <Card>
      <CardHeader title="Tax rules" subtitle="Allowed rates per jurisdiction and line category (* = any). Enter rate as a percentage. Exempt and zero-rated rules have rate 0; a reverse-charge rule in your own jurisdiction gives the rate you self-account at on supplies from vendors in other countries." />
      {isAdmin && (
        <div className="grid gap-3 p-5 sm:grid-cols-7">
          <Input placeholder="Jurisdiction" value={form.jurisdiction} onChange={(e) => setForm({ ...form, jurisdiction: e.target.value })} />
          <Input placeholder="Category or *" value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} />
          <select className="rounded-lg border border-brand-300 bg-white px-2 py-2 text-sm" aria-label="Treatment"
            value={form.treatment} onChange={(e) => setForm({ ...form, treatment: e.target.value,
              rate: e.target.value === "exempt" || e.target.value === "zero_rated" ? "0" : form.rate })}>
            <option value="standard">Standard</option>
            <option value="zero_rated">Zero-rated</option>
            <option value="exempt">Exempt</option>
            <option value="reverse_charge">Reverse charge</option>
          </select>
          <Input placeholder="Rate %" type="number" value={form.rate} disabled={nil} onChange={(e) => setForm({ ...form, rate: e.target.value })} />
          <Input placeholder="Name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <Input placeholder="From (optional)" value={form.effective_from} onChange={(e) => setForm({ ...form, effective_from: e.target.value })} />
          <Input placeholder="To (optional)" value={form.effective_to} onChange={(e) => setForm({ ...form, effective_to: e.target.value })} />
          <Button disabled={!form.jurisdiction || form.rate === "" || create.isPending}
            onClick={() => create.mutate({ ...form, rate: Number(form.rate) / 100 })}>Add rule</Button>
          <div className="sm:col-span-6"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
        </div>
      )}
      <Table headers={["Jurisdiction", "Category", "Treatment", "Rate", "Name", "Effective", ""]}>
        {(list.data ?? []).map((r) => (
          <tr key={r.id}>
            <td className="px-4 py-2">{r.jurisdiction}</td>
            <td className="px-4 py-2">{r.category}</td>
            <td className="px-4 py-2 text-xs">{(r.treatment ?? "standard").replace("_", " ")}</td>
            <td className="px-4 py-2">{(r.rate * 100).toFixed(2)}%</td>
            <td className="px-4 py-2">{r.name}</td>
            <td className="px-4 py-2 text-xs">{r.effective_from || "always"} to {r.effective_to || "open"}</td>
            <td className="px-4 py-2 text-right">{isAdmin && <button aria-label="Delete rule" onClick={() => remove.mutate(r.id)}><Trash2 className="h-4 w-4 text-brand-400 hover:text-red-600" /></button>}</td>
          </tr>
        ))}
      </Table>
    </Card>
  );
}

function FxTab({ isAdmin }: { isAdmin: boolean }) {
  const { list, create } = useCollection<FxRateRecord>("fx-rates");
  const [form, setForm] = useState({ currency: "", rate: "", rate_date: "" });
  return (
    <Card>
      <CardHeader title="FX rates" subtitle="1 unit of the currency = rate units of the base currency. The latest rate per currency is used." />
      {isAdmin && (
        <div className="grid gap-3 p-5 sm:grid-cols-4">
          <Input placeholder="Currency (e.g. EUR)" value={form.currency} onChange={(e) => setForm({ ...form, currency: e.target.value })} />
          <Input placeholder="Rate" type="number" value={form.rate} onChange={(e) => setForm({ ...form, rate: e.target.value })} />
          <Input placeholder="Rate date" value={form.rate_date} onChange={(e) => setForm({ ...form, rate_date: e.target.value })} />
          <Button disabled={!form.currency || !form.rate || create.isPending}
            onClick={() => create.mutate({ ...form, rate: Number(form.rate) })}>Add rate</Button>
          <div className="sm:col-span-4"><ErrorNote message={create.isError ? apiError(create.error) : null} /></div>
        </div>
      )}
      <Table headers={["Currency", "Rate", "Date"]}>
        {(list.data ?? []).map((r) => (
          <tr key={r.id}><td className="px-4 py-2">{r.currency}</td><td className="px-4 py-2">{r.rate}</td><td className="px-4 py-2">{r.rate_date}</td></tr>
        ))}
      </Table>
    </Card>
  );
}

export default function FinancePage() {
  const [tab, setTab] = useState<Tab>("Vendors");
  const isAdmin = useAuth((s) => s.user?.role === "admin");
  return (
    <AppShell>
      <PageHeader title="Vendors &" accent="orders" subtitle="Vendors, purchase orders, deliveries, tax and exchange rates. Axiom checks every invoice against them." />
      <div className="mb-5 flex flex-wrap gap-2">
        {TABS.filter((t) => isAdmin || !ADMIN_ONLY_TABS.includes(t)).map((t) => (
          <Button key={t} variant={t === tab ? "primary" : "secondary"} className="text-xs" onClick={() => setTab(t)}>{t}</Button>
        ))}
      </div>
      {tab === "Audit settings" && <SettingsTab isAdmin={isAdmin} />}
      {tab === "Vendors" && <VendorsTab />}
      {tab === "Staff register" && isAdmin && <EmployeesTab />}
      {tab === "Purchase orders" && <PurchaseOrdersTab />}
      {tab === "Goods receipts" && <ReceiptsTab />}
      {tab === "Tax rules" && <TaxRulesTab isAdmin={isAdmin} />}
      {tab === "FX rates" && <FxTab isAdmin={isAdmin} />}
      <p className="mt-6 flex items-center gap-2 text-xs text-brand-400"><Landmark className="h-4 w-4" />
        Checks that need a record you have not configured are reported as not performed, never as passed.</p>
    </AppShell>
  );
}
