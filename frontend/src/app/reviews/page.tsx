"use client";

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, ClipboardCheck } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { Review } from "@/lib/types";
import { formatDate, formatMoney } from "@/lib/utils";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorNote, Spinner } from "@/components/ui";
import { Select } from "@/components/select";

const FILTERS = [
  { value: "pending", label: "Pending" },
  { value: "decided", label: "Decided" },
  { value: "superseded", label: "Superseded" },
  { value: "all", label: "All" },
];

const DECISION_TEXT: Record<string, string> = {
  confirm: "Findings confirmed",
  accept_correction: "Correction accepted",
  override: "Findings overridden",
};

function riskSeverity(score: number): string {
  return score >= 60 ? "critical" : score >= 25 ? "medium" : "low";
}

function ReviewCard({ review }: { review: Review }) {
  const queryClient = useQueryClient();
  const [notes, setNotes] = useState("");
  const decide = useMutation({
    mutationFn: async (decision: string) =>
      (await api.post<Review>(`/reviews/${review.id}/decide`, { decision, notes })).data,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["reviews"] });
      void queryClient.invalidateQueries({ queryKey: ["audit", review.audit_id] });
    },
  });

  return (
    <Card>
      <CardHeader
        title={`${review.vendor || "Unknown vendor"} · ${review.invoice_number || "no invoice number"}`}
        subtitle={`${formatMoney(review.grand_total, review.currency)} · queued ${formatDate(review.created_at)}`}
        action={<Badge severity={riskSeverity(review.risk_score)}>risk {review.risk_score}</Badge>} />
      <div className="space-y-3 p-5">
        <ul className="list-disc space-y-1 pl-4 text-xs text-brand-700">
          {review.reasons.map((r, i) => <li key={i}>{r}</li>)}
        </ul>
        <Link href={`/audit/${review.audit_id}`} className="inline-block text-xs font-semibold text-brand-700 underline">
          Open the audit and source document
        </Link>
        {review.status === "pending" ? (
          <div className="space-y-2 border-t border-brand-100 pt-3">
            <textarea value={notes} onChange={(e) => setNotes(e.target.value)} rows={2}
              placeholder="Reviewer notes (required to override)"
              className="w-full rounded-xl border border-brand-200 bg-brand-50 px-3 py-2 text-sm focus:border-brand-400 focus:outline-none" />
            <div className="flex flex-wrap gap-2">
              <Button className="text-xs" disabled={decide.isPending} onClick={() => decide.mutate("confirm")}>
                Confirm findings
              </Button>
              <Button variant="secondary" className="text-xs" disabled={decide.isPending}
                onClick={() => decide.mutate("accept_correction")}>
                Accept proposed correction
              </Button>
              <Button variant="secondary" className="text-xs text-red-700 hover:border-red-200 hover:bg-red-50" disabled={decide.isPending}
                onClick={() => decide.mutate("override")}>
                Override findings
              </Button>
            </div>
            <ErrorNote message={decide.isError ? apiError(decide.error) : null} />
          </div>
        ) : (
          <div className="flex items-center gap-2 border-t border-brand-100 pt-3 text-xs text-brand-600">
            <CheckCircle2 className="h-4 w-4 text-accent-600" />
            {review.status === "superseded" ? "Superseded by a newer audit of this document"
              : `${DECISION_TEXT[review.decision] ?? review.decision} on ${formatDate(review.decided_at)}`}
            {review.notes && <span className="italic">: {review.notes}</span>}
          </div>
        )}
      </div>
    </Card>
  );
}

export default function ReviewsPage() {
  const [filter, setFilter] = useState("pending");
  const reviews = useQuery({
    queryKey: ["reviews", filter],
    queryFn: async () => (await api.get<Review[]>(`/reviews?status_filter=${filter}`)).data,
  });

  return (
    <AppShell>
      <PageHeader title="Review" accent="queue" subtitle="Invoices that need a decision, highest risk first. You cannot review an audit you ran yourself."
        action={<Select value={filter} onChange={setFilter} options={FILTERS} className="w-44" />} />
      {reviews.isLoading ? (
        <div className="flex justify-center p-10"><Spinner /></div>
      ) : reviews.isError ? (
        <ErrorNote message={apiError(reviews.error)} />
      ) : (reviews.data ?? []).length === 0 ? (
        <Card><EmptyState title="Nothing in this view" hint="Audits that need judgement appear here automatically." /></Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          {reviews.data!.map((r) => <ReviewCard key={r.id} review={r} />)}
        </div>
      )}
      <p className="mt-6 flex items-center gap-2 text-xs text-brand-400">
        <ClipboardCheck className="h-4 w-4" /> Every decision is recorded in the audit log and appended to the audit report.
      </p>
    </AppShell>
  );
}
