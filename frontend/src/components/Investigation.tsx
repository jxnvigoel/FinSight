"use client";

import { useQuery } from "@tanstack/react-query";
import { BookOpen, CircleCheck, X } from "lucide-react";
import { api, type AskHit, type CaseRow, type Finding, type Investigation as Case, type PageHit } from "../lib/api";
import { money, plural, scaleFor } from "../lib/format";
import { useCompany } from "./CompanyContext";
import { FactList } from "./HealthCard";

/** Places in the report, each with the words that were found there. The page number opens the page. */
export function PageHits({ hits, onPage, className = "" }: { hits: (PageHit | AskHit)[]; onPage: (doc: number, page: number) => void; className?: string }) {
  if (hits.length === 0) return null;
  return (
    <ul className={`space-y-1.5 ${className}`}>
      {hits.map((p) => (
        <li key={`${p.document_id}-${p.page}`} className="flex gap-3 rounded-md bg-sunk/70 px-3 py-2 text-[13px]">
          <button onClick={() => onPage(p.document_id, p.page)} className="shrink-0 self-start whitespace-nowrap font-semibold text-link underline decoration-rule underline-offset-2">Page {p.page}</button>
          <span className="min-w-0 text-muted">
            {p.snippet.split(/\[\[|\]\]/).map((part, i) => (i % 2 ? <mark key={i} className="marker px-0.5 text-ink">{part}</mark> : <span key={i}>{part}</span>))}
          </span>
        </li>
      ))}
    </ul>
  );
}

