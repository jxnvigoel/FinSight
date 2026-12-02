"use client";

import { useEffect, useRef, useState } from "react";

/**
 * Charts drawn by hand in SVG. Rules they follow:
 * one y-axis per chart, thin marks, a legend for two or more series, a hover and keyboard readout,
 * and a table view of the same numbers. Series colours come from --s1..--s4 in a fixed order.
 */
export type ChartSeries = { key: string; name: string; color: string; values: (number | null)[] };
type Shared = {
  years: number[];              // oldest first
  series: ChartSeries[];
  format: (v: number) => string; // full value, for the readout and the table
  tick: (v: number, reach: number, step?: number) => string;
  height?: number;
};

function useWidth() {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => setWidth(Math.round(entry.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, width] as const;
}

/** Round axis steps: 0, 50, 100, 150 and not 0, 47, 94. */
export function niceTicks(min: number, max: number, count = 4): number[] {
  if (!(max > min)) max = min + 1;
  const raw = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const n = raw / mag;
  const step = (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * mag;
  const lo = Math.floor(min / step + 1e-9) * step;
  const hi = Math.ceil(max / step - 1e-9) * step;
  const out: number[] = [];
  for (let i = 0; lo + i * step <= hi + step / 2; i++) out.push(+(lo + i * step).toPrecision(12));
  return out;
}

const numbers = (series: ChartSeries[]) => series.flatMap((s) => s.values).filter((v): v is number => v != null);

function Readout({ x, width, year, series, index, format, line }: { x: number; width: number; year: number; series: ChartSeries[]; index: number; format: (v: number) => string; line?: boolean }) {
  return (
    <div role="status" className="pointer-events-none absolute top-1 z-10 w-max max-w-[220px] -translate-x-1/2 rounded-md border border-rule bg-panel px-2.5 py-1.5 text-[12.5px] shadow-lg"
      style={{ left: Math.min(Math.max(x, 96), Math.max(96, width - 96)) }}>
      <p className="font-semibold">FY{year}</p>
      {series.map((s) => (
        <p key={s.key} className="flex items-center gap-1.5">
          <span aria-hidden className={line ? "h-0.5 w-3 rounded-full" : "size-2 rounded-[2px]"} style={{ background: s.color }} />
          <span className="num font-semibold">{s.values[index] == null ? "—" : format(s.values[index]!)}</span>
          <span className="text-muted">{s.name}</span>
        </p>
      ))}
    </div>
  );
}

const label = (year: number, series: ChartSeries[], i: number, format: (v: number) => string) =>
  `FY${year}: ${series.map((s) => `${s.name} ${s.values[i] == null ? "not available" : format(s.values[i]!)}`).join(", ")}`;

/** Grouped columns from a zero baseline. With `caps`, each column carries its value and the y-axis is dropped. */
export function Columns({ years, series, format, tick, height = 190, caps = false }: Shared & { caps?: boolean }) {
  const [ref, width] = useWidth();
  const [on, setOn] = useState<number | null>(null);
  const vals = numbers(series);
  const ticks = niceTicks(Math.min(0, ...vals), Math.max(0, ...vals));
  const lo = ticks[0], hi = ticks[ticks.length - 1];
  const reach = Math.max(Math.abs(lo), Math.abs(hi));
  const m = { l: caps ? 6 : 48, r: 6, t: caps ? 20 : 8, b: caps && lo < 0 ? 36 : 22 };
  const pw = Math.max(0, width - m.l - m.r), ph = height - m.t - m.b;
  const y = (v: number) => m.t + ph * (1 - (v - lo) / (hi - lo));
  const band = pw / Math.max(1, years.length);
  const n = series.length;
  const bar = Math.max(3, Math.min(24, (band * 0.72 - 2 * (n - 1)) / n));
  const group = n * bar + 2 * (n - 1);
  const col = (x: number, v: number) => {
    const y0 = y(0), y1 = y(v), r = Math.min(4, bar / 2, Math.abs(y1 - y0)), d = v >= 0 ? r : -r; // rounded data end, square at the baseline
    return `M${x},${y0}V${y1 + d}Q${x},${y1} ${x + r},${y1}H${x + bar - r}Q${x + bar},${y1} ${x + bar},${y1 + d}V${y0}Z`;
  };
  return (
    <div ref={ref} className="relative" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="group" aria-label="Column chart. Use Tab to step through the years.">
          {!caps && ticks.map((t) => (
            <g key={t}>
              <line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} stroke="var(--line)" />
              <text x={m.l - 6} y={y(t) + 3.5} textAnchor="end" fontSize="11" fill="var(--muted)" className="num">{tick(t, reach, ticks.length > 1 ? ticks[1] - ticks[0] : undefined)}</text>
            </g>
          ))}
          {years.map((yr, i) => {
            const x0 = m.l + i * band;
            return (
              <g key={yr} opacity={on === null || on === i ? 1 : 0.45}>
                {on === i && <rect x={x0 + 2} y={m.t} width={Math.max(0, band - 4)} height={ph} rx="4" fill="var(--sunk)" />}
                {series.map((s, j) => {
                  const v = s.values[i];
                  if (v == null) return null;
                  const x = x0 + (band - group) / 2 + j * (bar + 2);
                  return (
                    <g key={s.key}>
                      <path d={col(x, v)} fill={s.color} />
                      {caps && <text x={x + bar / 2} y={v >= 0 ? y(v) - 5 : y(v) + 13} textAnchor="middle" fontSize="11.5" fill="var(--ink)" className="num">{format(v)}</text>}
                    </g>
                  );
                })}
                <text x={x0 + band / 2} y={height - 6} textAnchor="middle" fontSize="11" fill="var(--muted)" className="num">FY{yr}</text>
              </g>
            );
          })}
          <line x1={m.l} x2={width - m.r} y1={y(0)} y2={y(0)} stroke="var(--rule)" />
          {years.map((yr, i) => (
            <rect key={yr} x={m.l + i * band} y={0} width={band} height={height} fill="transparent" tabIndex={0} role="img" aria-label={label(yr, series, i, format)}
              className="outline-none focus-visible:stroke-[var(--link)] focus-visible:stroke-2" onPointerEnter={() => setOn(i)} onPointerMove={() => setOn(i)}
              onPointerLeave={() => setOn(null)} onFocus={() => setOn(i)} onBlur={() => setOn(null)} />
          ))}
        </svg>
      )}
      {on !== null && !caps && <Readout x={m.l + (on + 0.5) * band} width={width} year={years[on]} series={series} index={on} format={format} />}
    </div>
  );
}

