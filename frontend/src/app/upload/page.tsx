"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { useDropzone, type FileRejection } from "react-dropzone";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowRight, ArrowUp, CheckCircle2, ChevronDown, FileText, MessageCircle, MinusCircle, RefreshCw,
  UploadCloud, XCircle,
} from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { Audit, Doc } from "@/lib/types";
import { cn, formatDate, formatMoney } from "@/lib/utils";
import { AppShell, PageHeader } from "@/components/app-shell";
import { EmailIntakeCard } from "@/components/email-intake";
import { Card, Spinner } from "@/components/ui";

const ACCEPT = { "application/pdf": [".pdf"], "image/png": [".png"], "image/jpeg": [".jpg", ".jpeg"] };
const MAX_MB = 25;

interface BatchItem { key: string; name: string; state: "uploading" | "queued" | "failed"; auditId?: string; error?: string }
interface Msg { id: string; role: "user" | "assistant"; text: string }

const uid = () => Math.random().toString(36).slice(2);

export default function UploadPage() {
  const queryClient = useQueryClient();
  const [batch, setBatch] = useState<BatchItem[]>([]);

  const update = (key: string, patch: Partial<BatchItem>) =>
    setBatch((items) => items.map((i) => (i.key === key ? { ...i, ...patch } : i)));

  async function check(file: File, key: string) {
    try {
      const form = new FormData();
      form.append("file", file);
      const { data: doc } = await api.post<Doc>("/documents/upload", form, { headers: { "Content-Type": "multipart/form-data" } });
      const { data: audit } = await api.post<Audit>("/audit/run", { doc_id: doc.id });
      update(key, { state: "queued", auditId: audit.id });
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    } catch (e) {
      update(key, { state: "failed", error: apiError(e) });
    }
  }

  // Files start uploading the moment they are dropped: no extra confirm step.
  function onDrop(accepted: File[], rejected: FileRejection[]) {
    const added: BatchItem[] = [
      ...accepted.map((f) => ({ key: uid(), name: f.name, state: "uploading" as const })),
      ...rejected.map((r) => ({
        key: uid(), name: r.file.name, state: "failed" as const,
        error: r.errors[0]?.code === "file-too-large" ? `Larger than ${MAX_MB} MB`
          : r.errors[0]?.code === "file-invalid-type" ? "Only PDF, PNG or JPG files can be checked" : r.errors[0]?.message,
      })),
    ];
    setBatch((items) => [...added, ...items]);
    // One after another, in the order dropped: the server checks a workspace's invoices
    // in that order, so the first of two copies is the original and the second the duplicate.
    void (async () => {
      for (const [i, file] of accepted.entries()) await check(file, added[i].key);
    })();
  }

  // One request for the whole batch (not one per file), every 2.5 s until all are done.
  const ids = batch.flatMap((i) => (i.auditId ? [i.auditId] : []));
  const audits = useQuery({
    queryKey: ["upload-batch"],
    enabled: ids.length > 0,
    queryFn: async () => (await api.get<{ items: Audit[] }>(`/audit?page_size=${Math.min(100, Math.max(20, ids.length + 10))}`)).data.items,
    refetchInterval: (q) => {
      const seen = new Map((q.state.data ?? []).map((a) => [a.id, a.status]));
      const busy = batch.some((i) => i.state === "uploading" || (i.auditId && !["completed", "failed"].includes(seen.get(i.auditId) ?? "")));
      return busy ? 2500 : false;
    },
  });
  const byId = new Map((audits.data ?? []).map((a) => [a.id, a]));
  const done = batch.filter((i) => i.state === "failed" || (i.auditId && ["completed", "failed"].includes(byId.get(i.auditId)?.status ?? ""))).length;
  const withIssues = batch.filter((i) => i.auditId && byId.get(i.auditId)?.findings_json?.verification_status === "discrepancies_found").length;
  const summary = done < batch.length
    ? `${done} of ${batch.length} checked`
    : `All ${batch.length} checked${withIssues ? `, ${withIssues} with issues` : ""}`;

  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    onDrop, accept: ACCEPT, maxSize: MAX_MB * 1024 * 1024, noClick: true, noKeyboard: true,
  });

  return (
    <AppShell>
      <PageHeader title="Upload" accent="invoices" subtitle="Every invoice is checked as soon as it arrives." />
      <div className="mx-auto max-w-4xl space-y-8">
        <div {...getRootProps()}
          className={cn(
            "rounded-3xl border-2 border-dashed bg-white px-6 py-14 text-center transition-colors",
            isDragActive ? "border-brand-500 bg-brand-50" : "border-brand-200",
          )}>
          <input {...getInputProps()} />
          <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-brand-100 text-brand-800">
            <UploadCloud className="h-7 w-7" />
          </span>
          <div className="mt-5 text-lg font-semibold text-brand-900">
            {isDragActive ? "Drop to start checking" : "Drag invoices here"}
          </div>
          <p className="mt-1 text-sm text-brand-500">PDF, PNG or JPG, up to {MAX_MB} MB each. You can drop several at once.</p>
          <button type="button" onClick={open}
            className="btn-ember mt-6 px-5 py-2.5 text-sm">
            Choose files
          </button>
        </div>

        {batch.length > 0 && (
          <Card className="overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-brand-100 px-6 py-4">
              <div>
                <div className="font-semibold text-brand-900">This upload</div>
                <div className="text-sm text-brand-500">{summary}</div>
              </div>
              <button type="button" onClick={() => setBatch([])} className="text-sm text-brand-500 hover:text-brand-900">Clear</button>
            </div>
            <ul className="divide-y divide-brand-100">
              {batch.map((item) => (
                <BatchRow key={item.key} item={item} audit={item.auditId ? byId.get(item.auditId) : undefined} />
              ))}
            </ul>
          </Card>
        )}

        <EmailIntakeCard />
        <RecentInvoices />
        <AskAxiom />
        <p className="text-center text-sm text-brand-500">
          Uploading a spending policy instead? Add it on the <Link href="/compliance" className="font-medium text-brand-700 hover:underline">Policies</Link> page.
        </p>
      </div>
    </AppShell>
  );
}

