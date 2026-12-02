"use client";

import { ArrowDownRight, ArrowUpRight, CircleCheck, Minus, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { ChartCard, type ChartSeries, Spark } from "../../../../components/charts";
import { Ready, useAnalysis, useCompany } from "../../../../components/CompanyContext";
import { HealthCard } from "../../../../components/HealthCard";
import { PlainWords } from "../../../../components/PlainWords";
import { Chip, SEVERITY } from "../../../../components/Status";
import type { Flag, Move } from "../../../../lib/api";
import { axisNumber, fmt, ratioText, scaleFor, signed } from "../../../../lib/format";

type Tone = "good" | "bad" | "neutral";
type Delta = { text: string; tone: Tone; dir: 1 | -1 | 0 };
type TileData = { label: string; value: string; unit?: string; note?: string; delta?: Delta; spark?: number[]; href: string };

const UP_WORDS = new Set(["turned positive", "less negative", "from nil"]);

/** A move since last year, and whether that direction is good for this figure. */
function deltaOf(move: Move | undefined, better: "higher" | "lower"): Delta | undefined {
  if (!move) return undefined;
  const tone = (up: boolean): Tone => ((better === "higher") === up ? "good" : "bad");
  if (move.pct != null) return Math.abs(move.pct) < 0.005 ? { text: "no change", tone: "neutral", dir: 0 } : { text: `${signed(move.pct * 100)}%`, tone: tone(move.pct > 0), dir: move.pct > 0 ? 1 : -1 };
  if (move.pp != null) return Math.abs(move.pp) < 0.05 ? { text: "no change", tone: "neutral", dir: 0 } : { text: `${signed(move.pp)} pp`, tone: tone(move.pp > 0), dir: move.pp > 0 ? 1 : -1 };
  if (move.words) { const up = UP_WORDS.has(move.words); return { text: move.words, tone: move.words === "from nil" ? "neutral" : tone(up), dir: up ? 1 : -1 }; }
  return undefined;
}

const TONE: Record<Tone, string> = { good: "text-accent", bad: "text-red", neutral: "text-muted" };

function Tile({ t, against }: { t: TileData; against: number | null }) {
  const Arrow = t.delta?.dir === 1 ? ArrowUpRight : t.delta?.dir === -1 ? ArrowDownRight : Minus;
  return (
    <Link href={t.href} className="flex flex-col rounded-lg border border-line bg-panel p-4 hover:border-rule">
      <p className="text-[13px] text-muted">{t.label}</p>
      <div className="mt-1.5 flex items-end gap-2">
        <p className="whitespace-nowrap text-[23px] font-bold leading-none tracking-tight">{t.value}</p>
        {t.unit && <span className="whitespace-nowrap pb-px text-[12px] text-faint">{t.unit}</span>}
        {t.spark && <span className="ml-auto"><Spark values={t.spark} /></span>}
      </div>
      {t.delta && against ? (
        <p className="mt-2.5 flex flex-wrap items-center gap-x-1 text-[12.5px]">
          <Arrow aria-hidden className={`size-3.5 ${TONE[t.delta.tone]}`} />
          <span className={`font-semibold ${TONE[t.delta.tone]}`}>{t.delta.text}</span>
          <span className="text-muted">since FY{against}</span>
        </p>
      ) : <p className="mt-2.5 text-[12.5px] text-muted">{t.note ?? (against ? "" : "Add last year's report to see the change")}</p>}
    </Link>
  );
}

/** The flags that were raised, most serious first, with a way through to all the checks. */
function WatchBox({ flags, financial }: { flags: Flag[]; financial: boolean }) {
  const { href } = useCompany();
  const raised = flags.filter((f) => f.status === "flagged");
  const ran = flags.filter((f) => f.status === "clear").length + raised.length;
  return (
    <section aria-labelledby="h-watch" className="flex flex-col rounded-lg border border-line bg-panel p-4">
      <p className="eyebrow">Red flags</p>
      <h2 id="h-watch" className="mt-2 text-[20px] font-bold tracking-tight">{raised.length === 0 ? "Nothing raised" : `${raised.length} to look at`}</h2>
      {raised.length === 0 ? (
        <p className="mt-1 flex items-start gap-2"><CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
          {ran ? `None of the ${ran} warning-sign checks that could be run was raised.` : "No check could be run yet."}</p>
      ) : (
        <ul className="mt-2 border-t border-line">
          {raised.slice(0, 4).map((f) => {
            const look = SEVERITY[f.severity ?? "low"];
            return (
              <li key={f.code} className="border-b border-line last:border-0">
                <Link href={href("flags", { pick: f.code })} className="flex items-start gap-3 py-2.5 hover:bg-accent-soft/30">
                  <span className="w-[84px] shrink-0"><Chip look={look}>{look.label}</Chip></span>
                  <span className="min-w-0"><span className="font-semibold">{f.title}.</span> <span className="text-muted">{f.summary}</span></span>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      <p className="mt-auto pt-3 text-[13px]">
        <Link href={href("flags")} className="text-link underline decoration-rule underline-offset-2 hover:decoration-link">
          {raised.length > 4 ? `See all ${raised.length} flags and the other checks` : `See all ${flags.length} checks`}
        </Link>
        <span className="text-muted">{financial ? " · wording checks only for a finance company" : " · fixed rules, no AI"}</span>
      </p>
    </section>
  );
}

export default function OverviewPage() {
  return <Ready><Overview /></Ready>;
}

function Overview() {
  const { company: c, href } = useCompany();
  const a = useAnalysis();
  if (a.isError) return <p role="alert" className="text-red">{(a.error as Error).message}</p>;
  if (!a.data) return <p className="text-muted">Loading…</p>;
  const d = a.data;
  if (d.years.length === 0) {
    return (
      <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">
        {c.busy ? "Reading the report. The overview appears here when it finishes." : <>No figures yet. <Link href={href("reports")} className="text-link underline">Add a report</Link> to begin.</>}
      </p>
    );
  }

  const sc = scaleFor(c.currency);
  const years = [...d.years].sort((x, y) => x - y);
  const last = d.years[0];
  const against = d.years.includes(last - 1) ? last - 1 : null;
  const S = Object.fromEntries(d.series.map((s) => [s.code, s]));
  const R = Object.fromEntries(d.groups.flatMap((g) => g.ratios).map((r) => [r.code, r]));
  const at = (code: string, year: number) => S[code]?.points.find((p) => p.year === year)?.value ?? null;
  const amount = (v: number) => fmt(v / sc.divisor, Math.abs(v / sc.divisor) >= 100 ? 0 : sc.digits, sc.locale);
  const spark = (code: string) => { const v = S[code].points.map((p) => p.value).filter((x): x is number => x != null); return v.length >= 3 ? v : undefined; };
  const moveOf = (code: string) => S[code]?.moves.find((m) => m.year === last);

  const moneyTile = (code: string, label: string, pick: string): TileData => {
    const v = at(code, last);
    return { label, value: v == null ? "N/A" : amount(v), unit: v == null ? undefined : sc.label, note: v == null ? "Not in the uploaded reports" : undefined,
      delta: deltaOf(moveOf(code), "higher"), spark: spark(code), href: href("figures", { pick, year: last }) };
  };
  const ratioTile = (code: string, label: string): TileData => {
    const r = R[code].values[last];
    return { label, value: r.value != null ? ratioText(r.value, R[code].unit, c.currency) : (r.label ?? "N/A"), note: r.value == null ? r.na_reason ?? undefined : undefined,
      delta: r.value == null ? undefined : deltaOf(moveOf(code), "higher"), spark: spark(code), href: href("ratios", { pick: code, year: last }) };
  };
  const debtTile = (): TileData => {
    const v = at("net_debt", last), p = against ? at("net_debt", against) : null;
    const link = href("figures", { pick: "net_debt", year: last });
    if (v == null) return { label: "Net debt", value: "N/A", note: "No balance sheet for this year", href: link };
    let delta: Delta | undefined;
    if (p != null && p > 0 !== v > 0) delta = { text: v > 0 ? "was net cash" : "was net debt", tone: v > 0 ? "bad" : "good", dir: v > 0 ? 1 : -1 };
    else if (p != null && p !== 0) {
      const g = (Math.abs(v) - Math.abs(p)) / Math.abs(p);                       // growth of the debt, or of the cash pile
      delta = Math.abs(g) < 0.005 ? { text: "no change", tone: "neutral", dir: 0 } : { text: `${signed(g * 100)}%`, tone: (v > 0) === (g > 0) ? "bad" : "good", dir: g > 0 ? 1 : -1 };
    }
    return { label: v > 0 ? "Net debt" : "Net cash", value: amount(Math.abs(v)), unit: sc.label, delta, href: link };
  };
  // A bank or finance company lends and borrows as its business: EBITDA, cash from operations and net debt would mislead, so they are left out.
  const tiles = c.is_financial
    ? [moneyTile("revenue", "Revenue", "revenue"), moneyTile("pat", "Net profit", "pat"), ratioTile("net_margin", "Net margin"), ratioTile("roe", "Return on equity")]
    : [moneyTile("revenue", "Revenue", "revenue"), ratioTile("ebitda_margin", "EBITDA margin"), moneyTile("pat", "Net profit", "pat"),
      moneyTile("cfo", "Cash from operations", "cfo"), ratioTile("roe", "Return on equity"), debtTile()];

  // Chart values are put in the company's scale (crore or million), percentages as whole per cent.
  const inMoney = (code: string) => years.map((y) => { const v = at(code, y); return v == null ? null : v / sc.divisor; });
  const inPct = (code: string) => years.map((y) => { const v = at(code, y); return v == null ? null : v * 100; });
  const ofRatio = (code: string) => years.map((y) => R[code].values[y]?.value ?? null);
  const series = (...rows: [string, string, (number | null)[]][]): ChartSeries[] => rows.map(([key, name, values], i) => ({ key, name, values, color: `var(--s${i + 1})` }));
  const money = { format: (v: number) => fmt(v, Math.abs(v) >= 100 ? 0 : sc.digits, sc.locale), tick: axisNumber, years };
  const pct = { format: (v: number) => ratioText(v / 100, "pct", null), tick: (v: number, reach: number, step?: number) => `${axisNumber(v, reach, step)}%`, years };
  const days = { format: (v: number) => ratioText(v, "days", null), tick: axisNumber, years };
  const basis = (code: string) => R[code].values[last]?.basis;
  const need2 = "Needs the balance sheet for these years.";

  return (
    <div className="space-y-6">
      <section aria-label={`Key figures for FY${last}`}>
        <p className="eyebrow">FY{last} at a glance{d.scopes.length > 1 ? ` · ${d.scope} accounts` : ""}</p>
        <div className={`mt-2 grid grid-cols-2 gap-3 ${c.is_financial ? "md:grid-cols-4" : "md:grid-cols-3 2xl:grid-cols-6"}`}>{tiles.map((t) => <Tile key={t.label} t={t} against={against} />)}</div>
      </section>

      {d.health && (
        <div className="grid gap-4 xl:grid-cols-[minmax(0,7fr)_minmax(0,5fr)]">
          <HealthCard health={d.health} />
          <WatchBox flags={d.flags} financial={c.is_financial} />
        </div>
      )}

      <PlainWords />

      <section aria-labelledby="h-say" className="rounded-lg border border-line bg-panel p-4">
        <h2 id="h-say" className="text-[15px] font-semibold">What the numbers say</h2>
        {d.insights.length === 0 ? (
          <p className="mt-2 text-muted">Only one year is on file. <Link href={href("reports")} className="text-link underline">Add last year&rsquo;s report</Link> to see how the figures moved.</p>
        ) : (
          <ul className="mt-2 grid gap-x-8 gap-y-1.5 md:grid-cols-2">
            {d.insights.map((i) => (
              <li key={i.text} className="flex gap-2">
                {i.tone === "good" ? <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" /> : i.tone === "bad" ? <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-red" /> : <Minus aria-hidden className="mt-0.5 size-4 shrink-0 text-faint" />}
                <span><span className="sr-only">{i.tone === "good" ? "Good: " : i.tone === "bad" ? "Watch: " : ""}</span>{i.text}</span>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-[12.5px] text-muted">Worked out from the figures by fixed rules. No AI wrote these lines.</p>
      </section>

      {c.is_financial ? (
        <section aria-label="Charts" className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
          <ChartCard kind="columns" title="Revenue and profit" sub={`in ${sc.label}`} {...money}
            series={series(["revenue", "Revenue", inMoney("revenue")], ["pat", "Net profit", inMoney("pat")])} />
          <ChartCard kind="lines" title="Net margin" sub="net profit as per cent of revenue" {...pct} series={series(["net_margin", "Net margin", inPct("net_margin")])} />
          <ChartCard kind="lines" title="Return on equity" sub="per cent" {...pct} empty={need2} series={series(["roe", "Return on equity", inPct("roe")])} />
          <p className="text-[12.5px] text-muted md:col-span-2 2xl:col-span-3">
            The charts of EBITDA, cash from operations, debt and working capital are left out: for a bank or finance company they do not mean what they mean elsewhere.
            Every figure the report prints is still under <Link href={href("figures")} className="text-link underline">Figures</Link>.
          </p>
        </section>
      ) : (
      <section aria-label="Charts" className="grid gap-4 md:grid-cols-2 2xl:grid-cols-3">
        <ChartCard kind="columns" title="Revenue and profit" sub={`in ${sc.label}`} {...money}
          series={series(["revenue", "Revenue", inMoney("revenue")], ["ebitda", "EBITDA", inMoney("ebitda")], ["pat", "Net profit", inMoney("pat")])} />
        <ChartCard kind="lines" title="Margins" sub="per cent of revenue" {...pct}
          series={series(["gross_margin", basis("gross_margin") === "material margin" ? "Material margin" : "Gross margin", inPct("gross_margin")],
            ["ebitda_margin", "EBITDA margin", inPct("ebitda_margin")], ["net_margin", "Net margin", inPct("net_margin")])} />
        <ChartCard kind="columns" title="Profit into cash" sub={`in ${sc.label}`} {...money} empty="Needs the cash flow statement."
          series={series(["cfo", "Cash from operations", inMoney("cfo")], ["fcf", "Free cash flow", inMoney("fcf")], ["pat", "Net profit", inMoney("pat")])} />
        <ChartCard kind="columns" title="Debt" sub={`in ${sc.label} · below zero means more cash than debt`} {...money} empty={need2}
          series={series(["total_debt", "Total debt", inMoney("total_debt")], ["net_debt", "Net debt", inMoney("net_debt")])} />
        <ChartCard kind="lines" title="Returns" sub="per cent" {...pct} empty={need2}
          series={series(["roe", "Return on equity", inPct("roe")], ["roce", "Return on capital employed", inPct("roce")])} />
        <ChartCard kind="columns" title="Working capital days" sub={basis("dio") || basis("dpo") ? `days · ${basis("dio") ?? basis("dpo")}` : "days"} {...days} empty={need2}
          series={series(["dso", "Receivable days", ofRatio("dso")], ["dio", "Inventory days", ofRatio("dio")], ["dpo", "Payable days", ofRatio("dpo")])} />
      </section>
      )}
    </div>
  );
}
