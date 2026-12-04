"use client";

import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Pin, RotateCcw, Target, X } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AskAbout } from "../../../../../components/AskAbout";
import { Ready, useCompany } from "../../../../../components/CompanyContext";
import { Chip, SEVERITY } from "../../../../../components/Status";
import { api, send, type Changes, type WhatIfAfter, type WhatIfBase, type WhatIfFlag, type WhatIfLever, type WhatIfRun, type WhatIfScenario, type WhatIfSolve } from "../../../../../lib/api";
import { plural } from "../../../../../lib/format";

/** Scenarios travel in the address as text: "revenue_pct:-15,cost_pct:5;debt_abs:5000000000". The backend writes links in the same form. */
const plain = (v: number) => (Number.isInteger(v) ? String(v) : v.toFixed(4).replace(/0+$/, "").replace(/\.$/, ""));
const encode = (list: Changes[]) => list.map((ch) => Object.entries(ch).map(([k, v]) => `${k}:${plain(v)}`).join(",")).join(";");
function decode(text: string | null): Changes[] {
  return (text ?? "").split(";").map((chunk) => {
    const pairs = chunk.split(",").map((pair) => [pair.slice(0, Math.max(pair.indexOf(":"), 0)), Number(pair.slice(pair.indexOf(":") + 1))] as const);
    return Object.fromEntries(pairs.filter(([k, v]) => k && Number.isFinite(v)));
  }).filter((ch) => Object.keys(ch).length > 0);
}

