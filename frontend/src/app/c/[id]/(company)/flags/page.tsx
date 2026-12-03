"use client";

import { BookOpen, ChevronDown, CircleCheck, CircleDashed, Search } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { AskAbout } from "../../../../../components/AskAbout";
import { Ready, useAnalysis, useCompany } from "../../../../../components/CompanyContext";
import { FactList } from "../../../../../components/HealthCard";
import { Investigation, PageHits } from "../../../../../components/Investigation";
import { PageView } from "../../../../../components/PageView";
import { Chip, SEVERITY } from "../../../../../components/Status";
import type { Flag, Screen } from "../../../../../lib/api";
import { plural, signed } from "../../../../../lib/format";

const minus = (v: number, digits = 2) => `${v < 0 ? "−" : ""}${Math.abs(v).toFixed(digits)}`;

/** Where a score sits against its two lines. The track is neutral: the verdict beside it carries the status. */
function ZoneScale({ value, min, max, cuts, zones, here }: { value: number; min: number; max: number; cuts: [number, number]; zones: [string, string, string]; here: number }) {
  const at = (v: number) => ((Math.min(max, Math.max(min, v)) - min) / (max - min)) * 100;
  const edges = [min, cuts[0], cuts[1], max];
  return (
    <div className="mt-3 max-w-[520px]" role="img" aria-label={`The score is ${minus(value)}, in the zone called ${zones[here]}. The lines are at ${minus(cuts[0])} and ${minus(cuts[1])}.`}>
      <div className="relative h-9">
        <span className="num absolute bottom-0 -translate-x-1/2 text-[12.5px] font-semibold" style={{ left: `clamp(18px, ${at(value)}%, calc(100% - 18px))` }}>
          {minus(value)}{value < min || value > max ? (value < min ? " ←" : " →") : ""}
        </span>
      </div>
      <div className="relative flex h-3 gap-[2px]">
        {zones.map((z, i) => (
          <span key={z} className={`h-full rounded-[3px] ${i === here ? "bg-rule" : "bg-sunk"}`} style={{ width: `${at(edges[i + 1]) - at(edges[i])}%` }} />
        ))}
        <span aria-hidden className="absolute -top-1 -bottom-1 w-[3px] -translate-x-1/2 rounded-full bg-ink ring-2 ring-panel" style={{ left: `${at(value)}%` }} />
      </div>
      <div className="mt-1 flex gap-[2px] text-[12px] text-muted">
        {zones.map((z, i) => <span key={z} className={`truncate ${i === here ? "font-semibold text-ink" : ""}`} style={{ width: `${at(edges[i + 1]) - at(edges[i])}%` }}>{z}</span>)}
      </div>
      <div className="relative mt-0.5 h-4 text-[11.5px] text-faint">
        {cuts.map((c) => <span key={c} className="num absolute -translate-x-1/2" style={{ left: `${at(c)}%` }}>{minus(c)}</span>)}
      </div>
    </div>
  );
}

const SCALE = {
  // Beneish: higher is worse. Altman: lower is worse. `order` maps the zone to its place on the track, left to right.
  BENEISH: { min: -4, max: 0, cuts: [-2.22, -1.78] as [number, number], zones: ["No sign", "Grey", "Flag"] as [string, string, string], order: { clear: 0, grey: 1, flag: 2 } },
  ALTMAN: { min: 0, max: 6, cuts: [1.1, 2.6] as [number, number], zones: ["Distress", "Grey", "Safe"] as [string, string, string], order: { flag: 0, grey: 1, clear: 2 } },
};
const ZONE_LOOK = { flag: SEVERITY.high, grey: SEVERITY.low, clear: { label: "Clear", Icon: CircleCheck, text: "text-accent", soft: "bg-accent-soft" } };

