import Link from "next/link";
import { ArrowDown, ArrowRight, AtSign, FileSpreadsheet, Globe, Lock, Mail, MessageCircle, Plus, Upload } from "lucide-react";
import { LandingNav } from "@/components/landing/nav";
import { RevealRoot } from "@/components/landing/motion";
import { AskDemo, ChecksPanel, HeroOrbit, PortalMock, WorkflowDemo } from "@/components/landing/demos";
import { UseCaseCarousel } from "@/components/landing/use-cases";
import { FAQ } from "@/components/landing/data";
import { DotDepth } from "@/components/landing/depth";

/* Ink & Volt: canvas #f4f4f1, ink #161616, muted #8a8a84, volt lime #c6f02b. */

const d = (ms: number) => ({ ["--d" as string]: `${ms}ms` }) as React.CSSProperties;

function SectionIntro({ eyebrow, line1, line2, body, children }: {
  eyebrow: string; line1: string; line2: string; body: string; children?: React.ReactNode;
}) {
  return (
    <div className="max-w-[640px]">
      <div className="reveal eyebrow">{eyebrow}</div>
      <h2 className="reveal display mt-7 text-[2.6rem] sm:text-[3.4rem] xl:text-[3.8rem]" style={d(80)}>
        {line1}<br /><span className="muted">{line2}</span>
      </h2>
      <p className="reveal mt-8 text-lg font-light leading-[1.7] text-brand-500 xl:text-[1.35rem]" style={d(160)}>{body}</p>
      {children}
    </div>
  );
}

const INTEGRATIONS = ["QuickBooks", "Xero", "Tally", "Odoo", "Sage", "Zoho Books", "NetSuite", "Excel", "Google Sheets", "Email inbox", "CSV import", "REST API"];

