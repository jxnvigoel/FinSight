"use client";

import { useQueryClient } from "@tanstack/react-query";
import { FileUp } from "lucide-react";
import { useRef, useState } from "react";
import { uploadFile } from "../lib/api";

/** Drop target for reports. With no company given, the company is worked out from the file. */
export function Dropzone({ companyId, compact }: { companyId?: number; compact?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(0);
  const [errors, setErrors] = useState<string[]>([]);
  const qc = useQueryClient();

  async function take(files: FileList | null) {
    if (!files?.length) return;
    setErrors([]);
    setBusy(files.length);
    const failed: string[] = [];
    for (const f of Array.from(files)) {
      try {
        await uploadFile(f, companyId);
      } catch (e) {
        failed.push(`${f.name}: ${(e as Error).message}`);
      }
      setBusy((n) => n - 1);
      qc.invalidateQueries();
    }
    setErrors(failed);
  }

  return (
    <div>
      <button type="button" onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}
        className={`flex w-full items-center gap-4 rounded-lg border-[1.5px] border-dashed text-left transition-colors ${compact ? "px-4 py-3" : "px-6 py-7"} ${over ? "border-accent bg-accent-soft" : "border-rule bg-panel hover:border-accent"}`}>
        <FileUp className={`shrink-0 text-accent ${compact ? "size-5" : "size-7"}`} aria-hidden />
        <span>
          <span className={`block font-semibold ${compact ? "" : "text-[16px]"}`}>
            {busy ? `Uploading ${busy} file${busy > 1 ? "s" : ""}…` : companyId ? "Add another year's report" : "Drop an annual report here, or click to choose"}
          </span>
          <span className="block text-[13px] text-muted">
            {compact ? "PDF, Excel or CSV" : "PDF, Excel or CSV. The company, year and units are worked out from the file, and it stays on this laptop."}
          </span>
        </span>
      </button>
      <input ref={input} type="file" multiple hidden accept=".pdf,.xlsx,.xlsm,.csv" onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      {errors.length > 0 && (
        <ul role="alert" className="mt-2 space-y-1 rounded-md bg-red-soft px-3 py-2 text-[13px] text-red">
          {errors.map((e) => <li key={e}>{e}</li>)}
        </ul>
      )}
    </div>
  );
}