/** From one total to the next, step by step. Each bar starts where the one above it ended, so the last total is what is left. */
function Bridge({ title, rows, note }: { title: string; rows: CaseRow[]; note: string | null }) {
  const { company: c } = useCompany();
  // Where each bar starts and ends: a step moves on from the running total, a total runs from zero.
  const spans = rows.reduce<{ from: number; to: number }[]>((out, r) => {
    const before = out.length ? out[out.length - 1].to : 0;
    return [...out, r.kind === "total" ? { from: 0, to: r.value } : { from: before, to: before + r.value }];
  }, []);
  const lo = Math.min(0, ...spans.flatMap((s) => [s.from, s.to]));
  const hi = Math.max(0, ...spans.flatMap((s) => [s.from, s.to]));
  const at = (v: number) => ((v - lo) / (hi - lo || 1)) * 100;
  return (
    <figure className="mt-4">
      <figcaption className="flex flex-wrap items-baseline gap-x-3">
        <span className="text-[13.5px] font-semibold">{title}</span>
        <span className="text-[12px] text-muted">{scaleFor(c.currency).label}</span>
      </figcaption>
      <table className="mt-1.5 w-full max-w-[720px] text-[13px]">
        <tbody>
          {rows.map((r, i) => {
            const s = spans[i];
            const total = r.kind === "total";
            const moves = rows.slice(0, i).some((x) => x.kind === "total");      // after the first total, each step adds to it or takes from it
            return (
              <tr key={r.label} className={total ? "border-y border-rule font-semibold" : "border-b border-line last:border-0"}>
                <th scope="row" className={`py-1.5 pr-3 text-left ${total ? "font-semibold" : "font-normal"}`}>{r.label}</th>
                <td className="num w-[1%] py-1.5 pr-4 text-right">{moves && !total && r.value > 0 ? "+" : ""}{money(r.value, c.currency)}</td>
                <td className="hidden w-[38%] py-1.5 sm:table-cell" aria-hidden>
                  <div className="relative h-3">
                    <span className="absolute inset-y-[-4px] w-px bg-rule" style={{ left: `${at(0)}%` }} />
                    <span className="absolute inset-y-0 rounded-[3px]"
                      style={{ left: `${at(Math.min(s.from, s.to))}%`, width: `max(2px, ${Math.abs(at(s.to) - at(s.from))}%)`, background: total ? "var(--muted)" : r.value >= 0 ? "var(--s1)" : "var(--s2)" }} />
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p className="mt-1.5 hidden items-center gap-x-4 text-[12px] text-muted sm:flex">
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-[2px]" style={{ background: "var(--s1)" }} />adds</span>
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-[2px]" style={{ background: "var(--s2)" }} />takes away</span>
        <span className="inline-flex items-center gap-1.5"><span className="size-2.5 rounded-[2px] bg-muted" />total</span>
      </p>
      {note && <p className="mt-1.5 max-w-[80ch] text-[12.5px] text-muted">{note}</p>}
    </figure>
  );
}

const LOOK = {
  supported: { Icon: CircleCheck, tone: "text-ink" },
  open: { Icon: BookOpen, tone: "text-muted" },
  ruled_out: { Icon: X, tone: "text-faint" },
} as const;

function FindingRow({ f, shareOf, onPage }: { f: Finding; shareOf: string; onPage: (doc: number, page: number) => void }) {
  const { Icon, tone } = LOOK[f.status];
  const pct = f.share == null ? null : Math.round(f.share * 100);
  return (
    <li className="flex gap-2.5 border-b border-line py-3 last:border-0">
      <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${tone}`} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h5 className={`font-semibold ${f.status === "ruled_out" ? "text-muted" : ""}`}>{f.title}</h5>
          {pct != null && f.status !== "ruled_out" && (
            <span className="inline-flex items-center gap-2 text-[12px] text-muted" title={`${pct}% ${shareOf}`}>
              <span aria-hidden className="relative h-1.5 w-20 overflow-hidden rounded-full bg-sunk"><span className="absolute inset-y-0 left-0 rounded-full bg-muted" style={{ width: `${Math.min(100, pct)}%` }} /></span>
              <span className="num font-semibold text-ink">{pct}%</span> {shareOf}
            </span>
          )}
        </div>
        <p className={`mt-0.5 max-w-[80ch] text-[13.5px] ${f.status === "ruled_out" ? "text-muted" : ""}`}>{f.summary}</p>
        {f.status !== "ruled_out" && <FactList facts={f.numbers} className="mt-2" />}
        <PageHits hits={f.pages} onPage={onPage} className="mt-2" />
        {f.read && <p className="mt-2 max-w-[80ch] text-[13px] text-muted"><span className="font-semibold text-ink">What to read.</span> {f.read}</p>}
      </div>
    </li>
  );
}

/** A raised flag followed to its likely causes. Every line here is worked out from the figures by rule. */
export function Investigation({ code, onPage }: { code: string; onPage: (doc: number, page: number) => void }) {
  const { id, scope, gone, company } = useCompany();
  const q = useQuery({
    queryKey: ["case", id, scope ?? null, code, company.busy],
    queryFn: () => api<Case>(`/companies/${id}/flags/${code}/investigation${scope ? `?scope=${scope}` : ""}`),
    enabled: !gone,
  });
  if (q.isError) return <p role="alert" className="mt-3 text-[13px] text-red">{(q.error as Error).message}</p>;
  if (!q.data) return <p className="mt-3 text-[13px] text-muted">Working through the figures…</p>;
  const d = q.data;
  const group = (status: Finding["status"]) => d.findings.filter((f) => f.status === status);
  const [supported, open, ruled] = [group("supported"), group("open"), group("ruled_out")];
  const list = (items: Finding[]) => <ul>{items.map((f) => <FindingRow key={f.key} f={f} shareOf={d.share_of} onPage={onPage} />)}</ul>;
  return (
    <section id={`case-${code}`} aria-label={d.question} className="mt-3 scroll-mt-20 rounded-md border border-line bg-bg/60 p-3.5 sm:p-4">
      <p className="eyebrow">Looking into it</p>
      <h4 className="mt-1 text-[15.5px] font-bold leading-snug">{d.question}</h4>
      <p className="mt-1 max-w-[80ch]">{d.verdict}</p>

      {d.bridge.length > 0 && d.bridge_title && <Bridge title={d.bridge_title} rows={d.bridge} note={d.bridge_note} />}

      {supported.length > 0 && (
        <div className="mt-4">
          <h5 className="text-[13px] font-semibold text-muted">What the figures point to ({supported.length})</h5>
          {list(supported)}
        </div>
      )}
      {open.length > 0 && (
        <div className="mt-3">
          <h5 className="text-[13px] font-semibold text-muted">Only the notes can settle ({open.length})</h5>
          {list(open)}
        </div>
      )}
      {ruled.length > 0 && (
        <details className="group mt-3">
          <summary className="cursor-pointer text-[13px] font-semibold text-muted hover:text-ink">Ruled out by the figures ({ruled.length})</summary>
          {list(ruled)}
        </details>
      )}
      <details className="mt-3">
        <summary className="cursor-pointer text-[13px] font-semibold text-muted hover:text-ink">How this was worked out</summary>
        <ol className="mt-1.5 list-decimal space-y-1 pl-5 text-[13px] text-muted">
          {d.trail.map((step, i) => <li key={i}>{step}</li>)}
        </ol>
        <p className="mt-2 max-w-[80ch] text-[12.5px] text-muted">
          {plural(d.findings.length, "possible explanation")} tested against the figures on file, by fixed rules. No AI wrote or chose any of this. It narrows down where to read; it does not prove a cause.
        </p>
      </details>
    </section>
  );
}
