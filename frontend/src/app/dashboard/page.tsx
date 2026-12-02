"use client";

import Link from "next/link";
import { useEffect, useId, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowRight, ArrowUpRight, Banknote, BarChart3, CalendarDays, ChevronRight, ClipboardCheck, FileCheck2, ShieldCheck, Upload,
} from "lucide-react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";
import { useAuth } from "@/stores/auth";
import type { Audit, Review, Summary, TrendPoint } from "@/lib/types";
import { cn, formatMoney } from "@/lib/utils";
import { AppShell } from "@/components/app-shell";
import { RecoveryFunnel, SampleDataCard } from "@/components/recovery";
import { Card, EmptyState, StatusBadge } from "@/components/ui";

/** Eased count-up to `target`; re-runs when the target changes. */
function useCountUp(target: number, duration = 900): number {
  const [value, setValue] = useState(0);
  useEffect(() => {
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / duration);
      setValue(target * (1 - Math.pow(1 - p, 3)));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, duration]);
  return value;
}

/** Change between the first and second half of a series, in percent. */
function periodDelta(values: number[]): number | null {
  if (values.length < 4) return null;
  const mid = Math.floor(values.length / 2);
  const prev = values.slice(0, mid).reduce((a, b) => a + b, 0);
  const cur = values.slice(mid).reduce((a, b) => a + b, 0);
  if (prev === 0) return cur > 0 ? 100 : null;
  return ((cur - prev) / prev) * 100;
}

const shortDate = (d: string) => new Date(d).toLocaleDateString("en-US", { month: "short", day: "numeric" });

function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

const TOOLTIP = { borderRadius: 12, border: "1px solid #e2e2de", fontSize: 13, boxShadow: "0 10px 30px rgba(22,22,22,0.12)" };

