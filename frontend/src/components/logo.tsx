import { cn } from "@/lib/utils";

/** The Axiom mark: white on ink, its lower block in cobalt. Shared with app/icon.svg. */
export const MARK_PATH =
  "M401 396H1531V1282H1290V793H1245C1245 970 1110 1106 945 1106H642V1282H401V861H810C920 861 1003 770 1003 680V636H401Z";

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 1919 1919" className={className} role="img" aria-label="Axiom AI">
      <rect width="1919" height="1919" rx="420" fill="var(--color-brand-900)" />
      <path d={MARK_PATH} fill="#ffffff" />
      <rect x="642" y="1282" width="648" height="270" fill="var(--color-accent-400)" />
    </svg>
  );
}

/**
 * Axiom AI logo: the mark followed by the "Axiom AI" wordmark. `size` sets the mark's
 * dimensions; `dark` switches the text to white for dark backgrounds;
 * `showText={false}` renders the mark alone. (`priority` is accepted for callers
 * written for the earlier image logo; an inline SVG needs no preloading.)
 */
export function Logo({
  size = "h-9 w-9", showText = true, dark = false, className,
}: {
  size?: string; showText?: boolean; dark?: boolean; priority?: boolean; className?: string;
}) {
  return (
    <span className={cn("inline-flex items-center gap-2.5", className)}>
      <LogoMark className={cn("shrink-0", size)} />
      {showText && (
        <span className={cn("whitespace-nowrap text-xl font-semibold tracking-[-0.03em]", dark ? "text-white" : "text-brand-900")}>
          Axiom <span className={cn("font-normal", dark ? "text-white/60" : "text-brand-400")}>AI</span>
        </span>
      )}
    </span>
  );
}
