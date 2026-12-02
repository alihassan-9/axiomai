"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Eye, EyeOff, ShieldCheck } from "lucide-react";
import { apiError } from "@/lib/api";
import { MFA_KEY, useAuth } from "@/stores/auth";
import { signInWithGoogle } from "@/utils/supabase/client";
import { ErrorNote } from "@/components/ui";
import { AuthShell, Field, SubmitButton, fieldClass } from "@/components/auth-shell";

export default function LoginPage() {
  const router = useRouter();
  const login = useAuth((s) => s.login);
  const verifyMfa = useAuth((s) => s.verifyMfa);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [code, setCode] = useState("");
  const [step, setStep] = useState<"password" | "code">("password");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // Arriving from Google sign-in on an account with two-factor sign-in turned on.
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("step") === "code" && sessionStorage.getItem(MFA_KEY)) {
      setStep("code"); // eslint-disable-line react-hooks/set-state-in-effect -- reads the URL once on arrival
    }
  }, []);

  function done() {
    router.replace(useAuth.getState().user?.must_change_password ? "/settings" : "/dashboard");
  }

  async function onPassword(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if ((await login(email, password)) === "mfa") {
        setStep("code");
        setBusy(false);
        return;
      }
      done();
    } catch (err) {
      setError(apiError(err));
      setBusy(false);
    }
  }

  async function onCode(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await verifyMfa(code);
      done();
    } catch (err) {
      setError(apiError(err));
      setBusy(false);
    }
  }

  return (
    <AuthShell mode="login" onGoogle={async () => {
      try { await signInWithGoogle(); } catch { setError("Couldn't start Google sign-in. Try again."); }
    }}>
      {step === "code" ? (
        <form onSubmit={onCode} className="space-y-4">
          <div className="flex items-start gap-3 rounded-xl bg-brand-50/70 p-3 text-sm text-brand-900">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-brand-600" />
            Enter the 6-digit code from your authenticator app, or one of your recovery codes.
          </div>
          <Field label="Code">
            <input inputMode="numeric" autoComplete="one-time-code" autoFocus required value={code}
              onChange={(e) => setCode(e.target.value.trim())} className={`${fieldClass} tracking-widest`}
              placeholder="123456" maxLength={20} />
          </Field>
          <ErrorNote message={error} />
          <SubmitButton busy={busy} idle="Verify" busyLabel="Checking…" />
          <button type="button" className="w-full text-center text-sm text-brand-500 hover:text-brand-700"
            onClick={() => { sessionStorage.removeItem(MFA_KEY); setStep("password"); setCode(""); setError(null); }}>
            Use a different account
          </button>
        </form>
      ) : (
        <form onSubmit={onPassword} className="space-y-4">
          <Field label="Email">
            <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)}
              className={fieldClass} placeholder="name@example.com" autoComplete="username" />
          </Field>
          <Field label="Password">
            <div className="relative">
              <input type={show ? "text" : "password"} required value={password}
                onChange={(e) => setPassword(e.target.value)} autoComplete="current-password"
                className={`${fieldClass} pr-11`} placeholder="••••••••••••" />
              <button type="button" onClick={() => setShow((s) => !s)}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-brand-400 hover:text-brand-600"
                aria-label={show ? "Hide password" : "Show password"}>
                {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </Field>

          <div className="flex justify-end">
            <Link href="/auth/forgot" className="text-sm font-medium text-brand-700 hover:underline">
              Forgot password?
            </Link>
          </div>

          <ErrorNote message={error} />
          <SubmitButton busy={busy} idle="Log in" busyLabel="Signing in…" />
        </form>
      )}
    </AuthShell>
  );
}
