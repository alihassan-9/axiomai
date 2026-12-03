import Link from "next/link";
import { Bot, FileLock2, Fingerprint, KeyRound, ScrollText, ServerCog, ShieldCheck, UserCheck } from "lucide-react";
import { Logo } from "@/components/logo";
import { SALES_EMAIL } from "@/lib/pricing";

export const metadata = { title: "Security · Axiom" };

const SECTIONS: { icon: React.ElementType; title: string; points: string[] }[] = [
  {
    icon: FileLock2, title: "Your data is encrypted",
    points: [
      "In transit: every connection uses HTTPS (TLS).",
      "At rest: invoice files and sensitive fields (bank accounts, tax IDs, findings, review notes, recovery notes, activity details) are encrypted with AES (Fernet: AES-128-CBC with HMAC-SHA256).",
      "Encryption keys are held apart from the data and can be rotated.",
    ],
  },
  {
    icon: ServerCog, title: "The AI runs on our own servers",
    points: [
      "Invoice content is never sent to an outside AI company. The language model runs on infrastructure we operate.",
      "Your data is never used to train AI models.",
      "Every check works even with the AI switched off: arithmetic, tax, duplicates, purchase-order matching and fraud controls are exact rules, not guesses.",
    ],
  },
  {
    icon: Fingerprint, title: "Each workspace is sealed off",
    points: [
      "Every record belongs to one workspace and every query is limited to it.",
      "Roles (admin, analyst, viewer) limit what each person can see and do.",
      "The staff register used for conflict-of-interest checks is visible to admins only, and identifiers are never shown in full.",
    ],
  },
  {
    icon: KeyRound, title: "Strong sign-in",
    points: [
      "Two-factor sign-in with an authenticator app, which admins can require for the whole workspace.",
      "Passwords stored only as bcrypt hashes; accounts lock after repeated failed attempts; requests are rate-limited.",
      "Changing a password signs out every other device; users can sign out everywhere at any time.",
    ],
  },
  {
    icon: Bot, title: "AI agents with least privilege",
    points: [
      "Each audit is run by specialist agents that see only the data they need and can change only what they own. A breach stops the audit.",
      "Text inside an invoice cannot steer which checks run: the coordinator follows fixed rules, not the document.",
      "Before any result is saved, an independent check confirms that serious findings went to human review and that the report states every finding.",
    ],
  },
  {
    icon: ScrollText, title: "Everything is on the record",
    points: [
      "Every action (uploads, decisions, plan and recovery changes) is written to a hash-chained activity log that reveals any later edit.",
      "Each audit keeps a tamper-evident journal of which agent ran and why.",
      "Admins can verify the log's integrity at any time from the Admin page.",
    ],
  },
  {
    icon: UserCheck, title: "People stay in charge",
    points: [
      "Serious findings always go to a human reviewer before anyone acts on them.",
      "The person who ran an audit cannot approve its own review (admins can, and it is recorded).",
      "Axiom gathers and tests evidence; it does not make payment decisions or give an audit opinion.",
    ],
  },
  {
    icon: ShieldCheck, title: "Your data stays yours",
    points: [
      "Admins can export everything the workspace holds, or permanently delete it, at any time.",
      "We process workspace data only on your instructions, under our Data Processing Agreement.",
      "Enterprise customers can run Axiom on their own servers or in the region they choose.",
      "Accounting connections (Odoo, Zoho Books) are read-only and use credentials you create and can revoke; they are encrypted and never shown again. API keys are stored only as hashes, limited to the permissions you choose, and revocable at once.",
    ],
  },
];

export default function SecurityPage() {
  return (
    <div className="min-h-screen px-4 py-10 sm:px-6">
      <div className="mx-auto max-w-6xl">
        <header className="flex items-center justify-between">
          <Link href="/"><Logo /></Link>
          <Link href="/pricing" className="rounded-full px-4 py-2.5 text-sm font-medium text-brand-600 hover:text-brand-900">
            Pricing
          </Link>
        </header>

        <div className="rise mx-auto mt-16 max-w-2xl text-center">
          <h1 className="display text-5xl">Built for <span className="muted">finance data</span></h1>
          <p className="mt-4 text-[15px] leading-relaxed text-brand-500">
            How Axiom protects your invoices, vendors and people, written for the IT and risk teams who review us.
          </p>
        </div>

        <div className="mt-14 grid gap-5 md:grid-cols-2">
          {SECTIONS.map(({ icon: Icon, title, points }) => (
            <section key={title} className="rounded-[26px] border border-black/[0.06] bg-white p-7 shadow-[0_18px_44px_-30px_rgba(22,22,22,0.3)]">
              <div className="flex items-center gap-3">
                <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-700">
                  <Icon className="h-5 w-5" />
                </span>
                <h2 className="text-lg font-semibold text-brand-900">{title}</h2>
              </div>
              <ul className="mt-4 space-y-2.5 text-sm leading-relaxed text-brand-600">
                {points.map((p) => <li key={p} className="flex gap-2.5"><span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-brand-400" />{p}</li>)}
              </ul>
            </section>
          ))}
        </div>

        <section className="mx-auto mt-12 max-w-3xl rounded-[26px] border border-amber-200 bg-amber-50 p-7 text-sm leading-relaxed text-amber-900">
          <h2 className="font-semibold">What we have not done yet</h2>
          <p className="mt-2">
            We do not yet hold an independent certification such as ISO 27001 or SOC 2, and an external penetration test is
            planned before general availability. We will share results with customers under NDA.
            {SALES_EMAIL && <> Ask for the latest status at <a href={`mailto:${SALES_EMAIL}`} className="font-semibold underline">{SALES_EMAIL}</a>.</>}
          </p>
        </section>

        <footer className="mt-16 flex flex-wrap justify-center gap-x-8 gap-y-2 border-t border-brand-200/70 pt-8 text-sm text-brand-500">
          <Link href="/legal/privacy" className="hover:text-brand-900">Privacy</Link>
          <Link href="/legal/terms" className="hover:text-brand-900">Terms</Link>
          <Link href="/pricing" className="hover:text-brand-900">Pricing</Link>
        </footer>
      </div>
    </div>
  );
}
