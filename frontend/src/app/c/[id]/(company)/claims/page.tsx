"use client";

import { useQuery } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, CircleDashed, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { AskAbout } from "../../../../../components/AskAbout";
import { Ready, useCompany } from "../../../../../components/CompanyContext";
import { FactList } from "../../../../../components/HealthCard";
import { PageView } from "../../../../../components/PageView";
import { Chip } from "../../../../../components/Status";
import { api, type Claim, type Claims, type ClaimStatus } from "../../../../../lib/api";
import { plural } from "../../../../../lib/format";

/** Status is never colour alone: each one has an icon and its own words. */
const LOOK: Record<ClaimStatus, { label: string; group: string; about: string; Icon: typeof CircleAlert; text: string; soft: string }> = {
  differs: { label: "Does not match", group: "Do not match the accounts", about: "The figure in the accounts is different from the one stated. Read the sentence on its page before deciding what it means.",
    Icon: CircleAlert, text: "text-red", soft: "bg-red-soft" },
  close: { label: "Close, not exact", group: "Close, but not exact", about: "Near the figure in the accounts, yet further off than rounding explains. Often the report measures the item in its own way.",
    Icon: TriangleAlert, text: "text-amber", soft: "bg-amber-soft" },
  supported: { label: "Matches", group: "Match the accounts", about: "The stated number agrees with the accounts, to the digits it was stated in.", Icon: CircleCheck, text: "text-accent", soft: "bg-accent-soft" },
  unchecked: { label: "Could not be checked", group: "Could not be checked", about: "The figures needed are not in the uploaded reports. Nothing is assumed in their place.",
    Icon: CircleDashed, text: "text-muted", soft: "bg-sunk" },
};
const ORDER: ClaimStatus[] = ["differs", "close", "supported", "unchecked"];
const KIND: Record<Claim["kind"], string> = { amount: "amount", growth: "growth over the year", change: "change over the year", margin: "margin", ratio: "ratio", state: "statement" };

function ClaimCard({ c, onPage }: { c: Claim; onPage: (doc: number, page: number) => void }) {
  const look = LOOK[c.status];
  const pageButton = (p: number) => (
    <button key={p} onClick={() => onPage(c.document_id, p)} className="whitespace-nowrap font-semibold text-link underline decoration-rule underline-offset-2">Page {p}</button>
  );
  return (
    <li className="rounded-lg border border-line bg-panel p-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Chip look={look}>{look.label}</Chip>
        <h4 className="text-[15px] font-bold">{c.metric} <span className="font-normal text-muted">· {KIND[c.kind]}</span></h4>
      </div>
      <blockquote className="mt-2.5 max-w-[85ch] border-l-2 border-rule pl-3 text-[14px]">
        “{c.quote.split(/\[\[|\]\]/).map((part, i) => (i % 2 ? <mark key={i} className="marker px-0.5 font-semibold text-ink">{part}</mark> : <span key={i}>{part}</span>))}”
        <footer className="mt-1 flex flex-wrap gap-x-3 text-[12.5px] text-muted">
          {pageButton(c.page)}
          {c.also_on.length > 0 && <span>Said again on {c.also_on.map((p, i) => <span key={p}>{i > 0 && ", "}{pageButton(p)}</span>)}</span>}
        </footer>
      </blockquote>
      <dl className="mt-3 flex flex-wrap gap-x-10 gap-y-2">
        <div><dt className="text-[12px] text-muted">The report says</dt><dd className="num text-[17px] font-semibold">{c.said}</dd></div>
        <div><dt className="text-[12px] text-muted">The accounts give</dt><dd className="num text-[17px] font-semibold">{c.found ?? "—"}</dd></div>
      </dl>
      <p className="mt-2 max-w-[85ch] text-[13.5px]">{c.note}</p>
      {c.numbers.length > 0 && (
        <div className="mt-3 border-t border-line pt-2.5">
          <p className="eyebrow">Worked out from</p>
          <FactList facts={c.numbers} className="mt-1" />
        </div>
      )}
    </li>
  );
}

export default function ClaimsPage() {
  return <Ready><ClaimsCheck /></Ready>;
}