export default function LandingPage() {
  return (
    <div className="relative overflow-x-clip text-brand-900 antialiased">
      <RevealRoot />
      <LandingNav />

      <main>
        {/* About · hero */}
        <section id="about" className="mx-auto grid min-h-screen max-w-[1440px] items-center gap-10 px-5 pb-16 pt-36 sm:px-10 lg:grid-cols-[1fr_1.05fr] lg:px-[6%]">
          <div className="max-w-[640px]">
            <div className="reveal eyebrow">From invoices to proof</div>
            <h1 className="reveal display mt-7 text-[3.3rem] sm:text-7xl lg:text-[5.4rem]" style={d(80)}>
              Catch the Error<br />Before You Pay<br />the Invoice.
            </h1>
            <p className="reveal mt-9 text-lg font-light leading-[1.7] text-brand-500 sm:text-[1.5rem]" style={d(180)}>
              Most tools store invoices or route them for approval. Axiom checks them: every line recomputed, every
              price matched to the order, every payment screened for fraud before money moves.
            </p>
            <div className="reveal mt-10 flex flex-wrap items-center gap-6" style={d(260)}>
              <Link href="/auth/register" className="btn-ember px-7 py-3.5 text-base">
                Start free trial <ArrowRight className="h-4 w-4" />
              </Link>
              <a href="#capabilities" className="inline-flex items-center gap-2 text-[15px] text-brand-600 transition-colors hover:text-brand-950">
                <ArrowDown className="h-4 w-4 animate-bounce motion-reduce:animate-none" /> Follow an invoice
              </a>
            </div>
          </div>
          <HeroOrbit />
        </section>

        {/* Capabilities */}
        <section id="capabilities" className="scroll-mt-10">
          <div className="mx-auto grid min-h-screen max-w-[1440px] items-center gap-14 px-5 py-24 sm:px-10 lg:grid-cols-[1fr_1.2fr] lg:px-[6%]">
            <SectionIntro eyebrow="Send the invoice"
              line1="Send the Invoice." line2="Axiom Runs the Checks."
              body="Forward an invoice or drop in a PDF. Axiom reads it, recomputes it, matches it to the order and the receipt, applies your policies, and reports what it found. When a decision needs a person, it routes it to the right one." />
            <div className="reveal" style={d(200)}><WorkflowDemo /></div>
          </div>

          <div className="mx-auto grid min-h-screen max-w-[1440px] items-center gap-14 px-5 py-24 sm:px-10 lg:grid-cols-[1fr_1.2fr] lg:px-[6%]">
            <SectionIntro eyebrow="Axiom checks what matters"
              line1="Read the Invoice." line2="Prove Every Number."
              body="Axiom reads invoices in any layout, breaks the check into clear steps, and pulls in the purchase orders, receipts and policies each step needs. Every finding comes with its evidence." />
            <div className="reveal" style={d(200)}><ChecksPanel /></div>
          </div>
        </section>

        {/* Use cases */}
        <section id="use-cases" className="dot-field relative scroll-mt-0 overflow-hidden py-28 sm:py-32">
          <DotDepth glow="left" speed={0.08} />
          <div className="pointer-events-none absolute inset-x-0 top-0 h-40 bg-gradient-to-b from-[#f2f2ef] to-transparent" />
          <div className="relative mx-auto max-w-[1440px] px-5 sm:px-10 lg:px-[6%]">
            <div className="mb-12 text-center">
              <div className="reveal eyebrow">Use cases</div>
              <h2 className="reveal display mx-auto mt-6 max-w-4xl text-[2.6rem] sm:text-6xl lg:text-7xl" style={d(80)}>
                Checks Built for<br /><span className="muted">How Finance Really Works</span>
              </h2>
            </div>
            <div className="reveal" style={d(160)}><UseCaseCarousel /></div>
          </div>
        </section>

        {/* How it works */}
        <section id="how" className="scroll-mt-0">
          <div className="mx-auto max-w-[1440px] px-5 pb-16 pt-32 sm:px-10 lg:px-[6%]">
            <div className="text-center">
              <div className="reveal eyebrow">How it works</div>
              <h2 className="reveal display mx-auto mt-6 max-w-4xl text-[2.6rem] sm:text-6xl lg:text-7xl" style={d(80)}>
                Ask in Plain Words.<br /><span className="muted">Get Proof Back.</span>
              </h2>
              <p className="reveal mx-auto mt-6 max-w-2xl text-lg font-light leading-relaxed text-brand-500" style={d(160)}>
                Ask about any invoice, supplier or payment. Axiom answers with the finding and the evidence behind it.
              </p>
            </div>
            <div className="reveal mt-14" style={d(220)}><AskDemo /></div>
          </div>

          <div className="relative mx-auto max-w-[1440px] px-5 pb-28 pt-16 sm:px-10 lg:px-[6%]">
            <div aria-hidden className="pointer-events-none absolute inset-0 -z-10 bg-[linear-gradient(rgba(22,22,22,0.04)_1px,transparent_1px),linear-gradient(90deg,rgba(22,22,22,0.04)_1px,transparent_1px)] bg-[size:120px_120px] [mask-image:radial-gradient(ellipse_at_center,#000_30%,transparent_75%)]" />
            <p className="reveal mx-auto mb-10 max-w-3xl text-center text-xl font-light leading-relaxed text-brand-500 sm:text-2xl">
              Track every invoice, approve what needs your team, and see what Axiom saved, all from one portal.
            </p>
            <div className="reveal" style={d(120)}><PortalMock /></div>
          </div>
        </section>

        {/* Integrations */}
        <section id="integrations" className="scroll-mt-0 py-28">
          <div className="mx-auto grid max-w-[1440px] items-center gap-14 px-5 sm:px-10 lg:grid-cols-[0.9fr_1.1fr] lg:px-[6%]">
            <SectionIntro eyebrow="Integrations"
              line1="Fits the Books" line2="You Already Keep."
              body="Import vendors and purchase orders from your accounting system as CSV, forward invoices from a shared inbox, or connect through the API. Every row is checked before anything is imported." />
            <div className="reveal grid gap-4 sm:grid-cols-3" style={d(160)}>
              {[
                [FileSpreadsheet, "CSV import", "Vendors, POs and receipts from any accounting system."],
                [Mail, "Email intake", "Forward invoices to your workspace address."],
                [Upload, "Upload & API", "Drop in PDFs, or send them from your own tools."],
              ].map(([Icon, title, body], k) => {
                const I = Icon as React.ElementType;
                return (
                  <div key={title as string} className="card-soft group p-6 transition-transform duration-500 hover:-translate-y-1" style={{ transitionDelay: `${k * 40}ms` }}>
                    <span className="flex h-11 w-11 items-center justify-center rounded-2xl bg-accent-500 text-brand-950 shadow-[0_10px_20px_-10px_rgba(140,180,0,0.7)]">
                      <I className="h-5 w-5" />
                    </span>
                    <div className="mt-5 text-lg font-medium text-brand-900">{title as string}</div>
                    <p className="mt-1.5 text-[15px] leading-relaxed text-brand-500">{body as string}</p>
                  </div>
                );
              })}
            </div>
          </div>
          <div className="relative mt-20 overflow-hidden [mask-image:linear-gradient(90deg,transparent,#000_12%,#000_88%,transparent)]">
            <div className="marquee flex w-max gap-3">
              {[...INTEGRATIONS, ...INTEGRATIONS].map((name, k) => (
                <span key={k} className="chip !px-5 !py-2.5 !text-[15px]">{name}</span>
              ))}
            </div>
          </div>
        </section>

        {/* FAQ */}
        <section id="faq" className="mx-auto grid max-w-[1440px] gap-12 px-5 py-28 sm:px-10 lg:grid-cols-[0.9fr_1.1fr] lg:px-[6%]">
          <div>
            <div className="reveal eyebrow">Questions</div>
            <h2 className="reveal display mt-6 text-5xl sm:text-6xl" style={d(80)}>
              Answers,<br /><span className="muted">Without the Fine Print.</span>
            </h2>
          </div>
          <div className="reveal space-y-3" style={d(160)}>
            {FAQ.map(([q, a]) => (
              <details key={q} className="card-soft group !rounded-3xl px-6 py-5 transition-colors open:!bg-white">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-6 text-lg text-brand-900 [&::-webkit-details-marker]:hidden">
                  {q}
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-100 text-brand-700 transition-all duration-500 group-open:rotate-45 group-open:bg-accent-500 group-open:text-brand-950">
                    <Plus className="h-4 w-4" />
                  </span>
                </summary>
                <p className="mt-3 max-w-2xl font-light leading-relaxed text-brand-500">{a}</p>
              </details>
            ))}
          </div>
        </section>

        {/* CTA */}
        <section className="px-3 pb-3 sm:px-5 sm:pb-5">
          <div className="reveal relative mx-auto max-w-[1440px] overflow-hidden rounded-[36px] bg-gradient-to-br from-[#dcf86b] via-[#c6f02b] to-[#b4df12] px-6 py-24 text-brand-950 sm:px-14 sm:py-28">
            <div aria-hidden className="pointer-events-none absolute inset-0 opacity-40 [background-image:radial-gradient(circle,rgba(255,255,255,0.7)_1.2px,transparent_1.7px)] [background-size:22px_22px] [mask-image:radial-gradient(ellipse_at_80%_20%,#000_10%,transparent_60%)]" />
            <div className="relative grid items-end gap-12 lg:grid-cols-[1fr_auto]">
              <h2 className="text-[13vw] font-light leading-[0.98] tracking-[-0.04em] sm:text-[8vw] lg:text-[5.6rem]">
                Pay What You Owe.<br /><span className="text-brand-950/50">Nothing More.</span>
              </h2>
              <div className="flex flex-col items-start gap-4">
                <Link href="/auth/register"
                  className="group inline-flex items-center gap-2 rounded-full bg-brand-950 px-7 py-3.5 text-base font-medium text-white shadow-[0_14px_30px_-14px_rgba(0,0,0,0.5)] transition-transform duration-500 hover:-translate-y-0.5">
                  Start free trial <ArrowRight className="h-4 w-4 transition-transform duration-500 group-hover:translate-x-1" />
                </Link>
                <span className="text-sm text-brand-950/70">14 days free · no card needed</span>
              </div>
            </div>
          </div>
        </section>
      </main>

      {/* Footer (the project's original design) */}
      <footer className="relative overflow-hidden">
        <div className="mx-auto max-w-6xl px-6 pb-2 pt-16 text-center">
          <nav aria-label="Footer" className="flex flex-wrap items-center justify-center gap-x-8 gap-y-3 text-sm text-brand-600">
            {([
              ["Capabilities", "#capabilities"], ["Use cases", "#use-cases"], ["How it works", "#how"],
              ["FAQ", "#faq"], ["Pricing", "/pricing"], ["Terms", "/legal/terms"], ["Privacy", "/legal/privacy"],
              ["Refunds", "/legal/refunds"], ["Security", "/security"],
            ] as const).map(([label, href]) => (
              <Link key={label} href={href} className="transition-colors hover:text-brand-900">{label}</Link>
            ))}
          </nav>
          <div className="mt-6 flex items-center justify-center gap-3 text-brand-500">
            {[Globe, AtSign, MessageCircle, Mail].map((Icon, i) => (
              <span key={i} aria-hidden className="flex h-9 w-9 items-center justify-center rounded-lg border border-brand-200 transition-colors hover:bg-brand-50">
                <Icon className="h-4 w-4" strokeWidth={1.75} />
              </span>
            ))}
          </div>
          <p className="mt-6 inline-flex items-center gap-2 text-[13px] text-brand-400">
            <Lock className="h-3.5 w-3.5" /> © {new Date().getFullYear()} Axiom AI · Encrypted. Your data stays yours.
          </p>
        </div>
        {/* giant faded wordmark */}
        <div aria-hidden className="select-none px-6 pt-8 text-center leading-none">
          <span className="block bg-gradient-to-b from-brand-200 to-transparent bg-clip-text text-[24vw] font-bold tracking-tighter text-transparent">
            axiom
          </span>
        </div>
      </footer>
    </div>
  );
}
