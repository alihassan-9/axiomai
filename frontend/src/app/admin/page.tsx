"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { UserPlus } from "lucide-react";
import { api, apiError } from "@/lib/api";
import type { AuditChainStatus, AuditLogEntry, Usage, User } from "@/lib/types";
import { formatDate } from "@/lib/utils";
import { AppShell, PageHeader } from "@/components/app-shell";
import { BillingCard } from "@/components/billing";
import { Badge, Button, Card, CardHeader, ErrorNote, Input, Label, Spinner, Table } from "@/components/ui";

const ROLES = ["admin", "analyst", "viewer"] as const;

function limit(value: number | null): string {
  return value === null ? "unlimited" : String(value);
}

export default function AdminPage() {
  const queryClient = useQueryClient();
  const users = useQuery({
    queryKey: ["admin-users"],
    queryFn: async () => (await api.get<User[]>("/admin/users")).data,
  });
  const usage = useQuery({
    queryKey: ["admin-usage"],
    queryFn: async () => (await api.get<Usage>("/admin/usage")).data,
  });
  const log = useQuery({
    queryKey: ["admin-log"],
    queryFn: async () => (await api.get<AuditLogEntry[]>("/admin/audit-log?limit=50")).data,
  });

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteName, setInviteName] = useState("");
  const [inviteRole, setInviteRole] = useState<(typeof ROLES)[number]>("analyst");
  const [tempPassword, setTempPassword] = useState<string | null>(null);

  const invite = useMutation({
    mutationFn: async () =>
      (await api.post<{ temporary_password: string }>("/admin/users/invite", {
        email: inviteEmail, full_name: inviteName, role: inviteRole,
      })).data,
    onSuccess: (data) => {
      setTempPassword(data.temporary_password);
      setInviteEmail(""); setInviteName("");
      void queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    },
  });

  const security = useMutation({
    mutationFn: async (require_2fa: boolean) => (await api.put<Usage>("/admin/security", { require_2fa })).data,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin-usage"] }),
  });

  const verifyChain = useMutation({
    mutationFn: async () => (await api.get<AuditChainStatus>("/admin/audit-log/verify")).data,
  });

  const changeRole = useMutation({
    mutationFn: async ({ id, role }: { id: string; role: string }) =>
      api.put(`/admin/users/${id}/role`, { role }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["admin-users"] }),
  });

  return (
    <AppShell>
      <PageHeader title="Admin" accent="panel" subtitle="Manage your team, see usage and review the activity history." />

      <div className="grid gap-4 md:grid-cols-4">
        {[
          ["Plan", usage.data?.plan_name ?? "…",
            usage.data?.trial_ends_at ? `Trial ends ${formatDate(usage.data.trial_ends_at)}` : ""],
          ["Invoices this month", usage.data ? `${usage.data.invoices_this_month} / ${limit(usage.data.invoice_limit)}` : "…",
            "Re-checking an invoice is free"],
          ["Users", usage.data ? `${usage.data.seats_used} / ${limit(usage.data.seat_limit)}` : "…", ""],
          ["Storage", usage.data ? `${(usage.data.storage_bytes / 1024 / 1024).toFixed(1)} MB` : "…",
            usage.data ? `${usage.data.audits_run} audits run` : ""],
        ].map(([label, value, note]) => (
          <Card key={label} className="p-5">
            <div className="text-sm text-brand-500">{label}</div>
            <div className="mt-1.5 text-2xl font-semibold tracking-tight">{value}</div>
            {note && <div className="mt-1 text-xs text-brand-400">{note}</div>}
          </Card>
        ))}
      </div>

      <BillingCard usage={usage.data} />

      <Card className="mt-6">
        <CardHeader title="Sign-in security"
          subtitle="Require every member to use two-factor sign-in (an authenticator app code at each sign-in)" />
        <div className="flex flex-wrap items-center justify-between gap-3 p-5">
          <span className="text-sm text-brand-600">
            {usage.data?.require_2fa ? "Required for everyone. Members without it are asked to set it up before they can continue."
              : "Optional. Each member decides in their own settings."}
          </span>
          <Button variant={usage.data?.require_2fa ? "secondary" : "primary"} disabled={!usage.data || security.isPending}
            onClick={() => security.mutate(!usage.data?.require_2fa)}>
            {usage.data?.require_2fa ? "Make optional" : "Require for everyone"}
          </Button>
        </div>
        {security.isError && <div className="px-5 pb-5"><ErrorNote message={apiError(security.error)} /></div>}
      </Card>

      <Card className="mt-6">
        <CardHeader title="Invite team member" subtitle="A temporary password is generated. Share it securely" />
        <div className="grid gap-3 p-5 md:grid-cols-4">
          <div>
            <Label>Email</Label>
            <Input type="email" value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)}
              placeholder="teammate@company.com" />
          </div>
          <div>
            <Label>Full name</Label>
            <Input value={inviteName} onChange={(e) => setInviteName(e.target.value)} placeholder="Optional" />
          </div>
          <div>
            <Label>Role</Label>
            <select className="w-full appearance-none rounded-xl border border-brand-200 bg-white bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2212%22 height=%2212%22 viewBox=%220 0 24 24%22 fill=%22none%22 stroke=%22%2371717a%22 stroke-width=%222%22><path d=%22m6 9 6 6 6-6%22/></svg>')] bg-[length:14px] bg-[right_0.75rem_center] bg-no-repeat pr-9 text-sm text-brand-900 shadow-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100 px-3.5 py-2.5 capitalize"
              value={inviteRole} onChange={(e) => setInviteRole(e.target.value as typeof inviteRole)}>
              {ROLES.map((r) => <option key={r}>{r}</option>)}
            </select>
          </div>
          <div className="flex items-end">
            <Button className="w-full" disabled={!inviteEmail || invite.isPending} onClick={() => invite.mutate()}>
              <UserPlus className="h-4 w-4" /> Invite
            </Button>
          </div>
        </div>
        {invite.isError && <div className="px-5 pb-4"><ErrorNote message={apiError(invite.error)} /></div>}
        {tempPassword && (
          <div className="mx-5 mb-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800">
            Temporary password (shown once): <span className="font-mono font-semibold">{tempPassword}</span>
          </div>
        )}
      </Card>

      <Card className="mt-6">
        <CardHeader title="Team members" />
        {users.isLoading ? (
          <div className="flex justify-center py-10"><Spinner /></div>
        ) : (
          <Table headers={["Member", "Email", "Role", "Joined"]}>
            {users.data?.map((u) => (
              <tr key={u.id} className="hover:bg-brand-50">
                <td className="px-4 py-3 font-medium">{u.full_name || "N/A"}</td>
                <td className="px-4 py-3 text-brand-600">{u.email}</td>
                <td className="px-4 py-3">
                  <select
                    className="appearance-none rounded-xl border border-brand-200 bg-white bg-[url('data:image/svg+xml;utf8,<svg xmlns=%22http://www.w3.org/2000/svg%22 width=%2212%22 height=%2212%22 viewBox=%220 0 24 24%22 fill=%22none%22 stroke=%22%2371717a%22 stroke-width=%222%22><path d=%22m6 9 6 6 6-6%22/></svg>')] bg-[length:14px] bg-[right_0.75rem_center] bg-no-repeat pr-9 text-sm text-brand-900 shadow-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100 px-3 py-1.5 capitalize"
                    value={u.role}
                    onChange={(e) => changeRole.mutate({ id: u.id, role: e.target.value })}
                  >
                    {ROLES.map((r) => <option key={r}>{r}</option>)}
                  </select>
                </td>
                <td className="px-4 py-3 text-brand-500">{formatDate(u.created_at)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>

      <Card className="mt-6">
        <CardHeader title="Activity history"
          subtitle="Every sensitive action is recorded. Verify shows whether any entry was changed or removed." />
        <div className="flex flex-wrap items-center gap-3 px-5 pb-4">
          <Button variant="secondary" disabled={verifyChain.isPending} onClick={() => verifyChain.mutate()}>
            Verify history
          </Button>
          {verifyChain.data && (verifyChain.data.valid ? (
            <span className="text-sm text-accent-700">
              Intact: {verifyChain.data.entries_checked} entries verified
              {verifyChain.data.legacy_unchained ? `, ${verifyChain.data.legacy_unchained} older entries predate the chain` : ""}
            </span>
          ) : (
            <span className="text-sm font-medium text-red-700">
              Broken at entry {verifyChain.data.first_break?.seq}: {verifyChain.data.first_break?.reason}
            </span>
          ))}
          {verifyChain.isError && <ErrorNote message={apiError(verifyChain.error)} />}
        </div>
        {log.isLoading ? (
          <div className="flex justify-center py-10"><Spinner /></div>
        ) : (
          <Table headers={["Action", "Entity", "IP", "When"]}>
            {log.data?.map((entry) => (
              <tr key={entry.id} className="hover:bg-brand-50">
                <td className="px-4 py-3"><Badge>{entry.action}</Badge></td>
                <td className="px-4 py-3 font-mono text-xs text-brand-600">
                  {entry.entity}{entry.entity_id ? `:${entry.entity_id.slice(0, 8)}` : ""}
                </td>
                <td className="px-4 py-3 text-brand-500">{entry.ip_address || "N/A"}</td>
                <td className="px-4 py-3 text-brand-500">{formatDate(entry.timestamp)}</td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </AppShell>
  );
}
