"use client";

import { useState } from "react";
import axios from "axios";
import { MailCheck } from "lucide-react";
import { apiError } from "@/lib/api";
import { ErrorNote } from "@/components/ui";
import { Field, SubmitButton, fieldClass } from "@/components/auth-shell";
import { SimpleAuthCard } from "@/components/simple-auth-card";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await axios.post("/api/v1/auth/password-reset/request", { email });
      setSent(true);
    } catch (err) {
      setError(apiError(err));
    }
    setBusy(false);
  }

  return (
    <SimpleAuthCard title="Reset your password" subtitle="We'll email you a link to choose a new one.">
      {sent ? (
        <div className="flex items-start gap-3 rounded-xl border border-accent-200 bg-accent-50 p-4 text-sm text-accent-700">
          <MailCheck className="mt-0.5 h-4 w-4 shrink-0" />
          If {email} has an account, a reset link is on its way. It works once, for 30 minutes.
          Check your spam folder if it hasn&apos;t arrived in a few minutes.
        </div>
      ) : (
        <form onSubmit={onSubmit} className="space-y-4">
          <Field label="Email">
            <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              className={fieldClass} placeholder="name@example.com" autoComplete="username" />
          </Field>
          <ErrorNote message={error} />
          <SubmitButton busy={busy} idle="Send reset link" busyLabel="Sending…" />
        </form>
      )}
    </SimpleAuthCard>
  );
}
