"use client";

import { useQuery } from "@tanstack/react-query";
import { Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { api, type AiStatus } from "../lib/api";

export function TopBar() {
  const path = usePathname();
  const { resolvedTheme, setTheme } = useTheme();
  const ai = useQuery({ queryKey: ["ai"], queryFn: () => api<AiStatus>("/ai/status"), refetchInterval: 30_000 });
  const providers = ai.data?.providers ?? [];
  const on = !!ai.data?.ready && providers.some((p) => p.has_key && !p.refused);
  const named = (name: string) => (name === "gemini" ? "Gemini" : name === "groq" ? "Groq" : name);
  // Said to a screen reader, and shown on hover: the two counts, and anything a provider said that stops it answering.
  const spoken = `AI calls today: ${providers.map((p) => `${named(p.name)} ${p.used_today}`).join(", ")}.`;
  const trouble = providers.map((p) => (!p.has_key ? `${named(p.name)} has no key.` : p.refused ? `${named(p.name)} turned the key away: ${p.refused}` : p.spent ?? "")).filter(Boolean).join(" ");
  const link = (href: string, label: string, on: boolean) => (
    <Link href={href} aria-current={on ? "page" : undefined}
      className={`border-b-2 px-1 py-3.5 font-medium ${on ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`}>
      {label}
    </Link>
  );
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-panel/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1700px] items-center gap-2 px-3 sm:gap-6 sm:px-6">
        <Link href="/" className="flex items-baseline gap-1.5 py-3 text-[17px] font-bold tracking-tight">
          <span aria-hidden className="text-accent">✓</span>FinSight
        </Link>
        <nav className="flex shrink-0 gap-2.5 whitespace-nowrap sm:gap-5">
          {link("/", "Companies", path === "/" || path.startsWith("/c/"))}
          {link("/compare", "Compare", path.startsWith("/compare"))}
        </nav>
        <div className="ml-auto flex items-center gap-1 sm:gap-3">
          {/* Today's calls to each AI service. On a phone the two counts sit one above the other, so both names stay readable;
              below 375 px there is room for the dot only, and the counts are still said to a screen reader. */}
          <div role="status" title={on ? `${spoken}${trouble ? ` ${trouble}` : ""}` : trouble || undefined}
            className="flex items-center gap-1.5 whitespace-nowrap py-1 text-[12.5px] text-muted sm:rounded-full sm:border sm:border-line sm:px-3">
            <span aria-hidden className={`size-2 shrink-0 rounded-full ${ai.isError ? "bg-red" : on ? "bg-accent min-[375px]:hidden sm:block" : "bg-faint"}`} />
            {ai.isError ? <><span className="sm:hidden">Not running</span><span className="hidden sm:inline">Backend not running</span></>
              : !ai.data ? <span className="hidden sm:inline">Checking…</span> : !on ? <span>AI off</span> : (
              <>
                <span className="sr-only">{spoken}</span>
                <span aria-hidden className="hidden md:inline">AI calls today</span>
                <span aria-hidden className="hidden flex-col text-[10.5px] leading-[1.25] min-[375px]:flex sm:flex-row sm:items-center sm:gap-1.5 sm:text-[12.5px]">
                  {providers.map((p, i) => (
                    <span key={p.name} className="flex items-center gap-1.5">
                      <span className={`hidden text-faint ${i === 0 ? "md:inline" : "sm:inline"}`}>·</span>
                      <span>{named(p.name)} <span className="font-semibold tabular-nums text-ink">{p.used_today}</span></span>
                    </span>
                  ))}
                </span>
              </>
            )}
          </div>
          <button aria-label="Switch between light and dark" onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
            className="rounded-md p-2 text-muted hover:bg-sunk hover:text-ink">
            <Sun className="hidden size-4 dark:block" /><Moon className="size-4 dark:hidden" />
          </button>
        </div>
      </div>
    </header>
  );
}
