"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowLeftRight, Check, Info } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { ChartCard } from "../../components/charts";
import { Chip, ratingOf, SEVERITY } from "../../components/Status";
import { api, type Company, type CompareArea, type CompareLine, type CompareSide, type Comparison } from "../../lib/api";
import { axisNumber, moneyWords, periodLabel, plural, ratioText, signed } from "../../lib/format";

type Side = "a" | "b";
/** The two companies keep one colour each, in every table and chart. The name beside the mark says which is which. */
const COLOR: Record<Side, string> = { a: "var(--s1)", b: "var(--s2)" };

function Dot({ side }: { side: Side }) {
  return <span aria-hidden className="inline-block size-2.5 shrink-0 rounded-[2px]" style={{ background: COLOR[side] }} />;
}

const scoped = (c: CompareSide) => (c.scope ? `?scope=${c.scope}` : "");

function Value({ line, side, co }: { line: CompareLine; side: Side; co: CompareSide }) {
  const v = line[side], words = side === "a" ? line.a_text : line.b_text;
  if (v == null) return <span className="text-[12.5px] text-muted">{words ?? "not available"}</span>;
  const text = line.kind === "growth" ? `${signed(v * 100)}%` : ratioText(v, line.unit, null);
  const body = <span className={`num ${line.winner === side ? "font-bold" : ""}`}>{text}</span>;
  return line.kind === "ratio"
    ? <Link href={`/c/${co.id}/ratios${scoped(co)}${co.scope ? "&" : "?"}pick=${line.code}&year=${co.year}`} title={`See how ${co.short} gets this`}
        className="underline decoration-rule decoration-dotted underline-offset-[3px] hover:decoration-link">{body}</Link>
    : body;
}

function Ahead({ winner, d }: { winner: CompareLine["winner"]; d: Comparison }) {
  if (winner === "tie") return <span className="text-muted">Even</span>;
  if (!winner) return <span className="text-faint" title="Not judged">—</span>;
  return <span className="inline-flex items-center gap-1.5 font-semibold"><Dot side={winner} /><Check aria-hidden className="size-3.5 text-accent" />{d[winner].short}</span>;
}

