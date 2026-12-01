"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Dropzone } from "../components/Dropzone";
import { api, type Company } from "../lib/api";
import { money, plural, scaleFor } from "../lib/format";

function Bars({ series }: { series: Company["series"] }) {
  const vals = series.map((s) => s.revenue ?? 0);
  const max = Math.max(...vals, 1);
  return (
    <span className="flex h-7 items-end gap-[3px]" aria-hidden>
      {series.map((s, i) => (
        <span key={s.year} title={`FY${s.year}`} className={`w-2 rounded-t-sm ${i === series.length - 1 ? "bg-accent" : "bg-rule"}`}
          style={{ height: `${Math.max(8, (vals[i] / max) * 100)}%` }} />
      ))}
    </span>
  );
}

export default function Home() {
  const q = useQuery({
    queryKey: ["companies"], queryFn: () => api<Company[]>("/companies"),
    refetchInterval: (query) => (query.state.data?.some((c) => c.busy) ? 1500 : false),
  });
  const list = q.data ?? [];
  return (
    <main className="mx-auto max-w-[1100px] px-6 py-8">
      <h1 className="text-[26px] font-bold tracking-tight">Companies</h1>
      <p className="mt-1 max-w-[62ch] text-muted">
        Upload a report and every figure is read from the page, checked against the others, and linked back to where it is printed.
      </p>
      <div className="mt-5"><Dropzone /></div>

      {q.isError && <p role="alert" className="mt-6 rounded-md bg-red-soft px-4 py-3 text-red">{(q.error as Error).message}</p>}
      {q.isPending && <p className="mt-8 text-muted">Loading…</p>}
      {q.isSuccess && list.length === 0 && (
        <ol className="mt-8 grid gap-6 border-t border-line pt-6 text-[13.5px] sm:grid-cols-3">
          {[["Read", "The balance sheet, profit and loss and cash flow are found among the pages and read line by line."],
            ["Check", "Totals are added up and statements compared with each other. A misread digit breaks the arithmetic and gets flagged."],
            ["Trace", "Click any figure to see the exact spot on the original page it came from."]].map(([h, t], i) => (
            <li key={h}><p className="eyebrow">Step {i + 1}</p><p className="mt-1 text-[15px] font-semibold">{h}</p><p className="mt-1 text-muted">{t}</p></li>
          ))}
        </ol>
      )}
      {list.length > 0 && (
        <div className="mt-8 overflow-x-auto rounded-lg border border-line bg-panel">
          <table className="w-full text-left">
            <thead>
              <tr className="eyebrow border-b border-line [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-[650]">
                <th>Company</th><th>Reports</th><th className="text-right">Revenue</th><th className="text-right">Net profit</th><th>Revenue by year</th><th>Checks</th>
              </tr>
            </thead>
            <tbody>
              {list.map((c) => {
                const last = c.series.at(-1);
                const unit = scaleFor(c.currency).label;
                return (
                  <tr key={c.id} className="border-b border-line last:border-0 hover:bg-accent-soft/40 [&>td]:px-4 [&>td]:py-3">
                    <td>
                      <Link href={`/c/${c.id}`} className="text-[15px] font-semibold hover:text-accent">{c.name}</Link>
                      <p className="text-[12.5px] text-muted">{[c.country === "IN" ? "India" : c.country === "US" ? "United States" : null, last && `FY${last.year}`].filter(Boolean).join(" · ") || "—"}</p>
                    </td>
                    <td className="text-muted">{c.busy ? <span className="font-medium text-accent">Reading…</span> : plural(c.documents, "report")}</td>
                    <td className="num text-right">{last?.revenue != null ? <>{money(last.revenue, c.currency)} <span className="text-[12px] text-faint">{unit}</span></> : "—"}</td>
                    <td className="num text-right">{last?.pat != null ? money(last.pat, c.currency) : "—"}</td>
                    <td>{c.series.length > 1 ? <Bars series={c.series} /> : <span className="text-faint">—</span>}</td>
                    <td>{c.series.length === 0 ? <span className="text-faint">—</span> : c.failed_checks
                      ? <span className="font-medium text-red">{plural(c.failed_checks, "check")} failed</span>
                      : <span className="font-medium text-accent">✓ All agree</span>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </main>
  );
}
