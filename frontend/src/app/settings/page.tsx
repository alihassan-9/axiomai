"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  Building2, CheckCircle2, KeyRound, LogOut, MonitorSmartphone, ShieldCheck, Smartphone, UserRound,
} from "lucide-react";
import { api, apiError, saveTokens } from "@/lib/api";
import type { User } from "@/lib/types";
import { useAuth } from "@/stores/auth";
import { AppShell, PageHeader } from "@/components/app-shell";
import { Button, Card, ErrorNote, Input } from "@/components/ui";

function initials(name: string): string {
  return name.split(/[\s@.]+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
}

export default function SettingsPage() {
  const { user, hydrate } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [password, setPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [saved, setSaved] = useState(false);

  const save = useMutation({
    mutationFn: async () => {
      const body: Record<string, string> = {};
      if (fullName) body.full_name = fullName;
      if (password) {
        body.password = password;
        body.current_password = currentPassword;
      }
      const { data } = await api.put<User>("/auth/me", body);
      // A password change ends every other session; this one continues with new tokens.
      if (data.tokens) saveTokens(data.tokens);
    },
    onSuccess: () => {
      setSaved(true);
      setPassword("");
      setCurrentPassword("");
      void hydrate();
      setTimeout(() => setSaved(false), 2500);
    },
  });

  const name = user?.full_name || user?.email || "";

  return (
    <AppShell>
      <PageHeader title="Account" accent="settings" subtitle="Your account and workspace preferences" />

      <div className="space-y-6">
        {user?.must_change_password && (
          <Card className="border-amber-300 bg-amber-50 p-5 text-sm text-amber-900">
            You signed in with a temporary password. Set a new password below (enter the temporary one as
            the current password) to start using Axiom.
          </Card>
        )}

        {/* Identity */}
        <Card className="flex flex-wrap items-center gap-x-8 gap-y-5 p-6">
          <div className="flex min-w-0 flex-1 items-center gap-4">
          <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-brand-400 to-brand-700 text-xl font-bold text-white shadow-lg shadow-brand-600/25">
            {initials(name)}
          </div>
          <div className="min-w-0">
            <div className="truncate text-lg font-bold tracking-tight text-brand-900">{name}</div>
            <div className="truncate text-sm text-brand-500">{user?.email}</div>
            <span className="mt-1.5 inline-flex items-center gap-1 rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-semibold capitalize text-brand-700">
              <ShieldCheck className="h-3 w-3" /> {user?.role}
            </span>
          </div>
          </div>
          <dl className="grid grid-cols-2 gap-x-10 gap-y-3 text-sm sm:flex sm:gap-x-12">
            <Fact label="Two-factor" value={user?.totp_enabled ? "On" : "Off"} good={!!user?.totp_enabled} />
            <Fact label="Role" value={user?.role ?? ""} />
            <Fact label="Password" value={user?.must_change_password ? "Temporary" : "Set"} good={!user?.must_change_password} />
          </dl>
        </Card>

        <div className="grid items-stretch gap-6 xl:grid-cols-2">

        {/* Profile */}
        <Section icon={UserRound} title="Profile" tint="bg-brand-50/60 text-brand-600">
          <Row label="Email" desc="Used to sign in; cannot be changed here">
            <Input value={user?.email ?? ""} disabled className="w-60 cursor-not-allowed bg-brand-100 text-brand-500" />
          </Row>
          <Row label="Full name" desc="Shown across your workspace">
            <Input value={fullName} placeholder={user?.full_name || "Your name"}
              onChange={(e) => setFullName(e.target.value)} className="w-60" />
          </Row>
          <Row label="New password" desc="Leave blank to keep your current password">
            <Input type="password" value={password} minLength={8}
              onChange={(e) => setPassword(e.target.value)} placeholder="At least 8 characters" className="w-60" />
          </Row>
          {password && (
            <Row label="Current password" desc="Required to set a new password">
              <Input type="password" value={currentPassword} autoComplete="current-password"
                onChange={(e) => setCurrentPassword(e.target.value)} className="w-60" />
            </Row>
          )}
          <div className="flex items-center justify-between gap-4 px-6 py-4">
            <div className="min-h-[1px] flex-1">
              {save.isError && <ErrorNote message={apiError(save.error)} />}
              {saved && (
                <div className="inline-flex items-center gap-2 rounded-xl border border-accent-200 bg-accent-50 px-3.5 py-2 text-sm font-medium text-accent-700">
                  <CheckCircle2 className="h-4 w-4" /> Changes saved.
                </div>
              )}
            </div>
            <Button onClick={() => save.mutate()} disabled={save.isPending}>
              <KeyRound className="h-4 w-4" /> {save.isPending ? "Saving…" : "Save changes"}
            </Button>
          </div>
        </Section>

        <TwoFactorSection enabled={!!user?.totp_enabled} onChange={() => void hydrate()} />

        {/* Workspace */}
        <Section icon={Building2} title="Workspace" tint="bg-iris-50 text-iris-600">
          <Row label="Workspace ID" desc="Share this with support if you need help">
            <span className="rounded-lg bg-brand-100 px-2.5 py-1 text-sm text-brand-900">{user?.org_id}</span>
          </Row>
          <Row label="Your role" desc="Determines what you can access">
            <span className="rounded-full bg-brand-100 px-3 py-1 text-xs font-semibold capitalize text-brand-900">{user?.role}</span>
          </Row>
          <div className="px-6 py-4 text-sm text-brand-500">
            Team members and usage are managed in the Admin panel (admins only).
          </div>
        </Section>

        <SessionsSection />
        </div>
      </div>
    </AppShell>
  );
}

function Section({ icon: Icon, title, tint, children }: {
  icon: React.ElementType; title: string; tint: string; children: React.ReactNode;
}) {
  return (
    <Card className="flex h-full flex-col overflow-hidden">
      <div className="flex items-center gap-2.5 border-b border-brand-100 px-6 py-4">
        <span className={`flex h-8 w-8 items-center justify-center rounded-xl ${tint}`}>
          <Icon className="h-4 w-4" />
        </span>
        <h3 className="text-[15px] font-semibold tracking-tight text-brand-900">{title}</h3>
      </div>
      <div className="flex-1 divide-y divide-brand-100">{children}</div>
    </Card>
  );
}

function Fact({ label, value, good }: { label: string; value: string; good?: boolean }) {
  return (
    <div>
      <dt className="text-xs text-brand-500">{label}</dt>
      <dd className={`mt-0.5 font-semibold capitalize ${good === false ? "text-amber-700" : "text-brand-900"}`}>{value}</dd>
    </div>
  );
}

function Row({ label, desc, children }: { label: string; desc: string; children: React.ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-4 px-6 py-4">
      <div className="min-w-0">
        <div className="text-sm font-medium text-brand-900">{label}</div>
        <div className="text-xs text-brand-500">{desc}</div>
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  );
}

function TwoFactorSection({ enabled, onChange }: { enabled: boolean; onChange: () => void }) {
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [code, setCode] = useState("");
  const [password, setPassword] = useState("");
  const [recovery, setRecovery] = useState<string[] | null>(null);

  const start = useMutation({
    mutationFn: async () => (await api.post<{ secret: string; otpauth_uri: string }>("/auth/2fa/setup")).data,
    onSuccess: (data) => { setSetup(data); setCode(""); },
  });
  const enable = useMutation({
    mutationFn: async () => (await api.post<{ recovery_codes: string[] }>("/auth/2fa/enable", { code })).data,
    onSuccess: (data) => { setRecovery(data.recovery_codes); setSetup(null); setCode(""); onChange(); },
  });
  const disable = useMutation({
    mutationFn: async () => api.post("/auth/2fa/disable", { password, code }),
    onSuccess: () => { setPassword(""); setCode(""); setRecovery(null); onChange(); },
  });
  const error = start.error ?? enable.error ?? disable.error;

  return (
    <Section icon={Smartphone} title="Two-factor sign-in" tint="bg-accent-50 text-accent-600">
      <Row label="Two-factor sign-in"
        desc={enabled ? "On: signing in needs a code from your authenticator app" : "Off: anyone with your password can sign in"}>
        <span className={`rounded-full px-3 py-1 text-xs font-semibold ${enabled ? "bg-accent-50 text-accent-700" : "bg-amber-50 text-amber-700"}`}>
          {enabled ? "On" : "Off"}
        </span>
      </Row>

      {recovery && (
        <div className="space-y-3 px-6 py-4">
          <p className="text-sm font-medium text-brand-900">Recovery codes: save these now. They are shown only once.</p>
          <p className="text-xs text-brand-500">Each works once if you lose your phone. Store them in a password manager or print them.</p>
          <div className="grid grid-cols-2 gap-2 rounded-xl bg-brand-50 p-4 font-mono text-sm sm:grid-cols-4">
            {recovery.map((c) => <span key={c}>{c}</span>)}
          </div>
        </div>
      )}

      {!enabled && !setup && (
        <div className="px-6 py-4">
          <Button onClick={() => start.mutate()} disabled={start.isPending}>
            <ShieldCheck className="h-4 w-4" /> Turn on two-factor sign-in
          </Button>
        </div>
      )}

      {!enabled && setup && (
        <div className="space-y-3 px-6 py-4 text-sm text-brand-700">
          <p>1. Open Google Authenticator, Microsoft Authenticator or 1Password and add an account with this key:</p>
          <div className="rounded-xl bg-brand-50 p-3 font-mono text-base tracking-widest text-brand-900">
            {setup.secret.match(/.{1,4}/g)?.join(" ")}
          </div>
          <p className="text-xs text-brand-500">
            On your phone? <a href={setup.otpauth_uri} className="font-semibold text-brand-700 hover:underline">Tap here to add it</a>.
          </p>
          <p>2. Enter the 6-digit code the app shows:</p>
          <div className="flex gap-2">
            <Input inputMode="numeric" value={code} maxLength={6} placeholder="123456" className="w-36 tracking-widest"
              onChange={(e) => setCode(e.target.value.trim())} />
            <Button onClick={() => enable.mutate()} disabled={code.length !== 6 || enable.isPending}>Confirm</Button>
          </div>
        </div>
      )}

      {enabled && (
        <div className="space-y-2 px-6 py-4">
          <p className="text-xs text-brand-500">To turn it off, enter your password and a current code.</p>
          <div className="flex flex-wrap gap-2">
            <Input type="password" value={password} placeholder="Password" className="w-44"
              onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
            <Input inputMode="numeric" value={code} placeholder="Code" className="w-28"
              onChange={(e) => setCode(e.target.value.trim())} />
            <Button variant="secondary" onClick={() => disable.mutate()} disabled={!password || !code || disable.isPending}>
              Turn off
            </Button>
          </div>
        </div>
      )}

      {error && <div className="px-6 py-4"><ErrorNote message={apiError(error)} /></div>}
    </Section>
  );
}

function SessionsSection() {
  const [signedOut, setSignedOut] = useState(false);
  const everywhere = useMutation({
    mutationFn: async () => api.post("/auth/logout-everywhere"),
    onSuccess: () => { setSignedOut(true); saveTokens(null); setTimeout(() => { window.location.href = "/auth/login"; }, 1500); },
  });

  return (
    <Section icon={MonitorSmartphone} title="Sessions" tint="bg-brand-50/60 text-brand-600">
      <Row label="This device" desc="You are signed in here now">
        <span className="rounded-full bg-accent-50 px-3 py-1 text-xs font-semibold text-accent-700">Active</span>
      </Row>
      <Row label="Sign out everywhere" desc="Ends your sessions on every device, including this one">
        <Button variant="secondary" onClick={() => everywhere.mutate()} disabled={everywhere.isPending || signedOut}>
          <LogOut className="h-4 w-4" /> {signedOut ? "Signed out" : "Sign out everywhere"}
        </Button>
      </Row>
      <div className="px-6 py-4 text-sm text-brand-500">
        Changing your password also signs out every other device.
      </div>
      {everywhere.isError && <div className="px-6 py-4"><ErrorNote message={apiError(everywhere.error)} /></div>}
    </Section>
  );
}
