"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { Columns } from "../../../../../components/charts";
import { AskAbout } from "../../../../../components/AskAbout";
import { Ready, useAnalysis, useCompany } from "../../../../../components/CompanyContext";
import type { Analysis, Ratio } from "../../../../../lib/api";
import { axisNumber, fmt, money, ratioText, scaleFor } from "../../../../../lib/format";

export default function RatiosPage() {
  return <Ready><Ratios /></Ready>;
}

function Ratios() {
  const { company: c, href } = useCompany();
  const params = useSearchParams();
  const a = useAnalysis();
  const [chosen, setChosen] = useState<{ code: string; year: number } | null>(null);
  const [closed, setClosed] = useState(false);
  if (a.isError) return <p role="alert" className="text-red">{(a.error as Error).message}</p>;
  if (!a.data) return <p className="text-muted">Loading…</p>;
  const d = a.data;
  if (d.years.length === 0) {
    return <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">{c.busy ? "Reading the report. Ratios appear here when it finishes." : <>No figures yet. <Link href={href("reports")} className="text-link underline">Add a report</Link>.</>}</p>;
  }
  const want = params.get("pick");
  const key = chosen ?? (want && !closed ? { code: want, year: d.years.includes(Number(params.get("year"))) ? Number(params.get("year")) : d.years[0] } : null);
  const group = key && d.groups.find((g) => g.ratios.some((r) => r.code === key.code));
  const ratio = group?.ratios.find((r) => r.code === key!.code);
  const sc = scaleFor(c.currency);

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(400px,40%)]">
      <section aria-labelledby="h-ratios" className="min-w-0">
        <div className="flex flex-wrap items-end gap-4">
          <h2 id="h-ratios" className="text-[18px] font-bold">Ratios</h2>
          <span className="text-[13px] text-muted">click any ratio to see the sum behind it</span>
        </div>
        <div className="mt-3 overflow-x-auto rounded-lg border border-line bg-panel">
          <table className="w-full">
            <thead>
              <tr className="border-b border-rule text-right [&>th]:px-4 [&>th]:py-2.5">
                <th className="text-left"><span className="sr-only">Ratio</span></th>
                {d.years.map((y) => <th key={y} className="font-semibold">FY{y}</th>)}
              </tr>
            </thead>
            {d.groups.map((g) => (
              <tbody key={g.key}>
                <tr><th colSpan={d.years.length + 1} className="eyebrow border-b border-line bg-sunk/60 px-4 py-1.5 text-left">{g.name}</th></tr>
                {g.ratios.map((r) => {
                  const basis = d.years.map((y) => r.values[y].basis).find(Boolean);
                  return (
                    <tr key={r.code} className="border-b border-line last:border-0 hover:bg-accent-soft/30">
                      <th scope="row" className="px-4 py-1.5 text-left font-normal">
                        {r.name}{r.unit === "money" && <span className="ml-1.5 text-[12px] text-faint">{sc.label}</span>}
                        {basis && <span className="ml-2 rounded bg-sunk px-1.5 py-px text-[11px] font-medium text-muted">{basis}</span>}
                      </th>
                      {d.years.map((y) => {
                        const v = r.values[y];
                        const on = key?.code === r.code && key.year === y;
                        return (
                          <td key={y} className="p-0 text-right">
                            <button onClick={() => { setChosen({ code: r.code, year: y }); setClosed(false); }} title={v.na_reason ? `${v.label ?? "Not available"}: ${v.na_reason}` : "Show how this is worked out"}
                              className={`num w-full px-4 py-1.5 text-right ${on ? "marker" : "hover:bg-accent-soft"} ${v.value == null ? "text-muted" : ""}`}>
                              {v.value != null ? ratioText(v.value, r.unit, c.currency) : v.label ? <span className="text-[13px]">{v.label}</span> : <span className="text-faint">N/A</span>}
                            </button>
                          </td>
                        );
                      })}
                    </tr>
                  );
                })}
              </tbody>
            ))}
          </table>
        </div>
        <p className="mt-3 max-w-[80ch] text-[13px] text-muted">
          Returns, turnover and days use the average of the opening and closing balance when last year is on file. A ratio that would mislead is not shown as a number:
          it gets a label such as &ldquo;Net cash&rdquo; or &ldquo;Loss year&rdquo;, or N/A with the reason.
        </p>
      </section>

      {!ratio || !key ? (
        <aside className="hidden xl:sticky xl:top-[68px] xl:flex xl:h-[calc(100vh-88px)] flex-col items-center justify-center rounded-lg border border-dashed border-rule px-10 text-center" aria-label="How a ratio is worked out">
          <span aria-hidden className="marker num rounded px-3 py-1 text-[20px] font-semibold">12.3%</span>
          <p className="mt-4 text-[16px] font-semibold">Click any ratio to see how it is worked out</p>
          <p className="mt-1.5 max-w-[40ch] text-muted">You get the formula, each figure that went into it with its year, and what the ratio tells you.</p>
        </aside>
      ) : (
        <aside className="xl:sticky xl:top-[68px] xl:max-h-[calc(100vh-88px)] xl:overflow-y-auto" aria-label="How this ratio is worked out">
          <RatioTrace d={d} ratio={ratio} group={group!.name} year={key.year} currency={c.currency} unit={sc.label} link={(code, year) => href("figures", { pick: code, year })} onClose={() => { setChosen(null); setClosed(true); }} />
        </aside>
      )}
    </div>
  );
}

