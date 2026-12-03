"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, KeyRound, Plug, RefreshCw, Trash2, Workflow } from "lucide-react";
import { api, apiError } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import { useAuth } from "@/stores/auth";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Button, Card, CardHeader, EmptyState, ErrorNote, Input, Label } from "@/components/ui";

interface IntegrationView {
  provider: "odoo" | "zoho_books";
  connected: boolean;
  status?: string;
  settings?: Record<string, string>;
  last_sync_at?: string | null;
  last_result?: {
    vendors?: { created: number; updated: number };
    "purchase-orders"?: { created: number; updated: number };
    skipped_invalid?: number;
    problems?: string[];
    vendor_bank_changes?: { vendor: string; before: string; after: string }[];
  };
  last_error?: string;
}
interface ApiKeyView {
  id: string; name: string; prefix: string; scopes: string[];
  created_at: string; last_used_at: string | null; revoked_at: string | null;
}

const SCOPES: [string, string][] = [
  ["invoices:write", "Send invoices to be checked"],
  ["records:write", "Send vendors, purchase orders and receipts"],
  ["audits:read", "Read audit results"],
];
const ZOHO_REGIONS: [string, string][] = [
  ["com", "United States (zoho.com)"], ["eu", "Europe (zoho.eu)"], ["in", "India (zoho.in)"],
  ["com.au", "Australia (zoho.com.au)"], ["jp", "Japan (zoho.jp)"], ["ca", "Canada (zohocloud.ca)"],
  ["sa", "Saudi Arabia (zoho.sa)"], ["uk", "United Kingdom (zoho.uk)"],
];

