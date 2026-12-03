"use client";

import Link from "next/link";
import { useState } from "react";
import { Ready, useAnalysis, useCompany } from "../../../../../components/CompanyContext";
import { FindInReports } from "../../../../../components/FindInReports";
import { PageView } from "../../../../../components/PageView";
import type { Change } from "../../../../../lib/api";
import { money, scaleFor, signed } from "../../../../../lib/format";

const SECTIONS: [Change["statement"], string][] = [["PL", "Profit and loss"], ["BS", "Balance sheet"], ["CF", "Cash flow"], ["calc", "Calculated figures"]];

/** How far a line moved, drawn from a centre line: right for up, left for down. Capped at 100%. */
function MoveBar({ pct }: { pct: number | null }) {
  const w = pct == null ? 0 : Math.min(1, Math.abs(pct)) * 50;
  return (
    <span aria-hidden className="relative block h-2 w-[104px]">
      <span className="absolute inset-y-[-3px] left-1/2 w-px bg-rule" />
      {pct != null && pct > 0 && <span className="absolute inset-y-0 left-[calc(50%+1px)] rounded-r-[3px] bg-s1" style={{ width: w }} />}
      {pct != null && pct < 0 && <span className="absolute inset-y-0 right-[calc(50%+1px)] rounded-l-[3px] bg-s2" style={{ width: w }} />}
    </span>
  );
}

export default function ChangesPage() {
  return <Ready><Changes /></Ready>;
}

function Changes() {
  const { id, company: c, href, ask } = useCompany();
  const a = useAnalysis();
  const [all, setAll] = useState(false);
  const [find, setFind] = useState<string | null>(null);
  const [page, setPage] = useState<{ doc: number; page: number } | null>(null);
  if (a.isError) return <p role="alert" className="text-red">{(a.error as Error).message}</p>;
  if (!a.data) return <p className="text-muted">Loading…</p>;
  const { changes, years } = a.data;
  if (!changes.against) {
    return (
      <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">
        {years.length === 0 ? (c.busy ? "Reading the report. Changes appear here when it finishes." : "No figures yet.") : `Only FY${years[0]} is on file, so there is nothing to compare it with.`}{" "}
        {!c.busy && <Link href={href("reports")} className="text-link underline">Add another year&rsquo;s report</Link>}
      </p>
    );
  }
  const sc = scaleFor(c.currency);
  const material = changes.rows.filter((r) => r.material);
  const rows = all ? changes.rows : material;
  const term = (name: string) => name.replace(/\(.*?\)/g, "").trim();

  return (
    <div className={`grid gap-6 ${find ? "xl:grid-cols-[minmax(0,1fr)_minmax(400px,40%)]" : ""}`}>
      <section aria-labelledby="h-chg" className="min-w-0">
        <div className="flex flex-wrap items-end gap-x-4 gap-y-2">
          <h2 id="h-chg" className="text-[18px] font-bold">What changed from FY{changes.against} to FY{changes.year}</h2>
          <span className="text-[13px] text-muted">in {sc.label}</span>
          <div className="ml-auto flex rounded-md border border-line bg-panel p-0.5 text-[13px]" role="group" aria-label="Which lines to show">
            {[[false, `Material changes (${material.length})`], [true, `All lines (${changes.rows.length})`]].map(([v, label]) => (
              <button key={String(v)} aria-pressed={all === v} onClick={() => setAll(v as boolean)}
                className={`rounded px-3 py-1 ${all === v ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:text-ink"}`}>{label as string}</button>
            ))}
          </div>
        </div>
        {rows.length === 0 ? <p className="mt-3 rounded-lg border border-line bg-panel px-4 py-6 text-muted">No line moved by a material amount. Switch to all lines to see every change.</p> : (
          <div className="mt-3 overflow-x-auto rounded-lg border border-line bg-panel">
            <table className="w-full">
              <thead>
                <tr className="border-b border-rule text-right [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-semibold">
                  <th className="text-left"><span className="sr-only">Line</span></th><th>FY{changes.against}</th><th>FY{changes.year}</th><th>Change</th><th>Change, %</th>
                  <th className="text-left font-normal"><span className="flex items-center gap-3 text-[12px] text-muted"><span className="flex items-center gap-1"><i className="size-2 rounded-[2px] bg-s2" />down</span><span className="flex items-center gap-1"><i className="size-2 rounded-[2px] bg-s1" />up</span></span></th>
                  <th><span className="sr-only">Ask why</span></th>
                </tr>
              </thead>
              {SECTIONS.map(([st, title]) => {
                const part = rows.filter((r) => r.statement === st);
                return part.length === 0 ? null : (
                  <tbody key={st}>
                    <tr><th colSpan={7} className="eyebrow border-b border-line bg-sunk/60 px-4 py-1.5 text-left">{title}</th></tr>
                    {part.map((r) => (
                      <tr key={r.code} className={`border-b border-line last:border-0 hover:bg-accent-soft/30 ${find === term(r.name) ? "bg-accent-soft/40" : ""}`}>
                        <th scope="row" className="px-4 py-1.5 text-left font-normal">
                          {st === "calc" ? r.name : (
                            <button onClick={() => { setFind(term(r.name)); setPage(null); }} title="Find where the report talks about this line"
                              className="text-left underline decoration-rule decoration-dotted underline-offset-[3px] hover:decoration-link">{r.name}</button>
                          )}
                          {all && r.material && <span className="ml-2 rounded bg-amber-soft px-1.5 py-px text-[11px] font-medium text-amber">material</span>}
                        </th>
                        <td className="num px-4 text-right text-muted">{money(r.before, c.currency)}</td>
                        <td className="num px-4 text-right">{money(r.after, c.currency)}</td>
                        <td className="num px-4 text-right">{money(r.change, c.currency)}</td>
                        <td className="num px-4 text-right">{r.pct != null ? `${signed(r.pct * 100)}%` : r.words ?? "—"}</td>
                        <td className="px-4"><MoveBar pct={r.pct} /></td>
                        <td className="py-1 pr-3 text-right">
                          <button onClick={() => ask({ kind: "figure", code: r.code, year: changes.year }, "Why did it change?")} aria-label={`Why did ${term(r.name).toLowerCase()} change?`}
                            className="rounded border border-line px-2 py-0.5 text-[12.5px] font-medium text-muted hover:border-rule hover:text-ink">Why?</button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                );
              })}
            </table>
          </div>
        )}
        <p className="mt-3 max-w-[80ch] text-[13px] text-muted">
          Material means the line moved by more than 10% and by more than 1% of revenue (1% of total assets for balance sheet lines). The bar stops at 100%.
          Click a line to find the pages where the report talks about it, or press Why? to see what moved behind it.
        </p>
      </section>

      {find && (
        <aside className="xl:sticky xl:top-[68px] xl:h-[calc(100vh-88px)] flex min-h-[420px] flex-col gap-3 xl:overflow-y-auto" aria-label="Where the report talks about this line">
          <div className="rounded-lg border border-line bg-panel p-4">
            <FindInReports key={find} companyId={id} initial={find} title="Where the report talks about this" onOpen={(h) => setPage({ doc: h.document_id, page: h.page })} />
            <button onClick={() => { setFind(null); setPage(null); }} className="mt-3 text-[13px] text-muted hover:text-ink">Close</button>
          </div>
          {page && <div className="min-h-[520px] flex-1"><PageView docId={page.doc} page={page.page} boxes={[]} /></div>}
        </aside>
      )}
    </div>
  );
}
