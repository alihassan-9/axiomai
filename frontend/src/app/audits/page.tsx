"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronRight, Upload } from "lucide-react";
import { api } from "@/lib/api";
import type { Audit } from "@/lib/types";
import { cn, formatMoney } from "@/lib/utils";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Button, Card, EmptyState, Spinner, StatusBadge } from "@/components/ui";

const shortDate = (d: string | null) =>
  d ? new Date(d).toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" }) : "N/A";

export default function AuditsPage() {
  const [page, setPage] = useState(1);
  const query = useQuery({
    queryKey: ["audits", page],
    queryFn: async () =>
      (await api.get<{ items: Audit[]; meta: { total: number; page_size: number } }>(
        `/audit?page=${page}&page_size=20`,
      )).data,
    refetchInterval: 5000,
  });

  const totalPages = query.data ? Math.max(1, Math.ceil(query.data.meta.total / query.data.meta.page_size)) : 1;

  return (
    <AppShell>
      <PageHeader title="All" accent="audits" subtitle="Every invoice Axiom has checked for your organisation."
        action={(
          <Link href="/upload"
            className="inline-flex items-center gap-2 rounded-xl border border-brand-200 bg-white px-4 py-2.5 text-sm font-medium text-brand-900 shadow-sm transition-colors hover:bg-brand-50">
            <Upload className="h-4 w-4" /> Upload invoices
          </Link>
        )} />
      <Card className="overflow-hidden">
        {query.isLoading ? (
          <div className="flex justify-center py-16"><Spinner /></div>
        ) : query.data?.items.length ? (
          <>
            <div className="hidden grid-cols-[minmax(0,2fr)_8rem_8rem_8rem_2rem] gap-4 border-b border-brand-100 bg-brand-50/70 px-6 py-3 text-[13px] font-medium text-brand-500 md:grid">
              <span>Invoice</span><span>Status</span><span className="text-right">Saved</span><span>Checked</span><span />
            </div>
            <div className="divide-y divide-brand-100">
              {query.data.items.map((a) => {
                const inv = a.findings_json?.invoice;
                return (
                  <Link key={a.id} href={`/audit/${a.id}`}
                    className="group grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 px-6 py-4 transition-colors hover:bg-brand-50 md:grid-cols-[minmax(0,2fr)_8rem_8rem_8rem_2rem]">
                    <div className="min-w-0">
                      <div className="truncate text-sm font-medium text-brand-900">{inv?.vendor || "Unreadable vendor"}</div>
                      <div className="truncate text-sm text-brand-500">
                        {inv?.invoice_number || "No invoice number"}
                        {inv?.grand_total != null ? ` · ${formatMoney(inv.grand_total, inv.currency)}` : ""}
                      </div>
                    </div>
                    <div className="hidden md:block"><StatusBadge status={a.status} /></div>
                    <div className={cn("text-right text-sm font-medium", a.savings_amount > 0 ? "text-accent-700" : "text-brand-400")}>
                      {a.savings_amount > 0 ? `+${formatMoney(a.savings_amount)}` : "None"}
                    </div>
                    <div className="hidden text-sm text-brand-500 md:block">{shortDate(a.completed_at || a.created_at)}</div>
                    <ChevronRight className="hidden h-4 w-4 text-brand-300 transition-colors group-hover:text-brand-700 md:block" />
                  </Link>
                );
              })}
            </div>
            <div className="flex items-center justify-between border-t border-brand-100 px-6 py-3.5">
              <span className="text-sm text-brand-500">Page {page} of {totalPages} · {query.data.meta.total} audits</span>
              <div className="flex gap-2">
                <Button variant="secondary" className="px-3 py-1.5" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</Button>
                <Button variant="secondary" className="px-3 py-1.5" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</Button>
              </div>
            </div>
          </>
        ) : (
          <EmptyState title="No audits yet" hint="Upload an invoice and Axiom checks it in seconds." />
        )}
      </Card>
    </AppShell>
  );
}
