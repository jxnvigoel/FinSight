"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, RotateCw, Trash2 } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { type Doc, send } from "../lib/api";
import { UNIT_NAMES } from "../lib/format";

export function Progress({ doc }: { doc: Doc }) {
  return (
    <div className="min-w-0 flex-1">
      <div className="flex justify-between gap-3 text-[13px]"><span className="truncate text-muted">{doc.step ?? "Starting…"}</span><span className="num text-faint">{Math.round(doc.progress * 100)}%</span></div>
      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-sunk" role="progressbar" aria-valuenow={Math.round(doc.progress * 100)} aria-valuemin={0} aria-valuemax={100}>
        <div className="h-full rounded-full bg-accent transition-[width] duration-500" style={{
          width: `${Math.max(4, doc.progress * 100)}%`,
          backgroundImage: "linear-gradient(45deg, rgb(255 255 255 / .25) 25%, transparent 25% 50%, rgb(255 255 255 / .25) 50% 75%, transparent 75%)",
          backgroundSize: "28px 28px", animation: "pulse-bar 1s linear infinite",
        }} />
      </div>
    </div>
  );
}

export function DocRow({ doc }: { doc: Doc }) {
  const qc = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  const done = () => qc.invalidateQueries();
  const retry = useMutation({ mutationFn: () => send("POST", `/documents/${doc.id}/retry`), onSettled: done });
  const remove = useMutation({ mutationFn: () => send("DELETE", `/documents/${doc.id}`), onSettled: done });
  const unit = useMutation({ mutationFn: (u: string) => send("PATCH", `/documents/${doc.id}`, { unit: u }), onSettled: done });
  const busy = doc.status === "queued" || doc.status === "processing";
  const error = (retry.error ?? remove.error ?? unit.error) as Error | null;

  return (
    <li className="border-t border-line px-4 py-3 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className="min-w-0 basis-64">
          <p className="truncate font-semibold" title={doc.filename}>{doc.filename}</p>
          <p className="text-[13px] text-muted">
            {doc.status === "ready" ? [doc.fiscal_year && `FY${doc.fiscal_year}`, doc.is_pdf ? `${doc.page_count} pages` : "Spreadsheet"].filter(Boolean).join(" · ")
              : doc.status === "failed" ? "Could not be read" : "Reading…"}
          </p>
        </div>
        {busy && <Progress doc={doc} />}
        {doc.status === "ready" && (
          <>
            <label className="flex items-center gap-1.5 text-[13px] text-muted">
              Figures in
              <select value={doc.unit ?? ""} disabled={unit.isPending} onChange={(e) => unit.mutate(e.target.value)}
                className={`rounded border bg-panel px-1.5 py-1 text-ink ${doc.unit ? "border-line" : "border-amber bg-amber-soft"}`}>
                {!doc.unit && <option value="">Choose…</option>}
                {Object.entries(UNIT_NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </label>
            <Link href={`/c/${doc.company_id}/review/${doc.id}`} className="ml-auto rounded-md border border-rule px-3 py-1.5 font-medium hover:border-accent hover:text-accent">
              Open working paper
            </Link>
          </>
        )}
        {doc.status === "failed" && (
          <button onClick={() => retry.mutate()} disabled={retry.isPending} className="ml-auto flex items-center gap-1.5 rounded-md border border-rule px-3 py-1.5 font-medium hover:border-accent">
            <RotateCw className="size-3.5" /> Retry
          </button>
        )}
        {!busy && (confirming ? (
          <span className="flex items-center gap-2 text-[13px]">
            Delete this report?
            <button onClick={() => remove.mutate()} disabled={remove.isPending} className="rounded bg-red px-2 py-1 font-semibold text-panel">Delete</button>
            <button onClick={() => setConfirming(false)} className="rounded px-2 py-1 text-muted hover:bg-sunk">Keep</button>
          </span>
        ) : (
          <button aria-label={`Delete ${doc.filename}`} onClick={() => setConfirming(true)} className="rounded p-1.5 text-faint hover:bg-red-soft hover:text-red"><Trash2 className="size-4" /></button>
        ))}
      </div>
      {doc.error && <p role="alert" className="mt-2 rounded-md bg-red-soft px-3 py-2 text-[13px] text-red">{doc.error}</p>}
      {error && <p role="alert" className="mt-2 text-[13px] text-red">{error.message}</p>}
      {doc.warnings.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-md bg-amber-soft px-3 py-2 text-[13px] text-amber">
          {doc.warnings.map((w) => <li key={w} className="flex gap-2"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />{w}</li>)}
        </ul>
      )}
    </li>
  );
}