function RatioTrace({ d, ratio, group, year, currency, unit, link, onClose }: {
  d: Analysis; ratio: Ratio; group: string; year: number; currency: string | null; unit: string; link: (code: string, year: number) => string; onClose: () => void;
}) {
  const v = ratio.values[year];
  const sc = scaleFor(currency);
  const years = [...d.years].sort((x, y) => x - y);
  const scale = ratio.unit === "pct" ? 100 : ratio.unit === "money" ? 1 / sc.divisor : 1;
  const history = years.map((y) => { const x = ratio.values[y].value; return x == null ? null : x * scale; });
  const show = (x: number) => ratio.unit === "pct" ? ratioText(x / 100, "pct", null) : ratio.unit === "money" ? fmt(x, Math.abs(x) >= 100 ? 0 : sc.digits, sc.locale) : ratioText(x, ratio.unit, null);
  return (
    <div className="rounded-lg border border-line bg-panel p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0">
          <p className="eyebrow">{group} · FY{year}</p>
          <p className="mt-0.5 text-[17px] font-bold">{ratio.name}</p>
        </div>
        <button aria-label="Close" onClick={onClose} className="ml-auto rounded p-1 text-muted hover:bg-sunk"><X className="size-4" /></button>
      </div>
      <p className="mt-1 text-[24px] font-bold tracking-tight">
        {v.value != null ? ratioText(v.value, ratio.unit, currency) : v.label ?? "Not available"}
        {v.value != null && ratio.unit === "money" && <span className="ml-2 text-[13px] font-normal text-muted">{unit}</span>}
        {v.basis && <span className="ml-2 rounded bg-sunk px-1.5 py-0.5 align-middle text-[12px] font-medium text-muted">{v.basis}</span>}
      </p>
      <p className="mt-2 text-[13.5px] text-muted">{ratio.formula}</p>
      {v.na_reason && <p className="mt-2 rounded-md bg-amber-soft px-3 py-2 text-[13.5px] text-amber">{v.label ? "No number is shown" : "Not calculated"}: {v.na_reason}.</p>}

      {v.inputs.length > 0 && (
        <table className="mt-3 w-full text-[13.5px]">
          <caption className="eyebrow pb-1 text-left">Figures used, in {unit}</caption>
          <tbody>
            {v.inputs.map((i) => (
              <tr key={`${i.code}${i.year}`} className="border-t border-line">
                <td className="py-1">
                  <Link href={link(i.code, i.year)} className="text-link underline decoration-rule underline-offset-2 hover:decoration-link">{i.name}</Link>
                  {i.derived && <span className="ml-2 rounded bg-sunk px-1.5 py-px text-[11px] font-medium text-muted">calculated</span>}
                </td>
                <td className="num w-16 py-1 text-right text-muted">FY{i.year}</td>
                <td className="num w-28 py-1 text-right">{money(i.value, currency)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {v.notes.map((n) => <p key={n} className="mt-2 text-[13px] text-muted">Note: {n}</p>)}

      <div className="mt-4 border-t border-line pt-3 text-[13.5px]">
        <p className="eyebrow">What it tells you</p>
        <p className="mt-1">{ratio.meaning}</p>
        <p className="mt-1 text-muted">{ratio.better === "higher" ? "Higher is generally better." : ratio.better === "lower" ? "Lower is generally better." : "Neither direction is simply good: read it with the rest."}</p>
        <AskAbout focus={{ kind: "ratio", code: ratio.code, year }} className="mt-2.5" />
      </div>

      {history.filter((x) => x != null).length >= 2 && (
        <div className="mt-4 border-t border-line pt-3">
          <p className="eyebrow">{ratio.name} over the years{ratio.unit === "money" ? `, in ${unit}` : ""}</p>
          <div className="mt-1">
            <Columns caps height={150} years={years} format={show} tick={axisNumber} series={[{ key: ratio.code, name: ratio.name, color: "var(--s1)", values: history }]} />
          </div>
        </div>
      )}
    </div>
  );
}
