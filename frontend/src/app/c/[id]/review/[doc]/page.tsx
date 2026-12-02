"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { PageView } from "../../../../../components/PageView";
import { api, type Cell, type Paper, type Row, send } from "../../../../../lib/api";
import { fmt, plural, STATEMENT, UNIT_SIZE, unitLabel } from "../../../../../lib/format";

type Catalog = { code: string; name: string; statement: string }[];

/** The mark beside each figure: how sure we are of it, and why. */
function Tick({ c }: { c: Cell }) {
  const off = c.disputed ? "text-red" : "text-link";
  const but = c.disputed ? ", but a sum it belongs to does not add up" : "";
  if (c.corrected) return <span className={off} title={`Corrected by you${but}`}>✎</span>;
  if (c.confirmed) return <span className={off} title={`Confirmed by you${but}`}>●</span>;
  if (c.review) return <span className="font-bold text-red" title="Needs a look">!</span>;
  if (c.ties && c.second_agrees) return <span className="text-accent" title="Adds up, and the AI second reading agrees">✓✓</span>;
  if (c.ties) return <span className="text-accent" title="Adds up with the other figures">✓</span>;
  if (c.second_agrees) return <span className="text-accent/70" title="The AI second reading agrees">✓</span>;
  return <span className="text-faint" title="Read from the page; no check covers this line">·</span>;
}

