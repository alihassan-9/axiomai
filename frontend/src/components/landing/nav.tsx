import Link from "next/link";
import { Logo } from "@/components/logo";

const NAV: [string, string][] = [
  ["Capabilities", "#capabilities"], ["Use cases", "#use-cases"], ["How it works", "#how"], ["Integrations", "#integrations"], ["Pricing", "/pricing"],
];

/** The project's original navbar: logo, a frosted pill of section links in the centre, sign-in actions on the right. */
export function LandingNav() {
  return (
    <header className="absolute inset-x-0 top-0 z-50">
      <div className="mx-auto grid max-w-6xl grid-cols-[1fr_auto_1fr] items-center px-6 py-6">
        <Link href="/" aria-label="Axiom AI home" className="flex items-center">
          <Logo priority />
        </Link>
        <nav aria-label="Main" className="hidden items-center gap-1 rounded-full border border-white/60 bg-white/50 px-2 py-1.5 shadow-sm backdrop-blur md:flex">
          {NAV.map(([label, href]) => (
            <a key={label} href={href}
              className="cursor-pointer rounded-full px-4 py-1.5 text-sm text-brand-600 transition-colors hover:bg-white hover:text-brand-900">
              {label}
            </a>
          ))}
        </nav>
        <div className="col-start-3 flex items-center justify-end gap-1">
          <Link href="/auth/login"
            className="rounded-full px-4 py-2.5 text-sm font-medium text-brand-600 transition-colors hover:text-brand-900">
            Sign in
          </Link>
          <Link href="/auth/register"
            className="rounded-full bg-brand-800 px-5 py-2.5 text-sm font-medium text-white transition-colors hover:bg-brand-700">
            Start free trial
          </Link>
        </div>
      </div>
    </header>
  );
}
