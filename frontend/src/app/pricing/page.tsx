import Link from "next/link";
import { Check } from "lucide-react";
import { Logo } from "@/components/logo";
import { PRICING, SALES_EMAIL, TRIAL_DAYS } from "@/lib/pricing";
import { cn } from "@/lib/utils";

export const metadata = { title: "Pricing · Axiom" };

const FAQ: [string, string][] = [
  ["What happens when the trial ends?",
    `Every new workspace gets ${TRIAL_DAYS} days of the full product. Afterwards it moves to the Free plan unless you choose a paid one. Nothing is deleted.`],
  ["How do I pay?",
    "Admins upgrade from the Admin page by card. Our reseller Paddle handles the payment, adds sales tax or VAT where it applies and emails the receipt. Annual invoicing by bank transfer is available on request."],
  ["Can I cancel?",
    "Yes, at any time. The paid plan stays until the end of the period you paid for, then the workspace moves to the Free plan with all its data."],
  ["What counts as an invoice?",
    "Each new invoice checked. Re-checking an invoice you already uploaded is free."],
];

export default function PricingPage() {
  const contact = SALES_EMAIL ? `mailto:${SALES_EMAIL}?subject=Axiom%20Enterprise` : "/auth/register";
  return (
    <div className="min-h-screen px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-7xl">
        <header className="flex items-center justify-between">
          <Link href="/"><Logo /></Link>
          <div className="flex items-center gap-1">
            <Link href="/auth/login" className="rounded-full px-4 py-2.5 text-sm font-medium text-brand-600 hover:text-brand-900">
              Sign in
            </Link>
            <Link href="/auth/register"
              className="rounded-full bg-brand-800 px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-brand-700">
              Start free trial
            </Link>
          </div>
        </header>

        <div className="rise mx-auto mt-16 max-w-2xl text-center">
          <h1 className="display text-5xl">Simple, <span className="muted">per-workspace</span> pricing</h1>
          <p className="mt-4 text-[15px] leading-relaxed text-brand-500">
            Start with a {TRIAL_DAYS}-day trial of everything. No card needed. Prices are in US dollars and exclude
            sales tax or VAT where it applies.
          </p>
        </div>

        <div className="mt-14 grid gap-5 md:grid-cols-2 xl:grid-cols-4">
          {PRICING.map((plan) => (
            <div key={plan.id} className={cn(
              "flex flex-col rounded-[26px] border bg-white p-7 shadow-[0_18px_44px_-30px_rgba(22,22,22,0.3)]",
              plan.highlight ? "border-accent-400 ring-1 ring-accent-300" : "border-black/[0.06]",
            )}>
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-semibold text-brand-900">{plan.name}</h2>
                {plan.highlight && (
                  <span className="rounded-full bg-accent-100 px-2.5 py-0.5 text-xs font-semibold text-accent-700">Most chosen</span>
                )}
              </div>
              <p className="mt-2 min-h-[40px] text-sm text-brand-500">{plan.blurb}</p>
              <div className="mt-6 flex items-baseline gap-2">
                <span className="text-4xl font-semibold tracking-tight text-brand-950">{plan.price}</span>
                <span className="text-sm text-brand-500">{plan.period}</span>
              </div>
              <div className="mt-5 space-y-1 rounded-xl bg-brand-50 px-4 py-3 text-sm font-medium text-brand-900">
                <div>{plan.invoices}</div>
                <div>{plan.users}</div>
              </div>
              <ul className="mt-6 flex-1 space-y-2.5 text-sm text-brand-700">
                {plan.features.map((f) => (
                  <li key={f} className="flex gap-2.5">
                    <Check className="mt-0.5 h-4 w-4 shrink-0 text-accent-600" />{f}
                  </li>
                ))}
              </ul>
              <Link href={plan.id === "enterprise" ? contact : "/auth/register"}
                className={cn(
                  "mt-8 rounded-full px-5 py-3 text-center text-sm font-medium transition-colors",
                  plan.highlight ? "bg-brand-900 text-white hover:bg-brand-800"
                    : "border border-brand-200 text-brand-900 hover:bg-brand-50",
                )}>
                {plan.id === "enterprise" ? "Contact us" : plan.id === "free" ? "Create workspace" : "Start free trial"}
              </Link>
            </div>
          ))}
        </div>

        <div className="mx-auto mt-20 grid max-w-5xl gap-x-12 gap-y-8 md:grid-cols-2">
          {FAQ.map(([q, a]) => (
            <div key={q}>
              <h3 className="font-semibold text-brand-900">{q}</h3>
              <p className="mt-2 text-sm leading-relaxed text-brand-600">{a}</p>
            </div>
          ))}
        </div>

        <footer className="mt-20 flex flex-wrap justify-center gap-x-8 gap-y-2 border-t border-brand-200/70 pt-8 text-sm text-brand-500">
          <Link href="/legal/terms" className="hover:text-brand-900">Terms</Link>
          <Link href="/legal/privacy" className="hover:text-brand-900">Privacy</Link>
          <Link href="/legal/refunds" className="hover:text-brand-900">Refunds</Link>
          <Link href="/security" className="hover:text-brand-900">Security</Link>
        </footer>
      </div>
    </div>
  );
}
