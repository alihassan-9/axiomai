"use client";

import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Mail, RefreshCw } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { EmailIntake } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { useAuth } from "@/stores/auth";
import { Button, Card, ErrorNote } from "@/components/ui";

/** The workspace's forwarding address: invoices emailed here are audited automatically. */
export function EmailIntakeCard() {
  const queryClient = useQueryClient();
  const isAdmin = useAuth((s) => s.user?.role === "admin");
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const intake = useQuery({
    queryKey: ["email-intake"],
    queryFn: async () => (await api.get<EmailIntake>("/intake/email")).data,
    refetchInterval: 15000,
  });
  const rotate = useMutation({
    mutationFn: async () => (await api.post<EmailIntake>("/intake/email/rotate")).data,
    onSuccess: (data) => { setError(null); queryClient.setQueryData(["email-intake"], data); },
    onError: (e) => setError(apiError(e)),
  });

  // Hidden entirely when the server has no inbound address configured.
  if (!intake.data?.enabled) return null;
  const { address, recent } = intake.data;

  async function copy() {
    await navigator.clipboard.writeText(address);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  return (
    <Card className="mt-10 p-6">
      <div className="flex items-start gap-4">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-100 text-brand-800">
          <Mail className="h-5 w-5" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="font-semibold text-brand-900">Or just email your invoices</div>
          <p className="mt-1 text-sm text-brand-600">
            Forward invoices to this address, or ask suppliers to send them here. Every PDF or image attached is
            checked automatically.
          </p>
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <code className="min-w-0 max-w-full truncate rounded-lg bg-brand-100 px-3 py-2 text-sm text-brand-900">{address}</code>
            <Button variant="secondary" className="px-3 py-2" onClick={() => void copy()}>
              {copied ? <><Check className="h-4 w-4 text-accent-600" /> Copied</> : <><Copy className="h-4 w-4" /> Copy</>}
            </Button>
            {isAdmin && (
              <Button variant="ghost" className="px-3 py-2" disabled={rotate.isPending}
                onClick={() => {
                  if (window.confirm("Create a new address? Email sent to the current one will stop being accepted.")) rotate.mutate();
                }}>
                <RefreshCw className="h-4 w-4" /> New address
              </Button>
            )}
          </div>
          <p className="mt-2 text-xs text-brand-500">Keep this address private: anyone who has it can send invoices in.</p>
          <ErrorNote message={error} />

          {recent.length > 0 && (
            <div className="mt-5 border-t border-brand-100 pt-4">
              <div className="text-sm font-medium text-brand-900">Recently received</div>
              <ul className="mt-2 divide-y divide-brand-100">
                {recent.slice(0, 5).map((e) => (
                  <li key={e.id} className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 py-2.5 text-sm">
                    <div className="min-w-0">
                      <div className="truncate text-brand-900">{e.subject || "(no subject)"}</div>
                      <div className="truncate text-xs text-brand-500">{e.sender} · {formatDate(e.created_at)}</div>
                    </div>
                    <div className="shrink-0 text-right text-xs">
                      {e.accepted > 0 ? (
                        e.audit_ids.length === 1 ? (
                          <Link href={`/audit/${e.audit_ids[0]}`} className="font-medium text-accent-700 hover:underline">
                            1 invoice checked
                          </Link>
                        ) : (
                          <Link href="/audits" className="font-medium text-accent-700 hover:underline">
                            {e.accepted} invoices checked
                          </Link>
                        )
                      ) : (
                        <span className="font-medium text-amber-700">No invoice found</span>
                      )}
                      {e.rejected.length > 0 && (
                        <div className="text-brand-500" title={e.rejected.map((r) => `${r.name}: ${r.reason}`).join("\n")}>
                          {e.rejected.length} attachment{e.rejected.length > 1 ? "s" : ""} skipped
                        </div>
                      )}
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
    </Card>
  );
}
