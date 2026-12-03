import fs from "node:fs";
import path from "node:path";
import Link from "next/link";
import { Logo } from "@/components/logo";

/** Set to true once a lawyer has approved the texts in src/content/legal/. */
export const LEGAL_REVIEWED = false;

function inline(text: string): React.ReactNode[] {
  // **bold** only; everything else is plain text (no HTML is ever injected).
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part);
}

/** Minimal Markdown (headings, paragraphs, bullet lists) for the legal texts, read at build time. */
export function LegalPage({ file }: { file: string }) {
  const source = fs.readFileSync(path.join(process.cwd(), "src", "content", "legal", file), "utf8");
  const blocks: React.ReactNode[] = [];
  let list: string[] = [];
  const flush = () => {
    if (list.length) {
      const items = list;
      blocks.push(<ul key={blocks.length} className="my-3 list-disc space-y-1.5 pl-6">{items.map((t, i) => <li key={i}>{inline(t)}</li>)}</ul>);
      list = [];
    }
  };
  for (const raw of source.split("\n")) {
    const line = raw.trim();
    if (line.startsWith("- ")) { list.push(line.slice(2)); continue; }
    flush();
    if (!line) continue;
    if (line.startsWith("# ")) blocks.push(<h1 key={blocks.length} className="display text-4xl">{line.slice(2)}</h1>);
    else if (line.startsWith("## ")) blocks.push(<h2 key={blocks.length} className="mt-8 text-lg font-semibold text-brand-900">{line.slice(3)}</h2>);
    else blocks.push(<p key={blocks.length} className="my-3">{inline(line)}</p>);
  }
  flush();
  return (
    <div className="min-h-screen px-4 py-10">
      <article className="mx-auto max-w-3xl rise rounded-[30px] border border-black/[0.06] bg-white p-8 text-sm leading-relaxed text-brand-700 shadow-[0_30px_70px_-45px_rgba(22,22,22,0.4)] sm:p-12">
        <Link href="/"><Logo /></Link>
        {!LEGAL_REVIEWED && (
          <div className="my-6 rounded-xl border border-amber-200 bg-amber-50 p-3 text-amber-800">
            Draft under legal review. Terms in brackets are not yet final.
          </div>
        )}
        <div className="mt-6">{blocks}</div>
      </article>
    </div>
  );
}
