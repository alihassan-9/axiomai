"use client";

// Authenticated layout: sidebar (a drawer on small screens) and the page column.
// Redirects to login when unauthenticated.
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BarChart3, BookOpen, ClipboardCheck, FileText, Landmark, LayoutDashboard, LogOut, Menu,
  Plug, Settings, Shield, ShieldCheck, Upload, X,
} from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { Review } from "@/lib/types";
import { useAuth } from "@/stores/auth";
import { cn } from "@/lib/utils";
import { Logo } from "@/components/logo";

const MENU = [
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/audits", label: "Audits", icon: FileText },
  { href: "/reviews", label: "Reviews", icon: ClipboardCheck },
  { href: "/compliance", label: "Policies", icon: ShieldCheck },
  { href: "/finance", label: "Vendors & orders", icon: Landmark },
  { href: "/accounting", label: "Accounting", icon: BookOpen },
  { href: "/reports", label: "Reports", icon: BarChart3 },
];
const GENERAL = [
  { href: "/integrations", label: "Integrations", icon: Plug, adminOnly: true },
  { href: "/settings", label: "Settings", icon: Settings },
  { href: "/admin", label: "Admin", icon: Shield, adminOnly: true },
];

function initials(name: string): string {
  return name.split(/[\s@.]+/).filter(Boolean).map((p) => p[0]).slice(0, 2).join("").toUpperCase();
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, hydrate, logout } = useAuth();
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  // How many invoices are waiting for a person, shown next to "Reviews".
  const waiting = useQuery({
    queryKey: ["reviews-waiting"],
    enabled: !!user,
    queryFn: async () => (await api.get<Review[]>("/reviews?status_filter=pending")).data.length,
    refetchInterval: 30000,
  });

  useEffect(() => {
    void hydrate();
  }, [hydrate]);

  useEffect(() => {
    if (!loading && !user) router.replace("/auth/login");
  }, [loading, user, router]);

  if (loading || !user) {
    return (
      <div role="status" className="flex min-h-screen flex-col items-center justify-center gap-6">
        <Logo size="h-12 w-12" showText={false} priority />
        <div className="h-1 w-36 overflow-hidden rounded-full bg-brand-200/80">
          <div className="loader-sweep h-full w-2/5 rounded-full bg-gradient-to-r from-accent-400 to-brand-950" />
        </div>
        <p className="text-sm text-brand-500">Loading your workspace</p>
      </div>
    );
  }

  const NavLink = ({ href, label, icon: Icon }: { href: string; label: string; icon: React.ElementType }) => {
    const active = pathname === href || pathname.startsWith(`${href}/`) || (href === "/audits" && pathname.startsWith("/audit/"));
    return (
      <Link
        href={href}
        onClick={() => setOpen(false)}
        aria-current={active ? "page" : undefined}
        className={cn(
          "group flex items-center gap-3 rounded-xl border px-3 py-2.5 text-[15px] transition-all duration-300",
          active
            ? "border-transparent bg-accent-500 font-medium text-brand-950 shadow-[0_6px_16px_-8px_rgba(120,160,0,0.7)]"
            : "border-transparent text-brand-600 hover:bg-white/80 hover:text-brand-900",
        )}
      >
        <Icon className={cn("h-[18px] w-[18px] transition-colors", active ? "text-brand-950" : "text-brand-400 group-hover:text-brand-700")} strokeWidth={1.8} />
        <span className="flex-1">{label}</span>
        {href === "/reviews" && !!waiting.data && (
          <span className={cn("rounded-full px-2 py-0.5 text-xs font-semibold", active ? "bg-brand-950 text-accent-400" : "bg-brand-950 text-white")}
            aria-label={`${waiting.data} waiting for review`}>
            {waiting.data}
          </span>
        )}
      </Link>
    );
  };

  const sidebar = (
    <div className="flex h-full flex-col px-4 py-5">
      <div className="flex items-center justify-between px-1">
        <Link href="/dashboard" onClick={() => setOpen(false)}><Logo priority /></Link>
        <button type="button" onClick={() => setOpen(false)} aria-label="Close menu"
          className="rounded-lg p-1.5 text-brand-500 hover:bg-brand-100 lg:hidden">
          <X className="h-5 w-5" />
        </button>
      </div>

      <Link href="/upload" onClick={() => setOpen(false)}
        className="btn-ember mt-6 px-4 py-3 text-sm">
        <Upload className="h-4 w-4" /> Upload invoices
      </Link>

      <nav className="no-scrollbar mt-6 flex-1 space-y-1 overflow-y-auto">
        {MENU.map((item) => <NavLink key={item.href} {...item} />)}
        <div className="mx-3 my-4 h-px bg-brand-200/70" />
        {GENERAL.filter((i) => !i.adminOnly || user.role === "admin").map((item) => <NavLink key={item.href} {...item} />)}
      </nav>

      <div className="mt-4 flex items-center gap-3 rounded-2xl border border-black/[0.06] bg-white p-2.5">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-brand-900 text-xs font-semibold text-white">
          {initials(user.full_name || user.email)}
        </div>
        <div className="min-w-0 flex-1 leading-tight">
          <div className="truncate text-sm font-medium text-brand-900">{user.full_name || user.email}</div>
          <div className="truncate text-xs capitalize text-brand-500">{user.role}</div>
        </div>
        <button type="button" aria-label="Log out" title="Log out"
          onClick={() => void logout().then(() => router.replace("/"))}
          className="rounded-lg p-2 text-brand-400 transition-colors hover:bg-red-50 hover:text-red-600">
          <LogOut className="h-4 w-4" />
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen">
      {/* Sidebar: fixed on large screens, a drawer below */}
      <aside className="fixed inset-y-3 left-3 z-30 hidden w-64 rounded-[26px] border border-black/[0.06] bg-[#f6f6f3]/90 shadow-[0_20px_50px_-35px_rgba(22,22,22,0.4)] backdrop-blur-xl lg:block">{sidebar}</aside>
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <button type="button" aria-label="Close menu" className="absolute inset-0 bg-brand-950/30 backdrop-blur-sm" onClick={() => setOpen(false)} />
          <aside className="rise absolute inset-y-0 left-0 w-72 bg-[#f6f6f3] shadow-2xl">{sidebar}</aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col lg:ml-[17rem]">
        {/* Top bar on small screens */}
        <header className="sticky top-0 z-20 flex items-center justify-between border-b border-black/[0.06] bg-white/85 px-4 py-3 backdrop-blur-xl lg:hidden">
          <button type="button" onClick={() => setOpen(true)} aria-label="Open menu"
            className="rounded-lg p-2 text-brand-600 hover:bg-brand-100">
            <Menu className="h-5 w-5" />
          </button>
          <Logo />
          <Link href="/upload" aria-label="Upload invoices" className="rounded-lg p-2 text-brand-600 hover:bg-brand-100">
            <Upload className="h-5 w-5" />
          </Link>
        </header>

        <main key={pathname} className="rise mx-auto w-full max-w-7xl flex-1 px-4 py-8 sm:px-6 lg:px-10 lg:py-10">{children}</main>
      </div>
    </div>
  );
}

export function PageHeader({ title, accent, subtitle, action }: {
  title: string; accent?: string; subtitle?: string; action?: React.ReactNode;
}) {
  return (
    <div className="mb-8 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="display text-4xl sm:text-[2.75rem]">
          {title}
          {accent && <>{" "}<span className="muted">{accent}</span></>}
        </h1>
        {subtitle && <p className="mt-3 max-w-2xl text-[15px] leading-relaxed text-brand-500">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}