export default function WorkingPaper() {
  const params = useParams<{ id: string; doc: string }>();
  const docId = Number(params.doc);
  const wanted = Number(useSearchParams().get("cell")) || null;
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["paper", docId], queryFn: () => api<Paper>(`/documents/${docId}/statements`) });
  const catalog = useQuery({ queryKey: ["items"], queryFn: () => api<Catalog>("/items"), staleTime: Infinity });
  const [tab, setTab] = useState<string>();
  const [sel, setSel] = useState<number | null>(wanted);
  const [page, setPage] = useState<number>();
  const [onlyReview, setOnlyReview] = useState(false);
  const [draft, setDraft] = useState("");
  const table = useRef<HTMLTableElement>(null);

  const stmts = q.data?.statements ?? [];
  const current = stmts.find((s) => `${s.scope}/${s.statement}` === tab) ?? stmts.find((s) => s.rows.some((r) => r.cells.some((c) => c.id === wanted))) ?? stmts[0];
  const pickedRow = current?.rows.find((r) => r.cells.some((c) => c.id === sel));
  const picked = pickedRow ? { row: pickedRow, cell: pickedRow.cells.find((c) => c.id === sel)! } : null;
  const shownPage = page ?? picked?.row.page ?? current?.pages[0];

  const arrived = useRef(false);
  useEffect(() => {
    const el = sel ? table.current?.querySelector(`[data-cell="${sel}"]`) : null;
    if (!el) return;
    // Arriving from a link, bring the figure to the middle; after that only scroll when it would leave view.
    el.scrollIntoView({ block: arrived.current ? "nearest" : "center" });
    arrived.current = true;
  }, [sel, current]);

  const done = () => qc.invalidateQueries();
  const edit = useMutation({ mutationFn: (body: object) => send("PATCH", `/cells/${sel}`, body), onSuccess: () => { setDraft(""); done(); } });
  const remap = useMutation({ mutationFn: (v: { row: number; code: string | null }) => send("PATCH", `/rows/${v.row}`, { item_code: v.code }), onSuccess: done });

  if (q.isError) return <main className="px-6 py-10"><p role="alert" className="text-red">{(q.error as Error).message}</p></main>;
  if (!q.data || !current) return <p className="px-6 py-10 text-muted">{q.data ? "No statements were read from this report." : "Loading…"}</p>;
  const doc = q.data.document;
  const unit = unitLabel(doc.unit, doc.currency);
  const size = UNIT_SIZE[doc.unit ?? "one"] ?? 1;
  const printed = (v: number | null) => fmt(v == null ? v : v / size, size > 1 ? 2 : 0);
  const scopes = [...new Set(stmts.map((s) => s.scope))];
  const needs = (list: typeof stmts) => list.reduce((n, s) => n + s.rows.reduce((m, r) => m + r.cells.filter((c) => c.review).length, 0), 0);
  const open = (s: (typeof stmts)[number]) => { setTab(`${s.scope}/${s.statement}`); setSel(null); setPage(undefined); setDraft(""); };
  const badge = (n: number) => n > 0 && <span className="ml-1.5 rounded-full bg-red px-1.5 text-[11px] font-bold text-panel">{n}</span>;
  const seg = (on: boolean) => `rounded px-3 py-1 text-[13px] ${on ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:text-ink"}`;
  // Per-share rows always show paise or cents; money rows follow the statement, so a printed "-" lines up as 0.00.
  const decimals = current.rows.some((r) => r.kind === "money" && r.cells.some((c) => /\.\d/.test(c.text))) ? 2 : 0;
  const digits = (r: Row) => (r.kind === "money" ? decimals : r.cells.some((c) => /\.\d/.test(c.text)) ? 2 : 0);
  const rows = onlyReview ? current.rows.filter((r) => r.cells.some((c) => c.review)) : current.rows;
  const toReview = needs(stmts);
  const checks = q.data.checks.filter((c) => c.scope === current.scope && c.status !== "skip");
  const failed = checks.filter((c) => c.status === "fail");
  const select = (r: Row, c: Cell) => { setSel(c.id); setPage(r.page || undefined); setDraft(""); };

  function move(e: React.KeyboardEvent) {
    if (!picked || !["ArrowDown", "ArrowUp"].includes(e.key) || (e.target as HTMLElement).tagName === "INPUT") return;
    e.preventDefault();
    const col = rows.flatMap((r) => r.cells.filter((c) => c.year === picked.cell.year).map((c) => ({ r, c })));
    const next = col[col.findIndex((x) => x.c.id === sel) + (e.key === "ArrowDown" ? 1 : -1)];
    if (next) select(next.r, next.c);
  }

  return (
    <main className="mx-auto max-w-[1700px] px-6 py-6">
      <Link href={`/c/${params.id}`} className="text-[13px] text-muted hover:text-ink">← {doc.company_name}</Link>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h1 className="text-[22px] font-bold tracking-tight">Working paper</h1>
        <span className="text-muted">{doc.filename} · figures as printed, in {unit}</span>
      </div>
      <p className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-[12.5px] text-muted">
        <span><b className="text-accent">✓</b> adds up with other figures</span>
        <span><b className="text-accent">✓✓</b> and the AI second reading agrees</span>
        <span><b className="text-red">!</b> needs a look</span>
        <span><b className="text-link">●</b> confirmed by you</span>
        <span><b className="text-link">✎</b> corrected by you</span>
        <span><b>·</b> read, not covered by a check</span>
      </p>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        {scopes.length > 1 && (
          <div className="flex gap-1 rounded-md border border-line bg-panel p-0.5" role="group" aria-label="Consolidated or standalone">
            {scopes.map((sc) => {
              const list = stmts.filter((s) => s.scope === sc);
              return (
                <button key={sc} aria-pressed={sc === current.scope} className={`${seg(sc === current.scope)} capitalize`}
                  onClick={() => open(list.find((s) => s.statement === current.statement) ?? list[0])}>{sc}{badge(needs(list))}</button>
              );
            })}
          </div>
        )}
        <div className="flex gap-1 rounded-md border border-line bg-panel p-0.5" role="tablist" aria-label="Statement">
          {stmts.filter((s) => s.scope === current.scope).map((s) => (
            <button key={s.statement} role="tab" aria-selected={s === current} onClick={() => open(s)} className={seg(s === current)}>
              {STATEMENT[s.statement]}{badge(needs([s]))}
            </button>
          ))}
        </div>
        <label className="flex items-center gap-2 text-[13px]"><input type="checkbox" checked={onlyReview} onChange={(e) => setOnlyReview(e.target.checked)} className="accent-[var(--accent)]" /> Only lines that need a look ({toReview})</label>
        <span className={`ml-auto text-[13px] font-medium ${failed.length ? "text-red" : "text-accent"}`}>
          {failed.length ? `${plural(failed.length, "check")} did not agree` : `✓ ${plural(checks.filter((c) => c.status === "pass").length, "check")} agree`}
        </span>
      </div>
      {failed.length > 0 && (
        <ul className="mt-3 rounded-md bg-red-soft px-4 py-2 text-[13.5px] text-red">
          {failed.map((c) => <li key={c.id}><b>FY{c.year}, not true here:</b> {c.title}. <span className="num">Printed {printed(c.expected)}, worked out {printed(c.actual)}, {printed(Math.abs((c.actual ?? 0) - (c.expected ?? 0)))} apart.</span></li>)}
        </ul>
      )}

      <div className="mt-3 grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(380px,46%)]">
        <div className="overflow-auto rounded-lg border border-line bg-panel lg:max-h-[calc(100vh-235px)]" onKeyDown={move}>
          <table ref={table} className="w-full border-separate border-spacing-0">
            <thead className="sticky top-0 z-10 bg-panel">
              <tr className="eyebrow [&>th]:border-b [&>th]:border-rule [&>th]:px-3 [&>th]:py-2">
                <th className="text-left">As printed</th><th className="text-left">Standard item</th>
                {current.years.map((y) => <th key={y} className="text-right">FY{y}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && <tr><td colSpan={9} className="px-3 py-6 text-muted">Nothing needs a look in this statement.</td></tr>}
              {rows.map((r) => {
                const heading = r.cells.length === 0;
                const line = r.is_total ? "border-t border-rule" : "";
                return (
                  <tr key={r.id} className={heading ? "" : "hover:bg-accent-soft/30"}>
                    <th scope="row" className={`min-w-[220px] max-w-[420px] py-1 pr-3 text-left ${line} ${heading ? "pt-2.5 pb-0.5 text-[12px] font-semibold uppercase tracking-wide text-muted" : r.is_total ? "font-semibold" : "font-normal"}`}
                      style={{ paddingLeft: 12 + Math.min(r.indent, 0.12) * 260 }}>{r.label}</th>
                    <td className={`px-3 py-0.5 ${line}`}>
                      {!heading && (
                        <select aria-label={`Standard item for ${r.label}`} value={r.item_code ?? ""} disabled={remap.isPending}
                          onChange={(e) => remap.mutate({ row: r.id, code: e.target.value || null })}
                          className={`w-full max-w-[180px] truncate rounded border border-transparent bg-transparent py-0.5 text-[12.5px] hover:border-line ${r.item_code ? "text-ink" : "text-faint"}`}>
                          <option value="">not used</option>
                          {catalog.data?.filter((i) => i.statement === current.statement).map((i) => <option key={i.code} value={i.code}>{i.name}</option>)}
                        </select>
                      )}
                      {r.map_method === "ai" && <span className="ml-1 text-[11px] text-amber" title="Matched by the AI">AI</span>}
                    </td>
                    {current.years.map((y) => {
                      const c = r.cells.find((x) => x.year === y);
                      return (
                        <td key={y} className={`p-0 text-right ${line}`}>
                          {c && (
                            <button data-cell={c.id} onClick={() => select(r, c)} aria-pressed={c.id === sel}
                              className={`num w-full px-3 py-1 text-right ${c.id === sel ? "marker" : c.review || c.disputed ? "bg-red-soft" : ""} ${r.is_total ? "font-semibold" : ""}`}>
                              {c.shown == null ? <span className="text-red">{c.text || "?"}</span> : fmt(c.shown, digits(r))} <span className="inline-block w-5 text-left text-[12px]"><Tick c={c} /></span>
                            </button>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>

        <div className="flex min-h-[560px] flex-col gap-3 lg:sticky lg:top-[68px] lg:h-[calc(100vh-88px)]">
          <div className="rounded-lg border border-line bg-panel p-3.5 text-[13.5px]">
            {!picked ? <p className="text-muted">Click any figure to see {doc.is_pdf ? "it on the page" : "which sheet and cell it came from"}. Arrow keys move up and down a column.</p> : (
              <>
                <p className="flex flex-wrap items-baseline gap-x-3">
                  <span className="font-semibold">{picked.row.label}</span>
                  <span className="text-muted">FY{picked.cell.year} · {picked.row.page ? `page ${picked.row.page}` : picked.cell.source_ref}{picked.row.note && ` · note ${picked.row.note}`}</span>
                </p>
                <p className="mt-1 text-muted">
                  Printed as <b className="num text-ink">{picked.cell.text}</b>
                  {picked.cell.corrected && <> · you corrected it to <b className="num text-ink">{fmt(picked.cell.shown, digits(picked.row))}</b></>}
                  {picked.cell.second_text != null && (picked.cell.second_agrees
                    ? <> · the AI second reading agrees</>
                    : <> · <span className="font-semibold text-red">the AI second reading saw {picked.cell.second_text}</span></>)}
                  {picked.cell.ties ? <> · adds up with the other figures</> : picked.cell.disputed ? <> · <span className="font-semibold text-red">a sum this line belongs to does not add up</span></> : null}
                </p>
                <form className="mt-2.5 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (draft.trim()) edit.mutate({ value: draft.trim() }); }}>
                  {!picked.cell.confirmed && !picked.cell.corrected && (
                    <button type="button" onClick={() => edit.mutate({ confirm: true })} disabled={edit.isPending} className="rounded-md bg-accent px-3 py-1.5 font-semibold text-panel">Matches the page</button>
                  )}
                  <label className="sr-only" htmlFor="fix">Corrected figure, as printed</label>
                  <input id="fix" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Correct it, e.g. 1,234.50" className="num w-44 rounded-md border border-rule bg-bg px-2 py-1.5 placeholder:text-faint" />
                  <button disabled={!draft.trim() || edit.isPending} className="rounded-md border border-rule px-3 py-1.5 font-medium enabled:hover:border-accent disabled:text-faint">Save correction</button>
                  {(picked.cell.confirmed || picked.cell.corrected) && <button type="button" onClick={() => edit.mutate({ reset: true })} disabled={edit.isPending} className="text-muted underline decoration-rule underline-offset-2">Undo</button>}
                </form>
                {edit.isError && <p role="alert" className="mt-2 text-red">{(edit.error as Error).message}</p>}
              </>
            )}
            {remap.isError && <p role="alert" className="mt-2 text-red">{(remap.error as Error).message}</p>}
          </div>
          <div className="min-h-0 flex-1">
            {doc.is_pdf && shownPage ? (
              <PageView docId={docId} page={shownPage} pages={current.pages} onPage={setPage}
                boxes={picked?.cell.bbox && picked.row.page === shownPage ? [{ bbox: picked.cell.bbox, key: picked.cell.id }] : []} />
            ) : <p className="rounded-lg border border-line bg-panel p-4 text-muted">This report is a spreadsheet, so each figure shows its sheet and cell instead of a page.</p>}
          </div>
        </div>
      </div>
    </main>
  );
}
