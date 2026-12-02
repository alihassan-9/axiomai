"use client";

import Link from "next/link";
import { Logo } from "@/components/logo";

/** Centered card for the short account pages (forgot and reset password). */
export function SimpleAuthCard({ title, subtitle, children }: {
  title: string; subtitle: string; children: React.ReactNode;
}) {
  return (
    <div className="flex min-h-screen items-center justify-center px-4 py-10"
     >
      <div className="rise w-full max-w-md rounded-[30px] border border-black/[0.06] bg-white p-8 shadow-[0_40px_90px_-45px_rgba(22,22,22,0.45)] sm:p-10">
        <Logo priority />
        <h1 className="display mt-7 text-[2rem]">{title}</h1>
        <p className="mt-2 text-sm text-brand-500">{subtitle}</p>
        <div className="mt-6">{children}</div>
        <p className="mt-6 text-center text-sm text-brand-500">
          <Link href="/auth/login" className="font-semibold text-accent-600 hover:underline">Back to log in</Link>
        </p>
      </div>
    </div>
  );
}