function AreaTable({ area, d }: { area: CompareArea; d: Comparison }) {
  return (
    <section aria-labelledby={`h-area-${area.key}`} className="rounded-lg border border-line bg-panel">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 pt-3">
        <h3 id={`h-area-${area.key}`} className="text-[16px] font-bold">{area.name}</h3>
        <p className="text-[13px] text-muted">
          {area.winner == null ? "Nothing here could be judged" : <>{d.a.short} <span className="num font-semibold text-ink">{area.a_points}</span> · {d.b.short} <span className="num font-semibold text-ink">{area.b_points}</span>{area.ties > 0 && <> · {area.ties} even</>}</>}
        </p>
      </div>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className="border-y border-line text-left text-[12px] text-muted [&>th]:px-2 [&>th]:py-1.5 [&>th]:font-medium [&>th:first-child]:pl-4 sm:[&>th]:px-4">
              <th>Measure</th>
              <th className="text-right"><span className="inline-flex items-center gap-1.5"><Dot side="a" />{d.a.short}</span></th>
              <th className="text-right"><span className="inline-flex items-center gap-1.5"><Dot side="b" />{d.b.short}</span></th>
              <th>Ahead</th>
            </tr>
          </thead>
          <tbody>
            {area.lines.map((x) => (
              <tr key={x.code} className="border-b border-line align-top last:border-0 [&>*]:px-2 [&>*]:py-2 [&>*:first-child]:pl-4 sm:[&>*]:px-4">
                <th scope="row" className="text-left font-normal">
                  {x.name}
                  <span className="block text-[12px] leading-snug text-muted">{x.note ?? (x.better === "higher" ? "higher is better" : x.better === "lower" ? "lower is better" : "neither way is simply better")}</span>
                </th>
                <td className="max-w-[180px] text-right"><Value line={x} side="a" co={d.a} /></td>
                <td className="max-w-[180px] text-right"><Value line={x} side="b" co={d.b} /></td>
                <td className="sm:whitespace-nowrap"><Ahead winner={x.winner} d={d} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Amounts, each in its own money. Set against each other only in one currency, or with a rate the reader gives. */
function Sizes({ d, onRate }: { d: Comparison; onRate: (rate: string, from: string) => void }) {
  const cur = d.currency!;
  const from = cur.a === "USD" || cur.b === "USD" ? "USD" : cur.b!, to = from === cur.a ? cur.b! : cur.a!;
  const [rate, setRate] = useState(cur.rate ? String(cur.rate) : "");
  const linked = cur.same || cur.rate != null;
  const larger = (t: number) => {
    const m = t >= 1 ? t : 1 / t;
    if (m < 1.05) return "About the same";
    return <><span className="font-semibold">{(t >= 1 ? d.a : d.b).short}</span>, <span className="num">{m >= 100 ? Math.round(m).toLocaleString("en-US") : m.toFixed(1)}×</span></>;
  };
  return (
    <section aria-labelledby="h-sizes" className="rounded-lg border border-line bg-panel">
      <div className="px-4 pt-3">
        <h3 id="h-sizes" className="text-[16px] font-bold">Size</h3>
        <p className="mt-0.5 max-w-[85ch] text-[13px] text-muted">Amounts are not scored: bigger is not better. They show how alike the two are in scale.</p>
        {!cur.same && (
          <form className="mt-2 flex flex-wrap items-center gap-2 text-[13.5px]" onSubmit={(e) => { e.preventDefault(); onRate(rate.trim(), from); }}>
            <label htmlFor="rate" className="font-medium">1 {from} =</label>
            <input id="rate" inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} placeholder="rate" aria-describedby="rate-note"
              className="num w-24 rounded-md border border-rule bg-panel px-2 py-1 outline-none focus:border-accent" />
            <span>{to}</span>
            <button className="rounded-md border border-rule px-2.5 py-1 font-semibold hover:border-ink disabled:opacity-50" disabled={!(Number(rate) > 0) && rate !== ""}>{cur.rate ? "Change rate" : "Use this rate"}</button>
            <span id="rate-note" className="basis-full text-[12.5px] text-muted">
              {cur.rate ? `Amounts of ${d.b.short} are turned into ${cur.a} at this rate. Clear the box to remove it.` : "No rate is assumed. Enter the year's average rate to set the amounts side by side."}
            </span>
          </form>
        )}
      </div>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className="border-y border-line text-left text-[12px] text-muted [&>th]:px-2 [&>th]:py-1.5 [&>th]:font-medium [&>th:first-child]:pl-4 sm:[&>th]:px-4">
              <th>Figure</th>
              <th className="text-right"><span className="inline-flex items-center gap-1.5"><Dot side="a" />{d.a.short}</span></th>
              <th className="text-right"><span className="inline-flex items-center gap-1.5"><Dot side="b" />{d.b.short}</span></th>
              {linked && !cur.same && <th className="text-right">{d.b.short}, in {cur.a}</th>}
              {linked && <th>Larger</th>}
            </tr>
          </thead>
          <tbody>
            {d.sizes.map((x) => (
              <tr key={x.code} className="border-b border-line last:border-0 [&>*]:px-2 [&>*]:py-2 [&>*:first-child]:pl-4 sm:[&>*]:px-4">
                <th scope="row" className="text-left font-normal">{x.name}</th>
                <td className="num whitespace-nowrap text-right">{x.a == null ? "—" : moneyWords(x.a, d.a.currency)}</td>
                <td className="num whitespace-nowrap text-right">{x.b == null ? "—" : moneyWords(x.b, d.b.currency)}</td>
                {linked && !cur.same && <td className="num whitespace-nowrap text-right">{x.b_in_a == null ? "—" : moneyWords(x.b_in_a, d.a.currency)}</td>}
                {linked && <td className="whitespace-nowrap">{x.times == null ? <span className="text-faint">—</span> : larger(x.times)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Result({ d, onRate }: { d: Comparison; onRate: (rate: string, from: string) => void }) {
  const v = d.verdict!;
  const head = (side: Side) => {
    const c = d[side];
    return (
      <div className="min-w-0">
        <p className="flex items-center gap-2 text-[16px] font-bold"><Dot side={side} /><Link href={`/c/${c.id}${scoped(c)}`} className="truncate hover:underline">{c.name}</Link></p>
        <p className="text-[13px] text-muted">
          FY{c.year}{c.period_end ? `, year to ${periodLabel(Number(c.period_end.slice(0, 4)), c.period_end)}` : ""} · {c.scope} · {c.currency}
        </p>
      </div>
    );
  };
  const unitOf = { pct: { format: (x: number) => ratioText(x / 100, "pct", null), tick: (x: number, reach: number, step?: number) => `${axisNumber(x, reach, step)}%`, scale: 100 },
    x: { format: (x: number) => ratioText(x, "x", null), tick: axisNumber, scale: 1 }, days: { format: (x: number) => ratioText(x, "days", null), tick: axisNumber, scale: 1 } };
  return (
    <div className="mt-6 space-y-5">
      <div className="grid gap-x-8 gap-y-3 sm:grid-cols-2">{head("a")}{head("b")}</div>

      <section aria-labelledby="h-verdict" className="rounded-lg border border-line bg-panel p-4">
        <h2 id="h-verdict" className="eyebrow">What the figures say</h2>
        <p className="mt-1 max-w-[80ch] text-[17px] font-semibold leading-snug">{v.headline}</p>
        <ul className="mt-1.5 max-w-[80ch] space-y-0.5">{v.points.map((p) => <li key={p}>{p}</li>)}</ul>
        <div className="mt-4 grid gap-x-10 gap-y-4 lg:grid-cols-2">
          <div>
            <h3 className="text-[13px] font-semibold">Area by area</h3>
            <table className="mt-1 w-full text-[13.5px]">
              <thead>
                <tr className="border-b border-rule text-left text-[12px] text-muted [&>th]:py-1 [&>th]:pr-3 [&>th]:font-medium">
                  <th>Area</th><th className="text-right">{d.a.short}</th><th className="text-right">{d.b.short}</th><th className="text-right">Even</th><th className="pl-3">Ahead</th>
                </tr>
              </thead>
              <tbody>
                {d.areas.map((x) => (
                  <tr key={x.key} className="border-b border-line last:border-0 [&>*]:py-1.5 [&>*]:pr-3">
                    <th scope="row" className="text-left font-normal"><a href={`#h-area-${x.key}`} className="underline decoration-rule decoration-dotted underline-offset-[3px] hover:decoration-link">{x.name}</a></th>
                    <td className="num text-right">{x.a_points}</td><td className="num text-right">{x.b_points}</td><td className="num text-right text-muted">{x.ties}</td>
                    <td className="whitespace-nowrap pl-3"><Ahead winner={x.winner} d={d} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {v.differences.length > 0 && (
            <div>
              <h3 className="text-[13px] font-semibold">The widest gaps</h3>
              <dl className="mt-1 space-y-2 text-[13.5px]">
                {v.differences.map((x) => (
                  <div key={x.code}>
                    <dt className="flex items-center gap-1.5 font-semibold"><Dot side={x.winner} />{x.name}</dt>
                    <dd className="text-muted">{x.text}</dd>
                  </div>
                ))}
              </dl>
            </div>
          )}
        </div>
      </section>

      <section aria-labelledby="h-fair" className="rounded-lg border border-line bg-sunk/60 p-4">
        <h2 id="h-fair" className="flex items-center gap-1.5 text-[14px] font-bold"><Info aria-hidden className="size-4 text-muted" />Before you lean on the score</h2>
        <ul className="mt-1.5 max-w-[90ch] list-disc space-y-1 pl-5 text-[13.5px]">{d.caveats.map((c) => <li key={c}>{c}</li>)}</ul>
      </section>

      {d.a.health && d.b.health && (
        <section aria-labelledby="h-health" className="rounded-lg border border-line bg-panel">
          <h2 id="h-health" className="px-4 pt-3 text-[16px] font-bold">Financial health, line by line</h2>
          <p className="px-4 text-[13px] text-muted">Each company&apos;s own health card and red flags, which look at its latest years on file{d.a.year !== d.a.years[0] || d.b.year !== d.b.years[0] ? ", not only the year compared above" : ""}.</p>
          <div className="mt-2 overflow-x-auto">
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="border-y border-line text-left text-[12px] text-muted [&>th]:px-2 [&>th]:py-1.5 [&>th]:font-medium [&>th:first-child]:pl-4 sm:[&>th]:px-4">
                  <th><span className="sr-only">Line</span></th>
                  <th className="w-[42%]"><span className="inline-flex items-center gap-1.5"><Dot side="a" />{d.a.short}</span></th>
                  <th className="w-[42%]"><span className="inline-flex items-center gap-1.5"><Dot side="b" />{d.b.short}</span></th>
                </tr>
              </thead>
              <tbody>
                {[{ key: "all", name: "Overall", a: { rating: d.a.health.rating, headline: d.a.health.headline, label: d.a.health.label }, b: { rating: d.b.health.rating, headline: d.b.health.headline, label: d.b.health.label } },
                  ...d.health.map((h) => ({ ...h, a: { ...h.a, label: null as string | null }, b: { ...h.b, label: null as string | null } }))].map((h) => (
                  <tr key={h.key} className={`border-b border-line align-top last:border-0 [&>*]:px-2 [&>*]:py-2 [&>*:first-child]:pl-4 sm:[&>*]:px-4 ${h.key === "all" ? "bg-sunk/40" : ""}`}>
                    <th scope="row" className="text-left font-semibold sm:whitespace-nowrap">{h.name}</th>
                    {(["a", "b"] as const).map((s) => {
                      const look = ratingOf(h[s].rating);
                      return <td key={s}><Chip look={look}>{h[s].label ?? look.label}</Chip><span className="mt-1 block text-[13px] text-muted">{h[s].headline}</span></td>;
                    })}
                  </tr>
                ))}
                <tr className="align-top [&>*]:px-2 [&>*]:py-2 [&>*:first-child]:pl-4 sm:[&>*]:px-4">
                  <th scope="row" className="text-left font-semibold sm:whitespace-nowrap">Red flags</th>
                  {(["a", "b"] as const).map((s) => (
                    <td key={s}>
                      {d[s].flags.length === 0 ? <span className="text-muted">None raised</span> : (
                        <ul className="space-y-1">
                          {d[s].flags.map((f) => (
                            <li key={f.code} className="flex flex-wrap items-center gap-1.5">
                              <Chip look={SEVERITY[f.severity ?? "low"]}>{SEVERITY[f.severity ?? "low"].label}</Chip>
                              <Link href={`/c/${d[s].id}/flags${scoped(d[s])}${d[s].scope ? "&" : "?"}pick=${f.code}`} className="text-link underline decoration-rule underline-offset-2">{f.title}</Link>
                            </li>
                          ))}
                        </ul>
                      )}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="space-y-4">
        <h2 className="text-[18px] font-bold">Measure by measure</h2>
        {d.areas.map((x) => <AreaTable key={x.key} area={x} d={d} />)}
      </div>

      {d.sizes.length > 0 && d.currency && <Sizes key={`${d.currency.rate}`} d={d} onRate={onRate} />}

      {d.charts.length > 0 && (
        <section aria-labelledby="h-years">
          <h2 id="h-years" className="text-[18px] font-bold">Through the years</h2>
          <p className="mt-0.5 text-[13px] text-muted">The same ratio for both, for every year on file.</p>
          <div className="mt-3 grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
            {d.charts.map((c) => {
              const u = unitOf[c.unit];
              const on = (list: (number | null)[]) => list.map((x) => (x == null ? null : x * u.scale));
              return (
                <ChartCard key={c.code} kind="lines" title={c.name} sub={c.unit === "pct" ? "per cent" : c.unit === "x" ? "times" : "days"} years={c.years} format={u.format} tick={u.tick}
                  series={[{ key: "a", name: d.a.short, color: COLOR.a, values: on(c.a) }, { key: "b", name: d.b.short, color: COLOR.b, values: on(c.b) }]} />
              );
            })}
          </div>
        </section>
      )}
    </div>
  );
}

export default function ComparePage() {
  const params = useSearchParams();
  const router = useRouter();
  const list = useQuery({ queryKey: ["companies"], queryFn: () => api<Company[]>("/companies") });
  const ready = (list.data ?? []).filter((c) => c.series.length > 0);
  const id = (k: string) => { const n = Number(params.get(k)); return ready.some((c) => c.id === n) ? n : null; };
  const a = id("a"), b = id("b");
  const set = (changes: Record<string, string | null>) => {
    const q = new URLSearchParams(params.toString());
    for (const [k, val] of Object.entries(changes)) { if (val) q.set(k, val); else q.delete(k); }
    router.replace(`/compare?${q.toString()}`, { scroll: false });
  };
  const query = new URLSearchParams({ a: String(a), b: String(b) });
  for (const [from, to] of [["sa", "scope_a"], ["sb", "scope_b"], ["rate", "rate"], ["from", "rate_from"]]) { const val = params.get(from); if (val) query.set(to, val); }
  const q = useQuery({ queryKey: ["compare", query.toString()], queryFn: () => api<Comparison>(`/compare?${query.toString()}`), enabled: a != null && b != null && a !== b });
  const d = a != null && b != null && a !== b ? q.data : undefined;

  const pick = (side: Side, chosen: number | null, other: number | null) => {
    const co = ready.find((c) => c.id === chosen);
    const scope = params.get(side === "a" ? "sa" : "sb") ?? co?.scopes[0];
    return (
      <div className="min-w-0 flex-1 basis-[260px]">
        <label htmlFor={`pick-${side}`} className="flex items-center gap-1.5 text-[12.5px] font-medium text-muted"><Dot side={side} />{side === "a" ? "First company" : "Second company"}</label>
        <select id={`pick-${side}`} value={chosen ?? ""} onChange={(e) => set({ [side]: e.target.value || null, [side === "a" ? "sa" : "sb"]: null, rate: null, from: null })}
          className="mt-1 w-full rounded-md border border-rule bg-panel px-2.5 py-2 text-[15px] font-semibold outline-none focus:border-accent">
          <option value="">Choose a company…</option>
          {ready.map((c) => <option key={c.id} value={c.id} disabled={c.id === other}>{c.name}</option>)}
        </select>
        {co && co.scopes.length > 1 && (
          <div role="group" aria-label={`Accounts of ${co.name}`} className="mt-1.5 inline-flex rounded-md border border-line p-0.5 text-[12.5px]">
            {co.scopes.map((s) => (
              <button key={s} onClick={() => set({ [side === "a" ? "sa" : "sb"]: s })} aria-pressed={scope === s}
                className={`rounded px-2 py-0.5 capitalize ${scope === s ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:text-ink"}`}>{s}</button>
            ))}
          </div>
        )}
      </div>
    );
  };

  return (
    <main className="mx-auto max-w-[1200px] px-4 py-8 sm:px-6">
      <h1 className="text-[26px] font-bold tracking-tight">Compare two companies</h1>
      <p className="mt-1 max-w-[75ch] text-muted">
        The same ratios for the same year, side by side. Ratios and growth need no currency, so an Indian and a US company can be compared as they are.
      </p>
      {list.isError && <p role="alert" className="mt-6 rounded-md bg-red-soft px-4 py-3 text-red">{(list.error as Error).message}</p>}
      {list.isSuccess && ready.length < 2 ? (
        <p className="mt-6 rounded-lg border border-line bg-panel px-4 py-6 text-muted">
          {ready.length === 0 ? "No company has figures yet." : `Only ${ready[0].name} has figures so far.`} Comparing needs two. <Link href="/" className="text-link underline">Upload a report</Link> for another company.
        </p>
      ) : (
        <div className="mt-5 flex flex-wrap items-start gap-3">
          {pick("a", a, b)}
          <button onClick={() => set({ a: b ? String(b) : null, b: a ? String(a) : null, sa: params.get("sb"), sb: params.get("sa") })} disabled={a == null && b == null}
            aria-label="Swap the two companies" title="Swap the two" className="mt-[22px] rounded-md border border-line p-2 text-muted hover:border-rule hover:text-ink disabled:opacity-40">
            <ArrowLeftRight aria-hidden className="size-4" />
          </button>
          {pick("b", b, a)}
        </div>
      )}
      {list.isSuccess && ready.length >= 2 && (a == null || b == null) && (
        <p className="mt-6 rounded-lg border border-dashed border-rule px-4 py-6 text-muted">Choose two companies. {plural(ready.length, "company", "companies")} {ready.length === 1 ? "has" : "have"} figures on file.</p>
      )}
      {q.isError && d === undefined && a != null && b != null && <p role="alert" className="mt-6 rounded-md bg-red-soft px-4 py-3 text-red">{(q.error as Error).message}</p>}
      {a != null && b != null && q.isPending && <p className="mt-6 text-muted">Comparing…</p>}
      {d && !d.ready && <p className="mt-6 rounded-lg border border-line bg-panel px-4 py-6 text-muted">{(d.a.year == null ? d.a : d.b).name} has no figures yet, so there is nothing to compare.</p>}
      {d && d.ready && <Result d={d} onRate={(rate, from) => set({ rate: rate || null, from: rate ? from : null })} />}
    </main>
  );
}
