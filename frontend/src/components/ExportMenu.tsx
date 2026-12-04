"use client";

import { ChevronDown, Download, FileSpreadsheet, FileText } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { API } from "../lib/api";

/** The whole analysis as a file to keep or send. Both are made on this computer, by rule: nothing is sent anywhere and no AI is asked. */
export function ExportMenu({ id, scope, cases }: { id: number; scope?: string; cases?: string | null }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { setOpen(false); box.current?.querySelector("button")?.focus(); } };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const q = new URLSearchParams({ ...(scope ? { scope } : {}), ...(cases ? { s: cases } : {}) }).toString();
  const link = (kind: "pdf" | "xlsx") => `${API}/companies/${id}/report.${kind}${q ? `?${q}` : ""}`;
  const item = "flex items-start gap-2.5 rounded-md px-3 py-2 hover:bg-sunk focus-visible:bg-sunk";
  return (
    <div ref={box} className="relative">
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="true"
        className="inline-flex items-center gap-1.5 rounded-md border border-rule bg-panel px-3 py-1.5 text-[13px] font-semibold hover:bg-sunk">
        <Download aria-hidden className="size-4" />Download<ChevronDown aria-hidden className={`size-3.5 text-muted transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="absolute right-0 z-30 mt-1.5 w-[290px] rounded-lg border border-line bg-panel p-1.5 text-[13.5px] shadow-lg">
          <a href={link("pdf")} onClick={() => setOpen(false)} className={item}>
            <FileText aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
            <span><span className="block font-semibold">Investor summary (PDF)</span>
              <span className="block text-[12.5px] text-muted">Health card, charts, ratios, red flags and where each leads, the claims check, what-if cases{cases ? ", yours included" : ""}, sources.</span></span>
          </a>
          <a href={link("xlsx")} onClick={() => setOpen(false)} className={item}>
            <FileSpreadsheet aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />
            <span><span className="block font-semibold">Figures and ratios (Excel)</span>
              <span className="block text-[12.5px] text-muted">The same figures as numbers you can work on.</span></span>
          </a>
          <p className="border-t border-line px-3 pb-1 pt-2 text-[12px] text-muted">Made on this computer by fixed rules. No AI, and nothing is sent anywhere.</p>
        </div>
      )}
    </div>
  );
}
