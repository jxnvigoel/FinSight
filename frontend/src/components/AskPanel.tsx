"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, ArrowUpRight, BookOpen, Info, Lock, Trash2, X } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, send, type AskBlock, type AskFocus, type Chat, type ChatMessage } from "../lib/api";
import { axisNumber, fmt, ratioText, scaleFor } from "../lib/format";
import { Columns } from "./charts";
import { useCompany } from "./CompanyContext";
import { FactList } from "./HealthCard";
import { PageView } from "./PageView";
import { Chip, ratingOf, SEVERITY } from "./Status";

export type AskRequest = { focus: AskFocus | null; question: string | null; n: number };
type Open = { at: string; doc: number; page: number };

const marked = (snippet: string) => snippet.split(/\[\[|\]\]/).map((part, i) => (i % 2 ? <mark key={i} className="marker bg-transparent px-0.5 text-ink">{part}</mark> : part));

function Trend({ b, currency }: { b: Extract<AskBlock, { type: "trend" }>; currency: string | null }) {
  const sc = scaleFor(currency);
  const scale = b.unit === "pct" ? 100 : b.unit === "money" ? 1 / sc.divisor : 1;
  const show = (x: number) => b.unit === "pct" ? ratioText(x / 100, "pct", null) : b.unit === "money" ? fmt(x, Math.abs(x) >= 100 ? 0 : sc.digits, sc.locale)
    : b.unit === "number" ? fmt(x, 2) : ratioText(x, b.unit, null);
  return (
    <figure className="rounded-md border border-line p-3">
      <figcaption className="eyebrow">{b.name} over the years{b.unit === "money" ? `, in ${sc.label}` : ""}</figcaption>
      <div className="mt-1">
        <Columns caps height={130} years={b.points.map((p) => p.year)} format={show} tick={axisNumber}
          series={[{ key: b.code, name: b.name, color: "var(--s1)", values: b.points.map((p) => p.value * scale) }]} />
      </div>
    </figure>
  );
}

