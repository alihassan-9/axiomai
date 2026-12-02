"use client";

import { useEffect, useRef } from "react";

/**
 * Layered dot backdrop with depth: a perspective floor of fine dots receding to a horizon,
 * a nearer layer of larger dots that drifts against the scroll (parallax), and a soft lime glow.
 * Place inside a `relative` container; it fills it and ignores pointer events.
 */
export function DotDepth({ dark = false, glow = "right", speed = 0.12 }: {
  dark?: boolean; glow?: "left" | "right" | "center" | "none"; speed?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let raf = 0;
    const update = () => {
      raf = 0;
      const r = el.getBoundingClientRect();
      // 0 when the block is centred in the viewport; the near layer moves opposite to the scroll.
      const offset = r.top + r.height / 2 - window.innerHeight / 2;
      el.style.setProperty("--py", `${(-offset * speed).toFixed(1)}px`);
    };
    const onScroll = () => { if (!raf) raf = requestAnimationFrame(update); };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [speed]);

  const pos = glow === "left" ? "-left-[12%] top-[8%]" : glow === "center" ? "left-1/2 top-[12%] -translate-x-1/2" : "-right-[10%] -top-[6%]";
  return (
    <div ref={ref} aria-hidden className={`depth ${dark ? "depth-dark" : ""}`}>
      {glow !== "none" && <div className={`depth-glow ${pos}`} />}
      <div className="depth-near" />
      <div className="depth-floor" />
    </div>
  );
}
