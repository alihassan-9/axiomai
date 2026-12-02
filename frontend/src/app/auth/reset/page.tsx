"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import axios from "axios";
import { CheckCircle2 } from "lucide-react";
import { apiError } from "@/lib/api";
import { ErrorNote } from "@/components/ui";
import { Field, SubmitButton, fieldClass } from "@/components/auth-shell";
import { SimpleAuthCard } from "@/components/simple-auth-card";

export default function ResetPasswordPage() {
  const [token, setToken] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const value = new URLSearchParams(window.location.search).get("token") ?? "";
    setToken(value); // eslint-disable-line react-hooks/set-state-in-effect -- reads the link once on arrival
    // Drop the token from the address bar and history once read.
    window.history.replaceState(null, "", "/auth/reset");
  }, []);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await axios.post("/api/v1/auth/password-reset/confirm", { token, password });
      setDone(true);
    } catch (err) {
      setError(apiError(err));
    }
    setBusy(false);
  }

  return (
    <SimpleAuthCard title="Choose a new password" subtitle="You'll be signed out on every device.">
      {done ? (
        <div className="space-y-4">
          <div className="flex items-start gap-3 rounded-xl border border-accent-200 bg-accent-50 p-4 text-sm text-accent-700">
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" /> Your password has been changed.
          </div>
          <Link href="/auth/login" className="btn-ember w-full py-3 text-sm">
            Log in
          </Link>
        </div>
      ) : !token ? (
        <ErrorNote message="This page needs the link from your reset email. Ask for a new link if it has expired." />
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <Field label="New password">
            <input type="password" required minLength={8} value={password} autoComplete="new-password"
              onChange={(e) => setPassword(e.target.value)} className={fieldClass} placeholder="At least 8 characters" />
          </Field>
          <Field label="Repeat new password">
            <input type="password" required minLength={8} value={confirm} autoComplete="new-password"
              onChange={(e) => setConfirm(e.target.value)} className={fieldClass} />
          </Field>
          <ErrorNote message={error} />
          <SubmitButton busy={busy} idle="Change password" busyLabel="Saving…" />
        </form>
      )}
    </SimpleAuthCard>
  );
}
