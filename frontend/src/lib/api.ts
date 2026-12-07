export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000/api";

export class ApiError extends Error {}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API + path, init);
  } catch {
    throw new ApiError("The FinSight backend is not running. Start it with ./start.sh and reload.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail;
    throw new ApiError(typeof detail === "string" ? detail : "Something went wrong. Try again.");
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export const send = <T,>(method: string, path: string, body?: unknown) =>
  api<T>(path, { method, headers: body ? { "Content-Type": "application/json" } : undefined, body: body ? JSON.stringify(body) : undefined });

export function uploadFile(file: File, companyId?: number) {
  const form = new FormData();
  form.append("file", file);
  if (companyId) form.append("company_id", String(companyId));
  return api<Doc>("/documents", { method: "POST", body: form });
}

export type Doc = {
  id: number; company_id: number; company_name: string; filename: string; doc_type: string | null; fiscal_year: number | null;
  currency: string | null; unit: string | null; unit_confirmed: boolean; page_count: number; is_pdf: boolean;
  status: "queued" | "processing" | "ready" | "failed"; step: string | null; progress: number; error: string | null; warnings: string[];
};
export type Company = {
  id: number; name: string; country: string | null; currency: string | null; is_financial: boolean; documents: number; busy: boolean;
  failed_checks: number; scopes: string[]; series: { year: number; revenue: number | null; pat: number | null }[]; document_list?: Doc[];
};
export type Check = {
  id: number; year: number; scope: string; code: string; title: string; status: "pass" | "fail" | "warn" | "skip";
  expected: number | null; actual: number | null; detail: string; items: string[];
};
export type Source = { cell_id: number; document_id: number; page: number | null; label: string; text: string; bbox: number[] | null; ref: string | null };
export type Item = {
  code: string; name: string; kind: string; value: number; source_kind: string; confidence: number; restates: number | null; sources: Source[];
};
export type Derived = {
  code: string; name: string; value: number | null; formula: string; notes: string[]; na_reason: string | null;
  parts: { code: string; name: string; sign: number; value: number }[];
};
export type Figures = {
  company: Company; scope: string | null; scopes: string[]; checks: Check[];
  years: { year: number; period_end: string; items: Record<string, Item>; derived: Derived[] }[];
};
export type Cell = {
  id: number; year: number; text: string; value: number | null; shown: number | null; bbox: number[] | null; source_ref: string | null;
  corrected: boolean; confirmed: boolean; ties: boolean; second_text: string | null; second_agrees: boolean | null; disputed: boolean; review: boolean;
};
export type Row = {
  id: number; label: string; page: number | null; note: string | null; indent: number; is_total: boolean; kind: string; section: string | null;
  item_code: string | null; item_name: string | null; map_method: string | null; cells: Cell[];
};
export type Statement = { scope: string; statement: "PL" | "BS" | "CF"; pages: number[]; years: number[]; rows: Row[] };
export type Paper = { document: Doc; statements: Statement[]; checks: Check[] };
export type AiStatus = {
  enabled: boolean; ready: boolean;
  /** `refused`: what the provider said when it turned the key or the account away. It is not asked again until a test passes or the backend restarts. */
  providers: { name: string; model: string; has_key: boolean; refused: string | null;
    /** Set when the provider itself said its allowance for the day is used up: it is not asked again until then. */
    spent: string | null; used_today: number; daily_limit: number }[];
};
export type AiCall = { id: number; at: string; provider: string; model: string; task: string; sent: string; document: string | null; ok: boolean; error: string | null;
  /** Why a call failed, in plain words. */
  why: string | null };
export type Hit = { document_id: number; page: number; snippet: string; filename: string };

export type Unit = "pct" | "x" | "days" | "money";
export type RatioInput = { code: string; name: string; year: number; value: number; derived: boolean };
export type RatioValue = { value: number | null; label: string | null; na_reason: string | null; basis: string | null; notes: string[]; inputs: RatioInput[] };
export type Ratio = {
  code: string; name: string; unit: Unit; formula: string; better: "higher" | "lower" | null; meaning: string; values: Record<string, RatioValue>;
};
export type Move = { year: number; pct: number | null; pp: number | null; words: string | null };
export type Series = {
  code: string; name: string; unit: "money" | "pct"; points: { year: number; value: number | null }[]; moves: Move[];
  cagr: number | null; cagr_from: number | null; cagr_to: number | null; direction: string | null; change_pp: number | null; up_years: number; steps: number;
};
export type Insight = { tone: "good" | "bad" | "neutral"; text: string; codes: string[] };
export type Change = {
  code: string; name: string; statement: "PL" | "BS" | "CF" | "calc"; before: number; after: number; change: number;
  pct: number | null; words: string | null; material: boolean; share: number;
};
export type Rating = "green" | "yellow" | "red" | null;
/** A number behind a rating or a flag, with the ratio or figure that shows its working. */
export type Fact = {
  label: string; value: number | null; unit: "pct" | "pp" | "x" | "days" | "money" | "count" | "score" | "number" | "text"; text: string | null;
  code: string | null; kind: "ratio" | "figure" | "screen" | null; year: number | null;
};
export type Area = { key: string; name: string; rating: Rating; headline: string; rule: string; facts: Fact[] };
export type Health = { rating: Rating; label: string; headline: string; areas: Area[]; window: number[] };
export type Severity = "critical" | "high" | "medium" | "low";
export type PageHit = { document_id: number; page: number; phrase: string; snippet: string };
export type Flag = {
  code: string; title: string; why: string; check: string; status: "flagged" | "clear" | "skipped"; severity: Severity | null;
  summary: string; numbers: Fact[]; pages: PageHit[]; can_investigate: boolean;
};
/** One possible explanation of a flag, and what the figures say about it. */
export type Finding = {
  key: string; title: string; status: "supported" | "ruled_out" | "open"; summary: string; how: string; numbers: Fact[];
  amount: number | null; share: number | null; pages: AskHit[]; read: string | null;
};
export type CaseRow = { label: string; value: number; kind: "step" | "total" };
export type Investigation = {
  scope: string | null; flag: { code: string; title: string; severity: Severity | null; summary: string };
  code: string; question: string; verdict: string; findings: Finding[]; trail: string[]; year: number | null; share_of: string;
  bridge_title: string | null; bridge: CaseRow[]; bridge_note: string | null;
};
/** One statement by management that carries a number about the year, set against the accounts. The stated number sits between [[ and ]] in the quote. */
export type ClaimStatus = "differs" | "close" | "supported" | "unchecked";
export type Claim = {
  document_id: number; page: number; quote: string; kind: "amount" | "growth" | "change" | "margin" | "ratio" | "state"; metric: string;
  said: string; status: ClaimStatus; found: string | null; note: string; numbers: Fact[]; also_on: number[];
};
export type Claims = { scope: string | null; year: number | null; pages_read: number; headline: string; counts: Record<ClaimStatus, number>; claims: Claim[] };
/** Two companies side by side. `winner` is a, b, tie, or null when a measure cannot be judged. */
export type CompareSide = {
  id: number; name: string; short: string; country: string | null; currency: string | null; is_financial: boolean; scope: string | null; scopes: string[];
  year: number | null; period_end: string | null; years: number[]; health: { rating: Rating; label: string; headline: string } | null;
  flags: { code: string; title: string; severity: Severity | null }[];
};
export type CompareLine = {
  code: string; name: string; unit: "pct" | "x" | "days"; kind: "ratio" | "growth"; better: "higher" | "lower" | null; a: number | null; b: number | null;
  a_text: string | null; b_text: string | null; winner: "a" | "b" | "tie" | null; note: string | null;
};
export type CompareArea = { key: string; name: string; lines: CompareLine[]; a_points: number; b_points: number; ties: number; winner: "a" | "b" | "tie" | null };
export type CompareSize = { code: string; name: string; a: number | null; b: number | null; b_in_a: number | null; times: number | null };
export type Comparison = {
  a: CompareSide; b: CompareSide; ready: boolean; same_year: boolean;
  currency: { same: boolean; a: string | null; b: string | null; rate: number | null; rate_from: string | null } | null;
  areas: CompareArea[]; sizes: CompareSize[];
  charts: { code: string; name: string; unit: "pct" | "x" | "days"; years: number[]; a: (number | null)[]; b: (number | null)[] }[];
  health: { key: string; name: string; a: { rating: Rating; headline: string }; b: { rating: Rating; headline: string } }[];
  verdict: { headline: string; points: string[]; differences: { code: string; kind: string; name: string; winner: "a" | "b"; text: string }[] } | null;
  caveats: string[];
};
export type ScorePart = { code: string; name: string; formula: string; value: number | null; weight: number; neutral: number; note: string | null; missing: string | null };
export type Screen = {
  code: "BENEISH" | "ALTMAN"; name: string; value: number | null; zone: "flag" | "grey" | "clear" | null; verdict: string;
  parts: ScorePart[]; caveat: string; na_reason: string | null; driver: string | null;
};
export type Analysis = {
  company: Company; scope: string | null; scopes: string[]; years: number[]; period_ends: Record<string, string>;
  groups: { key: string; name: string; ratios: Ratio[] }[]; series: Series[]; insights: Insight[];
  health: Health | null; flags: Flag[]; screens: Screen[];
  changes: { year: number | null; against: number | null; rows: Change[] };
};
export type PlainLine = { text: string; kind: "ratio" | "figure" | "flag" | null; code: string | null; year: number | null };
export type PlainSection = { key: string; title: string; term: string; lines: PlainLine[]; rating: Rating };
export type AiSentence = { text: string; page: number | null; document_id: number | null; verified: boolean; note: string | null };
export type Summary = {
  company: Company; scope: string | null; year: number | null;
  verdict: { rating: Rating; label: string; headline: string } | null;
  sections: PlainSection[];
  business: { sections: { key: string; title: string; sentences: AiSentence[] }[]; provider: string; pages: { document_id: number; page: number; filename: string | null }[] } | null;
  ai: { can_run: boolean; reason: string | null; sends: string | null };
};

/** What a question is about: the ratio, figure, flag or part of the report the reader was looking at. */
export type AskFocus = { kind: "ratio" | "figure" | "screen" | "concept" | "flag" | "health" | "flags" | "claims" | "topic" | "scenario"; code?: string | null; year?: number | null };
export type AskHit = { document_id: number; page: number; filename: string | null; snippet: string };
export type AskSentence = { text: string; verified: boolean; note: string | null; pages: { document_id: number; page: number }[]; interpretation: boolean };
/** An answer is a list of blocks, each drawn its own way. */
export type AskBlock =
  | { type: "text" | "note"; text: string }
  | { type: "definition"; term: string; text: string; thumb: string | null }
  | { type: "working"; title: string; formula: string; inputs: { label: string; text: string; code: string; kind: "ratio" | "figure"; year: number }[]; result: string; basis: string | null; notes: string[]; code: string; kind: "ratio" | "figure"; year: number }
  | { type: "facts"; facts: Fact[] }
  | { type: "trend"; name: string; unit: Unit | "number"; code: string; kind: string; points: { year: number; value: number }[] }
  | { type: "table"; title: string; columns: string[]; rows: string[][]; note?: string }
  | { type: "points"; title: string; points: { title: string; text: string }[] }
  | { type: "list"; title: string; items: string[] }
  | { type: "pages"; title: string; hits: AskHit[] }
  | { type: "flags"; flags: { code: string; title: string; severity: Severity | null; summary: string }[] }
  | { type: "areas"; areas: { name: string; rating: Rating; headline: string }[] }
  | { type: "link"; text: string; tab: string; pick?: string; year?: number; hash?: string; case?: boolean; query?: string }
  | { type: "ai"; provider: string; sentences: AskSentence[] };
export type ChatMessage = {
  id: number; role: "user" | "assistant"; text: string; at: string; about?: string | null;
  intent?: string; blocks?: AskBlock[]; focus?: AskFocus | null; suggestions?: string[]; source?: string; sent?: string | null;
};
export type Chat = { messages: ChatMessage[]; starters: string[]; about?: string | null; ai: { can_run: boolean; reason: string | null; sends: string } };

/** What if: one year reworked after a change. A change is a lever's key and how far it moves. */
export type Changes = Record<string, number>;
export type WhatIfLever = {
  key: string; name: string; unit: "pct" | "pp" | "days" | "rate" | "money"; low: number; high: number; step: number; group: string; help: string;
  /** False for a lever that is reached only from a question in words. */
  slider: boolean; now: number | null; now_unit: string; now_shown: string | null;
};
export type WhatIfRow = { code: string; kind: "figure" | "ratio"; name: string; unit: string; better: "higher" | "lower"; before: { value: number | null; text: string | null }; shown: string };
/** `good`: true when the row moved the right way, false the wrong way, null when it did not move or cannot be said. */
export type WhatIfAfter = { code: string; value: number | null; text: string | null; shown: string; change: string | null; good: boolean | null; moved: boolean };
export type WhatIfFlag = { code: string; title: string; severity: Severity; summary: string };
export type WhatIfScenario = {
  name: string; changes: Changes; described: string[]; parts: { key: string; text: string }[]; effect: string; summary: string;
  rows: WhatIfAfter[]; flags_on: WhatIfFlag[]; flags_off: WhatIfFlag[]; notes: string[];
};
export type WhatIfBase = {
  scope: string | null; ready: boolean; reason: string | null; year: number; currency: string | null; levers: WhatIfLever[]; rows: WhatIfRow[];
  presets: { key: string; name: string; says: string; changes: Changes }[]; assumptions: string[]; flags: WhatIfFlag[];
};
export type WhatIfRun = { scope: string | null; year: number; scenarios: WhatIfScenario[] };
export type WhatIfSolve = { scope: string | null; year: number; found: boolean; why?: string; already?: boolean; told?: number; scenario: WhatIfScenario | null };