/** One file in the current upload, from upload through to its result. */
function BatchRow({ item, audit }: { item: BatchItem; audit?: Audit }) {
  const result = audit ? outcome(audit) : null;
  const waiting = !audit || audit.status === "pending";

  return (
    <li className="flex items-center justify-between gap-4 px-6 py-4">
      <div className="flex min-w-0 items-center gap-3">
        <FileText className="h-5 w-5 shrink-0 text-brand-400" />
        <div className="min-w-0">
          <div className="truncate text-sm font-medium text-brand-900">
            {audit?.findings_json?.invoice?.vendor || item.name}
          </div>
          <div className="truncate text-sm text-brand-500">
            {item.state === "failed" ? item.error : audit?.findings_json?.invoice?.invoice_number || item.name}
          </div>
        </div>
      </div>
      <div className="flex shrink-0 items-center gap-3 text-sm">
        {item.state === "failed" ? (
          <span className="inline-flex items-center gap-1.5 font-medium text-red-700"><XCircle className="h-4 w-4" /> Not uploaded</span>
        ) : !result ? (
          <span className="inline-flex items-center gap-2 text-brand-500">
            <Spinner className="h-4 w-4" />
            {item.state === "uploading" ? "Uploading" : waiting ? "Waiting its turn" : "Checking"}
          </span>
        ) : (
          <>
            <span className={cn("inline-flex items-center gap-1.5 font-medium", result.tone)}>
              <result.icon className="h-4 w-4" /> {result.label}
            </span>
            <Link href={`/audit/${item.auditId}`} className="inline-flex items-center gap-1 font-medium text-brand-700 hover:underline">
              Open <ArrowRight className="h-3.5 w-3.5" />
            </Link>
          </>
        )}
      </div>
    </li>
  );
}

/** The plain-language result of a finished audit, or null while it is still running. */
function outcome(a: Audit) {
  if (a.status === "failed") return { label: "Check failed", icon: XCircle, tone: "text-red-700" };
  if (a.status !== "completed") return null;
  const f = a.findings_json;
  if ((f.math_findings ?? []).some((m) => m.code === "DATA_NOT_INVOICE"))
    return { label: "Not an invoice", icon: MinusCircle, tone: "text-amber-700" };
  if (f.verification_status === "discrepancies_found") {
    const n = [...(f.math_findings ?? []), ...(f.control_findings ?? [])].filter((x) => x.kind === "discrepancy").length
      + (f.policy_findings ?? []).length;
    const money = a.savings_amount > 0 ? `, ${formatMoney(a.savings_amount, f.invoice?.currency)} to recover` : "";
    return { label: `${n || 1} issue${n === 1 ? "" : "s"}${money}`, icon: AlertTriangle, tone: "text-red-700" };
  }
  if (f.verification_status === "incomplete" || f.review_required)
    return { label: "Needs a look", icon: MinusCircle, tone: "text-amber-700" };
  return { label: "All clear", icon: CheckCircle2, tone: "text-accent-700" };
}

