"use client";

import { useEffect, useRef, useState } from "react";

/** Adds `is-in` to every `.reveal` element as it enters the viewport (once). */
export function RevealRoot() {
  useEffect(() => {
    const els = Array.from(document.querySelectorAll<HTMLElement>(".reveal:not(.is-in)"));
    if (!("IntersectionObserver" in window)) {
      els.forEach((el) => el.classList.add("is-in"));
      return;
    }
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (e.isIntersecting) {
          e.target.classList.add("is-in");
          io.unobserve(e.target);
        }
      }
    }, { rootMargin: "0px 0px -10% 0px", threshold: 0.12 });
    els.forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);
  return null;
}

/** True while the element is at least `threshold` visible. */
export function useInView<T extends HTMLElement>(threshold = 0.35) {
  const ref = useRef<T>(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { threshold });
    io.observe(el);
    return () => io.disconnect();
  }, [threshold]);
  return [ref, inView] as const;
}

/** Eased count-up that starts when `run` becomes true. */
export function useCountUp(target: number, run: boolean, duration = 1400) {
  const [value, setValue] = useState(0);
  useEffect(() => {
    if (!run) return;
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      const p = Math.min(1, (now - start) / duration);
      setValue(Math.round(target * (1 - Math.pow(1 - p, 3))));
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, run, duration]);
  return value;
}

/**
 * A looping step counter: 0..steps, advancing every `interval` ms while `run` is true,
 * holding on the last step for `hold` ms before starting again.
 */
export function useStepLoop(steps: number, run: boolean, interval = 1100, hold = 3200) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    if (!run) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      if (step === steps) return;
      const t = setTimeout(() => setStep(steps), 0);
      return () => clearTimeout(t);
    }
    const t = setTimeout(() => setStep((s) => (s >= steps ? 0 : s + 1)), step >= steps ? hold : step === 0 ? 600 : interval);
    return () => clearTimeout(t);
  }, [step, steps, run, interval, hold]);
  return step;
}

/** Dot-matrix disc: the flat, clean stand-in for the 3D orb. */
export function DotOrb({ className = "", tone = "ink" }: { className?: string; tone?: "ink" | "ember" | "white" }) {
  const dot = tone === "ember" ? "rgba(22,22,22,0.55)" : tone === "white" ? "rgba(255,255,255,0.75)" : "rgba(85,85,79,0.55)";
  const glow = tone === "ember"
    ? "radial-gradient(circle at 35% 30%, #f4fdd0 0%, #d6f65c 45%, #b4df12 100%)"
    : tone === "white"
      ? "radial-gradient(circle at 35% 30%, rgba(255,255,255,0.45) 0%, rgba(255,255,255,0.08) 70%)"
      : "radial-gradient(circle at 35% 30%, #ffffff 0%, #efefec 55%, #e2e2de 100%)";
  return (
    <div aria-hidden className={`relative aspect-square overflow-hidden rounded-full ${className}`} style={{ background: glow,
      boxShadow: tone === "ember" ? "0 30px 60px -25px rgba(140,180,0,0.6)" : "inset 0 -12px 30px rgba(22,22,22,0.06), 0 30px 60px -35px rgba(22,22,22,0.35)" }}>
      <div className="spin-slow absolute inset-0 rounded-full"
        style={{
          backgroundImage: `radial-gradient(circle, ${dot} 1.2px, transparent 1.7px)`,
          backgroundSize: "11px 11px",
          WebkitMaskImage: "radial-gradient(circle at 40% 35%, #000 25%, transparent 72%)",
          maskImage: "radial-gradient(circle at 40% 35%, #000 25%, transparent 72%)",
        }} />
    </div>
  );
}