export default function DashboardPage() {
  const user = useAuth((st) => st.user);
  const summary = useQuery({
    queryKey: ["summary"],
    queryFn: async () => (await api.get<Summary>("/reports/summary")).data,
    refetchInterval: 20000,
  });
  const trends = useQuery({
    queryKey: ["trends"],
    queryFn: async () => (await api.get<TrendPoint[]>("/reports/trends?days=30")).data,
    refetchInterval: 20000,
  });
  const audits = useQuery({
    queryKey: ["audits", "recent"],
    queryFn: async () => (await api.get<{ items: Audit[] }>("/audit?page=1&page_size=6")).data.items,
    refetchInterval: 20000,
  });
  const reviews = useQuery({
    queryKey: ["reviews", "pending"],
    queryFn: async () => (await api.get<Review[]>("/reviews?status_filter=pending")).data,
    refetchInterval: 20000,
  });

  const s = summary.data;
  const t = useMemo(() => trends.data ?? [], [trends.data]);
  const recent = audits.data ?? [];
  const pending = reviews.data ?? [];

  const savingsCurve = useMemo(() => {
    const byDate = new Map(t.map((p) => [p.date.slice(0, 10), p.savings]));
    const days = Array.from({ length: 30 }, (_, i) => {
      const d = new Date();
      d.setDate(d.getDate() - (29 - i));
      return d.toISOString().slice(0, 10);
    });
    return days.reduce<{ date: string; saved: number }[]>((acc, key) => {
      const prev = acc.length ? acc[acc.length - 1].saved : 0;
      return [...acc, { date: key, saved: prev + (byDate.get(key) ?? 0) }];
    }, []);
  }, [t]);
  const last7 = useMemo(() => {
    const byDate = new Map(t.map((p) => [p.date.slice(0, 10), p]));
    return Array.from({ length: 7 }, (_, i) => {
      const d = new Date();
      d.setDate(d.getDate() - (6 - i));
      const pt = byDate.get(d.toISOString().slice(0, 10));
      return { day: d.toLocaleDateString("en-US", { weekday: "short" }), checked: pt?.audits ?? 0, issues: pt?.violations ?? 0 };
    });
  }, [t]);

  // One point per day for the last 30 days, for the KPI sparklines.
  const daily = useMemo(() => {
    const byDate = new Map(t.map((p) => [p.date.slice(0, 10), p]));
    return Array.from({ length: 30 }, (_, i) => {
      const d = new Date();
      d.setDate(d.getDate() - (29 - i));
      const pt = byDate.get(d.toISOString().slice(0, 10));
      return { savings: pt?.savings ?? 0, audits: pt?.audits ?? 0, violations: pt?.violations ?? 0 };
    });
  }, [t]);

  const saved = useCountUp(s?.total_savings ?? 0);
  const checked = Math.round(useCountUp(s?.total_audits ?? 0));
  const issues = Math.round(useCountUp(s?.total_violations ?? 0));
  const firstName = (user?.full_name || "").split(" ")[0];

  const today = new Date().toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });

  return (
    <AppShell>
      {/* Header */}
      <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="inline-flex items-center gap-2 rounded-full border border-brand-200 bg-white px-3 py-1 text-xs font-medium text-brand-600">
            <CalendarDays className="h-3.5 w-3.5" /> {today}
          </span>
          <h1 className="mt-4 text-4xl font-medium tracking-[-0.035em] text-brand-950 sm:text-[2.75rem]">
            {greeting()}{firstName ? `, ${firstName}` : ""}
          </h1>
          <p className="mt-2 text-[15px] text-brand-500">
            {pending.length
              ? `${pending.length} invoice${pending.length === 1 ? "" : "s"} waiting for your review.`
              : "You're all caught up. Here's what Axiom found this month."}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link href="/reports"
            className="inline-flex items-center gap-2 rounded-full border border-brand-200 bg-white px-5 py-2.5 text-sm font-medium text-brand-900 transition-colors hover:border-brand-300 hover:bg-brand-50">
            <BarChart3 className="h-4 w-4" /> Reports
          </Link>
          <Link href="/upload" className="btn-ember px-5 py-2.5 text-sm">
            <Upload className="h-4 w-4" /> Upload invoices
          </Link>
        </div>
      </div>

      <SampleDataCard summary={s} />

      {/* KPIs */}
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Kpi dark icon={Banknote} label="Overcharges found" value={formatMoney(saved)}
          delta={periodDelta(t.map((p) => p.savings))}
          hint={s?.recovered_amount ? `${formatMoney(s.recovered_amount)} recovered so far` : "Record recoveries on each audit"}
          spark={savingsCurve.map((p) => p.saved)} color="#c6f02b" />
        <Kpi icon={FileCheck2} label="Invoices checked" value={String(checked)}
          delta={periodDelta(t.map((p) => p.audits))} hint={s ? `${s.completed_audits} completed` : " "}
          spark={daily.map((p) => p.audits)} color="#8b3dff" />
        <Kpi icon={AlertTriangle} label="Issues found" value={String(issues)}
          delta={periodDelta(t.map((p) => p.violations))} invert hint="Lower is better"
          spark={daily.map((p) => p.violations)} color="#ff4f9a" />
        <ComplianceKpi score={s?.compliance_score ?? 0} />
      </div>

      <RecoveryFunnel summary={s} />

      {/* Savings and review queue */}
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="p-6 xl:col-span-2">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-base font-semibold text-brand-950">Savings over time</h2>
              <div className="mt-2 flex items-baseline gap-3">
                <span className="text-3xl font-medium tabular-nums tracking-tight text-brand-950">{formatMoney(s?.total_savings ?? 0)}</span>
                <span className="text-sm text-brand-500">
                  {s && s.completed_audits ? `${formatMoney(s.total_savings / s.completed_audits)} per invoice` : "No completed audits yet"}
                </span>
              </div>
            </div>
            <span className="rounded-full bg-brand-100 px-3 py-1.5 text-xs font-medium text-brand-700">Last 30 days</span>
          </div>
          <div className="mt-6 h-64">
            {t.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={savingsCurve} margin={{ top: 6, right: 4, left: 4, bottom: 0 }}>
                  <defs>
                    <linearGradient id="savedFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#8b3dff" stopOpacity={0.25} />
                      <stop offset="100%" stopColor="#8b3dff" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid vertical={false} stroke="#eeeeeb" strokeDasharray="4 6" />
                  <XAxis dataKey="date" tickFormatter={(d) => new Date(d).toLocaleDateString("en-US", { month: "short", day: "numeric" })}
                    tick={{ fontSize: 12, fill: "#72726c" }} axisLine={false} tickLine={false} minTickGap={36} />
                  <YAxis hide />
                  <Tooltip formatter={(v) => [formatMoney(Number(v)), "Saved"]}
                    labelFormatter={(d) => new Date(String(d)).toLocaleDateString("en-US", { month: "long", day: "numeric" })}
                    contentStyle={TOOLTIP} cursor={{ stroke: "#161616", strokeDasharray: "3 4" }} />
                  <Area type="monotone" dataKey="saved" stroke="#8b3dff" strokeWidth={2.5} fill="url(#savedFill)"
                    activeDot={{ r: 5, fill: "#c6f02b", stroke: "#161616", strokeWidth: 2 }} />
                </AreaChart>
              </ResponsiveContainer>
            ) : <EmptyState title="No savings yet" hint="Savings appear here after your first audits." />}
          </div>
        </Card>

        <Card className="flex flex-col overflow-hidden">
          <div className="flex items-center justify-between px-6 py-5">
            <div>
              <h2 className="text-base font-semibold text-brand-950">Needs your review</h2>
              <p className="mt-0.5 text-sm text-brand-500">Highest risk first</p>
            </div>
            <span className="flex h-8 min-w-8 items-center justify-center rounded-full bg-accent-500 px-2.5 text-sm font-semibold text-brand-950">
              {pending.length}
            </span>
          </div>
          <div className="flex-1 space-y-1.5 px-3">
            {pending.slice(0, 5).map((r) => (
              <Link key={r.id} href={`/audit/${r.audit_id}`}
                className="flex items-center gap-3 rounded-2xl px-3 py-3 transition-colors hover:bg-brand-50">
                <span className={cn("flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                  r.risk_score >= 60 ? "bg-pink-50 text-pink-600" : r.risk_score >= 25 ? "bg-amber-50 text-amber-700" : "bg-brand-100 text-brand-600")}>
                  {(r.vendor || "?").slice(0, 1).toUpperCase()}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm font-medium text-brand-950">{r.vendor || "Unknown vendor"}</div>
                  <div className="truncate text-xs text-brand-500">{r.invoice_number || "No invoice number"}</div>
                </div>
                <div className="text-right text-sm font-medium tabular-nums text-brand-950">
                  {r.grand_total != null ? formatMoney(r.grand_total, r.currency) : ""}
                </div>
              </Link>
            ))}
            {!pending.length && (
              <div className="flex flex-col items-center px-6 py-12 text-center">
                <span className="flex h-11 w-11 items-center justify-center rounded-full bg-accent-500 text-brand-950">
                  <ClipboardCheck className="h-5 w-5" />
                </span>
                <p className="mt-3 text-sm font-medium text-brand-950">Nothing waiting</p>
                <p className="mt-1 text-sm text-brand-500">Invoices that need a decision appear here.</p>
              </div>
            )}
          </div>
          <Link href="/reviews"
            className="m-3 flex items-center justify-center gap-1 rounded-full bg-brand-950 py-3 text-sm font-medium text-white transition-colors hover:bg-brand-800">
            Open review queue <ChevronRight className="h-4 w-4" />
          </Link>
        </Card>
      </div>

      {/* Recent audits and weekly volume */}
      <div className="mt-4 grid gap-4 xl:grid-cols-3">
        <Card className="overflow-hidden xl:col-span-2">
          <div className="flex items-center justify-between px-6 py-5">
            <h2 className="text-base font-semibold text-brand-950">Recent audits</h2>
            <Link href="/audits" className="inline-flex items-center gap-1 rounded-full px-3 py-1.5 text-sm font-medium text-brand-700 transition-colors hover:bg-brand-100 hover:text-brand-950">
              View all <ArrowRight className="h-4 w-4" />
            </Link>
          </div>
          {recent.length ? (
            <div className="px-3 pb-3">
              <div className="hidden grid-cols-[minmax(0,1fr)_7rem_7rem_6rem] gap-4 px-3 pb-2 text-xs font-medium uppercase tracking-wider text-brand-400 sm:grid">
                <span>Invoice</span><span>Date</span><span>Status</span><span className="text-right">Saved</span>
              </div>
              {recent.map((a) => (
                <Link key={a.id} href={`/audit/${a.id}`} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-4 rounded-2xl px-3 py-3 transition-colors hover:bg-brand-50 sm:grid-cols-[minmax(0,1fr)_7rem_7rem_6rem]">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-brand-950">{a.findings_json?.invoice?.vendor || "Invoice"}</div>
                    <div className="truncate text-xs text-brand-500">{a.findings_json?.invoice?.invoice_number || shortDate(a.created_at)}</div>
                  </div>
                  <div className="hidden text-sm text-brand-500 sm:block">{shortDate(a.created_at)}</div>
                  <div className="hidden sm:block"><StatusBadge status={a.status} /></div>
                  <div className="text-right">
                    {a.savings_amount > 0
                      ? <span className="rounded-full bg-accent-100 px-2.5 py-1 text-xs font-semibold tabular-nums text-accent-700">+{formatMoney(a.savings_amount)}</span>
                      : <span className="text-sm text-brand-400">None</span>}
                  </div>
                </Link>
              ))}
            </div>
          ) : (
            <EmptyState title="No audits yet" hint="Upload an invoice and Axiom checks it in seconds." />
          )}
        </Card>

        <Card className="p-6">
          <h2 className="text-base font-semibold text-brand-950">This week</h2>
          <p className="mt-0.5 text-sm text-brand-500">Invoices checked and issues found</p>
          <div className="mt-6 h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={last7} barCategoryGap="28%" barGap={4}>
                <XAxis dataKey="day" tick={{ fontSize: 12, fill: "#72726c" }} axisLine={false} tickLine={false} />
                <YAxis hide allowDecimals={false} />
                <Tooltip cursor={{ fill: "rgba(22,22,22,0.04)", radius: 10 }} contentStyle={TOOLTIP} />
                <Bar dataKey="checked" name="Checked" fill="#8b3dff" radius={[99, 99, 99, 99]} maxBarSize={14} />
                <Bar dataKey="issues" name="Issues" fill="#ff4f9a" radius={[99, 99, 99, 99]} maxBarSize={14} />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="mt-3 flex gap-4 text-sm text-brand-600">
            <span className="flex items-center gap-2"><i className="h-2.5 w-2.5 rounded-full bg-iris-500" /> Checked</span>
            <span className="flex items-center gap-2"><i className="h-2.5 w-2.5 rounded-full bg-pink-500" /> Issues</span>
          </div>
        </Card>
      </div>
    </AppShell>
  );
}