function ScorePanel({ s }: { s: Screen }) {
  const scale = SCALE[s.code];
  const beneish = s.code === "BENEISH";
  // Beneish parts are read against "no change" (1 for an index, 0 for accruals); Altman parts simply add up.
  const effect = (p: Screen["parts"][number]) => (p.value == null ? null : p.weight * (beneish ? p.value - p.neutral : p.value));
  return (
    <section id={`score-${s.code}`} aria-labelledby={`h-${s.code}`} className="scroll-mt-20 rounded-lg border border-line bg-panel p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h3 id={`h-${s.code}`} className="text-[16px] font-bold">{s.name}</h3>
        {s.value != null && s.zone ? <Chip look={ZONE_LOOK[s.zone]}>{s.zone === "flag" ? "Flag" : s.zone === "grey" ? "Grey zone" : "Clear"}</Chip>
          : <Chip look={{ Icon: CircleDashed, text: "text-muted", soft: "bg-sunk" }}>Not available</Chip>}
      </div>
      {s.value != null && s.zone ? (
        <>
          <p className="mt-1">{s.verdict}.</p>
          <ZoneScale value={s.value} min={scale.min} max={scale.max} cuts={scale.cuts} zones={scale.zones} here={scale.order[s.zone]} />
        </>
      ) : <p className="mt-1 text-muted">The score {s.na_reason}. No part is filled in with a guess.</p>}

      {s.parts.length > 0 && (
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-[13px] md:min-w-[560px]">
            <thead>
              <tr className="border-b border-rule text-left [&>th]:py-1.5 [&>th]:pr-3 [&>th]:font-semibold">
                <th>Part</th><th className="hidden md:table-cell">How it is worked out</th><th className="text-right">Value</th><th className="hidden text-right sm:table-cell">Weight</th>
                <th className="text-right">{beneish ? "Push on the score" : "Adds to the score"}</th>
              </tr>
            </thead>
            <tbody>
              {s.parts.map((p) => {
                const e = effect(p);
                return (
                  <tr key={p.code} className="border-b border-line align-top last:border-0">
                    <th scope="row" className="py-1.5 pr-3 text-left font-normal">
                      <span className="font-semibold">{p.code}</span> <span className="text-muted">{p.name}</span>
                      {s.driver === p.code && <span className="ml-2 whitespace-nowrap rounded bg-amber-soft px-1.5 py-px text-[11px] font-medium text-amber">{beneish ? "biggest push up" : "weakest part"}</span>}
                      <span className="block text-[12px] text-muted md:hidden">{p.formula}</span>
                      {p.note && <span className="block text-[12px] text-muted">{p.note}</span>}
                    </th>
                    <td className="hidden py-1.5 pr-3 text-muted md:table-cell">{p.formula}</td>
                    <td className="num py-1.5 pr-3 text-right">{p.value == null ? <span className="whitespace-normal text-muted">not available: {p.missing}</span> : minus(p.value, 3)}</td>
                    <td className="num hidden py-1.5 pr-3 text-right text-muted sm:table-cell">{minus(p.weight, 3)}</td>
                    <td className="num py-1.5 text-right">{e == null ? "—" : signed(e, 3)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 max-w-[85ch] text-[12.5px] text-muted">
        {beneish ? "The push is measured against a year with no change in any part, which scores −2.48. " : "The score is the sum of the last column. "}{s.caveat}
      </p>
    </section>
  );
}

function FlagCard({ f, picked, wanted, onPage }: { f: Flag; picked: boolean; wanted: boolean; onPage: (doc: number, page: number) => void }) {
  const look = SEVERITY[f.severity ?? "low"];
  // Open when a link asked for it, until the reader opens or closes it by hand.
  const [chosen, setChosen] = useState<boolean | null>(null);
  const open = f.can_investigate && (chosen ?? wanted);
  return (
    <li id={`flag-${f.code}`} className={`scroll-mt-20 rounded-lg border bg-panel p-4 ${picked ? "border-rule ring-2 ring-accent-soft" : "border-line"}`}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
        <Chip look={look}>{look.label}</Chip>
        <h3 className="min-w-0 flex-1 basis-[260px] text-[15.5px] font-bold leading-snug">{f.title}</h3>
      </div>
      <p className="mt-1.5 max-w-[80ch]">{f.summary}</p>
      <FactList facts={f.numbers} className="mt-3" />
      <PageHits hits={f.pages} onPage={onPage} className="mt-3" />
      <dl className="mt-3 grid gap-x-8 gap-y-2 text-[13px] md:grid-cols-2">
        <div><dt className="font-semibold">Why it matters</dt><dd className="text-muted">{f.why}</dd></div>
        <div><dt className="font-semibold">What to check</dt><dd className="text-muted">{f.check}</dd></div>
      </dl>
      <div className="mt-3 flex flex-wrap gap-2">
        {f.can_investigate && (
          <button onClick={() => setChosen(!open)} aria-expanded={open} aria-controls={`case-${f.code}`}
            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-rule bg-panel px-2.5 py-1 text-[12.5px] font-semibold hover:border-ink">
            <Search aria-hidden className="size-3.5" />{open ? "Hide what was found" : "Look into it"}
            <ChevronDown aria-hidden className={`size-3.5 text-muted transition-transform ${open ? "rotate-180" : ""}`} />
          </button>
        )}
        <AskAbout focus={{ kind: "flag", code: f.code }}>Ask about this flag</AskAbout>
      </div>
      {open && <Investigation code={f.code} onPage={onPage} />}
    </li>
  );
}

/** A note whose amounts are not read as figures: where it is, and what to hold its total against. */
function NoteCard({ f, picked, onPage }: { f: Flag; picked: boolean; onPage: (doc: number, page: number) => void }) {
  return (
    <li id={`flag-${f.code}`} className={`scroll-mt-20 rounded-lg border bg-panel p-4 ${picked ? "border-rule ring-2 ring-accent-soft" : "border-line"}`}>
      <div className="flex flex-wrap items-start gap-x-3 gap-y-1.5">
        <Chip look={{ Icon: BookOpen, text: "text-muted", soft: "bg-sunk" }}>To read</Chip>
        <h3 className="min-w-0 flex-1 basis-[260px] text-[15.5px] font-bold leading-snug">{f.title}</h3>
      </div>
      <p className="mt-1.5 max-w-[80ch]">{f.summary}</p>
      <FactList facts={f.numbers} className="mt-3" />
      <PageHits hits={f.pages} onPage={onPage} className="mt-3" />
      <dl className="mt-3 grid gap-x-8 gap-y-2 text-[13px] md:grid-cols-2">
        <div><dt className="font-semibold">Why it matters</dt><dd className="text-muted">{f.why}</dd></div>
        <div><dt className="font-semibold">What to check</dt><dd className="text-muted">{f.check}</dd></div>
      </dl>
      <AskAbout focus={{ kind: "flag", code: f.code }} className="mt-3">Ask about this note</AskAbout>
    </li>
  );
}

export default function FlagsPage() {
  return <Ready><Flags /></Ready>;
}

function Flags() {
  const { company: c, href } = useCompany();
  const params = useSearchParams();
  const pick = params.get("pick");
  const wanted = params.get("case") ? pick : null;      // a link that asks for a flag's investigation to be open
  const a = useAnalysis();
  const [page, setPage] = useState<{ doc: number; page: number } | null>(null);
  const ready = !!a.data;
  useEffect(() => {
    if (ready && pick) document.getElementById(`flag-${pick}`)?.scrollIntoView({ block: "center" });
  }, [ready, pick]);
  if (a.isError) return <p role="alert" className="text-red">{(a.error as Error).message}</p>;
  if (!a.data) return <p className="text-muted">Loading…</p>;
  const d = a.data;
  if (d.years.length === 0) {
    return <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">{c.busy ? "Reading the report. The checks run when it finishes." : <>No figures yet. <Link href={href("reports")} className="text-link underline">Add a report</Link>.</>}</p>;
  }
  const raised = d.flags.filter((f) => f.status === "flagged");
  const clear = d.flags.filter((f) => f.status === "clear");
  const notes = d.flags.filter((f) => f.status === "skipped" && f.pages.length > 0);
  const skipped = d.flags.filter((f) => f.status === "skipped" && f.pages.length === 0);
  const onPage = (doc: number, p: number) => setPage({ doc, page: p });
  const quiet = (list: Flag[], open: boolean, title: string, note: string) => list.length > 0 && (
    <details open={open || list.some((f) => f.code === pick)} className="group rounded-lg border border-line bg-panel">
      <summary className="flex items-center gap-2 px-4 py-3 font-semibold">{title} <span className="font-normal text-muted">({list.length})</span><span className="ml-auto text-[13px] font-normal text-muted group-open:hidden">Show</span></summary>
      <p className="px-4 text-[13px] text-muted">{note}</p>
      <ul className="mt-2 border-t border-line">
        {list.map((f) => (
          <li key={f.code} id={`flag-${f.code}`} className={`scroll-mt-20 border-b border-line px-4 py-2.5 last:border-0 ${f.code === pick ? "bg-accent-soft/40" : ""}`}>
            <p className="font-medium">{f.title}</p>
            <p className="text-[13px] text-muted">{f.summary}</p>
          </li>
        ))}
      </ul>
    </details>
  );

  return (
    <div className={`grid gap-6 ${page ? "xl:grid-cols-[minmax(0,1fr)_minmax(400px,40%)]" : ""}`}>
      <div className="min-w-0 space-y-5">
        <section aria-labelledby="h-flags">
          <div className="flex flex-wrap items-end gap-x-4 gap-y-1">
            <h2 id="h-flags" className="text-[18px] font-bold">Red flags{d.years.length ? ` · FY${d.years[0]}` : ""}</h2>
            <p className="text-[13px] text-muted">{plural(raised.length, "flag")} raised · {clear.length} clear{notes.length ? ` · ${plural(notes.length, "note")} to read` : ""} · {skipped.length} could not be run</p>
          </div>
          <p className="mt-1 max-w-[85ch] text-[13px] text-muted">
            {c.is_financial ? "For a bank or finance company only the report's wording is checked: the rules on the figures do not fit its statements. "
              : "Fixed rules run over the figures and over the report's wording. No AI decides what is flagged. "}
            A flag is a reason to read further, not proof that something is wrong.
          </p>
          {raised.length === 0 ? (
            <p className="mt-3 flex items-center gap-2 rounded-lg border border-line bg-panel px-4 py-4">
              <CircleCheck aria-hidden className="size-5 shrink-0 text-accent" />None of the {clear.length} checks that could be run raised a flag.
            </p>
          ) : (
            <ul className="mt-3 space-y-3">{raised.map((f) => <FlagCard key={f.code} f={f} picked={f.code === pick} wanted={f.code === wanted} onPage={onPage} />)}</ul>
          )}
        </section>

        {notes.length > 0 && (
          <section aria-labelledby="h-notes">
            <h2 id="h-notes" className="text-[16px] font-bold">Notes to read yourself</h2>
            <p className="mt-1 max-w-[85ch] text-[13px] text-muted">
              The amounts in these notes sit in tables that differ from report to report, so they are not picked up as figures. Here is where each note is, and what to compare its total with.
            </p>
            <ul className="mt-3 space-y-3">{notes.map((f) => <NoteCard key={f.code} f={f} picked={f.code === pick} onPage={onPage} />)}</ul>
          </section>
        )}

        {d.screens.length > 0 && (
          <section aria-labelledby="h-scores" className="space-y-3">
            <h2 id="h-scores" className="text-[16px] font-bold">Two well-known scores, part by part</h2>
            {d.screens.map((s) => <ScorePanel key={s.code} s={s} />)}
          </section>
        )}

        {quiet(clear, false, "Checked and clear", "These rules were run and found nothing to raise.")}
        {quiet(skipped, false, "Could not be run", "These checks need figures or a note that the uploaded reports do not have. Nothing is assumed in their place.")}
      </div>

      {page && (
        <aside className="xl:sticky xl:top-[68px] xl:h-[calc(100vh-88px)] flex min-h-[520px] flex-col gap-2" aria-label="The page of the report">
          <div className="min-h-[520px] flex-1"><PageView docId={page.doc} page={page.page} boxes={[]} /></div>
          <button onClick={() => setPage(null)} className="self-start text-[13px] text-muted hover:text-ink">Close page</button>
        </aside>
      )}
    </div>
  );
}