/** A value that settles only after it has stopped changing, so that dragging a slider does not ask the backend at every step. */
function useSettled(value: string, ms: number) {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setSettled(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return settled;
}

const sign = (v: number) => (v > 0 ? "+" : v < 0 ? "−" : "");
/** How far a lever has been moved, in its own words: "−15%", "+2 points", "+30 days", or a level for the tax rate. */
function moved(l: WhatIfLever, v: number, changed: boolean) {
  if (l.unit === "rate") return `${v}%`;
  if (!changed) return "no change";
  const n = Math.abs(v);
  if (l.unit === "pct") return `${sign(v)}${n}%`;
  if (l.unit === "pp") return `${sign(v)}${n} ${n === 1 ? "point" : "points"}`;
  return `${sign(v)}${n} ${n === 1 ? "day" : "days"}`;
}

function LeverControl({ lever, value, onChange }: { lever: WhatIfLever; value: number | undefined; onChange: (v: number | null) => void }) {
  // A rate is a level, not a change: unmoved, its slider rests at today's rate.
  const rest = lever.unit === "rate" ? Math.round((lever.now ?? 0) * 1000) / 10 : 0;
  const at = value ?? rest;
  const changed = value !== undefined;
  const id = `lever-${lever.key}`;
  const take = (text: string) => {
    if (text.trim() === "" || !Number.isFinite(Number(text))) return onChange(null);
    const v = Math.min(Math.max(Number(text), lever.low), lever.high);
    onChange(Math.abs(v - rest) < 1e-9 ? null : v);
  };
  return (
    <div className="py-2.5">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <label htmlFor={id} className="font-medium">{lever.name}</label>
        {lever.now_shown && <span className="text-[12.5px] text-muted">now {lever.now_shown}</span>}
        <span className={`num ml-auto text-[13.5px] font-semibold ${changed ? "text-ink" : "text-faint"}`}>{moved(lever, at, changed)}</span>
        {changed && (
          <button onClick={() => onChange(null)} aria-label={`Put ${lever.name.toLowerCase()} back`} title="Put it back" className="self-center rounded p-0.5 text-muted hover:text-ink">
            <RotateCcw aria-hidden className="size-3.5" />
          </button>
        )}
      </div>
      <div className="mt-1 flex items-center gap-3">
        <input id={id} type="range" min={lever.low} max={lever.high} step={lever.step} value={at} onChange={(e) => take(e.target.value)} aria-describedby={`${id}-help`}
          className="h-1.5 w-full min-w-0 cursor-pointer accent-accent" />
        <input type="number" aria-label={`${lever.name}, typed in`} min={lever.low} max={lever.high} step={lever.step} value={at} onChange={(e) => take(e.target.value)}
          className="num w-[76px] shrink-0 rounded-md border border-line bg-panel px-2 py-1 text-right text-[13px]" />
      </div>
      <p id={`${id}-help`} className="mt-0.5 text-[12px] text-muted">{lever.help}</p>
    </div>
  );
}

/** How a row moved: the size of the change, coloured, and always with the word "better" or "worse" beside it. */
function Change({ r }: { r: WhatIfAfter }) {
  if (!r.moved) return <span className="text-faint">—</span>;
  const tone = r.good === true ? "text-accent" : r.good === false ? "text-red" : "text-muted";
  return (
    <span className={`whitespace-nowrap font-semibold ${tone}`}>
      {r.change ?? "changed"}
      {r.good != null && <span className="block text-[11px] font-medium sm:ml-1.5 sm:inline sm:text-[11.5px]">{r.good ? "better" : "worse"}</span>}
    </span>
  );
}

function Flags({ title, list, calm }: { title: string; list: WhatIfFlag[]; calm?: boolean }) {
  if (list.length === 0) return null;
  return (
    <div>
      <p className="text-[13px] font-semibold">{title}</p>
      <ul className="mt-1.5 space-y-1.5">
        {list.map((f) => (
          <li key={f.code} className="flex flex-wrap items-start gap-x-2 gap-y-1 text-[13.5px]">
            {calm ? <span className="rounded-full bg-accent-soft px-2 py-0.5 text-[12px] font-semibold text-accent">Clears</span> : <Chip look={SEVERITY[f.severity]}>{SEVERITY[f.severity].label}</Chip>}
            <span className="min-w-0 flex-1"><span className="font-medium">{f.title}.</span>{!calm && <span className="text-muted"> {f.summary}</span>}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function WhatIfPage() {
  return <Ready><Gate /></Ready>;
}

function Gate() {
  const { id, scope, gone, company: c, href } = useCompany();
  const params = useSearchParams();
  const base = useQuery({ queryKey: ["whatif", id, scope ?? null, c.busy], queryFn: () => api<WhatIfBase>(`/companies/${id}/whatif${scope ? `?scope=${scope}` : ""}`), enabled: !gone });
  if (base.isError) return <p role="alert" className="text-red">{(base.error as Error).message}</p>;
  if (!base.data) return <p className="text-muted">Loading…</p>;
  if (!base.data.ready) {
    return (
      <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">
        {c.busy ? "Reading the report. What if opens when it finishes." : base.data.reason}
        {!c.busy && c.series.length === 0 && <> <Link href={href("reports")} className="text-link underline">Add a report</Link>.</>}
      </p>
    );
  }
  // A link from an answer carries the changes in `d`. Opening such a link starts the sliders afresh from it.
  const d = params.get("d") ?? "";
  return <Bench key={d} base={base.data} start={decode(d)[0] ?? {}} />;
}

function Bench({ base, start }: { base: WhatIfBase; start: Changes }) {
  const { id, scope, gone } = useCompany();
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const [draft, setDraft] = useState<Changes>(start);
  const pinned = decode(params.get("s")).slice(0, 4);
  const draftKey = encode([draft]);
  const settled = useSettled(draftKey, 180);
  const pinnedKey = encode(pinned);
  const run = useQuery({
    queryKey: ["whatif-run", id, scope ?? null, settled, pinnedKey],
    queryFn: () => send<WhatIfRun>("POST", `/companies/${id}/whatif`, { scope, scenarios: [{ changes: decode(settled)[0] ?? {} }, ...decode(pinnedKey).map((changes) => ({ changes }))] }),
    placeholderData: keepPreviousData, enabled: !gone,
  });

  const sliders = base.levers.filter((l) => l.slider);
  const groups = [...new Set(sliders.map((l) => l.group))];
  const set = (key: string, value: number | null) => setDraft((old) => {
    const next = { ...old };
    if (value == null) delete next[key]; else next[key] = value;
    if (!("debt_abs" in next) && !("debt_pct" in next)) delete next.debt_rate;      // a rate on new debt means nothing without the debt
    return next;
  });
  const setPinned = (list: Changes[]) => {
    const q = new URLSearchParams(params.toString());
    if (list.length) q.set("s", encode(list)); else q.delete("s");
    router.replace(`${path}${q.toString() ? `?${q.toString()}` : ""}`, { scroll: false });
  };

  const now = run.data?.scenarios[0];
  const kept: WhatIfScenario[] = run.data && run.data.scenarios.length === pinned.length + 1 ? run.data.scenarios.slice(1) : [];
  const stale = run.isPlaceholderData || settled !== draftKey;
  const touched = Object.keys(draft).length > 0;
  const already = pinned.some((p) => encode([p]) === draftKey);

  return (
    <div className="space-y-6">
      <section aria-labelledby="h-whatif">
        <div className="flex flex-wrap items-end gap-x-4 gap-y-1">
          <h2 id="h-whatif" className="text-[18px] font-bold">What if · FY{base.year}</h2>
          <p className="text-[13px] text-muted">The latest year, worked out again after a change</p>
        </div>
        <p className="mt-1 max-w-[85ch] text-[13px] text-muted">
          Move a lever and every figure below is reworked by fixed rules. No AI is used. It shows the direction and the rough size of an effect. It is not a forecast.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <span className="text-[13px] text-muted">Try</span>
          {base.presets.map((p) => (
            <button key={p.key} onClick={() => setDraft(p.changes)} aria-pressed={encode([p.changes]) === draftKey}
              className="rounded-md border border-line bg-panel px-3 py-1.5 text-left text-[13px] hover:border-rule aria-pressed:border-accent">
              <span className="font-semibold">{p.name}</span><span className="text-muted"> · {p.says}</span>
            </button>
          ))}
          {touched && (
            <button onClick={() => setDraft({})} className="inline-flex items-center gap-1.5 rounded-md px-2 py-1.5 text-[13px] font-medium text-muted hover:text-ink">
              <RotateCcw aria-hidden className="size-3.5" />Put everything back
            </button>
          )}
          <AskAbout focus={{ kind: "scenario" }} className="ml-auto">Ask a what-if in words</AskAbout>
        </div>
      </section>

      <div className="grid items-start gap-6 lg:grid-cols-[minmax(300px,380px)_minmax(0,1fr)]">
        <div className="space-y-4">
          {groups.map((g) => (
            <fieldset key={g} className="min-w-0 rounded-lg border border-line bg-panel px-4 pb-1 pt-3">
              <legend className="eyebrow float-left w-full">{g}</legend>
              <div className="clear-both divide-y divide-line">
                {sliders.filter((l) => l.group === g).map((l) => <LeverControl key={l.key} lever={l} value={draft[l.key]} onChange={(v) => set(l.key, v)} />)}
              </div>
            </fieldset>
          ))}
          {now && touched && (
            <p aria-hidden className={`sticky bottom-2 z-10 flex flex-wrap items-baseline gap-x-4 gap-y-0.5 rounded-lg border border-rule bg-panel px-3 py-2 text-[13px] shadow-md transition-opacity lg:hidden ${stale ? "opacity-60" : ""}`}>
              {[1, 3].map((i) => (
                <span key={base.rows[i].code}><span className="text-muted">{base.rows[i].name}</span> <span className="num font-semibold">{now.rows[i].shown}</span> <span className={`num font-semibold ${now.rows[i].good === false ? "text-red" : now.rows[i].good ? "text-accent" : "text-muted"}`}>{now.rows[i].change ?? ""}</span></span>
              ))}
              <a href="#h-result" className="ml-auto font-medium text-link underline decoration-rule underline-offset-2">See all</a>
            </p>
          )}
        </div>

        <section aria-labelledby="h-result" className="min-w-0 space-y-4">
          <h3 id="h-result" className="sr-only scroll-mt-20">The result</h3>
          {run.isError && <p role="alert" className="text-red">{(run.error as Error).message}</p>}
          {!now && !run.isError && <p className="text-muted">Working it out…</p>}
          {now && (
            <div className={`space-y-4 transition-opacity ${stale ? "opacity-60" : ""}`} aria-busy={stale}>
              <p aria-live="polite" className="rounded-lg border border-line bg-panel px-4 py-3 text-[15px] font-medium">{now.summary}</p>

              {now.parts.length > 0 && (
                <ul className="flex flex-wrap items-center gap-2" aria-label="What is changed">
                  {now.parts.map((p) => (
                    <li key={p.key} className="inline-flex items-center gap-1 rounded-full bg-sunk py-0.5 pl-2.5 pr-1 text-[12.5px] font-medium">
                      {p.text}
                      <button onClick={() => set(p.key, null)} aria-label={`Take away: ${p.text}`} className="rounded-full p-0.5 text-muted hover:text-ink"><X aria-hidden className="size-3.5" /></button>
                    </li>
                  ))}
                  <li>
                    <button onClick={() => setPinned([...pinned, draft])} disabled={!touched || already || pinned.length >= 4}
                      className="inline-flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1 text-[12.5px] font-semibold enabled:hover:border-accent disabled:text-faint">
                      <Pin aria-hidden className="size-3.5" />{already ? "Kept below" : pinned.length >= 4 ? "Four kept already" : "Keep to compare"}
                    </button>
                  </li>
                </ul>
              )}

              {now.notes.length > 0 && (
                <ul className="space-y-1.5 rounded-lg bg-amber-soft px-4 py-3 text-[13.5px] text-amber">{now.notes.map((n) => <li key={n}>{n}</li>)}</ul>
              )}

              <div className="relative overflow-x-auto rounded-lg border border-line bg-panel">
                <table className="w-full text-[12.5px] sm:text-[13.5px]">
                  <caption className="sr-only">Each measure for FY{base.year}: as it is, after the change, and how far it moved</caption>
                  <thead>
                    <tr className="border-b border-rule text-right text-[12.5px] text-muted [&>th]:px-1.5 [&>th]:py-2 [&>th]:font-medium sm:[&>th]:px-4">
                      <th scope="col" className="text-left">Measure</th><th scope="col">Now</th><th scope="col">After</th><th scope="col">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {base.rows.map((row, i) => {
                      const r = now.rows[i];
                      return (
                        <tr key={row.code} className="border-t border-line align-top first:border-t-0 [&>*]:px-1.5 [&>*]:py-1.5 sm:[&>*]:px-4">
                          <th scope="row" className="text-left font-medium">{row.name}</th>
                          <td className="num text-right text-muted">{row.shown}</td>
                          <td className={`num text-right ${r.moved ? "font-semibold" : "text-muted"}`}>{r.shown}</td>
                          <td className="num text-right"><Change r={r} /></td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              <div className="space-y-3 rounded-lg border border-line bg-panel px-4 py-3">
                <p className="eyebrow">Red flags</p>
                <Flags title={`Would be raised (${now.flags_on.length})`} list={now.flags_on} />
                <Flags title={`Would clear (${now.flags_off.length})`} list={now.flags_off} calm />
                {now.flags_on.length + now.flags_off.length === 0 && (
                  <p className="text-[13.5px] text-muted">
                    No flag switches on or off. {base.flags.length === 0 ? "None is raised on the figures today." : `${plural(base.flags.length, "flag")} raised on the figures today ${base.flags.length === 1 ? "stays" : "stay"} as ${base.flags.length === 1 ? "it is" : "they are"}.`}
                  </p>
                )}
                <p className="text-[12px] text-muted">Only the flags worked out from the figures are tested here. The two fraud and distress scores and the notes to read are left out.</p>
              </div>
            </div>
          )}
        </section>
      </div>

      {pinned.length > 0 && (
        <section aria-labelledby="h-kept">
          <h3 id="h-kept" className="text-[16px] font-bold">Kept side by side <span className="font-normal text-muted">({pinned.length} of 4)</span></h3>
          <p className="mt-1 max-w-[85ch] text-[13px] text-muted">Each one starts from the real FY{base.year} on its own. They are kept in the address of this page, so a bookmark brings them back.</p>
          <div className="relative mt-3 overflow-x-auto rounded-lg border border-line bg-panel">
            <table className="w-full text-[13.5px]">
              <caption className="sr-only">The kept scenarios, measure by measure</caption>
              <thead>
                <tr className="border-b border-rule align-bottom text-right [&>th]:px-2 [&>th]:py-2 sm:[&>th]:px-4">
                  <th scope="col" className="text-left text-[12.5px] font-medium text-muted">Measure</th>
                  <th scope="col" className="text-[12.5px] font-medium text-muted">Now</th>
                  {pinned.map((p, i) => (
                    <th key={encode([p])} scope="col" className="min-w-[150px] max-w-[220px] font-semibold">
                      <span className="block text-[13px] leading-snug">{kept[i]?.name ?? "…"}</span>
                      <span className="mt-1 flex justify-end gap-3 text-[12px] font-medium">
                        <button onClick={() => setDraft(p)} className="text-link underline decoration-rule underline-offset-2">Load</button>
                        <button onClick={() => setPinned(pinned.filter((_, n) => n !== i))} aria-label={`Remove ${kept[i]?.name ?? "this scenario"}`} className="text-muted hover:text-ink">Remove</button>
                      </span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {base.rows.map((row, r) => (
                  <tr key={row.code} className="border-t border-line first:border-t-0 [&>*]:px-2 [&>*]:py-1.5 sm:[&>*]:px-4">
                    <th scope="row" className="text-left font-medium">{row.name}</th>
                    <td className="num text-right text-muted">{row.shown}</td>
                    {pinned.map((p, i) => {
                      const cell = kept[i]?.rows[r];
                      const tone = !cell?.moved ? "text-muted" : cell.good === true ? "font-semibold text-accent" : cell.good === false ? "font-semibold text-red" : "font-semibold";
                      return (
                        <td key={encode([p])} className={`num text-right ${tone}`}>
                          {cell?.shown ?? "…"}{cell?.moved && cell.good != null && <span className="sr-only"> ({cell.good ? "better" : "worse"})</span>}
                        </td>
                      );
                    })}
                  </tr>
                ))}
                {(["flags_on", "flags_off"] as const).map((which) => (
                  <tr key={which} className="border-t border-rule align-top [&>*]:px-2 [&>*]:py-1.5 sm:[&>*]:px-4">
                    <th scope="row" className="text-left font-medium">{which === "flags_on" ? "Flags raised" : "Flags cleared"}</th>
                    <td className="text-right text-muted">—</td>
                    {pinned.map((p, i) => (
                      <td key={encode([p])} className="text-right text-[12.5px]">
                        {!kept[i] ? "…" : kept[i][which].length === 0 ? <span className="text-muted">None</span> : kept[i][which].map((f) => <span key={f.code} className="block">{f.title}</span>)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[12px] text-muted">Green is a move for the better, red a move for the worse, against the figures as they are now.</p>
        </section>
      )}

      <TippingPoint base={base} onLoad={setDraft} />

      <details className="rounded-lg border border-line bg-panel px-4 py-3">
        <summary className="font-semibold">What the model assumes</summary>
        <ul className="mt-2 max-w-[85ch] list-disc space-y-1 pl-5 text-[13.5px] marker:text-faint">{base.assumptions.map((a) => <li key={a}>{a}</li>)}</ul>
      </details>
    </div>
  );
}

/** The other way round: how far one lever can move before a measure crosses a line. */
function TippingPoint({ base, onLoad }: { base: WhatIfBase; onLoad: (ch: Changes) => void }) {
  const { id, scope } = useCompany();
  const levers = base.levers.filter((l) => l.slider && l.unit !== "rate");
  const rows = base.rows.filter((r) => r.before.value != null);
  const [lever, setLever] = useState(levers[0]?.key ?? "");
  const [row, setRow] = useState(rows.find((r) => r.code === "interest_cover")?.code ?? rows.find((r) => r.code === "pat")?.code ?? rows[0]?.code ?? "");
  const [below, setBelow] = useState(true);
  const [target, setTarget] = useState("2");
  const picked = rows.find((r) => r.code === row);
  const money = picked?.unit === "money";
  const typed = Number(target);
  const find = useMutation({
    mutationFn: () => send<WhatIfSolve>("POST", `/companies/${id}/whatif/solve`, { scope, lever, row, below, side: 0, target: money ? 0 : picked?.unit === "pct" ? typed / 100 : typed }),
  });
  if (levers.length === 0 || rows.length === 0) return null;
  const pick = "rounded-md border border-line bg-panel px-2 py-1.5 text-[13.5px]";
  const found = find.data;
  return (
    <section aria-labelledby="h-tip" className="rounded-lg border border-line bg-panel px-4 py-4">
      <h3 id="h-tip" className="flex items-center gap-2 text-[16px] font-bold"><Target aria-hidden className="size-4 text-muted" />Find the tipping point</h3>
      <p className="mt-1 max-w-[85ch] text-[13px] text-muted">How far can one thing move before a measure crosses a line? Everything else is held as it is.</p>
      <form onSubmit={(e) => { e.preventDefault(); find.mutate(); }} className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-2 text-[13.5px]">
        <label htmlFor="tip-lever">How far can</label>
        <select id="tip-lever" value={lever} onChange={(e) => { setLever(e.target.value); find.reset(); }} className={pick}>
          {levers.map((l) => <option key={l.key} value={l.key}>{l.name.toLowerCase()}</option>)}
        </select>
        <label htmlFor="tip-row">move before</label>
        <select id="tip-row" value={row} onChange={(e) => { setRow(e.target.value); find.reset(); }} className={pick}>
          {rows.map((r) => <option key={r.code} value={r.code}>{r.name.toLowerCase()}</option>)}
        </select>
        <select aria-label="Which side of the line" value={below ? "below" : "above"} onChange={(e) => { setBelow(e.target.value === "below"); find.reset(); }} className={pick}>
          <option value="below">falls below</option><option value="above">rises above</option>
        </select>
        {money ? <span className="font-medium">zero</span> : (
          <span className="inline-flex items-center gap-1">
            <input aria-label="The line" type="number" step="any" value={target} onChange={(e) => { setTarget(e.target.value); find.reset(); }} className={`num w-[84px] text-right ${pick}`} />
            <span className="text-muted">{picked?.unit === "pct" ? "%" : picked?.unit === "x" ? "×" : picked?.unit === "days" ? "days" : ""}</span>
          </span>
        )}
        <button type="submit" disabled={find.isPending || (!money && (target.trim() === "" || !Number.isFinite(typed)))}
          className="rounded-md bg-accent px-3 py-1.5 font-semibold text-white enabled:hover:opacity-90 disabled:opacity-50">{find.isPending ? "Looking…" : "Find it"}</button>
        <span className="text-[12.5px] text-muted">It is {picked?.shown} today.</span>
      </form>
      <div aria-live="polite">
        {find.isError && <p role="alert" className="mt-3 text-[13.5px] text-red">{(find.error as Error).message}</p>}
        {found && !found.found && <p className="mt-3 text-[14px] font-medium">{found.why}</p>}
        {found?.found && found.scenario && (
          <div className="mt-3 border-t border-line pt-3">
            <p className="text-[15px] font-medium">The line is reached with {found.scenario.described.join(" and ")}.</p>
            <p className="mt-1 max-w-[85ch] text-[13.5px] text-muted">At that point: {found.scenario.effect}</p>
            <button onClick={() => onLoad(found.scenario!.changes)} className="mt-2 text-[13.5px] font-semibold text-link underline decoration-rule underline-offset-2">Put this on the sliders</button>
          </div>
        )}
      </div>
    </section>
  );
}
