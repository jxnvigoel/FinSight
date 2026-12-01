import { CircleAlert, CircleCheck, CircleDashed, Info, OctagonAlert, TriangleAlert } from "lucide-react";
import type { Fact, Rating, Severity } from "../lib/api";
import { moneyWords, ratioText, signed } from "../lib/format";

/** Status is never colour alone: every rating and severity carries an icon and a word. */
export const RATING = {
  green: { label: "Fine", Icon: CircleCheck, text: "text-accent", soft: "bg-accent-soft" },
  yellow: { label: "Watch", Icon: TriangleAlert, text: "text-amber", soft: "bg-amber-soft" },
  red: { label: "Weak", Icon: CircleAlert, text: "text-red", soft: "bg-red-soft" },
  none: { label: "Not rated", Icon: CircleDashed, text: "text-muted", soft: "bg-sunk" },
} as const;
export const ratingOf = (r: Rating) => RATING[r ?? "none"];

export const SEVERITY: Record<Severity, { label: string; Icon: typeof Info; text: string; soft: string }> = {
  critical: { label: "Critical", Icon: OctagonAlert, text: "text-red", soft: "bg-red-soft" },
  high: { label: "High", Icon: TriangleAlert, text: "text-red", soft: "bg-red-soft" },
  medium: { label: "Medium", Icon: TriangleAlert, text: "text-amber", soft: "bg-amber-soft" },
  low: { label: "Low", Icon: Info, text: "text-muted", soft: "bg-sunk" },
};

export function Chip({ look, children }: { look: { Icon: typeof Info; text: string; soft: string }; children: React.ReactNode }) {
  return (
    <span className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[12px] font-semibold ${look.soft} ${look.text}`}>
      <look.Icon aria-hidden className="size-3.5" />{children}
    </span>
  );
}

/** A fact in its own unit. Growth and changes always show their sign. */
export function factText(f: Pick<Fact, "label" | "value" | "unit" | "text">, currency: string | null) {
  if (f.value == null || f.unit === "count" || f.unit === "text") return f.text ?? (f.value == null ? "—" : String(f.value));
  if (f.unit === "pct") return /growth|change/i.test(f.label) ? `${signed(f.value * 100)}%` : ratioText(f.value, "pct", null);
  if (f.unit === "pp") return `${signed(f.value)} points`;
  if (f.unit === "x") return `${f.value < 0 ? "−" : ""}${Math.abs(f.value).toFixed(2)}×`;
  if (f.unit === "days") return `${Math.round(f.value)} days`;
  if (f.unit === "money") return moneyWords(f.value, currency);
  return `${f.value < 0 ? "−" : ""}${Math.abs(f.value).toFixed(2)}`;
}
