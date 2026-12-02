"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { MessageCircleQuestion } from "lucide-react";
import Link from "next/link";
import { useParams, usePathname, useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { AskPanel, type AskRequest } from "../../../../components/AskPanel";
import { CompanyContext, type CompanyCtx } from "../../../../components/CompanyContext";
import { Progress } from "../../../../components/DocRow";
import { ExportMenu } from "../../../../components/ExportMenu";
import { type Analysis, api, type AskFocus, type Company, send } from "../../../../lib/api";
import { plural } from "../../../../lib/format";

const TABS = [["", "Overview"], ["flags", "Red flags"], ["claims", "Claims"], ["figures", "Figures"], ["ratios", "Ratios"], ["changes", "Changes"], ["whatif", "What if"], ["reports", "Reports"]] as const;

export default function CompanyLayout({ children }: { children: React.ReactNode }) {
  const id = Number(useParams<{ id: string }>().id);
  const path = usePathname();
  const params = useSearchParams();
  const router = useRouter();
  const qc = useQueryClient();
  const [renaming, setRenaming] = useState<string | null>(null);
  const [gone, setGone] = useState(false);
  // The Ask panel. Each opening is a new request, so a question handed over with it is asked exactly once.
  const [asking, setAsking] = useState<{ open: boolean; request: AskRequest }>({ open: false, request: { focus: null, question: null, n: 0 } });
  const ask = (focus?: AskFocus | null, question?: string) => setAsking((a) => ({ open: true, request: { focus: focus ?? null, question: question ?? null, n: a.request.n + 1 } }));

  const company = useQuery({
    queryKey: ["company", id], queryFn: () => api<Company>(`/companies/${id}`), enabled: !gone,
    refetchInterval: (q) => (q.state.data?.busy ? 1200 : false),
  });
  const rename = useMutation({ mutationFn: (name: string) => send("PATCH", `/companies/${id}`, { name }), onSuccess: () => { setRenaming(null); qc.invalidateQueries(); } });

  const c = company.data;
  const asked = params.get("scope");
  const scope = c && asked && c.scopes.includes(asked) ? asked : undefined;
  // Same key as useAnalysis, so the tab's count costs no extra request.
  const study = useQuery({ queryKey: ["analysis", id, scope ?? null, c?.busy], queryFn: () => api<Analysis>(`/companies/${id}/analysis${scope ? `?scope=${scope}` : ""}`), enabled: !!c && !gone });
  const raised = study.data?.flags.filter((f) => f.status === "flagged").length ?? 0;
  const shown = scope ?? c?.scopes[0];
  const href = (tab = "", extra: Record<string, string | number> = {}) => {
    const q = new URLSearchParams({ ...(scope ? { scope } : {}), ...Object.fromEntries(Object.entries(extra).map(([k, v]) => [k, String(v)])) }).toString();
    return `/c/${id}${tab ? `/${tab}` : ""}${q ? `?${q}` : ""}`;
  };
  const setScope = (s: string) => router.replace(`${path}?scope=${s}`, { scroll: false });
  const tab = path.replace(/\/$/, "").split("/")[3] ?? "";
  const reading = c?.document_list?.filter((d) => d.status === "queued" || d.status === "processing") ?? [];
  const value: CompanyCtx | "loading" | "error" = company.isError ? "error" : !c ? "loading" : { id, company: c, scope, setScope, href, gone, leave: () => setGone(true), ask };

  // The page below is always rendered (it shows its own loading state), so navigation between tabs stays instant.
  return (
    <CompanyContext.Provider value={value}>
      {/* On a very wide screen the page moves over for the Ask panel; on a narrower one the panel lies over it. */}
      <div className={asking.open ? "min-[1700px]:mr-[440px]" : ""}>
      <main className="mx-auto max-w-[1500px] px-4 py-6 sm:px-6">
        <Link href="/" className="text-[13px] text-muted hover:text-ink">← Companies</Link>
        {company.isError && <p role="alert" className="mt-3 text-red">{(company.error as Error).message}</p>}
        {c && <>
        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-2">
          {renaming === null ? (
            <>
              <h1 className="text-[26px] font-bold tracking-tight">{c.name}</h1>
              <button onClick={() => setRenaming(c.name)} className="text-[13px] text-muted underline decoration-rule underline-offset-2 hover:text-ink">Rename</button>
            </>
          ) : (
            <form className="flex items-center gap-2" onSubmit={(e) => { e.preventDefault(); if (renaming.trim()) rename.mutate(renaming.trim()); }}>
              <input autoFocus aria-label="Company name" value={renaming} onChange={(e) => setRenaming(e.target.value)} maxLength={120}
                className="rounded-md border border-rule bg-panel px-2 py-1 text-[20px] font-bold" />
              <button className="rounded-md bg-accent px-3 py-1.5 font-semibold text-panel" disabled={rename.isPending}>Save</button>
              <button type="button" onClick={() => setRenaming(null)} className="px-2 py-1.5 text-muted">Cancel</button>
            </form>
          )}
          <span className="text-muted">{[c.country === "IN" ? "India" : c.country === "US" ? "United States" : null, c.currency].filter(Boolean).join(" · ")}</span>
          <div className="ml-auto flex flex-wrap items-center gap-3">
            {c.scopes.length > 0 && (
              <Link href={href("figures")} className={`text-[13px] font-medium ${c.failed_checks ? "text-red" : "text-accent"} hover:underline`}>
                {c.failed_checks ? `! ${plural(c.failed_checks, "check")} did not agree` : "✓ Arithmetic checks agree"}
              </Link>
            )}
            {c.scopes.length > 1 && (
              <div className="flex rounded-md border border-line bg-panel p-0.5 text-[13px]" role="group" aria-label="Which accounts">
                {c.scopes.map((s) => (
                  <button key={s} aria-pressed={s === shown} onClick={() => setScope(s)}
                    className={`rounded px-3 py-1 capitalize ${s === shown ? "bg-accent-soft font-semibold text-accent" : "text-muted hover:text-ink"}`}>{s}</button>
                ))}
              </div>
            )}
            {/* The what-if cases a reader kept travel in this page's address, so the report can carry them too. */}
            {c.scopes.length > 0 && !c.busy && <ExportMenu id={id} scope={scope} cases={tab === "whatif" ? params.get("s") : null} />}
            <button onClick={() => (asking.open ? setAsking((a) => ({ ...a, open: false })) : ask())} aria-expanded={asking.open}
              className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-[13px] font-semibold text-panel hover:opacity-90">
              <MessageCircleQuestion aria-hidden className="size-4" />Ask
            </button>
          </div>
        </div>
        {c.is_financial && <p className="mt-3 rounded-md bg-amber-soft px-4 py-2.5 text-amber">This looks like a bank or finance company. EBITDA, working capital and debt figures do not mean the same thing for it.</p>}

        <nav aria-label="Company sections" className="mt-4 flex gap-1 overflow-x-auto border-b border-line">
          {TABS.map(([key, label]) => (
            <Link key={key} href={href(key)} aria-current={tab === key ? "page" : undefined}
              className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 font-medium ${tab === key ? "border-accent text-ink" : "border-transparent text-muted hover:text-ink"}`}>
              {label}
              {key === "flags" && raised > 0 && <span className="ml-1.5 rounded-full bg-sunk px-1.5 py-px text-[11.5px] font-semibold text-ink"><span className="sr-only">: </span>{raised}<span className="sr-only"> raised</span></span>}
            </Link>
          ))}
        </nav>
        {reading.length > 0 && tab !== "reports" && (
          <div className="mt-4 space-y-2 rounded-lg border border-line bg-panel px-4 py-3">
            {reading.map((d) => <div key={d.id} className="flex items-center gap-4"><span className="w-56 truncate font-medium" title={d.filename}>{d.filename}</span><Progress doc={d} /></div>)}
          </div>
        )}
        </>}
        <div className="mt-6">{children}</div>
      </main>
      </div>
      {asking.open && c && !gone && <AskPanel key={asking.request.n} request={asking.request} onClose={() => setAsking((a) => ({ ...a, open: false }))} />}
    </CompanyContext.Provider>
  );
}
