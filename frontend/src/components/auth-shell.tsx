"use client";

import Link from "next/link";
import {
  ArrowRight, BadgeCheck, Banknote, Calculator, Coins, FileCheck2, FileText, Landmark, Percent, Receipt,
  ScanSearch, ShieldCheck, Sparkles, Wallet,
} from "lucide-react";
import { Logo } from "@/components/logo";

// Decorative finance icons scattered behind the card (low opacity).
const FLOATERS: { Icon: React.ElementType; className: string; size: number }[] = [
  { Icon: Receipt, className: "left-[8%] top-[14%]", size: 26 },
  { Icon: Percent, className: "left-[22%] top-[20%] -rotate-12", size: 18 },
  { Icon: FileText, className: "left-[60%] top-[9%]", size: 24 },
  { Icon: Landmark, className: "right-[10%] top-[18%]", size: 26 },
  { Icon: Calculator, className: "left-[5%] top-[40%] -rotate-12", size: 22 },
  { Icon: Coins, className: "left-[11%] top-[58%]", size: 18 },
  { Icon: ShieldCheck, className: "left-[19%] top-[76%]", size: 24 },
  { Icon: Wallet, className: "left-[9%] top-[90%]", size: 26 },
  { Icon: BadgeCheck, className: "left-[36%] top-[95%]", size: 22 },
  { Icon: ScanSearch, className: "right-[8%] top-[44%] -rotate-12", size: 22 },
  { Icon: Banknote, className: "right-[18%] top-[68%]", size: 22 },
  { Icon: FileCheck2, className: "right-[6%] top-[78%]", size: 26 },
  { Icon: Receipt, className: "right-[20%] top-[97%] rotate-6", size: 24 },
];

const COPY = {
  login: {
    badge: "Welcome back",
    title: ["Pick up exactly", "where you left off."],
    body: "Log in to your workspace. Your invoices, audits and reports are all where you left them.",
    footPrompt: "Don't have an account?",
    footLink: "Sign up",
    footHref: "/auth/register",
    headingLead: "Log in to your",
    headingAccent: "workspace",
  },
  register: {
    badge: "Get started",
    title: ["Start auditing", "in minutes."],
    body: "Create your workspace. Upload an invoice and catch overcharges, tax errors and policy breaches in seconds.",
    footPrompt: "Already have an account?",
    footLink: "Log in",
    footHref: "/auth/login",
    headingLead: "Create your",
    headingAccent: "workspace",
  },
};

