"use client";

import { X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { AskAbout } from "../../../../../components/AskAbout";
import { Ready, useCompany, useFigures } from "../../../../../components/CompanyContext";
import { PageView } from "../../../../../components/PageView";
import type { Check, Derived, Item } from "../../../../../lib/api";
import { money, periodLabel, plural, scaleFor } from "../../../../../lib/format";

// Which lines to show, in the order an analyst reads them. A leading "=" marks a figure we derive.
const LAYOUT: [string, string[]][] = [
  ["Profit and loss", ["revenue", "other_income", "=gross_profit", "employee_cost", "=ebitda", "depreciation", "=ebit", "finance_cost",
    "associates_share", "exceptional_items", "pbt", "tax", "pat", "pat_owners", "eps_basic"]],
  ["Balance sheet", ["total_assets", "ppe", "inventories", "receivables", "cash", "total_equity", "=total_debt", "=net_debt", "payables",
    "=working_capital", "=capital_employed"]],
  ["Cash flow", ["cfo", "capex", "=fcf", "cfi", "cff", "dividends_paid"]],
];

type Picked = { year: number; item?: Item; derived?: Derived };

export default function FiguresPage() {
  return <Ready><Figures /></Ready>;
}

function Figures() {
  const { id, company: c, href } = useCompany();
  const params = useSearchParams();
  const figs = useFigures();
  const [chosen, setChosen] = useState<Picked | null>(null);
  const [closed, setClosed] = useState(false);

  const f = figs.data;
  const sc = scaleFor(c.currency);
  const years = f?.years ?? [];
  const derivedOf = (y: (typeof years)[number], code: string) => y.derived.find((d) => d.code === code);
  // A link from a ratio or a tile arrives as ?pick=code&year=2024 and opens that figure.
  const want = params.get("pick");
  const wantYear = years.find((y) => y.year === Number(params.get("year"))) ?? years[0];
  const asked: Picked | null = want && wantYear && !closed
    ? (wantYear.items[want] ? { year: wantYear.year, item: wantYear.items[want] } : derivedOf(wantYear, want) ? { year: wantYear.year, derived: derivedOf(wantYear, want) } : null)
    : null;
  const live = chosen && years.find((y) => y.year === chosen.year);
  const code = chosen?.item?.code ?? chosen?.derived?.code;
  // Re-read the picked figure from fresh data, so a correction shows at once.
  const picked: Picked | null = chosen && live && code
    ? (chosen.item ? (live.items[code] ? { year: live.year, item: live.items[code] } : null) : { year: live.year, derived: derivedOf(live, code) })
    : asked;
  const src = picked?.item?.sources[0];
  const page = src?.page ? { doc: src.document_id, page: src.page } : null;
  const open = (p: Picked) => { setChosen(p); setClosed(false); };
  const close = () => { setChosen(null); setClosed(true); };

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(420px,44%)]">
      <section aria-labelledby="h-fig" className="min-w-0">
        <div className="flex flex-wrap items-end gap-4">
          <h2 id="h-fig" className="text-[18px] font-bold">Figures</h2>
          <span className="text-[13px] text-muted">in {sc.label}, except per-share amounts</span>
        </div>
        {years.length === 0 ? (
          <p className="mt-3 rounded-lg border border-line bg-panel px-4 py-6 text-muted">
            {c.busy ? "Reading the report. Figures appear here when it finishes." : figs.isError ? (figs.error as Error).message : figs.isPending ? "Loading…"
              : <>No figures yet. <Link href={href("reports")} className="text-link underline">Add a report</Link>.</>}
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto rounded-lg border border-line bg-panel">
            <table className="w-full">
              <thead>
                <tr className="border-b border-rule text-right [&>th]:px-4 [&>th]:py-2.5">
                  <th className="text-left"><span className="sr-only">Line</span></th>
                  {years.map((y) => <th key={y.year} className="font-semibold"><span className="block text-[12px] font-normal text-muted">{periodLabel(y.year, y.period_end)}</span>FY{y.year}</th>)}
                </tr>
              </thead>
              {LAYOUT.map(([title, lines]) => {
                const shown = lines.filter((l) => years.some((y) => (l[0] === "=" ? derivedOf(y, l.slice(1)) : y.items[l])));
                return shown.length === 0 ? null : (
                  <tbody key={title}>
                    <tr><th colSpan={years.length + 1} className="eyebrow border-b border-line bg-sunk/60 px-4 py-1.5 text-left">{title}</th></tr>
                    {shown.map((l) => {
                      const calc = l[0] === "=";
                      const code = calc ? l.slice(1) : l;
                      const name = years.map((y) => (calc ? derivedOf(y, code)?.name : y.items[code]?.name)).find(Boolean);
                      return (
                        <tr key={l} className="border-b border-line last:border-0 hover:bg-accent-soft/30">
                          <th scope="row" className={`px-4 py-1.5 text-left font-normal ${calc ? "font-semibold" : ""}`}>
                            {name}{calc && <span className="ml-2 rounded bg-sunk px-1.5 py-px text-[11px] font-medium text-muted">calculated</span>}
                          </th>
                          {years.map((y) => {
                            const it = calc ? undefined : y.items[code];
                            const d = calc ? derivedOf(y, code) : undefined;
                            const v = it?.value ?? d?.value;
                            const on = picked?.year === y.year && (picked.item?.code ?? picked.derived?.code) === code;
                            if (!it && !d) return <td key={y.year} className="px-4 text-right text-faint">—</td>;
                            return (
                              <td key={y.year} className="p-0 text-right">
                                <button onClick={() => open({ year: y.year, item: it, derived: d })} title={d?.na_reason ? `Not available: ${d.na_reason}` : "Show where this comes from"}
                                  className={`num w-full px-4 py-1.5 text-right ${on ? "marker" : "hover:bg-accent-soft"} ${calc ? "font-semibold" : ""} ${v == null ? "text-faint" : ""}`}>
                                  {v == null ? "N/A" : money(v, c.currency, it?.kind)}
                                  {it && it.confidence < 0.7 && <span className="ml-1 font-bold text-amber" title="Needs review">!</span>}
                                  {it?.source_kind === "corrected" && <span className="ml-1 text-link" title="Corrected by you">✎</span>}
                                </button>
                              </td>
                            );
                          })}
                        </tr>
                      );
                    })}
                  </tbody>
                );
              })}
            </table>
          </div>
        )}
        {f && <Checks checks={f.checks} />}
      </section>

      {!picked && (
        <aside className="hidden xl:sticky xl:top-[68px] xl:flex xl:h-[calc(100vh-88px)] flex-col items-center justify-center rounded-lg border border-dashed border-rule px-10 text-center" aria-label="Where a figure comes from">
          <span aria-hidden className="marker num rounded px-3 py-1 text-[20px] font-semibold">1,234.50</span>
          <p className="mt-4 text-[16px] font-semibold">Click any figure to see where it comes from</p>
          <p className="mt-1.5 max-w-[40ch] text-muted">A printed figure opens the page of the report with the number highlighted. A calculated one shows the sum behind it, line by line.</p>
        </aside>
      )}
      {picked && (
        <aside className="xl:sticky xl:top-[68px] xl:h-[calc(100vh-88px)] flex min-h-[520px] flex-col gap-3" aria-label="Where this figure comes from">
          <Trace p={picked} companyId={id} currency={c.currency} unit={sc.label} onPart={(code) => {
            const y = years.find((y) => y.year === picked.year);
            if (y?.items[code]) open({ year: picked.year, item: y.items[code] });
          }} onClose={close} />
          {page && picked.item && (
            <div className="min-h-0 flex-1">
              <PageView docId={page.doc} page={page.page} boxes={picked.item.sources.filter((s) => s.bbox && s.page === page.page).map((s) => ({ bbox: s.bbox!, key: s.cell_id }))} />
            </div>
          )}
        </aside>
      )}
    </div>
  );
}

