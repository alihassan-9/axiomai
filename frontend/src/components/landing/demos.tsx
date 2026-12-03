"use client";

import {
  ArrowRight, ArrowUp, Bot, Building2, Camera, Check, ChevronDown, Database, FileText, Hand, Inbox, LayoutDashboard,
  Landmark, Mail, MessagesSquare, Mic, Monitor, Moon, PanelLeft, Percent, Receipt, Route, Settings, ShieldCheck,
  Sparkles, Sun, Tag, Target, TrendingUp, Users,
} from "lucide-react";
import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { LogoMark } from "@/components/logo";
import { DotOrb, useCountUp, useInView, useStepLoop } from "./motion";

/* ================================================================== hero orbit */

const ORBIT_CHIPS: { label: string; icon: React.ElementType; pos: string; strong?: boolean; delay: number }[] = [
  { label: "Unit prices", icon: Tag, pos: "left-[22%] top-[3%]", delay: 0 },
  { label: "Bank details", icon: Landmark, pos: "left-[48%] top-[8%]", delay: 1.1 },
  { label: "Approval limits", icon: Hand, pos: "right-[-4%] top-[15%]", delay: 2.2 },
  { label: "Tax codes", icon: Percent, pos: "left-[6%] top-[43%]", delay: 0.6 },
  { label: "Purchase orders", icon: FileText, pos: "left-[-6%] top-[54%]", strong: true, delay: 1.6 },
  { label: "Vendor master", icon: Building2, pos: "right-[-8%] top-[49%]", strong: true, delay: 2.8 },
  { label: "Goods received", icon: Receipt, pos: "right-[-2%] top-[69%]", strong: true, delay: 0.3 },
  { label: "Duplicates", icon: Users, pos: "left-[34%] top-[87%]", delay: 1.9 },
  { label: "Payment terms", icon: Database, pos: "left-[30%] top-[96%]", delay: 3.1 },
];

const LEDGER = [
  { label: "Invoices", fill: 3 },
  { label: "Purchase orders", fill: 2 },
  { label: "Vendors", fill: 2 },
  { label: "Policies", fill: 6 },
];

