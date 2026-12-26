import "./globals.css";

import type { Metadata } from "next";
import Link from "next/link";

import { ClockBar } from "@/components/clock-bar";

export const metadata: Metadata = {
  title: "FreightResolve",
  description: "LTL freight billing exceptions. Synthetic data.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <p className="bg-amber-200 px-4 py-1 text-center text-sm font-medium text-amber-950">
          Synthetic data, no real messages are sent
        </p>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <nav className="flex items-center gap-4">
            <Link href="/" className="text-lg font-semibold">FreightResolve</Link>
            <Link href="/" className="text-sm underline-offset-4 hover:underline">Cases</Link>
            <Link href="/results" className="text-sm underline-offset-4 hover:underline">Results</Link>
          </nav>
          <ClockBar />
        </header>
        <main className="mx-auto max-w-[100rem] p-4">{children}</main>
      </body>
    </html>
  );
}
