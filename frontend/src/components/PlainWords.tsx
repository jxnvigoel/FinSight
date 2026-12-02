"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api, type PlainLine, type Summary } from "../lib/api";
import { useCompany, useSummary } from "./CompanyContext";
import { PageView } from "./PageView";
import { ratingOf } from "./Status";

function Working({ line }: { line: PlainLine }) {
  const { href } = useCompany();
  if (!line.kind || !line.code) return null;
  const to = line.kind === "flag" ? href("flags", { pick: line.code }) : href(line.kind === "ratio" ? "ratios" : "figures", { pick: line.code, ...(line.year ? { year: line.year } : {}) });
  return <Link href={to} className="ml-1.5 whitespace-nowrap text-[12.5px] text-link underline decoration-rule underline-offset-2 hover:decoration-link">working</Link>;
}

/** What the company does, written by the AI from the report's own pages. Sentences whose numbers are not on the cited page are greyed. */
function Business({ data, onAgain, busy }: { data: NonNullable<Summary["business"]>; onAgain: () => void; busy: boolean }) {
  const [open, setOpen] = useState<{ doc: number; page: number } | null>(null);
  const unverified = data.sections.flatMap((s) => s.sentences).filter((x) => !x.verified).length;
  const files = [...new Set(data.pages.map((p) => p.filename).filter(Boolean))];
  return (
    <div className="border-b border-line pb-4">
      <div className="grid gap-x-10 gap-y-4 md:grid-cols-2">
        {data.sections.map((s) => (
          <div key={s.key}>
            <h3 className="font-semibold">{s.title}</h3>
            {s.sentences.length === 0 ? <p className="mt-1 text-muted">The pages sent do not say.</p> : (
              <p className="mt-1 max-w-[65ch]">
                {s.sentences.map((x, i) => (
                  <span key={i} className={x.verified ? "" : "text-faint"} title={x.note ?? undefined}>
                    {x.text}
                    {x.page != null && x.document_id != null && (
                      <button onClick={() => setOpen({ doc: x.document_id!, page: x.page! })} aria-label={`Open page ${x.page} of the report`}
                        className="mx-1 rounded bg-sunk px-1 text-[11.5px] font-medium text-muted hover:text-ink">p.{x.page}</button>
                    )}
                    {!x.verified && <span className="text-[12px]"> (not confirmed) </span>}{" "}
                  </span>
                ))}
              </p>
            )}
          </div>
        ))}
      </div>
      <p className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-[12.5px] text-muted">
        <Sparkles aria-hidden className="size-3.5" />
        <span>Written by AI ({data.provider}) from page {data.pages.map((p) => p.page).join(", ")}{files.length ? ` of ${files.join(", ")}` : ""}. Every number was checked against the page it cites.</span>
        {unverified > 0 && <span>{unverified === 1 ? "One sentence" : `${unverified} sentences`} in grey could not be confirmed.</span>}
        <button onClick={onAgain} disabled={busy} className="underline decoration-rule underline-offset-2 hover:text-ink disabled:opacity-60">{busy ? "Asking again…" : "Write again"}</button>
      </p>
      {open && (
        <div className="mt-3">
          <div className="h-[560px]"><PageView docId={open.doc} page={open.page} boxes={[]} /></div>
          <button onClick={() => setOpen(null)} className="mt-2 text-[13px] text-muted hover:text-ink">Close page</button>
        </div>
      )}
    </div>
  );
}

export function PlainWords() {
  const { id, scope } = useCompany();
  const qc = useQueryClient();
  const sum = useSummary();
  const ask = useMutation({
    mutationFn: (fresh: boolean) => {
      const q = new URLSearchParams({ ...(scope ? { scope } : {}), ...(fresh ? { fresh: "true" } : {}) }).toString();
      return api<Summary>(`/companies/${id}/summary/business${q ? `?${q}` : ""}`, { method: "POST" });
    },
    onSuccess: (data) => qc.setQueryData(sum.key, data),
  });
  if (sum.isError || !sum.data) return null;
  const d = sum.data;
  const shown = d.sections.filter((s) => s.key !== "watch");   // what to watch has its own box beside the health card
  if (shown.length === 0) return null;

  return (
    <section aria-labelledby="h-plain" className="rounded-lg border border-line bg-panel p-4">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 id="h-plain" className="text-[15px] font-semibold">In plain words</h2>
        <p className="text-[13px] text-muted">For someone new to company accounts{d.year ? ` · FY${d.year}` : ""}</p>
      </div>

      <div className="mt-3">
        {d.business ? <Business data={d.business} busy={ask.isPending} onAgain={() => ask.mutate(true)} /> : (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md bg-sunk/70 px-3 py-2.5">
            <div className="min-w-0 flex-1 basis-[320px]">
              <p className="font-semibold">What does this company do, and how does it make money?</p>
              <p className="text-[13px] text-muted">
                {d.ai.can_run ? <>The AI can write this from the report&rsquo;s own pages. It sends {d.ai.sends} to the AI service, and nothing else.</>
                  : <>This part needs AI. {d.ai.reason} {/key|switched off/.test(d.ai.reason ?? "") && <>Keys and the AI switch are in the <code className="num text-[12px]">.env</code> file in the project folder.</>}</>}
              </p>
              {ask.isError && <p role="alert" className="mt-1 text-[13px] text-red">{(ask.error as Error).message}</p>}
            </div>
            {d.ai.can_run && (
              <button onClick={() => ask.mutate(false)} disabled={ask.isPending}
                className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 font-semibold text-panel disabled:opacity-60">
                <Sparkles aria-hidden className="size-4" />{ask.isPending ? "Asking the AI…" : "Write it"}
              </button>
            )}
          </div>
        )}
      </div>

      <div className="mt-4 grid gap-x-10 gap-y-5 md:grid-cols-2">
        {shown.map((s) => {
          const look = ratingOf(s.rating);
          return (
            <div key={s.key}>
              <h3 className="flex items-center gap-1.5 font-semibold">
                {s.rating && <look.Icon aria-hidden className={`size-4 ${look.text}`} />}
                {s.title}{s.rating && <span className="sr-only"> ({look.label})</span>}
              </h3>
              <ul className="mt-1 space-y-1">
                {s.lines.map((l) => <li key={l.text} className="max-w-[65ch]">{l.text}<Working line={l} /></li>)}
              </ul>
              <p className="mt-1.5 max-w-[65ch] text-[12.5px] text-muted">{s.term}</p>
            </div>
          );
        })}
      </div>
      <p className="mt-4 text-[12.5px] text-muted">The four answers above are written from the figures by fixed rules, so they are the same every time. Open &ldquo;working&rdquo; to see the numbers behind a line.</p>
    </section>
  );
}