/** Tiny trend line under each KPI. */
function Spark({ data, color }: { data: number[]; color: string }) {
  const id = useId().replace(/:/g, "");
  if (!data.some((v) => v > 0)) return <div className="h-12" />;
  return (
    <div className="h-12">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data.map((v, i) => ({ i, v }))} margin={{ top: 4, right: 0, left: 0, bottom: 0 }}>
          <defs>
            <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.3} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          <Area type="monotone" dataKey="v" stroke={color} strokeWidth={2} fill={`url(#${id})`} isAnimationActive={false} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}

function Kpi({ icon: Icon, label, value, hint, delta = null, invert = false, dark = false, spark, color }: {
  icon: React.ElementType; label: string; value: string; hint: string;
  delta?: number | null; invert?: boolean; dark?: boolean; spark: number[]; color: string;
}) {
  const good = delta === null ? true : invert ? delta <= 0 : delta >= 0;
  return (
    <Card className={cn("flex flex-col p-5", dark && "border-transparent bg-brand-950 text-white shadow-[0_24px_50px_-28px_rgba(0,0,0,0.6)]")}>
      <div className="flex items-center justify-between">
        <span className={cn("flex items-center gap-2 text-sm font-medium", dark ? "text-white/70" : "text-brand-500")}>
          <span className={cn("flex h-8 w-8 items-center justify-center rounded-full", dark ? "bg-accent-500 text-brand-950" : "bg-brand-100 text-brand-800")}>
            <Icon className="h-4 w-4" />
          </span>
          {label}
        </span>
        {delta !== null && (
          <span className={cn("inline-flex items-center gap-0.5 rounded-full px-2 py-0.5 text-xs font-semibold",
            good ? (dark ? "bg-accent-500 text-brand-950" : "bg-accent-100 text-accent-700")
              : (dark ? "bg-pink-500/20 text-pink-300" : "bg-pink-50 text-pink-600"))}>
            <ArrowUpRight className={cn("h-3.5 w-3.5", delta < 0 && "rotate-90")} />{Math.abs(delta).toFixed(0)}%
          </span>
        )}
      </div>
      <div className={cn("mt-4 text-3xl font-medium tabular-nums tracking-tight", dark && "text-accent-400")}>{value}</div>
      <div className={cn("mt-1 text-sm", dark ? "text-white/60" : "text-brand-500")}>{hint}</div>
      <div className="mt-auto pt-3"><Spark data={spark} color={color} /></div>
    </Card>
  );
}