function Trace({ p, companyId, currency, unit, onPart, onClose }: { p: Picked; companyId: number; currency: string | null; unit: string; onPart: (code: string) => void; onClose: () => void }) {
  const { item, derived } = p;
  const src = item?.sources ?? [];
  const code = item?.code ?? derived?.code;
  return (
    <div className="rounded-lg border border-line bg-panel p-4">
      <div className="flex items-start gap-3">
        <div className="min-w-0">
          <p className="eyebrow">{derived ? "Calculated" : item?.source_kind === "corrected" ? "Corrected by you" : "Printed in the report"} · FY{p.year}</p>
          <p className="mt-0.5 text-[17px] font-bold">{item?.name ?? derived?.name}</p>
        </div>
        <button aria-label="Close" onClick={onClose} className="ml-auto rounded p-1 text-muted hover:bg-sunk"><X className="size-4" /></button>
      </div>
      <p className="num mt-1 text-[24px] font-bold tracking-tight">
        {(item?.value ?? derived?.value) == null ? "Not available" : money(item?.value ?? derived?.value, currency, item?.kind)}
        {(item?.value ?? derived?.value) != null && item?.kind !== "per_share" && <span className="ml-2 text-[13px] font-normal text-muted">{unit}</span>}
      </p>
      {derived && (
        <div className="mt-2 text-[13.5px]">
          <p className="text-muted">{derived.formula}</p>
          {derived.na_reason && <p className="mt-2 rounded-md bg-amber-soft px-3 py-2 text-amber">Not calculated: {derived.na_reason}.</p>}
          {derived.parts.length > 0 && (
            <table className="mt-2 w-full">
              <tbody>
                {derived.parts.map((x) => (
                  <tr key={x.code} className="border-t border-line">
                    <td className="w-5 py-1 text-muted">{x.sign > 0 ? "+" : "−"}</td>
                    <td><button onClick={() => onPart(x.code)} className="text-link underline decoration-rule underline-offset-2 hover:decoration-link">{x.name}</button></td>
                    <td className="num py-1 text-right">{money(Math.abs(x.value), currency)}</td>
                  </tr>
                ))}
                <tr className="border-t-2 border-rule font-semibold"><td className="py-1">=</td><td>{derived.name}</td><td className="num text-right">{money(derived.value, currency)}</td></tr>
              </tbody>
            </table>
          )}
          {derived.notes.map((n) => <p key={n} className="mt-2 text-[13px] text-muted">Note: {n}</p>)}
        </div>
      )}
      {item && (
        <div className="mt-2 space-y-1 text-[13.5px]">
          {src.map((s) => (
            <p key={s.cell_id} className="flex gap-2">
              <span className="min-w-0 flex-1 truncate text-muted" title={s.label}>{s.label}</span>
              <span className="num">{s.text}</span>
              <span className="text-faint">{s.page ? `p. ${s.page}` : s.ref}</span>
            </p>
          ))}
          {src.length > 1 && <p className="text-[13px] text-muted">These {src.length} printed lines are added together.</p>}
          {item.restates != null && <p className="text-[13px] text-amber">An earlier report showed {money(item.restates, currency)} for this year. The later report&rsquo;s figure is used.</p>}
          {src[0] && <Link href={`/c/${companyId}/review/${src[0].document_id}?cell=${src[0].cell_id}`} className="inline-block pt-1 text-link underline decoration-rule underline-offset-2">Open in working paper</Link>}
        </div>
      )}
      {code && <AskAbout focus={{ kind: "figure", code, year: p.year }} className="mt-3" />}
    </div>
  );
}