/** Lines over the years. One y-axis; a crosshair snaps to the nearest year and reads out every series. */
export function Lines({ years, series, format, tick, height = 190 }: Shared) {
  const [ref, width] = useWidth();
  const [on, setOn] = useState<number | null>(null);
  const vals = numbers(series);
  let low = Math.min(...vals), high = Math.max(...vals);
  if (low >= 0 && low <= high * 0.6) low = 0;   // start at zero when zero is near, so slopes are not exaggerated
  if (low === high) { low -= Math.abs(low) * 0.1 || 1; high += Math.abs(high) * 0.1 || 1; }
  const ticks = niceTicks(low, high);
  const lo = ticks[0], hi = ticks[ticks.length - 1];
  const reach = Math.max(Math.abs(lo), Math.abs(hi));
  const last = years.length - 1;
  const m = { l: 48, r: 58, t: 10, b: 22 };
  const pw = Math.max(0, width - m.l - m.r), ph = height - m.t - m.b;
  const x = (i: number) => m.l + (last === 0 ? pw / 2 : 14 + (i * (pw - 28)) / last);
  const y = (v: number) => m.t + ph * (1 - (v - lo) / (hi - lo));
  const slice = last === 0 ? pw : (pw - 28) / last;
  const path = (s: ChartSeries) => {
    let d = "", pen = false;
    s.values.forEach((v, i) => { if (v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${x(i)},${y(v)}`; pen = true; });
    return d;
  };
  // Value labels at the line ends, only when they are far enough apart to stay beside their own line.
  const ends = series.map((s) => ({ s, v: s.values[last] })).filter((e): e is { s: ChartSeries; v: number } => e.v != null).sort((a, b) => y(a.v) - y(b.v));
  const roomy = ends.every((e, i) => i === 0 || y(e.v) - y(ends[i - 1].v) >= 13);
  return (
    <div ref={ref} className="relative" style={{ height }}>
      {width > 0 && (
        <svg width={width} height={height} role="group" aria-label="Line chart. Use Tab to step through the years.">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} stroke={t === 0 ? "var(--rule)" : "var(--line)"} />
              <text x={m.l - 6} y={y(t) + 3.5} textAnchor="end" fontSize="11" fill="var(--muted)" className="num">{tick(t, reach, ticks.length > 1 ? ticks[1] - ticks[0] : undefined)}</text>
            </g>
          ))}
          {years.map((yr, i) => <text key={yr} x={x(i)} y={height - 6} textAnchor="middle" fontSize="11" fill="var(--muted)" className="num">FY{yr}</text>)}
          {on !== null && <line x1={x(on)} x2={x(on)} y1={m.t} y2={m.t + ph} stroke="var(--rule)" />}
          {series.map((s) => <path key={s.key} d={path(s)} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" />)}
          {series.map((s) => s.values.map((v, i) => v == null ? null : (
            <circle key={`${s.key}${i}`} cx={x(i)} cy={y(v)} r={on === i ? 5 : 4} fill={s.color} stroke="var(--panel)" strokeWidth="2" />
          )))}
          {roomy && ends.map((e) => <text key={e.s.key} x={x(last) + 9} y={y(e.v) + 4} fontSize="11.5" fill="var(--ink)" className="num">{format(e.v)}</text>)}
          {years.map((yr, i) => (
            <rect key={yr} x={x(i) - slice / 2} y={0} width={slice} height={height} fill="transparent" tabIndex={0} role="img" aria-label={label(yr, series, i, format)}
              className="outline-none focus-visible:stroke-[var(--link)] focus-visible:stroke-2" onPointerEnter={() => setOn(i)} onPointerMove={() => setOn(i)}
              onPointerLeave={() => setOn(null)} onFocus={() => setOn(i)} onBlur={() => setOn(null)} />
          ))}
        </svg>
      )}
      {on !== null && <Readout x={x(on)} width={width} year={years[on]} series={series} index={on} format={format} line />}
    </div>
  );
}

/** A card holding one chart, its legend, and the same numbers as a table. */
export function ChartCard({ title, sub, kind, empty, ...chart }: Shared & { title: string; sub: string; kind: "columns" | "lines"; empty?: string }) {
  const [table, setTable] = useState(false);
  const series = chart.series.filter((s) => s.values.some((v) => v != null));
  const usable = series.length > 0;
  return (
    <figure className="flex flex-col rounded-lg border border-line bg-panel p-4">
      <div className="flex items-start gap-3">
        <figcaption className="min-w-0">
          <h3 className="text-[15px] font-semibold">{title}</h3>
          <p className="text-[12.5px] text-muted">{sub}</p>
        </figcaption>
        {usable && (
          <button onClick={() => setTable(!table)} aria-pressed={table}
            className="ml-auto shrink-0 rounded border border-line px-2 py-0.5 text-[12px] text-muted hover:border-rule hover:text-ink">{table ? "Chart" : "Table"}</button>
        )}
      </div>
      {!usable ? (
        <p className="mt-3 flex flex-1 items-center rounded-md bg-sunk/60 px-3 py-6 text-[13px] text-muted">{empty ?? "The uploaded reports do not have the figures for this chart."}</p>
      ) : (
        <>
          {series.length > 1 && (
            <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-muted">
              {series.map((s) => (
                <li key={s.key} className="flex items-center gap-1.5">
                  <span aria-hidden className={kind === "lines" ? "h-0.5 w-3.5 rounded-full" : "size-2.5 rounded-[2px]"} style={{ background: s.color }} />{s.name}
                </li>
              ))}
            </ul>
          )}
          <div className="mt-3">
            {table ? (
              <div className="overflow-x-auto" style={{ minHeight: chart.height ?? 190 }}>
                <table className="w-full text-[13px]">
                  <thead><tr className="border-b border-rule text-right text-muted [&>th]:px-2 [&>th]:py-1 [&>th]:font-medium"><th className="text-left"><span className="sr-only">Series</span></th>{chart.years.map((y) => <th key={y}>FY{y}</th>)}</tr></thead>
                  <tbody>
                    {series.map((s) => (
                      <tr key={s.key} className="border-b border-line last:border-0 [&>*]:px-2 [&>*]:py-1.5">
                        <th scope="row" className="text-left font-normal">{s.name}</th>
                        {s.values.map((v, i) => <td key={chart.years[i]} className="num text-right">{v == null ? "—" : chart.format(v)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : kind === "lines" ? <Lines {...chart} series={series} /> : <Columns {...chart} series={series} />}
          </div>
        </>
      )}
    </figure>
  );
}

/** A tiny trend line for a stat tile: the shape of the years, with the latest year marked. */
export function Spark({ values }: { values: number[] }) {
  const w = 68, h = 22, lo = Math.min(...values), hi = Math.max(...values);
  const x = (i: number) => 3 + (i * (w - 6)) / (values.length - 1);
  const y = (v: number) => (hi === lo ? h / 2 : 3 + (h - 6) * (1 - (v - lo) / (hi - lo)));
  return (
    <svg width={w} height={h} aria-hidden className="shrink-0">
      <polyline points={values.map((v, i) => `${x(i)},${y(v)}`).join(" ")} fill="none" stroke="var(--faint)" strokeWidth="1.5" strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(values.length - 1)} cy={y(values[values.length - 1])} r="2.5" fill="var(--accent)" />
    </svg>
  );
}
