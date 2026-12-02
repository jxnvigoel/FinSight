"use client";

import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { api, type Analysis, type AskFocus, type Company, type Figures, type Summary } from "../lib/api";

type Ctx = {
  id: number;
  company: Company;
  /** Consolidated or standalone. Undefined means the default (consolidated when the report has both). */
  scope: string | undefined;
  setScope: (scope: string) => void;
  /** Link to a tab of this company, keeping the chosen accounts. */
  href: (tab?: string, extra?: Record<string, string | number>) => string;
  /** True once the company has been deleted: stop asking the backend about it while leaving the page. */
  gone: boolean;
  leave: () => void;
  /** Open the Ask panel, about what the reader is looking at, and with a question to send straight away if one is given. */
  ask: (focus?: AskFocus | null, question?: string) => void;
};

export type CompanyCtx = Ctx;
export const CompanyContext = createContext<Ctx | "loading" | "error">("loading");

export function useCompany() {
  const c = useContext(CompanyContext);
  if (typeof c === "string") throw new Error("useCompany must be used inside <Ready>");
  return c;
}

/** Shows a page of the company only once the company itself has loaded. Every page wraps its content in this. */
export function Ready({ children }: { children: React.ReactNode }) {
  const c = useContext(CompanyContext);
  return c === "error" ? null : c === "loading" ? <p className="text-muted">Loading…</p> : children;
}

const query = (scope?: string) => (scope ? `?scope=${scope}` : "");

export function useAnalysis() {
  const { id, scope, gone, company } = useCompany();
  return useQuery({ queryKey: ["analysis", id, scope ?? null, company.busy], queryFn: () => api<Analysis>(`/companies/${id}/analysis${query(scope)}`), enabled: !gone });
}

/** The plain-words summary. Reading it never calls the AI: the AI part shows only if it was asked for before. */
export function useSummary() {
  const { id, scope, gone, company } = useCompany();
  const key = ["summary", id, scope ?? null, company.busy];
  return { key, ...useQuery({ queryKey: key, queryFn: () => api<Summary>(`/companies/${id}/summary${query(scope)}`), enabled: !gone }) };
}

export function useFigures() {
  const { id, scope, gone, company } = useCompany();
  return useQuery({ queryKey: ["figures", id, scope ?? null, company.busy], queryFn: () => api<Figures>(`/companies/${id}/figures${query(scope)}`), enabled: !gone });
}