export function HeroOrbit() {
  const [ref, inView] = useInView<HTMLDivElement>(0.2);
  const facts = useCountUp(1681, inView, 2200);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!inView) return;
    const t = setInterval(() => setTick((n) => n + 1), 700);
    return () => clearInterval(t);
  }, [inView]);

  return (
    <div ref={ref} className="relative mx-auto aspect-square w-full max-w-[600px]">
      {/* rings */}
      {[0, 9, 18].map((inset) => (
        <div key={inset} aria-hidden className="absolute rounded-full border border-dashed border-brand-300/70"
          style={{ inset: `${inset}%` }} />
      ))}

      {/* chips */}
      {ORBIT_CHIPS.map((c, i) => (
        <div key={c.label} className={cn("reveal absolute z-10", c.pos)} style={{ ["--d" as string]: `${300 + i * 90}ms` }}>
          <span className="float block" style={{ ["--fd" as string]: `${c.delay}s` }}>
            <span className={cn("chip", c.strong ? "border-brand-400/60 text-brand-900 text-[15px]" : "text-brand-500/80 text-[13px] opacity-80")}>
              <c.icon className="h-4 w-4" strokeWidth={1.7} /> {c.label}
            </span>
          </span>
        </div>
      ))}

      {/* centre card */}
      <div className="reveal absolute left-1/2 top-1/2 w-[58%] min-w-[250px] -translate-x-1/2 -translate-y-1/2" style={{ ["--d" as string]: "150ms" }}>
        <div className="card-soft !rounded-[30px] !bg-white/90 p-4">
          <div className="flex items-center justify-between">
            <span className="flex items-center gap-1.5 rounded-full bg-brand-50 px-2.5 py-1 text-[13px] font-medium text-brand-900">
              <Database className="h-3.5 w-3.5" /> Axiom ledger
            </span>
            <span className="rounded-full bg-brand-50 px-2.5 py-1 text-[13px] text-brand-500">Finance</span>
          </div>
          <div className="my-3 flex justify-center">
            <DotOrb className="w-[62%]" />
          </div>
          <div className="space-y-2.5 border-t border-brand-100 pt-3">
            {LEDGER.map((row, r) => (
              <div key={row.label} className="flex items-center justify-between gap-3">
                <span className={cn("text-[13px]", r === 0 ? "font-medium text-brand-900" : "text-brand-500")}>{row.label}</span>
                <span className="flex gap-[5px]">
                  {Array.from({ length: 10 }, (_, d) => {
                    const scan = (tick + r * 3) % 10 === d;
                    return (
                      <i key={d} className={cn("h-[5px] w-[5px] rounded-full transition-colors duration-500",
                        d < row.fill ? "bg-brand-600" : scan ? "bg-accent-500" : "bg-brand-200")} />
                    );
                  })}
                </span>
              </div>
            ))}
          </div>
          <div className="mt-3 flex items-center gap-2 border-t border-brand-100 pt-3 text-[13px] text-brand-500">
            <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-brand-400" /> Indexing invoices ·
            <span className="font-medium tabular-nums text-brand-900">{facts.toLocaleString()} facts</span>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ================================================================== workflow: say it, Axiom runs it */

const STEPS = [
  { title: "Read", detail: "Invoice 4471 · 8 line items" },
  { title: "Recompute", detail: "Totals and tax recalculated exactly" },
  { title: "Match", detail: "PO-7781 and GRN-1 compared" },
  { title: "Policy", detail: "Unit price is above the agreed rate" },
  { title: "Route", detail: "Sent to the finance controller" },
];

function StepDot({ state, last }: { state: "todo" | "doing" | "done"; last?: boolean }) {
  return (
    <span className={cn("relative z-10 flex h-[30px] w-[30px] shrink-0 items-center justify-center rounded-full border transition-all duration-500",
      state === "done" ? (last ? "border-brand-400 bg-white text-brand-700" : "border-brand-600 bg-brand-600 text-white")
        : state === "doing" ? "border-accent-400 bg-white" : "border-brand-200 bg-white")}>
      {state === "done" ? (last ? <Route className="h-3.5 w-3.5" /> : <Check className="h-3.5 w-3.5" strokeWidth={3} />)
        : state === "doing" ? <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-accent-500 border-t-transparent" /> : null}
    </span>
  );
}

export function WorkflowDemo() {
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  // 0: idle · 1: user message · 2: reply · 3..7: steps done · 8: routed to reviewer
  const step = useStepLoop(8, inView, 1000, 4200);
  const doneSteps = Math.max(0, step - 2);
  const routed = step >= 8;

  return (
    <div ref={ref} className="grid items-stretch gap-4 md:grid-cols-3">
      {/* request */}
      <div className="card-soft relative flex min-h-[520px] flex-col overflow-hidden !rounded-[28px] !bg-white">
        <div className="relative flex flex-1 items-center justify-center bg-gradient-to-b from-brand-50 to-white px-8 pt-6">
          <DotOrb className="w-[78%]" />
          <span className="absolute bottom-6 left-1/2 flex -translate-x-1/2 items-center gap-1.5 rounded-full bg-white px-3 py-1 text-[13px] text-brand-900 shadow-sm">
            <span className="h-1.5 w-1.5 rounded-full bg-brand-500" /> Axiom
          </span>
        </div>
        <div className="flex min-h-[170px] flex-col justify-end gap-2 p-4">
          <p className={cn("ml-auto max-w-[88%] rounded-2xl bg-brand-900 px-4 py-2.5 text-[14px] leading-snug text-white transition-all duration-500",
            step >= 1 ? "translate-y-0 opacity-100" : "translate-y-3 opacity-0")}>
            Check invoice 4471 from Globex against PO-7781.
          </p>
          <p className={cn("max-w-[80%] rounded-2xl bg-brand-50 px-4 py-2.5 text-[14px] leading-snug text-brand-700 transition-all duration-500",
            step >= 2 ? "translate-y-0 opacity-100" : "translate-y-3 opacity-0")}>
            On it. Reading the invoice now.
          </p>
        </div>
        <span className="absolute -right-[18px] top-1/2 z-20 hidden h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full bg-brand-600 text-white shadow-md md:flex">
          <ArrowRight className="h-4 w-4" />
        </span>
      </div>

      {/* steps */}
      <div className="card-soft relative flex flex-col !rounded-[28px] !bg-white p-5">
        <div className="flex items-center justify-between text-[14px]">
          <span className="flex items-center gap-2 font-medium text-brand-900"><Sparkles className="h-4 w-4" /> Axiom is checking</span>
          <span className="tabular-nums text-brand-400">{doneSteps}/5</span>
        </div>
        <ol className="relative mt-5 flex flex-1 flex-col justify-between gap-4">
          <span aria-hidden className="absolute bottom-4 left-[14.5px] top-4 w-px bg-brand-200" />
          {STEPS.map((s, i) => {
            const state = i < doneSteps ? "done" : i === doneSteps && step >= 2 && step < 8 ? "doing" : "todo";
            return (
              <li key={s.title} className="relative flex gap-3">
                <StepDot state={state} last={i === STEPS.length - 1} />
                <div className={cn("transition-opacity duration-500", state === "todo" ? "opacity-40" : "opacity-100")}>
                  <div className="text-[15px] font-medium text-brand-900">{s.title}</div>
                  <div className="text-[13px] leading-snug text-brand-500">{s.detail}</div>
                </div>
              </li>
            );
          })}
        </ol>
        <span className={cn("absolute -right-[18px] top-1/2 z-20 hidden h-9 w-9 -translate-y-1/2 items-center justify-center rounded-full border shadow-sm transition-colors duration-500 md:flex",
          routed ? "border-brand-600 bg-brand-600 text-white" : "border-brand-200 bg-white text-brand-400")}>
          <ArrowRight className="h-4 w-4" />
        </span>
      </div>

      {/* reviewer */}
      <div className="card-soft flex flex-col items-center !rounded-[28px] !bg-white p-5">
        <div className="relative mt-3">
          <span className="flex h-20 w-20 items-center justify-center rounded-full bg-gradient-to-br from-brand-200 to-brand-400 text-xl font-semibold text-white">MC</span>
          <span className="absolute bottom-0.5 right-0.5 h-4 w-4 rounded-full border-2 border-white bg-accent-500" />
        </div>
        <div className="mt-3 text-lg font-medium text-brand-900">Maya Chen</div>
        <div className="text-[14px] text-brand-500">Finance controller</div>
        <div className="mt-auto w-full pt-6">
          {routed ? (
            <div key="routed" className="rise rounded-2xl border border-brand-100 bg-white p-4 shadow-[0_14px_30px_-20px_rgba(22,22,22,0.4)]">
              <div className="flex items-center gap-2 text-[13px] font-medium text-accent-600">
                <span className="h-1.5 w-1.5 rounded-full bg-pink-500" /> Needs your approval
              </div>
              <div className="mt-2 text-[15px] font-medium text-brand-900">Globex Supplies · INV-4471</div>
              <div className="text-[13px] text-brand-500">$45.00 above PO-7781</div>
              <div className="mt-3 grid grid-cols-2 gap-2 text-[13px] font-medium">
                <span className="rounded-full bg-brand-900 py-2 text-center text-white">Hold</span>
                <span className="rounded-full border border-brand-200 py-2 text-center text-brand-700">Approve</span>
              </div>
            </div>
          ) : (
            <div className="rounded-2xl border border-dashed border-brand-200 py-6 text-center text-[14px] text-brand-400">
              Nothing needs you yet
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* ================================================================== checks panel */

const CHECK_TABS = ["Invoice", "Math", "Match", "Policy", "Report"];

export function ChecksPanel() {
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  const step = useStepLoop(5, inView, 1300, 3800); // number of completed tabs
  const lines = step >= 2 ? 8 : 0;
  const matched = step >= 3 ? 3 : 0;
  const rules = step >= 4 ? 12 : 0;

  return (
    <div ref={ref} className="card-soft overflow-hidden !rounded-[30px] !bg-[#fafaf8]">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-brand-100 px-5 py-4">
        <div className="text-[15px] text-brand-400">Audits / <span className="text-brand-900">Invoice 4471</span></div>
        <div className="flex items-center gap-3 text-[13px] text-brand-500">
          <span className="hidden h-1 w-16 overflow-hidden rounded-full bg-brand-100 sm:block">
            <span className="block h-full rounded-full bg-brand-600 transition-[width] duration-700" style={{ width: `${(step / 5) * 100}%` }} />
          </span>
          <span className="hidden sm:inline">Evidence</span>
          <span className={cn("flex items-center gap-1.5 rounded-full px-3 py-1 font-medium transition-colors duration-500",
            step >= 5 ? "bg-accent-50 text-accent-700" : "bg-brand-100 text-brand-600")}>
            <Target className="h-3.5 w-3.5" /> {step >= 5 ? "Report ready" : "Checking"}
          </span>
        </div>
      </div>

      {/* stepper */}
      <div className="flex items-center gap-2 overflow-x-auto border-b border-brand-100 px-5 py-3.5 text-[13px]">
        {CHECK_TABS.map((t, i) => {
          const done = i < step;
          const current = i === step;
          return (
            <div key={t} className="flex items-center gap-2">
              <span className={cn("flex h-5 w-5 items-center justify-center rounded-full border text-[11px] transition-all duration-500",
                done ? "border-accent-500 bg-accent-500 text-brand-950" : current ? "border-brand-700 text-brand-900" : "border-brand-300 text-brand-400")}>
                {done ? <Check className="h-3 w-3" strokeWidth={3} /> : i + 1}
              </span>
              <span className={cn("whitespace-nowrap transition-colors", done ? "font-medium text-accent-700" : current ? "font-medium text-brand-900" : "text-brand-400")}>{t}</span>
              {i < CHECK_TABS.length - 1 && (
                <span className="relative mx-1 h-px w-10 bg-brand-200 sm:w-16 lg:w-20">
                  <span className="absolute inset-y-0 left-0 bg-accent-500 transition-[width] duration-700" style={{ width: done ? "100%" : "0%" }} />
                </span>
              )}
            </div>
          );
        })}
      </div>

      <div className="relative grid min-h-[360px] gap-4 p-4 sm:grid-cols-2">
        <div className="pointer-events-none absolute left-1/2 top-[58%] w-[42%] max-w-[270px] -translate-x-1/2 -translate-y-1/2"><DotOrb className="w-full" /></div>
        <div className="relative z-10 self-start rounded-2xl border border-brand-100 bg-white p-4 shadow-sm">
          <div className="flex items-center justify-between text-[14px] font-medium text-brand-900">
            <span className="flex items-center gap-2"><Inbox className="h-4 w-4 text-brand-500" /> Invoice received</span>
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-accent-500 text-brand-950"><Check className="h-3 w-3" strokeWidth={3} /></span>
          </div>
          <div className="mt-3 rounded-xl border border-brand-100 px-3 py-2.5 text-[13px] leading-relaxed text-brand-700">
            Globex Supplies · INV-4471 · $285.00, due in 30 days
          </div>
        </div>
        <div className="relative z-10 min-h-[220px] rounded-2xl border border-brand-100 bg-white/80 p-4 backdrop-blur-md">
          <div className="flex items-center gap-2 text-[14px] font-medium text-brand-900"><LayoutDashboard className="h-4 w-4 text-brand-500" /> Findings</div>
          {step < 2 ? (
            <div className="typing mt-4 flex gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-brand-500" /><span className="h-1.5 w-1.5 rounded-full bg-brand-500" /><span className="h-1.5 w-1.5 rounded-full bg-brand-500" /></div>
          ) : (
            <ul className="mt-3 space-y-2 text-[13px]">
              {[
                ["Totals and tax recomputed", step >= 2, ""],
                ["Unit price $5.63 above PO", step >= 3, "bad"],
                ["Bank details unchanged", step >= 4, ""],
                ["$45.00 to recover", step >= 5, "good"],
              ].filter(([, show]) => show).map(([label, , tone]) => (
                <li key={label as string} className="rise flex items-center gap-2 rounded-lg bg-brand-50 px-3 py-2">
                  <span className={cn("h-1.5 w-1.5 rounded-full", tone === "bad" ? "bg-pink-500" : tone === "good" ? "bg-accent-500" : "bg-brand-400")} />
                  <span className="text-brand-700">{label as string}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-2 p-4 pt-0 md:grid-cols-4">
        {[
          ["Invoice", 1, "Globex · INV-4471", true],
          ["Lines", lines, "Recomputed", lines > 0],
          ["Documents", matched, "Matched", matched > 0],
          ["Rules", rules, "Policies applied", rules > 0],
        ].map(([label, value, hint, on]) => (
          <div key={label as string} className="rounded-2xl border border-brand-100 bg-white p-3.5">
            <div className="flex items-center gap-1.5 text-[13px] text-brand-500">
              <span className={cn("h-1.5 w-1.5 rounded-full transition-colors", on ? "bg-accent-500" : "bg-brand-300")} /> {label as string}
            </div>
            <div className="mt-1 text-2xl font-medium tabular-nums text-brand-900">{value as number}</div>
            <div className="text-[12px] text-brand-400">{hint as string}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ================================================================== portal mockup */

const SEGMENTS = [
  { label: "Overcharges", pct: 38 },
  { label: "Duplicates", pct: 24 },
  { label: "Tax errors", pct: 18 },
  { label: "Missing PO", pct: 12 },
  { label: "Fraud signals", pct: 8 },
];

const FUNNEL = [
  { n: 1, title: "Invoices received", value: 1396, by: 100, appr: 0, a: "Across email, upload and API", b: "97% went on · 44 duplicates removed" },
  { n: 2, title: "Read & recomputed", value: 1352, by: 94, appr: 3, a: "1,311 automatically · 41 with a person", b: "95% went on · 68 waiting for documents" },
  { n: 3, title: "Matched to PO & receipt", value: 1284, by: 88, appr: 4, a: "3,972 documents compared", b: "92% went on · 103 held for review" },
  { n: 4, title: "Approved & paid", value: 1181, by: 80, appr: 5, a: "Every approval on the record", b: "" },
];

function Donut({ run }: { run: boolean }) {
  const R = 120;
  const C = 2 * Math.PI * R;
  const gap = 4;
  const starts = SEGMENTS.map((_, i) => SEGMENTS.slice(0, i).reduce((a, s) => a + (s.pct / 100) * C, 0));
  return (
    <svg viewBox="0 0 300 300" className="h-full w-full -rotate-90">
      <circle cx="150" cy="150" r={R} fill="none" stroke="rgba(255,255,255,0.1)" strokeWidth="16" />
      {SEGMENTS.map((s, i) => {
        const len = (s.pct / 100) * C - gap;
        return (
          <circle key={s.label} cx="150" cy="150" r={R} fill="none" stroke="#c6f02b" strokeWidth="16"
            strokeDasharray={`${run ? len : 0} ${C}`} strokeDashoffset={-starts[i]}
            style={{ transition: `stroke-dasharray 1.1s var(--ease-out) ${i * 160}ms`, opacity: 1 - i * 0.14 }} />
        );
      })}
    </svg>
  );
}

export function PortalMock() {
  const [ref, inView] = useInView<HTMLDivElement>(0.25);
  const tasks = useCountUp(1284, inView);
  const lines = useCountUp(9972, inView);
  const pass = useCountUp(92, inView);
  const saved = useCountUp(214, inView);

  const NAV: [React.ElementType, string, number?, boolean?][] = [
    [LayoutDashboard, "Dashboard"], [Inbox, "Reviews", 12], [MessagesSquare, "Audits"], [Bot, "Policies"], [TrendingUp, "Insights", undefined, true],
  ];

  return (
    <div ref={ref} className="rounded-[34px] border border-black/[0.06] bg-white/70 p-3 shadow-[0_40px_100px_-50px_rgba(22,22,22,0.45)] backdrop-blur-xl">
      <div className="flex gap-1.5 px-3 pb-3 pt-1">
        {[0, 1, 2].map((d) => <span key={d} className="h-3 w-3 rounded-full bg-brand-200" />)}
      </div>
      <div className="flex overflow-hidden rounded-[24px] border border-brand-100 bg-white">
        {/* sidebar */}
        <aside className="hidden w-[230px] shrink-0 flex-col border-r border-brand-100 bg-brand-50/60 p-4 md:flex">
          <div className="flex items-start justify-between">
            <div>
              <div className="flex items-center gap-2 text-lg font-semibold text-brand-900"><LogoMark className="h-6 w-6" /> Axiom</div>
              <div className="mt-0.5 text-[10px] tracking-[0.25em] text-brand-400">DEMO WORKSPACE</div>
            </div>
            <PanelLeft className="h-4 w-4 text-brand-400" />
          </div>
          <nav className="mt-7 space-y-1 text-[14px]">
            {NAV.map(([Icon, label, badge, active]) => (
              <div key={label} className={cn("flex items-center gap-2.5 rounded-xl px-3 py-2",
                active ? "border border-brand-100 bg-white font-medium text-brand-900 shadow-sm" : "text-brand-600")}>
                <Icon className="h-4 w-4" strokeWidth={1.7} /> <span className="flex-1">{label}</span>
                {badge && <span className="rounded-full bg-accent-500 px-1.5 text-[11px] font-semibold text-brand-950">{badge}</span>}
              </div>
            ))}
            <div className="mt-3 flex items-center gap-2.5 border-t border-brand-100 px-3 pt-4 text-brand-500">
              <ChevronDown className="h-4 w-4" /> <span className="flex-1">More</span> <span className="text-[12px]">5</span>
            </div>
          </nav>
          <div className="mt-auto space-y-3 pt-10">
            <div className="flex items-center gap-2.5 px-3 text-[14px] text-brand-600"><Settings className="h-4 w-4" /> Settings</div>
            <div className="flex w-fit gap-1 rounded-xl border border-brand-100 bg-white p-1">
              {[Sun, Monitor, Moon].map((I, i) => (
                <span key={i} className={cn("rounded-lg p-1.5", i === 0 ? "bg-brand-100 text-brand-900" : "text-brand-400")}><I className="h-3.5 w-3.5" /></span>
              ))}
            </div>
          </div>
        </aside>

        {/* main */}
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between border-b border-brand-100 px-5 py-4 sm:px-7">
            <h3 className="text-xl font-medium text-brand-900">Insights</h3>
            <div className="flex items-center gap-3">
              <span className="flex items-center gap-1.5 rounded-full border border-brand-100 px-3 py-1.5 text-[13px] text-brand-800">
                <Hand className="h-3.5 w-3.5 text-accent-600" /> Approvals
                <span className="rounded-full bg-accent-500 px-1.5 text-[11px] font-semibold text-brand-950">12</span>
              </span>
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-900 text-[11px] font-semibold text-white">AA</span>
            </div>
          </div>

          <div className="px-5 py-5 sm:px-7">
            <div className="flex gap-6 border-b border-brand-100 text-[14px]">
              <span className="border-b-2 border-accent-500 pb-2.5 font-medium text-brand-900">Overview</span>
              <span className="pb-2.5 text-brand-400">Detailed insights</span>
            </div>

            <div className="mt-5 grid grid-cols-2 gap-3 xl:grid-cols-4">
              {[
                ["Invoices checked", tasks.toLocaleString(), "+18% on last month"],
                ["Lines recomputed", lines.toLocaleString(), "Across 6 currencies"],
                ["Passed with no issues", `${pass}%`, "With no one stepping in"],
                ["Time saved", `${saved} hrs`, "Against checking by hand"],
              ].map(([l, v, h]) => (
                <div key={l} className="rounded-2xl border border-brand-100 p-4">
                  <div className="text-[13px] text-brand-500">{l}</div>
                  <div className="mt-1 text-[26px] font-medium tabular-nums tracking-tight text-brand-900">{v}</div>
                  <div className="text-[12px] text-brand-400">{h}</div>
                </div>
              ))}
            </div>

            <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_1.05fr]">
              <div className="rounded-2xl border border-brand-100">
                <div className="border-b border-brand-100 p-4">
                  <div className="text-[15px] font-medium text-brand-900">From upload to paid</div>
                  <p className="mt-1 text-[13px] text-brand-500">How many invoices reached each step, and how many went on to the next.</p>
                  <div className="mt-3 flex gap-4 text-[12px] text-brand-600">
                    <span className="flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-accent-500" /> By Axiom</span>
                    <span className="flex items-center gap-1.5"><i className="h-2 w-2 rounded-full bg-brand-900" /> With approval</span>
                  </div>
                </div>
                <div className="space-y-4 p-4">
                  {FUNNEL.map((f, i) => (
                    <div key={f.n} className="flex gap-3">
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand-100 text-[11px] text-brand-600">{f.n}</span>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline justify-between gap-2 text-[14px]">
                          <span className="font-medium text-brand-900">{f.title}</span>
                          <span className="text-[12px] text-brand-500"><b className="font-semibold text-brand-900">{f.value.toLocaleString()}</b> invoices</span>
                        </div>
                        <div className="mt-1.5 flex h-1.5 overflow-hidden rounded-full bg-brand-100">
                          <span className="h-full bg-accent-500 transition-[width] duration-[1200ms] [transition-timing-function:var(--ease-out)]"
                            style={{ width: inView ? `${f.by - f.appr}%` : "0%", transitionDelay: `${i * 150}ms` }} />
                          <span className="h-full bg-brand-900 transition-[width] duration-[1200ms]"
                            style={{ width: inView ? `${f.appr}%` : "0%", transitionDelay: `${i * 150 + 300}ms` }} />
                        </div>
                        <div className="mt-1 text-[12px] text-brand-400">{f.a}</div>
                        {f.b && <div className="text-[12px] text-brand-500">{f.b}</div>}
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="relative min-h-[360px] overflow-hidden rounded-2xl bg-gradient-to-br from-[#2a2a27] via-[#161616] to-[#0b0b0b] p-4 text-white">
                <span className="relative z-10 inline-flex items-center gap-1.5 rounded-full bg-white/20 px-3 py-1 text-[12px] backdrop-blur">
                  <span className="pulse-dot h-1.5 w-1.5 rounded-full bg-white" /> Checking now
                </span>
                <div className="absolute left-1/2 top-1/2 aspect-square w-[78%] max-w-[330px] -translate-x-1/2 -translate-y-1/2">
                  <Donut run={inView} />
                  <div className="absolute left-1/2 top-1/2 w-[64%] -translate-x-1/2 -translate-y-1/2"><DotOrb tone="white" className="w-full" /></div>
                  <div className="absolute inset-0 flex flex-col items-center justify-center">
                    <div className="text-3xl font-medium tabular-nums">{Math.round(tasks * 0.08).toLocaleString()}</div>
                    <div className="text-[12px] text-white/80">findings this month</div>
                  </div>
                </div>
                <ul className="absolute bottom-4 right-4 z-10 space-y-1 rounded-xl border border-white/25 bg-white/15 px-3 py-2.5 text-[12px] backdrop-blur-md">
                  {SEGMENTS.map((s, i) => (
                    <li key={s.label} className="flex items-center gap-2">
                      <i className="h-2 w-2 rounded-full border border-accent-400" style={{ background: `rgba(198,240,43,${1 - i * 0.18})` }} />
                      {s.label} <span className="ml-auto pl-3 tabular-nums text-white/75">{s.pct}%</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

/* ================================================================== ask Axiom */

const PROMPTS = [
  { q: "Did Globex charge us more than the PO?", card: 0 },
  { q: "Have we paid this invoice before?", card: 1 },
  { q: "Is the VAT on invoice 5120 right?", card: 2 },
  { q: "Who changed the Initech bank account?", card: 3 },
];

const ANSWERS: { icon: React.ElementType; kicker: string; title: string; sub: string; tone: string }[] = [
  { icon: Receipt, kicker: "Overcharge", title: "$45.00 to recover", sub: "8 × $5.63 above PO-7781", tone: "accent" },
  { icon: ShieldCheck, kicker: "Duplicate", title: "Payment blocked", sub: "INV-4471 paid on 12 May", tone: "indigo" },
  { icon: Percent, kicker: "Tax", title: "VAT corrected", sub: "20% → 0% on line 3", tone: "emerald" },
  { icon: Landmark, kicker: "Bank change", title: "Held for review", sub: "Changed 2 days before due", tone: "amber" },
];

const INVOICES = [
  { kicker: "Steel & hardware", name: "Globex Supplies", amount: "$285.00", tag: "PO-7781" },
  { kicker: "Logistics", name: "Northwind Freight", amount: "$12,600.00", tag: "Due in 4 days" },
  { kicker: "Software", name: "Initech Cloud", amount: "$2,950.00", tag: "Annual plan" },
  { kicker: "Facilities", name: "Umbrella Services", amount: "$21,000.00", tag: "Last 30 days" },
];

const TONES: Record<string, string> = {
  accent: "border-accent-400 shadow-[0_20px_40px_-20px_rgba(140,180,0,0.45)]",
  indigo: "border-iris-300 shadow-[0_20px_40px_-20px_rgba(139,61,255,0.45)]",
  emerald: "border-accent-400 shadow-[0_20px_40px_-20px_rgba(140,180,0,0.45)]",
  amber: "border-amber-400 shadow-[0_20px_40px_-20px_rgba(245,158,11,0.5)]",
};

export function AskDemo() {
  const [ref, inView] = useInView<HTMLDivElement>(0.3);
  const [i, setI] = useState(0);
  const [chars, setChars] = useState(0);
  const current = PROMPTS[i];
  const typed = current.q.slice(0, chars);
  const done = chars >= current.q.length;

  // Type one character at a time, hold the answer, then move to the next prompt.
  useEffect(() => {
    if (!inView) return;
    const t = setTimeout(() => {
      if (!done) setChars((c) => c + 1);
      else { setChars(0); setI((v) => (v + 1) % PROMPTS.length); }
    }, done ? 2600 : 38);
    return () => clearTimeout(t);
  }, [chars, done, inView]);

  return (
    <div ref={ref} className="relative grid items-center gap-4 lg:grid-cols-[1fr_1.6fr_1fr]">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-1">
        {INVOICES.map((inv, k) => (
          <div key={inv.name} className={cn("rounded-3xl border-2 bg-white/85 p-4 backdrop-blur transition-all duration-700",
            k === current.card ? "border-accent-400 opacity-100 shadow-[0_20px_40px_-24px_rgba(140,180,0,0.45)]" : "border-transparent opacity-50")}>
            <div className="text-[12px] text-brand-400">{inv.kicker}</div>
            <div className="text-[15px] font-medium text-brand-900">{inv.name}</div>
            <div className="text-[15px] font-semibold text-brand-900">{inv.amount}</div>
            <span className="mt-2 inline-block rounded-full bg-brand-50 px-2 py-0.5 text-[11px] text-brand-500">{inv.tag}</span>
          </div>
        ))}
      </div>

      <div className="relative flex min-h-[420px] items-center justify-center">
        <div className="absolute left-1/2 top-1/2 w-[88%] max-w-[460px] -translate-x-1/2 -translate-y-1/2 opacity-90"><DotOrb tone="ember" className="w-full" /></div>
        <div className="relative z-10 w-full rounded-[26px] border border-white/70 bg-white/80 p-5 shadow-[0_30px_60px_-30px_rgba(22,22,22,0.45)] backdrop-blur-xl">
          <p className="min-h-[3.2em] text-[17px] text-brand-900 sm:text-lg">
            {typed}
            <span className={cn("ml-0.5 inline-block h-5 w-[2px] translate-y-1 bg-accent-500", done && "animate-pulse")} />
          </p>
          <div className="mt-4 flex items-center justify-between text-brand-600">
            <div className="flex gap-3"><Camera className="h-5 w-5" /><Mic className="h-5 w-5" /><Mail className="h-5 w-5" /></div>
            <span className={cn("flex h-9 w-9 items-center justify-center rounded-full transition-colors duration-300", done ? "bg-accent-500 text-brand-950" : "bg-brand-100 text-brand-500")}>
              <ArrowUp className="h-4 w-4" />
            </span>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-1">
        {ANSWERS.map((a, k) => {
          const on = k === current.card && done;
          return (
            <div key={a.kicker} className={cn("rounded-3xl border-2 bg-white/85 p-4 backdrop-blur transition-all duration-700",
              on ? cn("opacity-100", TONES[a.tone]) : "border-transparent opacity-50")}>
              <a.icon className="h-5 w-5 text-brand-500" />
              <div className="mt-2 text-[12px] text-brand-400">{a.kicker}</div>
              <div className="text-[15px] font-semibold text-brand-900">{a.title}</div>
              <div className="text-[12px] text-brand-500">{a.sub}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
