"use client";

import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useState } from "react";
import { api, type Hit } from "../lib/api";

/** Word search over every page of the company's reports. Runs on this laptop; nothing is sent anywhere. */
export function FindInReports({ companyId, onOpen, initial = "", title = "Find in the reports" }: { companyId: number; onOpen: (h: Hit) => void; initial?: string; title?: string }) {
  const [text, setText] = useState(initial);
  const [q, setQ] = useState(initial);
  const res = useQuery({ queryKey: ["search", companyId, q], queryFn: () => api<Hit[]>(`/companies/${companyId}/search?q=${encodeURIComponent(q)}`), enabled: q.length > 1 });
  return (
    <section aria-labelledby="h-find">
      <h2 id="h-find" className="text-[18px] font-bold">{title}</h2>
      <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); setQ(text.trim()); }}>
        <label className="flex flex-1 items-center gap-2 rounded-md border border-rule bg-panel px-3">
          <Search className="size-4 text-faint" aria-hidden /><span className="sr-only">Words to find</span>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="contingent liabilities, related party, auditor…" className="w-full bg-transparent py-2 outline-none placeholder:text-faint" />
        </label>
        <button className="rounded-md bg-accent px-4 font-semibold text-panel">Find</button>
      </form>
      {res.isFetching && <p className="mt-3 text-muted">Searching…</p>}
      {res.isError && <p role="alert" className="mt-3 text-red">{(res.error as Error).message}</p>}
      {res.data && res.data.length === 0 && <p className="mt-3 text-muted">No page contains all of those words.</p>}
      {res.data && res.data.length > 0 && (
        <ul className="mt-3 rounded-lg border border-line bg-panel text-[13.5px]">
          {res.data.map((h) => (
            <li key={`${h.document_id}-${h.page}`} className="border-b border-line last:border-0">
              <button onClick={() => onOpen(h)} className="flex w-full gap-3 px-4 py-2 text-left hover:bg-accent-soft/40">
                <span className="num w-14 shrink-0 font-semibold text-link">p. {h.page}</span>
                <span className="min-w-0 text-muted">{h.snippet.split(/\[\[|\]\]/).map((part, i) => (i % 2 ? <mark key={i} className="marker bg-transparent px-0.5 text-ink">{part}</mark> : part))}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
