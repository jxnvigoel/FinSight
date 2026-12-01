import type { Metadata } from "next";
import { Suspense } from "react";
import { TopBar } from "../components/TopBar";
import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: "FinSight",
  description: "Financial reports, read and checked on this laptop.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-screen">
        <Providers>
          <Suspense fallback={<div className="h-[51px] border-b border-line bg-panel" />}><TopBar /></Suspense>
          <Suspense fallback={<p className="px-6 py-10 text-muted">Loading…</p>}>{children}</Suspense>
        </Providers>
      </body>
    </html>
  );
}
