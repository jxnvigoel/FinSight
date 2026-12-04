"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Ready, useCompany } from "../../../../../components/CompanyContext";
import { DocRow } from "../../../../../components/DocRow";
import { Dropzone } from "../../../../../components/Dropzone";
import { FindInReports } from "../../../../../components/FindInReports";
import { PageView } from "../../../../../components/PageView";
import { send } from "../../../../../lib/api";
import { plural } from "../../../../../lib/format";

export default function ReportsPage() {
  return <Ready><Reports /></Ready>;
}

function Reports() {
  const { id, company: c, leave } = useCompany();
  const router = useRouter();
  const qc = useQueryClient();
  const [page, setPage] = useState<{ doc: number; page: number } | null>(null);
  const [removing, setRemoving] = useState(false);
  const remove = useMutation({ mutationFn: () => send("DELETE", `/companies/${id}`), onSuccess: () => { leave(); qc.invalidateQueries({ queryKey: ["companies"] }); router.push("/"); } });

  return (
    <div className={`grid gap-6 ${page ? "xl:grid-cols-[minmax(0,1fr)_minmax(420px,44%)]" : "max-w-[900px]"}`}>
      <div className="min-w-0 space-y-8">
        <section aria-labelledby="h-rep">
          <h2 id="h-rep" className="text-[18px] font-bold">Reports</h2>
          <p className="mt-1 text-muted">Add last year&rsquo;s report too: trends and changes need at least two years.</p>
          {c.document_list && c.document_list.length > 0 && <ul className="mt-3 rounded-lg border border-line bg-panel">{c.document_list.map((d) => <DocRow key={d.id} doc={d} />)}</ul>}
          <div className="mt-3"><Dropzone companyId={id} compact /></div>
        </section>

        <FindInReports companyId={id} onOpen={(h) => setPage({ doc: h.document_id, page: h.page })} />

        <section className="border-t border-line pt-4 text-[13px]">
          {removing ? (
            <p className="flex flex-wrap items-center gap-3">Delete {c.name} and all {plural(c.documents, "report")}? This cannot be undone.
              <button onClick={() => remove.mutate()} disabled={remove.isPending} className="rounded bg-red px-3 py-1 font-semibold text-panel">Delete everything</button>
              <button onClick={() => setRemoving(false)} className="text-muted">Cancel</button></p>
          ) : <button onClick={() => setRemoving(true)} className="text-muted underline decoration-rule underline-offset-2 hover:text-red">Delete this company</button>}
        </section>
      </div>
      {page && (
        <aside className="xl:sticky xl:top-[68px] xl:h-[calc(100vh-88px)] flex min-h-[520px] flex-col gap-2" aria-label="Page of the report">
          <div className="min-h-0 flex-1"><PageView docId={page.doc} page={page.page} boxes={[]} /></div>
          <button onClick={() => setPage(null)} className="self-end text-[13px] text-muted hover:text-ink">Close page</button>
        </aside>
      )}
    </div>
  );
}