export function AuthShell({
  mode, children, onGoogle,
}: {
  mode: "login" | "register";
  children: React.ReactNode;
  onGoogle?: () => void;
}) {
  const c = COPY[mode];

  return (
    <div className="relative flex min-h-screen items-center justify-center overflow-hidden px-4 py-10"
     >
      {/* floating decorative icons */}
      <div className="pointer-events-none absolute inset-0">
        {FLOATERS.map((f, i) => (
          <f.Icon key={i} className={`float absolute text-brand-300/50 ${f.className}`}
            style={{ width: f.size, height: f.size, ["--fd" as string]: `${i * 0.4}s` }} strokeWidth={1.5} />
        ))}
      </div>

      {/* card */}
      <div className="rise relative grid w-full max-w-4xl gap-2 rounded-[34px] border border-black/[0.06] bg-white/80 p-2 shadow-[0_40px_90px_-45px_rgba(22,22,22,0.45)] backdrop-blur-xl md:grid-cols-2">
        {/* left brand panel */}
        <div className="relative hidden flex-col justify-between overflow-hidden rounded-[28px] bg-gradient-to-br from-[#2a2a27] via-[#161616] to-[#0b0b0b] p-9 text-white md:flex">
          <div aria-hidden className="pointer-events-none absolute inset-0 opacity-60 [background-image:radial-gradient(circle,rgba(198,240,43,0.55)_1.2px,transparent_1.7px)] [background-size:20px_20px] [mask-image:radial-gradient(ellipse_at_85%_15%,#000_10%,transparent_65%)]" />
          <Logo dark priority className="relative" />

          <div className="relative">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-accent-500 px-3 py-1 text-xs font-semibold uppercase tracking-widest text-brand-950">
              <Sparkles className="h-3 w-3" /> {c.badge}
            </span>
            <h2 className="mt-5 text-[2.5rem] font-light leading-[1.05] tracking-[-0.035em]">
              {c.title[0]}
              <br />
              <span className="text-accent-400">{c.title[1]}</span>
            </h2>
            <p className="mt-5 max-w-xs text-[15px] leading-relaxed text-white/85">{c.body}</p>
          </div>

          <p className="relative text-sm text-white/80">
            {c.footPrompt}{" "}
            <Link href={c.footHref} className="font-semibold text-accent-400 hover:underline">{c.footLink}</Link>
          </p>
        </div>

        {/* right form panel */}
        <div className="rounded-[28px] bg-white p-8 sm:p-10">
          {/* tabs */}
          <div className="inline-flex rounded-2xl bg-brand-100/80 p-1 text-sm">
            <Link href="/auth/login"
              className={`rounded-xl px-5 py-2 font-medium transition-all duration-300 ${mode === "login" ? "bg-white text-accent-600 shadow-sm" : "text-brand-500 hover:text-brand-800"}`}>
              Log in
            </Link>
            <Link href="/auth/register"
              className={`rounded-xl px-5 py-2 font-medium transition-all duration-300 ${mode === "register" ? "bg-white text-accent-600 shadow-sm" : "text-brand-500 hover:text-brand-800"}`}>
              Sign up
            </Link>
          </div>

          <h1 className="display mt-7 text-[2rem]">
            {c.headingLead}{" "}
            <span className="muted">{c.headingAccent}</span>
          </h1>

          <div className="mt-6">{children}</div>

          <div className="my-5 flex items-center gap-3 text-xs font-medium uppercase tracking-widest text-brand-400">
            <span className="h-px flex-1 bg-brand-200" /> or <span className="h-px flex-1 bg-brand-200" />
          </div>

          <button type="button" onClick={onGoogle}
            className="flex w-full items-center justify-center gap-2.5 rounded-full border border-brand-200 bg-white py-3 text-sm font-medium text-brand-800 transition-colors hover:border-brand-300 hover:bg-brand-50">
            <GoogleMark /> Continue with Google
          </button>

          {/* mobile-only switch (left panel hidden on small screens) */}
          <p className="mt-6 text-center text-sm text-brand-500 md:hidden">
            {c.footPrompt}{" "}
            <Link href={c.footHref} className="font-semibold text-accent-600 hover:underline">{c.footLink}</Link>
          </p>
        </div>
      </div>
    </div>
  );
}

// Shared field primitives styled to the reference (uppercase labels, filled inputs).
export function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-medium uppercase tracking-[0.18em] text-brand-400">{label}</span>
      {children}
    </label>
  );
}

export const fieldClass =
  "w-full rounded-xl border border-brand-200 bg-brand-50/60 px-4 py-3 text-sm text-brand-900 " +
  "placeholder:text-brand-400 transition-colors focus:border-accent-400 focus:bg-white focus:outline-none focus:ring-4 focus:ring-accent-100";

export function SubmitButton({ busy, idle, busyLabel }: { busy: boolean; idle: string; busyLabel: string }) {
  return (
    <button type="submit" disabled={busy}
      className="btn-ember w-full py-3.5 text-sm disabled:opacity-60">
      {busy ? busyLabel : <>{idle} <ArrowRight className="h-4 w-4" /></>}
    </button>
  );
}

function GoogleMark() {
  return (
    <svg className="h-4 w-4" viewBox="0 0 24 24" aria-hidden>
      <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92a5.06 5.06 0 0 1-2.2 3.32v2.76h3.56c2.08-1.92 3.28-4.74 3.28-8.09Z" />
      <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.56-2.76c-.98.66-2.24 1.06-3.72 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84A11 11 0 0 0 12 23Z" />
      <path fill="#FBBC05" d="M5.84 14.11a6.6 6.6 0 0 1 0-4.22V7.05H2.18a11 11 0 0 0 0 9.9l3.66-2.84Z" />
      <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1A11 11 0 0 0 2.18 7.05l3.66 2.84C6.71 7.31 9.14 5.38 12 5.38Z" />
    </svg>
  );
}