/** One block of an answer. `at` names the block, so a page opened from it shows under it. */
function Block({ b, at, open, setOpen, go }: { b: AskBlock; at: string; open: Open | null; setOpen: (o: Open | null) => void; go: () => void }) {
  const { company: c, href } = useCompany();
  const link = "text-link underline decoration-rule underline-offset-2 hover:decoration-link";
  const page = open?.at === at && (
    <div className="mt-2">
      <div className="h-[440px]"><PageView docId={open.doc} page={open.page} boxes={[]} /></div>
      <button onClick={() => setOpen(null)} className="mt-1.5 text-[13px] text-muted hover:text-ink">Close page</button>
    </div>
  );
  switch (b.type) {
    case "text":
      return <p className="max-w-[65ch]">{b.text}</p>;
    case "note":
      return <p className="flex gap-1.5 text-[13px] text-muted"><Info aria-hidden className="mt-0.5 size-3.5 shrink-0" /><span>{b.text}</span></p>;
    case "definition":
      return (
        <div className="rounded-md bg-sunk/70 px-3 py-2.5">
          <p className="flex items-center gap-1.5 font-semibold"><BookOpen aria-hidden className="size-4 text-muted" />{b.term}</p>
          <p className="mt-1">{b.text}</p>
          {b.thumb && <p className="mt-1.5 text-[13px] text-muted"><span className="font-semibold">Rule of thumb.</span> {b.thumb}</p>}
        </div>
      );
    case "working":
      return (
        <div className="rounded-md border border-line p-3 text-[13.5px]">
          <p className="eyebrow">{b.title}{b.basis && <span className="ml-2 rounded bg-sunk px-1.5 py-px font-medium normal-case tracking-normal">{b.basis}</span>}</p>
          <p className="mt-0.5 text-muted">{b.formula}</p>
          {b.inputs.length > 0 && (
            <table className="mt-2 w-full">
              <tbody>
                {b.inputs.map((i) => (
                  <tr key={`${i.code}${i.year}`} className="border-t border-line">
                    <td className="py-1 pr-2"><Link href={href(i.kind === "ratio" ? "ratios" : "figures", { pick: i.code, year: i.year })} onClick={go} className={link}>{i.label}</Link></td>
                    <td className="num py-1 text-right">{i.text}</td>
                  </tr>
                ))}
                <tr className="border-t border-rule font-semibold"><td className="py-1 pr-2">Result</td><td className="num py-1 text-right">{b.result}</td></tr>
              </tbody>
            </table>
          )}
          {b.notes.map((n) => <p key={n} className="mt-1.5 text-[13px] text-muted">Note: {n}</p>)}
          <p className="mt-2"><Link href={href(b.kind === "ratio" ? "ratios" : "figures", { pick: b.code, year: b.year })} onClick={go} className={`text-[13px] ${link}`}>Open the full working</Link></p>
        </div>
      );
    case "facts":
      return <FactList facts={b.facts} pairs />;
    case "trend":
      return <Trend b={b} currency={c.currency} />;
    case "table":
      return (
        <div>
          <p className="eyebrow">{b.title}</p>
          <table className="mt-1 w-full text-[13px]">
            <thead><tr className="border-b border-rule text-right text-muted [&>th]:py-1 [&>th]:pl-2 [&>th]:font-medium">{b.columns.map((col, i) => <th key={i} className={i === 0 ? "text-left" : ""}>{col || <span className="sr-only">Line</span>}</th>)}</tr></thead>
            <tbody>
              {b.rows.map((row) => (
                <tr key={row[0]} className="border-b border-line last:border-0">
                  {row.map((cell, i) => i === 0 ? <th key={i} scope="row" className="py-1 text-left font-normal">{cell}</th> : <td key={i} className="num py-1 pl-2 text-right">{cell}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
          {b.note && <p className="mt-1.5 text-[12.5px] text-muted">{b.note}</p>}
        </div>
      );
    case "points":
      return (
        <div>
          <p className="eyebrow">{b.title}</p>
          <dl className="mt-1 divide-y divide-line rounded-md border border-line text-[13px]">
            {b.points.map((x) => (
              <div key={x.title} className="px-3 py-2">
                <dt className="font-semibold">{x.title}</dt>
                <dd className="mt-0.5 text-muted">{x.text}</dd>
              </div>
            ))}
          </dl>
        </div>
      );
    case "pages":
      return (
        <div>
          <p className="eyebrow">{b.title}</p>
          <ul className="mt-1 rounded-md border border-line text-[13px]">
            {b.hits.map((h) => (
              <li key={`${h.document_id}-${h.page}`} className="border-b border-line last:border-0">
                <button onClick={() => setOpen({ at, doc: h.document_id, page: h.page })} aria-label={`Open page ${h.page}`}
                  className={`flex w-full gap-2.5 px-3 py-1.5 text-left hover:bg-accent-soft/40 ${open?.at === at && open.doc === h.document_id && open.page === h.page ? "bg-accent-soft/40" : ""}`}>
                  <span className="num w-11 shrink-0 font-semibold text-link">p. {h.page}</span>
                  <span className="min-w-0 text-muted">{marked(h.snippet)}</span>
                </button>
              </li>
            ))}
          </ul>
          {page}
        </div>
      );
    case "flags":
      return (
        <ul className="space-y-2">
          {b.flags.map((f) => {
            const look = SEVERITY[f.severity ?? "low"];
            return (
              <li key={f.code} className="rounded-md border border-line p-3">
                <div className="flex flex-wrap items-start gap-x-2 gap-y-1">
                  <Chip look={look}>{look.label}</Chip>
                  <Link href={href("flags", { pick: f.code })} onClick={go} className={`min-w-0 flex-1 basis-[180px] font-semibold ${link}`}>{f.title}</Link>
                </div>
                <p className="mt-1 text-[13px] text-muted">{f.summary}</p>
              </li>
            );
          })}
        </ul>
      );
    case "areas":
      return (
        <ul className="rounded-md border border-line">
          {b.areas.map((a) => {
            const look = ratingOf(a.rating);
            return (
              <li key={a.name} className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-b border-line px-3 py-2 last:border-0">
                <span className="font-semibold">{a.name}</span><Chip look={look}>{look.label}</Chip>
                <span className="basis-full text-[13px] text-muted">{a.headline}</span>
              </li>
            );
          })}
        </ul>
      );
    case "list":
      return (
        <div>
          <p className="eyebrow">{b.title}</p>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-[13px] marker:text-faint">{b.items.map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
      );
    case "link":
      return (
        <p>
          <Link href={b.hash ? `${href(b.tab)}#${b.hash}` : href(b.tab, { ...(b.pick ? { pick: b.pick } : {}), ...(b.year ? { year: b.year } : {}), ...(b.case ? { case: 1 } : {}),
            ...(b.query ? Object.fromEntries(new URLSearchParams(b.query)) : {}) })} onClick={go}
            className={`inline-flex items-center gap-1 ${link}`}>{b.text}<ArrowUpRight aria-hidden className="size-3.5" /></Link>
        </p>
      );
    case "ai": {
      const doubt = b.sentences.filter((x) => !x.verified).length;
      return (
        <div className="rounded-md border border-line p-3">
          <p className="max-w-[65ch]">
            {b.sentences.map((x, i) => (
              <span key={i} className={`${x.verified ? "" : "text-faint"} ${x.interpretation ? "italic" : ""}`} title={x.note ?? undefined}>
                {x.text}
                {x.pages.map((p) => (
                  <button key={`${p.document_id}-${p.page}`} onClick={() => setOpen({ at, doc: p.document_id, page: p.page })} aria-label={`Open page ${p.page} of the report`}
                    className="mx-1 rounded bg-sunk px-1 text-[11.5px] font-medium not-italic text-muted hover:text-ink">p.{p.page}</button>
                ))}
                {!x.verified && <span className="text-[12px] not-italic"> (not confirmed)</span>}{" "}
              </span>
            ))}
          </p>
          {doubt > 0 && <p className="mt-2 text-[12px] text-muted">{doubt === 1 ? "One sentence" : `${doubt} sentences`} in grey could not be confirmed against the figure or page it cites.</p>}
          {page}
        </div>
      );
    }
  }
}

const chip = "rounded-full border border-line bg-panel px-2.5 py-1 text-left text-[13px] text-ink hover:border-rule hover:bg-accent-soft/40 disabled:opacity-60";

/** Questions and answers about one company. Opens beside the page; the conversation is kept on this laptop. */
export function AskPanel({ request, onClose }: { request: AskRequest; onClose: () => void }) {
  const { id, company: c, scope } = useCompany();
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const [focus, setFocus] = useState(request.focus);
  const [open, setOpen] = useState<Open | null>(null);
  const [clearing, setClearing] = useState(false);
  const [useAi, setUseAi] = useState(() => typeof window === "undefined" || window.localStorage.getItem("finsight.ask.ai") !== "off");
  const lastQ = useRef<HTMLDivElement>(null);
  const sentFirst = useRef(false);

  const key = ["chat", id, scope ?? null];
  const q = scope ? `?scope=${scope}` : "";
  const chat = useQuery({ queryKey: key, queryFn: () => api<Chat>(`/companies/${id}/chat${q}`) });
  const hint = useQuery({
    queryKey: ["chat-hint", id, scope ?? null, focus?.kind, focus?.code, focus?.year], enabled: !!focus,
    queryFn: () => api<Chat>(`/companies/${id}/chat?${new URLSearchParams({ ...(scope ? { scope } : {}), kind: focus!.kind, ...(focus!.code ? { code: focus!.code } : {}), ...(focus!.year ? { year: String(focus!.year) } : {}) })}`),
  });
  const ask = useMutation({
    mutationFn: (v: { question: string; focus: AskFocus | null }) =>
      send<{ question: ChatMessage; answer: ChatMessage }>("POST", `/companies/${id}/chat`, { question: v.question, scope: scope ?? null, focus: v.focus, use_ai: useAi }),
    onSuccess: (r) => {
      if (qc.getQueryData(key)) qc.setQueryData<Chat>(key, (old) => old && { ...old, messages: [...old.messages, r.question, r.answer] });
      else qc.invalidateQueries({ queryKey: key });
      setFocus(null);
    },
  });
  const clear = useMutation({
    mutationFn: () => send("DELETE", `/companies/${id}/chat`),
    onSuccess: () => { qc.setQueryData<Chat>(key, (old) => old && { ...old, messages: [] }); setOpen(null); setClearing(false); },
  });

  const put = (question: string) => {
    const t = question.trim();
    if (!t || ask.isPending) return;
    setText("");
    ask.mutate({ question: t.slice(0, 500), focus });
  };

  // A question handed over with the request ("Why?" on a line of the Changes tab) is asked once, as the panel opens.
  useEffect(() => {
    if (request.question && !sentFirst.current) {
      sentFirst.current = true;
      ask.mutate({ question: request.question, focus: request.focus });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const messages = chat.data?.messages ?? [];
  const count = messages.length;
  useEffect(() => { lastQ.current?.scrollIntoView({ block: "start", behavior: "smooth" }); }, [count, ask.isPending]);

  const ai = chat.data?.ai;
  const lastUser = messages.findLastIndex((m) => m.role === "user");
  const starters = (focus ? hint.data?.starters : chat.data?.starters) ?? [];
  const about = focus ? hint.data?.about : null;
  const go = () => { if (window.innerWidth < 1700) onClose(); };   // on a narrower screen the panel covers the page the link opens

  return (
    <aside aria-label="Ask about this company" onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}
      className="fixed inset-x-0 bottom-0 top-0 z-20 flex flex-col border-l border-line bg-panel pt-[51px] shadow-[-12px_0_32px_-16px_rgb(0_0_0/0.25)] sm:left-auto sm:w-[440px]">
      <div className="flex items-center gap-2 border-b border-line px-4 py-2.5">
        <div className="min-w-0">
          <h2 className="truncate text-[15px] font-bold">Ask about {c.name}</h2>
          <p className="flex items-center gap-1 text-[12px] text-muted"><Lock aria-hidden className="size-3" />Worked out on this laptop from the figures</p>
        </div>
        {count > 0 && (
          <button onClick={() => setClearing(!clearing)} aria-expanded={clearing} aria-label="Clear this conversation" title="Clear this conversation"
            className="ml-auto rounded p-1.5 text-muted hover:bg-sunk hover:text-ink"><Trash2 className="size-4" /></button>
        )}
        <button onClick={onClose} aria-label="Close the Ask panel" className={`${count > 0 ? "" : "ml-auto"} rounded p-1.5 text-muted hover:bg-sunk hover:text-ink`}><X className="size-4" /></button>
      </div>

      {clearing && count > 0 && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-line bg-sunk/60 px-4 py-2 text-[13px]">
          <span className="min-w-0 flex-1 basis-[200px]">Remove all {count / 2 === 1 ? "of this question and its answer" : `${Math.ceil(count / 2)} questions and their answers`}? This cannot be undone.</span>
          <button onClick={() => clear.mutate()} disabled={clear.isPending} className="rounded-md border border-rule px-2.5 py-1 font-semibold text-red hover:bg-red-soft">Clear</button>
          <button onClick={() => setClearing(false)} className="rounded-md px-2 py-1 text-muted hover:text-ink">Keep</button>
          {clear.isError && <span role="alert" className="basis-full text-red">{(clear.error as Error).message}</span>}
        </div>
      )}

      <div role="log" aria-live="polite" aria-label="Conversation" className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {chat.isError && <p role="alert" className="text-red">{(chat.error as Error).message}</p>}
        {chat.data && count === 0 && !ask.isPending && (
          <div>
            <p className="max-w-[60ch] text-muted">Ask about a figure, a ratio, why something changed, or what a part of the report says. Every answer shows its working, and you can keep asking.</p>
            {!focus && starters.length > 0 && (
              <>
                <p className="eyebrow mt-4">Try</p>
                <ul className="mt-1.5 flex flex-col items-start gap-1.5">{starters.map((s) => <li key={s}><button className={chip} onClick={() => put(s)}>{s}</button></li>)}</ul>
              </>
            )}
          </div>
        )}
        {messages.map((m, i) => m.role === "user" ? (
          <div key={m.id} ref={i === lastUser && !ask.isPending ? lastQ : undefined} className="flex scroll-mt-3 flex-col items-end">
            <p className="max-w-[88%] rounded-2xl rounded-br-md bg-accent-soft px-3 py-1.5">{m.text}</p>
            {m.about && <p className="mt-0.5 text-[11.5px] text-muted">about {m.about}</p>}
          </div>
        ) : (
          <div key={m.id} className="space-y-2.5">
            {(m.blocks ?? []).map((b, j) => <Block key={j} b={b} at={`${m.id}-${j}`} open={open} setOpen={setOpen} go={go} />)}
            {i === count - 1 && !ask.isPending && (m.suggestions ?? []).length > 0 && (
              <ul className="flex flex-wrap gap-1.5 pt-1">{m.suggestions!.map((s) => <li key={s}><button className={chip} onClick={() => put(s)}>{s}</button></li>)}</ul>
            )}
          </div>
        ))}
        {ask.isPending && (
          <>
            <div ref={lastQ} className="flex scroll-mt-3 flex-col items-end"><p className="max-w-[88%] rounded-2xl rounded-br-md bg-accent-soft px-3 py-1.5">{ask.variables.question}</p></div>
            <p className="text-muted">Working it out…</p>
          </>
        )}
        {ask.isError && <p role="alert" className="text-red">{(ask.error as Error).message}</p>}
      </div>

      <div className="border-t border-line px-4 pb-3 pt-2.5">
        {focus && (
          <div className="mb-2">
            <p className="flex items-center gap-1.5 text-[12.5px] text-muted">
              <span>About <span className="font-semibold text-ink">{about ?? "this"}</span></span>
              <button onClick={() => setFocus(null)} aria-label="Ask about the whole company instead" className="rounded p-0.5 hover:bg-sunk hover:text-ink"><X className="size-3.5" /></button>
            </p>
            {starters.length > 0 && <ul className="mt-1.5 flex flex-wrap gap-1.5">{starters.map((s) => <li key={s}><button className={chip} disabled={ask.isPending} onClick={() => put(s)}>{s}</button></li>)}</ul>}
          </div>
        )}
        <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); put(text); }}>
          <label className="flex-1">
            <span className="sr-only">Your question</span>
            <input autoFocus value={text} onChange={(e) => setText(e.target.value)} maxLength={500} placeholder={focus ? "Ask about it…" : "Ask about revenue, debt, ROCE, the auditor…"}
              className="w-full rounded-md border border-rule bg-panel px-3 py-2 outline-none placeholder:text-faint focus:border-accent" />
          </label>
          <button aria-label="Ask" disabled={!text.trim() || ask.isPending} className="rounded-md bg-accent p-2 text-panel disabled:opacity-50"><ArrowUp className="size-5" /></button>
        </form>
        {ai && (ai.can_run ? (
          <label className="mt-2 flex items-start gap-2 text-[12px] text-muted">
            <input type="checkbox" checked={useAi} className="mt-0.5 accent-[var(--accent)]"
              onChange={(e) => { setUseAi(e.target.checked); window.localStorage.setItem("finsight.ask.ai", e.target.checked ? "on" : "off"); }} />
            <span>Let the AI explain &ldquo;why&rdquo; and questions about the text. That sends {ai.sends} to the AI service. Figures, ratios and meanings never need it.</span>
          </label>
        ) : (
          <p className="mt-2 text-[12px] text-muted">
            AI is off, so nothing is sent anywhere: answers come from the figures and a word search of the report. To switch it on, add a key to the <code className="num text-[12px]">.env</code> file in the project folder.
          </p>
        ))}
      </div>
    </aside>
  );
}
