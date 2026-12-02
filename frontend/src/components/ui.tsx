"use client";

// Minimal component kit (button, card, input, badge, spinner, table) in the Axiom style.
import * as React from "react";
import { cn, SEVERITY_STYLES } from "@/lib/utils";

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  className, variant = "primary", disabled, ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant }) {
  const variants: Record<ButtonVariant, string> = {
    primary: "btn-ember",
    secondary: "bg-white text-brand-900 border border-brand-200 shadow-[0_1px_2px_rgba(22,22,22,0.05)] hover:border-brand-300 hover:bg-brand-50",
    ghost: "text-brand-600 hover:bg-brand-100 hover:text-brand-900",
    danger: "bg-red-600 text-white shadow-sm hover:bg-red-700",
  };
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-full px-5 py-2.5 text-sm font-medium",
        "transition-all duration-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-400 focus-visible:ring-offset-2",
        "active:scale-[0.98] disabled:pointer-events-none disabled:opacity-50",
        variants[variant], className,
      )}
      disabled={disabled}
      {...props}
    />
  );
}

export function Card({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={cn(
      "rounded-[22px] border border-black/[0.06] bg-white",
      "shadow-[0_1px_2px_rgba(22,22,22,0.04),0_18px_44px_-30px_rgba(22,22,22,0.3)]",
      className,
    )} {...props} />
  );
}

export function CardHeader({ title, subtitle, action, icon: Icon }: {
  title: string; subtitle?: string; action?: React.ReactNode; icon?: React.ElementType;
}) {
  return (
    <div className="flex items-start justify-between gap-4 border-b border-brand-100 px-6 py-5">
      <div className="flex items-start gap-3">
        {Icon && (
          <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-accent-50 text-accent-600">
            <Icon className="h-[18px] w-[18px]" />
          </span>
        )}
        <div>
          <h3 className="text-base font-medium tracking-tight text-brand-900">{title}</h3>
          {subtitle && <p className="mt-0.5 text-sm text-brand-500">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  );
}

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className, ...props }, ref) {
    return (
      <input
        ref={ref}
        className={cn(
          "w-full rounded-xl border border-brand-200 bg-white px-3.5 py-2.5 text-sm text-brand-900 shadow-[0_1px_2px_rgba(22,22,22,0.04)]",
          "placeholder:text-brand-400 transition-colors hover:border-brand-300 focus:border-accent-400",
          "focus:outline-none focus:ring-4 focus:ring-accent-100 disabled:bg-brand-50 disabled:text-brand-400",
          className,
        )}
        {...props}
      />
    );
  },
);

export function Label({ className, ...props }: React.LabelHTMLAttributes<HTMLLabelElement>) {
  return <label className={cn("mb-1.5 block text-sm font-medium text-brand-700", className)} {...props} />;
}

export function Badge({ severity, children, className }: {
  severity?: string; children: React.ReactNode; className?: string;
}) {
  return (
    <span className={cn(
      "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize",
      severity ? SEVERITY_STYLES[severity] ?? "bg-brand-100 text-brand-700 border-brand-200"
               : "bg-brand-100 text-brand-700 border-brand-200",
      className,
    )}>
      {children}
    </span>
  );
}

const STATUS: Record<string, [string, string]> = {
  completed: ["Completed", "bg-accent-50 text-accent-700 border-accent-200"],
  running: ["Checking", "bg-iris-50 text-iris-700 border-iris-200"],
  processing: ["Processing", "bg-iris-50 text-iris-700 border-iris-200"],
  pending: ["Queued", "bg-brand-100 text-brand-600 border-brand-200"],
  uploaded: ["Uploaded", "bg-brand-100 text-brand-600 border-brand-200"],
  extracted: ["Read", "bg-accent-50 text-accent-700 border-accent-200"],
  indexed: ["Ready", "bg-accent-50 text-accent-700 border-accent-200"],
  failed: ["Failed", "bg-red-50 text-red-700 border-red-200"],
  deleted: ["Deleted", "bg-brand-100 text-brand-500 border-brand-200"],
};

export function StatusBadge({ status }: { status: string }) {
  const [label, style] = STATUS[status] ?? [status, "bg-brand-100 text-brand-600 border-brand-200"];
  const live = status === "running" || status === "processing";
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium", style)}>
      <span className={cn("h-1.5 w-1.5 rounded-full bg-current", live && "pulse-dot")} />
      {label}
    </span>
  );
}

/** Loading indicator: three equaliser bars that rise and fall in turn. Size it with h-/w- classes;
 *  the bars take the current text colour, so it reads on lime, ink and white surfaces alike. */
export function Spinner({ className }: { className?: string }) {
  return (
    <span role="status" aria-label="Loading"
      className={cn("loader-bars inline-flex h-5 w-5 shrink-0 items-center justify-center gap-[14%] text-brand-900", className)}>
      <span className="h-full w-[18%] rounded-full bg-current" />
      <span className="h-full w-[18%] rounded-full bg-current" />
      <span className="h-full w-[18%] rounded-full bg-current" />
    </span>
  );
}

export function Table({ headers, children }: { headers: string[]; children: React.ReactNode }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-brand-100 bg-brand-50/70 text-left text-[13px] text-brand-500">
            {headers.map((h, i) => <th key={`${h}-${i}`} className="whitespace-nowrap px-4 py-3 font-medium">{h}</th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-brand-100 [&>tr]:transition-colors [&>tr:hover]:bg-brand-50/70">{children}</tbody>
      </table>
    </div>
  );
}

export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      <span className="mb-3 flex h-11 w-11 items-center justify-center rounded-2xl bg-accent-50">
        <span className="h-2 w-2 rounded-full bg-accent-500" />
      </span>
      <p className="text-sm font-medium text-brand-900">{title}</p>
      {hint && <p className="mt-1 max-w-xs text-sm text-brand-500">{hint}</p>}
    </div>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-700">
      {message}
    </div>
  );
}