function RecentInvoices() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const documents = useQuery({
    queryKey: ["documents"],
    queryFn: async () => (await api.get<Doc[]>("/documents")).data,
  });
  const invoices = [...(documents.data ?? [])].filter((d) => d.type === "invoice")
    .sort((a, b) => +new Date(b.created_at) - +new Date(a.created_at)).slice(0, 8);

  async function rerun(doc: Doc) {
    setBusy(doc.id);
    setError(null);
    try {
      const { data } = await api.post<Audit>("/audit/run", { doc_id: doc.id });
      router.push(`/audit/${data.id}`);
    } catch (e) {
      setError(apiError(e));
      setBusy(null);
    }
  }

  if (!invoices.length) return null;
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between border-b border-brand-100 px-6 py-4">
        <div className="font-semibold text-brand-900">Recently uploaded</div>
        <Link href="/audits" className="text-sm font-medium text-brand-700 hover:underline">All audits</Link>
      </div>
      {error && <p className="px-6 pt-3 text-sm text-red-700">{error}</p>}
      <ul className="divide-y divide-brand-100">
        {invoices.map((d) => (
          <li key={d.id} className="flex items-center justify-between gap-4 px-6 py-3.5">
            <div className="min-w-0">
              <div className="truncate text-sm font-medium text-brand-900">{d.filename}</div>
              <div className="text-sm text-brand-500">{formatDate(d.created_at)}</div>
            </div>
            <button type="button" onClick={() => void rerun(d)} disabled={busy !== null}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-brand-200 bg-white px-3 py-1.5 text-sm font-medium text-brand-900 shadow-sm transition-colors hover:bg-brand-50 disabled:opacity-50">
              {busy === d.id ? <Spinner className="h-3.5 w-3.5" /> : <RefreshCw className="h-3.5 w-3.5" />} Check again
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** The audit assistant: answers questions about audits, savings and issues. */
function AskAxiom() {
  const [open, setOpen] = useState(false);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    const history = messages.slice(-6).map((m) => ({ role: m.role, content: m.text }));
    setMessages((m) => [...m, { id: uid(), role: "user", text }]);
    setBusy(true);
    try {
      const { data } = await api.post<{ reply: string }>("/chat", { message: text, history });
      setMessages((m) => [...m, { id: uid(), role: "assistant", text: data.reply }]);
    } catch (e) {
      setMessages((m) => [...m, { id: uid(), role: "assistant", text: apiError(e) }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="overflow-hidden">
      <button type="button" onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-6 py-4 text-left">
        <span className="flex items-center gap-3">
          <MessageCircle className="h-5 w-5 text-brand-700" />
          <span>
            <span className="block font-semibold text-brand-900">Ask about your audits</span>
            <span className="block text-sm text-brand-500">For example: how much have we saved this month?</span>
          </span>
        </span>
        <ChevronDown className={cn("h-5 w-5 text-brand-400 transition-transform", open && "rotate-180")} />
      </button>
      {open && (
        <div className="border-t border-brand-100 p-4">
          {messages.length > 0 && (
            <div className="mb-3 max-h-80 space-y-3 overflow-y-auto px-2">
              {messages.map((m) => (
                <div key={m.id} className={cn("flex", m.role === "user" ? "justify-end" : "justify-start")}>
                  <div className={cn("max-w-[85%] whitespace-pre-wrap rounded-2xl px-4 py-2.5 text-sm",
                    m.role === "user" ? "bg-brand-900 text-white" : "border border-brand-200 bg-white text-brand-900")}>
                    {m.text}
                  </div>
                </div>
              ))}
              {busy && <div className="flex items-center gap-2 text-sm text-brand-500"><Spinner className="h-4 w-4" /> Thinking</div>}
            </div>
          )}
          <div className="flex items-end gap-2 rounded-2xl border border-brand-200 bg-white p-2">
            <textarea value={input} rows={1} onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); void send(); } }}
              placeholder="Ask a question about your invoices"
              className="max-h-32 flex-1 resize-none bg-transparent px-2 py-1.5 text-sm text-brand-900 placeholder:text-brand-400 focus:outline-none" />
            <button type="button" onClick={() => void send()} disabled={busy || !input.trim()}
              className="flex h-9 w-9 items-center justify-center rounded-full bg-accent-500 text-brand-950 transition-colors hover:bg-accent-400 disabled:opacity-40">
              <ArrowUp className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </Card>
  );
}
