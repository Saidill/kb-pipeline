import type { Metadata } from "next";
import { Suspense } from "react";

import { Nav, NavFallback } from "@/components/Nav";
import "./globals.css";

export const metadata: Metadata = {
  title: "Retrieval Explorer · KB Pipeline",
  description: "Cari, telusuri, dan evaluasi knowledge base yang dikontrol aksesnya.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="id">
      <body className="min-h-screen bg-slate-50 text-slate-900 antialiased">
        <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/90 backdrop-blur">
          <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="grid h-7 w-7 place-items-center rounded-lg bg-slate-900 text-xs font-bold text-white">
                KB
              </span>
              <div>
                <div className="text-sm font-semibold leading-tight">Retrieval Explorer</div>
                <div className="text-xs leading-tight text-slate-500">KB Pipeline · data sintetis</div>
              </div>
            </div>
            <Suspense fallback={<NavFallback />}>
              <Nav />
            </Suspense>
          </div>
          <div className="border-t border-amber-200 bg-amber-50">
            <p className="mx-auto max-w-7xl px-4 py-1.5 text-xs text-amber-900">
              <span aria-hidden>⚠ </span>
              Demo: role dipilih manual. Di produksi role berasal dari SSO.
            </p>
          </div>
        </header>
        <main className="mx-auto max-w-7xl px-4 py-6">{children}</main>
      </body>
    </html>
  );
}