function ClaimsCheck() {
  const { id, scope, gone, company: c, href } = useCompany();
  const q = useQuery({ queryKey: ["claims", id, scope ?? null, c.busy], queryFn: () => api<Claims>(`/companies/${id}/claims${scope ? `?scope=${scope}` : ""}`), enabled: !gone });
  const [page, setPage] = useState<{ doc: number; page: number } | null>(null);
  if (q.isError) return <p role="alert" className="text-red">{(q.error as Error).message}</p>;
  if (!q.data) return <p className="text-muted">Loading…</p>;
  const d = q.data;
  if (d.year == null) {
    return <p className="rounded-lg border border-line bg-panel px-4 py-6 text-muted">{c.busy ? "Reading the report. The check runs when it finishes." : <>No figures yet. <Link href={href("reports")} className="text-link underline">Add a report</Link>.</>}</p>;
  }
  const onPage = (doc: number, p: number) => setPage({ doc, page: p });
  const groups = ORDER.map((s) => ({ status: s, list: d.claims.filter((x) => x.status === s) })).filter((g) => g.list.length > 0);
  // The ones to look at stay open. A long list of matches is folded away once there is something above it.
  const fold = (s: ClaimStatus, n: number) => s === "supported" && n > 4 && groups[0].status !== "supported";

  return (
    <div className={`grid gap-6 ${page ? "xl:grid-cols-[minmax(0,1fr)_minmax(400px,40%)]" : ""}`}>
      <div className="min-w-0 space-y-5">
        <section aria-labelledby="h-claims">
          <div className="flex flex-wrap items-end gap-x-4 gap-y-1">
            <h2 id="h-claims" className="text-[18px] font-bold">What management says, against the accounts · FY{d.year}</h2>
            <p className="text-[13px] text-muted">{plural(d.pages_read, "page")} of letters and discussion read</p>
          </div>
          <p className="mt-1 max-w-[85ch] text-[13px] text-muted">
            Sentences that state a number about the whole company for the year are picked out by fixed rules and set against the figures in the statements. No AI is used.
            Sentences about one business or region, forecasts and targets are left out, because the statements cannot settle them.
          </p>
          <p className="mt-3 rounded-lg border border-line bg-panel px-4 py-3 text-[15px] font-medium">{d.headline}</p>
          {d.claims.length > 0 && (
            <ul className="mt-3 flex flex-wrap gap-2" aria-label="Count by result">
              {ORDER.filter((s) => d.counts[s] > 0).map((s) => (
                <li key={s}><a href={`#claims-${s}`} className="rounded-full hover:opacity-80"><Chip look={LOOK[s]}><span className="num">{d.counts[s]}</span>&nbsp;{LOOK[s].label.toLowerCase()}</Chip></a></li>
              ))}
            </ul>
          )}
          {d.claims.length === 0 && (
            <p className="mt-3 max-w-[85ch] text-[13px] text-muted">
              {d.pages_read === 0 ? "The latest report has no pages of letters or discussion before its statements, so there was nothing to read. A results filing is often like this."
                : "The pages before the statements speak about single businesses or products, or give no number about the year that the statements can settle."}
            </p>
          )}
        </section>

        {groups.map((g) => {
          const look = LOOK[g.status];
          const cards = <ul className="mt-3 space-y-3">{g.list.map((x, i) => <ClaimCard key={`${x.page}-${x.metric}-${x.kind}-${i}`} c={x} onPage={onPage} />)}</ul>;
          const head = <>{look.group} <span className="font-normal text-muted">({g.list.length})</span></>;
          return fold(g.status, g.list.length) ? (
            <details key={g.status} id={`claims-${g.status}`} className="group scroll-mt-20">
              <summary className="flex items-center gap-2 rounded-lg border border-line bg-panel px-4 py-3 text-[16px] font-bold">{head}<span className="ml-auto text-[13px] font-normal text-muted group-open:hidden">Show</span></summary>
              <p className="mt-2 max-w-[85ch] text-[13px] text-muted">{look.about}</p>
              {cards}
            </details>
          ) : (
            <section key={g.status} id={`claims-${g.status}`} aria-labelledby={`h-claims-${g.status}`} className="scroll-mt-20">
              <h3 id={`h-claims-${g.status}`} className="text-[16px] font-bold">{head}</h3>
              <p className="mt-1 max-w-[85ch] text-[13px] text-muted">{look.about}</p>
              {cards}
            </section>
          );
        })}

        {d.claims.length > 0 && <AskAbout focus={{ kind: "claims" }} question="Does what management says match the accounts?">Ask about these statements</AskAbout>}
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
