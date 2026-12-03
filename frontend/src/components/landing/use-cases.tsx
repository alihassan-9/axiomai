"use client";

import { useEffect, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { cn } from "@/lib/utils";
import { DotOrb } from "./motion";
import { USE_CASES, type Feature } from "./data";

function FeatureCard({ f, i }: { f: Feature; i: number }) {
  return (
    <div className="uc-in flex w-[300px] shrink-0 flex-col rounded-[28px] border border-white/80 bg-white/70 p-3 backdrop-blur-xl sm:w-[400px]"
      style={{ animationDelay: `${120 + i * 110}ms` }}>
      <div className="flex min-h-[230px] flex-col justify-center gap-2 rounded-[20px] bg-white/80 p-4">
        {f.kind === "list" ? (
          <>
            <div className="flex items-center gap-2 rounded-full border border-brand-200 bg-white px-4 py-2.5 text-[14px] text-brand-800">
              <Search className="h-4 w-4 text-brand-400" /> {f.query}
            </div>
            {f.rows.map(([k, v, tone], r) => (
              <div key={k} className="flex items-center gap-3 rounded-xl border border-brand-100 bg-white px-3 py-2.5 text-[14px]">
                <span className="h-6 w-6 shrink-0 rounded-md bg-gradient-to-br from-[#e1f794] to-[#b9e61c]" style={{ opacity: 1 - r * 0.22 }} />
                <span className="flex-1 truncate text-brand-800">{k}</span>
                <span className={cn("tabular-nums", tone === "bad" ? "text-pink-600" : tone === "good" ? "font-medium text-accent-700" : "text-brand-500")}>{v}</span>
              </div>
            ))}
          </>
        ) : (
          <>
            <p className="ml-auto max-w-[85%] rounded-full bg-brand-900 px-4 py-2 text-[14px] text-white">{f.query}</p>
            <p className="max-w-[92%] rounded-2xl border border-brand-100 bg-white px-4 py-3 text-[14px] leading-snug text-brand-800">{f.rows[0][0]}</p>
          </>
        )}
      </div>
      <div className="flex items-start gap-3 px-2 pb-2 pt-4">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent-500 text-brand-950 shadow-sm">
          <f.icon className="h-[18px] w-[18px]" />
        </span>
        <p className="text-[16px] leading-snug text-brand-900">{f.caption}</p>
      </div>
    </div>
  );
}

export function UseCaseCarousel() {
  const [i, setI] = useState(0);
  const uc = USE_CASES[i];
  const total = USE_CASES.length;

  useEffect(() => {
    const onOpen = (e: Event) => setI((e as CustomEvent<number>).detail);
    window.addEventListener("axiom:usecase", onOpen);
    return () => window.removeEventListener("axiom:usecase", onOpen);
  }, []);

  const go = (d: number) => setI((v) => (v + d + total) % total);

  return (
    <div className="relative">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-stretch">
        {/* summary card */}
        <div key={`s-${i}`} className="uc-in card-soft flex w-full shrink-0 flex-col !rounded-[32px] !bg-[#f8fde8]/90 p-7 sm:p-8 lg:w-[480px]">
          <div className="flex items-start justify-between">
            <span className="text-2xl font-semibold tracking-tight text-brand-900">{uc.name}</span>
            <span className="pt-1 text-[15px] tabular-nums text-brand-500">{String(i + 1).padStart(2, "0")} / {String(total).padStart(2, "0")}</span>
          </div>
          <h3 className="mt-5 text-[2.1rem] font-light leading-[1.08] tracking-[-0.03em] text-brand-900 sm:text-[2.6rem]">{uc.title}</h3>
          <DotOrb tone="ember" className="mx-auto my-7 w-24" />
          <p className="text-[16px] leading-relaxed text-brand-600">{uc.body}</p>
          <span className="mt-6 h-8 w-px bg-accent-400" />
          <div className="mt-4 text-[13px] font-medium tracking-[0.2em] text-brand-900">OUTCOME</div>
          <p className="mt-2 text-[15px] leading-relaxed text-brand-600">{uc.outcome}</p>
        </div>

        {/* feature cards */}
        <div key={`f-${i}`} className="flex snap-x gap-4 overflow-x-auto pb-2 [scrollbar-width:none] lg:items-end">
          {uc.features.map((f, k) => <FeatureCard key={f.caption} f={f} i={k} />)}
        </div>
      </div>

      <div className="mt-8 flex items-center justify-center gap-5">
        <button type="button" onClick={() => go(-1)} aria-label="Previous use case"
          className="flex h-11 w-11 items-center justify-center rounded-full border border-brand-200 bg-white text-brand-700 transition-all duration-300 hover:-translate-x-0.5 hover:border-brand-300">
          <ChevronLeft className="h-5 w-5" />
        </button>
        <div className="flex gap-2">
          {USE_CASES.map((u, k) => (
            <button key={u.name} type="button" onClick={() => setI(k)} aria-label={`Show ${u.name}`} aria-current={k === i}
              className={cn("h-2 rounded-full transition-all duration-500", k === i ? "w-8 bg-accent-500" : "w-2 bg-brand-300 hover:bg-brand-400")} />
          ))}
        </div>
        <button type="button" onClick={() => go(1)} aria-label="Next use case"
          className="flex h-11 w-11 items-center justify-center rounded-full border border-brand-200 bg-white text-brand-700 transition-all duration-300 hover:translate-x-0.5 hover:border-brand-300">
          <ChevronRight className="h-5 w-5" />
        </button>
      </div>
    </div>
  );
}
