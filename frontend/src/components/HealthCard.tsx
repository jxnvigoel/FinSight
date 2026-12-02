"use client";

import { ChevronDown } from "lucide-react";
import Link from "next/link";
import type { Fact, Health } from "../lib/api";
import { useCompany } from "./CompanyContext";
import { Chip, factText, ratingOf } from "./Status";

/** A number with a link to the ratio or figure that shows how it was worked out. */
export function FactList({ facts, className = "", pairs = false }: { facts: Fact[]; className?: string; pairs?: boolean }) {
  const { company: c, href } = useCompany();
  if (facts.length === 0) return null;
  return (
    <dl className={`${pairs ? "grid grid-cols-2" : "flex flex-wrap"} gap-x-6 gap-y-1.5 ${className}`}>
      {facts.map((f) => {
        const to = f.kind === "ratio" && f.code ? href("ratios", { pick: f.code, ...(f.year ? { year: f.year } : {}) })
          : f.kind === "figure" && f.code ? href("figures", { pick: f.code, ...(f.year ? { year: f.year } : {}) })
          : f.kind === "screen" && f.code ? `#score-${f.code}` : null;
        const value = <span className="num font-semibold">{factText(f, c.currency)}</span>;
        return (
          <div key={f.label} className="min-w-0">
            <dt className="text-[12px] text-muted">{f.label}</dt>
            <dd>{to ? <Link href={to} title="See how this is worked out" className="underline decoration-rule decoration-dotted underline-offset-[3px] hover:decoration-link">{value}</Link> : value}</dd>
          </div>
        );
      })}
    </dl>
  );
}

export function HealthCard({ health }: { health: Health }) {
  const overall = ratingOf(health.rating);
  const w = health.window;
  return (
    <section aria-labelledby="h-health" className="rounded-lg border border-line bg-panel p-4">
      <p className="eyebrow">Financial health{w.length > 1 ? ` · FY${w[0]} to FY${w[w.length - 1]}` : w.length ? ` · FY${w[0]}` : ""}</p>
      <div className="mt-2 flex items-center gap-2.5">
        <overall.Icon aria-hidden className={`size-6 shrink-0 ${overall.text}`} />
        <h2 id="h-health" className="text-[20px] font-bold tracking-tight">{health.label}</h2>
      </div>
      <p className="mt-1 max-w-[70ch]">{health.headline}</p>

      {health.areas.length > 0 && (
        <ul className="mt-3 border-t border-line">
          {health.areas.map((a) => {
            const look = ratingOf(a.rating);
            return (
              <li key={a.key} className="border-b border-line last:border-0">
                <details className="group">
                  {/* On a phone the sentence drops to its own line under the name and the rating. */}
                  <summary className="flex list-none flex-wrap items-start gap-x-3 gap-y-1 py-2.5 [&::-webkit-details-marker]:hidden">
                    <span className="w-[68px] shrink-0 pt-px font-semibold">{a.name}</span>
                    <span className="shrink-0 sm:w-[92px]"><Chip look={look}>{look.label}</Chip></span>
                    <span className="order-last basis-full sm:order-none sm:min-w-0 sm:flex-1 sm:basis-0">{a.headline}</span>
                    <ChevronDown aria-hidden className="ml-auto mt-0.5 size-4 shrink-0 text-faint transition-transform group-open:rotate-180 sm:ml-0" />
                  </summary>
                  <div className="pb-3 sm:pl-[184px]">
                    <FactList facts={a.facts} />
                    <p className="mt-2 max-w-[75ch] text-[12.5px] text-muted"><span className="font-semibold">The rule.</span> {a.rule}</p>
                  </div>
                </details>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-3 text-[12.5px] text-muted">Each colour comes from a fixed rule, shown when you open a line. No AI chose them. This is a reading of the accounts, not advice to buy or sell.</p>
    </section>
  );
}