/** Compliance as a row of capsules that fill up to the score. */
function ComplianceKpi({ score }: { score: number }) {
  const shown = Math.round(useCountUp(score));
  const filled = Math.round((Math.min(score, 100) / 100) * 20);
  const ok = score >= 90;
  return (
    <Card className="flex flex-col p-5">
      <div className="flex items-center justify-between">
        <span className="flex items-center gap-2 text-sm font-medium text-brand-500">
          <span className="flex h-8 w-8 items-center justify-center rounded-full bg-brand-100 text-brand-800"><ShieldCheck className="h-4 w-4" /></span>
          Compliance
        </span>
        <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", ok ? "bg-accent-100 text-accent-700" : "bg-amber-50 text-amber-700")}>
          {ok ? "On target" : "Below 90%"}
        </span>
      </div>
      <div className="mt-4 text-3xl font-medium tabular-nums tracking-tight text-brand-950">{shown}%</div>
      <div className="mt-1 text-sm text-brand-500">Target is 90%</div>
      <div className="mt-auto flex h-12 items-end gap-[3px] pt-3" aria-hidden>
        {Array.from({ length: 20 }, (_, i) => (
          <span key={i}
            className={cn("flex-1 rounded-full transition-colors duration-700", i < filled ? "bg-accent-500" : "bg-brand-100")}
            style={{ height: "100%", transitionDelay: `${i * 30}ms` }} />
        ))}
      </div>
    </Card>
  );
}