function Checks({ checks }: { checks: Check[] }) {
  const ran = checks.filter((c) => c.status !== "skip");
  const failed = ran.filter((c) => c.status === "fail");
  const warned = ran.filter((c) => c.status === "warn");
  if (!ran.length) return null;
  return (
    <details className="mt-3 rounded-lg border border-line bg-panel" open={failed.length > 0}>
      <summary className="flex items-center gap-2 px-4 py-2.5 font-medium">
        {failed.length ? <span className="text-red">{plural(failed.length, "check")} did not agree</span> : <span className="text-accent">✓ All {ran.length - warned.length} arithmetic checks agree</span>}
        {warned.length > 0 && <span className="text-amber">· {plural(warned.length, "note")}</span>}
        <span className="ml-auto text-[13px] font-normal text-muted">Show checks</span>
      </summary>
      <ul className="border-t border-line text-[13.5px]">
        {[...failed, ...warned, ...ran.filter((c) => c.status === "pass")].map((c) => (
          <li key={c.id} className="flex flex-wrap gap-x-3 border-b border-line px-4 py-1.5 last:border-0">
            <span className={`w-4 font-bold ${c.status === "pass" ? "text-accent" : c.status === "fail" ? "text-red" : "text-amber"}`}>{c.status === "pass" ? "✓" : "!"}</span>
            <span className="num w-14 text-muted">FY{c.year}</span>
            <span className="min-w-0 flex-1">{c.title}{c.status !== "pass" && <span className="block text-muted">{c.detail}</span>}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