function CopyButton({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return (
    <Button variant="secondary" className="px-3 py-2" onClick={() => {
      void navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    }}>
      {done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {done ? "Copied" : "Copy"}
    </Button>
  );
}

function ConnectorCard({ view, title, steps, fields }: {
  view?: IntegrationView; title: string; steps: React.ReactNode[];
  fields: { name: string; label: string; type?: string; placeholder?: string; options?: [string, string][];
    hint?: string }[];
}) {
  const queryClient = useQueryClient();
  const provider = view?.provider ?? "odoo";
  const [form, setForm] = useState<Record<string, string>>({});
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["integrations"] });
  const connect = useMutation({
    mutationFn: async () => (await api.put(`/integrations/${provider}`, { ...view?.settings, ...form })).data,
    onSuccess: () => { setForm({}); refresh(); },
  });
  const sync = useMutation({ mutationFn: async () => (await api.post(`/integrations/${provider}/sync`)).data,
    onSettled: refresh });
  const remove = useMutation({ mutationFn: async () => api.delete(`/integrations/${provider}`), onSuccess: refresh });
  const r = view?.last_result;

  return (
    <Card className="flex flex-col">
      <CardHeader icon={Plug} title={title}
        subtitle={view?.connected ? (view.status === "error" ? "Connected, last sync failed" : "Connected")
          : "Not connected"}
        action={view?.connected ? <span className="rounded-full bg-accent-50 px-3 py-1 text-xs font-semibold text-accent-700">On</span> : undefined} />
      <div className="flex-1 space-y-4 p-6">
        {!view?.connected && (
          <ol className="list-decimal space-y-1.5 pl-5 text-sm text-brand-600">{steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {fields.map((f) => (
            <div key={f.name} className={f.options ? "sm:col-span-2" : ""}>
              <Label>{f.label}</Label>
              {f.options ? (
                <select className="w-full rounded-xl border border-brand-200 bg-white px-3 py-2.5 text-sm"
                  value={form[f.name] ?? view?.settings?.[f.name] ?? f.options[0][0]}
                  onChange={(e) => setForm({ ...form, [f.name]: e.target.value })}>
                  {f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              ) : (
                <Input type={f.type ?? "text"} autoComplete="off" placeholder={
                  view?.connected && f.type === "password" ? "Saved (leave blank to keep)" : f.placeholder}
                  value={form[f.name] ?? (f.type === "password" ? "" : view?.settings?.[f.name] ?? "")}
                  onChange={(e) => setForm({ ...form, [f.name]: e.target.value })} />
              )}
              {f.hint && <p className="mt-1 text-xs text-brand-500">{f.hint}</p>}
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button disabled={connect.isPending} onClick={() => connect.mutate()}>
            {connect.isPending ? "Testing…" : view?.connected ? "Test and save" : "Connect"}
          </Button>
          {view?.connected && (
            <>
              <Button variant="secondary" disabled={sync.isPending} onClick={() => sync.mutate()}>
                <RefreshCw className={`h-4 w-4 ${sync.isPending ? "animate-spin" : ""}`} /> {sync.isPending ? "Syncing…" : "Sync now"}
              </Button>
              <Button variant="ghost" onClick={() => {
                if (window.confirm(`Disconnect ${title}? The saved credentials are erased; imported records stay.`)) remove.mutate();
              }}>
                Disconnect
              </Button>
            </>
          )}
        </div>
        <ErrorNote message={connect.isError ? apiError(connect.error) : sync.isError ? apiError(sync.error) : view?.last_error || null} />
        {view?.last_sync_at && r && (
          <div className="rounded-xl bg-brand-50 p-4 text-sm text-brand-700">
            <div className="font-medium text-brand-900">Last sync {formatDate(view.last_sync_at)}</div>
            <div className="mt-1">
              Vendors: {r.vendors?.created ?? 0} new, {r.vendors?.updated ?? 0} updated · Purchase orders:{" "}
              {r["purchase-orders"]?.created ?? 0} new, {r["purchase-orders"]?.updated ?? 0} updated
              {!!r.skipped_invalid && ` · ${r.skipped_invalid} skipped (incomplete in the source)`}
            </div>
            {!!r.vendor_bank_changes?.length && (
              <div className="mt-2 text-amber-800">
                Bank account changed for: {r.vendor_bank_changes.map((c) => `${c.vendor} (${c.before || "none"} → ${c.after})`).join(", ")}.
                Confirm these with the vendors through a known contact.
              </div>
            )}
            {!!r.problems?.length && <ul className="mt-2 list-disc pl-5 text-xs text-brand-500">{r.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
          </div>
        )}
      </div>
    </Card>
  );
}

function ApiKeys() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<string[]>(["invoices:write", "audits:read"]);
  const [created, setCreated] = useState<string | null>(null);
  const keys = useQuery({ queryKey: ["api-keys"], queryFn: async () => (await api.get<ApiKeyView[]>("/admin/api-keys")).data });
  const create = useMutation({
    mutationFn: async () => (await api.post<{ key: string }>("/admin/api-keys", { name, scopes })).data,
    onSuccess: (data) => { setCreated(data.key); setName(""); void queryClient.invalidateQueries({ queryKey: ["api-keys"] }); },
  });
  const revoke = useMutation({
    mutationFn: async (id: string) => api.delete(`/admin/api-keys/${id}`),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["api-keys"] }),
  });

  return (
    <Card>
      <CardHeader icon={KeyRound} title="API keys"
        subtitle="For systems, not people: Zapier, Make, n8n or your own scripts. A key reaches only the inbound API, never your account." />
      <div className="space-y-5 p-6">
        {created && (
          <div className="space-y-2 rounded-xl border border-accent-200 bg-accent-50 p-4">
            <div className="text-sm font-semibold text-brand-900">Copy this key now. It will not be shown again.</div>
            <div className="flex flex-wrap items-center gap-2">
              <code className="min-w-0 flex-1 break-all rounded-lg bg-white px-3 py-2 text-xs text-brand-900">{created}</code>
              <CopyButton text={created} />
            </div>
          </div>
        )}
        <div className="grid gap-4 lg:grid-cols-[1fr_auto]">
          <div className="space-y-3">
            <div>
              <Label>Name</Label>
              <Input value={name} maxLength={100} placeholder="Zapier: QuickBooks bills" onChange={(e) => setName(e.target.value)} />
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-2">
              {SCOPES.map(([scope, label]) => (
                <label key={scope} className="flex items-center gap-2 text-sm text-brand-700">
                  <input type="checkbox" checked={scopes.includes(scope)}
                    onChange={(e) => setScopes(e.target.checked ? [...scopes, scope] : scopes.filter((s) => s !== scope))} />
                  {label}
                </label>
              ))}
            </div>
          </div>
          <Button className="self-end" disabled={!name.trim() || !scopes.length || create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? "Creating…" : "Create key"}
          </Button>
        </div>
        <ErrorNote message={create.isError ? apiError(create.error) : null} />
        {keys.data?.length ? (
          <ul className="divide-y divide-brand-100 rounded-xl border border-brand-100">
            {keys.data.map((k) => (
              <li key={k.id} className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm">
                <div className="min-w-0">
                  <div className="font-medium text-brand-900">{k.name} <code className="ml-1 text-xs text-brand-500">{k.prefix}…</code></div>
                  <div className="text-xs text-brand-500">
                    {k.scopes.join(", ")} · created {formatDate(k.created_at)} · {k.last_used_at ? `last used ${formatDate(k.last_used_at)}` : "never used"}
                  </div>
                </div>
                {k.revoked_at ? (
                  <span className="text-xs text-brand-400">Revoked {formatDate(k.revoked_at)}</span>
                ) : (
                  <Button variant="ghost" className="px-3 py-1.5 text-xs text-red-600"
                    onClick={() => { if (window.confirm(`Revoke "${k.name}"? Systems using it stop working at once.`)) revoke.mutate(k.id); }}>
                    <Trash2 className="h-3.5 w-3.5" /> Revoke
                  </Button>
                )}
              </li>
            ))}
          </ul>
        ) : <p className="text-sm text-brand-500">No keys yet.</p>}
      </div>
    </Card>
  );
}

function AutomationGuide() {
  const base = typeof window !== "undefined" ? `${window.location.origin}/api/v1/inbound` : "/api/v1/inbound";
  const curl = `curl -X POST ${base}/invoices \\\n  -H "X-Api-Key: YOUR_KEY" \\\n  -F "file=@bill.pdf"`;
  return (
    <Card>
      <CardHeader icon={Workflow} title="QuickBooks, Xero, Tally and others"
        subtitle="Connect them yourself through an automation tool you already use. No approval needed from anyone." />
      <div className="grid gap-6 p-6 lg:grid-cols-2">
        <div className="space-y-3 text-sm text-brand-700">
          <p className="font-medium text-brand-900">With Zapier, Make or n8n</p>
          <ol className="list-decimal space-y-1.5 pl-5">
            <li>Create an API key above with “Send invoices to be checked”.</li>
            <li>Trigger: <b>New bill</b> in QuickBooks or Xero (or a new file in a folder).</li>
            <li>Action: <b>HTTP request / Webhook POST</b> to the address below, header <code>X-Api-Key</code>, the bill PDF as form field <code>file</code>.</li>
            <li>Optional: send vendors and purchase orders as JSON to <code>/records/vendors</code> or <code>/records/purchase-orders</code>.</li>
          </ol>
          <p className="text-xs text-brand-500">Simplest of all: forward bills to your workspace&apos;s email address (Upload page).</p>
        </div>
        <div className="space-y-3">
          <div>
            <Label>Send an invoice</Label>
            <div className="flex items-center gap-2">
              <code className="min-w-0 flex-1 break-all rounded-lg bg-brand-50 px-3 py-2 text-xs text-brand-900">POST {base}/invoices</code>
              <CopyButton text={`${base}/invoices`} />
            </div>
          </div>
          <pre className="overflow-x-auto rounded-xl bg-brand-950 p-4 text-xs leading-relaxed text-brand-100">{curl}</pre>
          <p className="text-xs text-brand-500">
            The answer includes an <code>audit_id</code>; read the result from <code>GET {base}/audits/&#123;audit_id&#125;</code> with the “Read audit results” permission.
          </p>
        </div>
      </div>
    </Card>
  );
}

export default function IntegrationsPage() {
  const isAdmin = useAuth((s) => s.user?.role === "admin");
  const list = useQuery({
    queryKey: ["integrations"], enabled: isAdmin,
    queryFn: async () => (await api.get<IntegrationView[]>("/integrations")).data,
  });
  const view = (p: string) => list.data?.find((i) => i.provider === p);

  return (
    <AppShell>
      <PageHeader title="Integrations" accent="& API"
        subtitle="Bring vendors, purchase orders and invoices in from the systems you already use." />
      {!isAdmin ? (
        <Card><EmptyState title="Admins only" hint="Ask a workspace admin to connect your accounting system." /></Card>
      ) : (
        <div className="space-y-6">
          <div className="grid items-start gap-6 xl:grid-cols-2">
            <ConnectorCard view={view("odoo")} title="Odoo"
              steps={[
                <>In Odoo, open your profile: <b>Preferences → Account Security → New API Key</b>.</>,
                <>Enter your Odoo address, database name, login email and the key below.</>,
                <>Odoo Online needs the <b>Custom</b> plan for API access; self-hosted Odoo and Odoo.sh work on any plan.</>,
              ]}
              fields={[
                { name: "url", label: "Odoo address", placeholder: "https://yourcompany.odoo.com" },
                { name: "database", label: "Database name", placeholder: "yourcompany" },
                { name: "username", label: "Login email", placeholder: "accounts@yourcompany.com" },
                { name: "api_key", label: "API key", type: "password" },
              ]} />
            <ConnectorCard view={view("zoho_books")} title="Zoho Books"
              steps={[
                <>Open the Zoho API console for your region (for example api-console.zoho.com) → <b>Add Client → Self Client</b>.</>,
                <>Under <b>Generate Code</b>, enter scope <code className="break-all text-xs">ZohoBooks.contacts.READ,ZohoBooks.purchaseorders.READ,ZohoBooks.settings.READ</code>, pick the longest duration, and create it.</>,
                <>Paste the client ID, client secret and code below and connect before the code expires.</>,
              ]}
              fields={[
                { name: "region", label: "Zoho region", options: ZOHO_REGIONS },
                { name: "client_id", label: "Client ID" },
                { name: "client_secret", label: "Client secret", type: "password" },
                { name: "code", label: "Generated code", type: "password", hint: "Used once; Axiom keeps only a refresh token, encrypted." },
                { name: "organization_id", label: "Organisation ID (only if you have several)" },
              ]} />
          </div>
          <ApiKeys />
          <AutomationGuide />
        </div>
      )}
    </AppShell>
  );
}
