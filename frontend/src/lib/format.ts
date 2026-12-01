export const STATEMENT = { PL: "Profit and loss", BS: "Balance sheet", CF: "Cash flow" } as const;
export const UNIT_NAMES: Record<string, string> = {
  one: "ones", thousand: "thousands", lakh: "lakh", million: "millions", crore: "crore", billion: "billions",
};

export const UNIT_SIZE: Record<string, number> = { one: 1, thousand: 1e3, lakh: 1e5, million: 1e6, crore: 1e7, billion: 1e9 };

/** Indian companies are shown in ₹ crore, everyone else in millions: the units their own reports use. */
export function scaleFor(currency: string | null) {
  return currency === "INR"
    ? { divisor: 1e7, label: "₹ crore", locale: "en-IN", digits: 2 }
    : { divisor: 1e6, label: `${currency === "USD" || !currency ? "$" : currency} million`, locale: "en-US", digits: 0 };
}

/** Accounting style: negatives in brackets, never a minus sign that is easy to miss. */
export function fmt(value: number | null | undefined, digits = 2, locale = "en-US") {
  if (value === null || value === undefined) return "—";
  const s = Math.abs(value).toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return value < 0 && Number(s.replace(/[^\d.]/g, "")) !== 0 ? `(${s})` : s;
}

export function money(value: number | null | undefined, currency: string | null, kind = "money") {
  if (kind !== "money") return fmt(value, 2);
  const sc = scaleFor(currency);
  return fmt(value == null ? value : value / sc.divisor, sc.digits, sc.locale);
}

export function periodLabel(year: number, end?: string) {
  if (!end) return `FY${year}`;
  const month = new Date(end + "T00:00:00").toLocaleString("en-US", { month: "short" });
  return `${month} ${year}`;
}

const SIGN: Record<string, string> = { INR: "₹", USD: "$", EUR: "€", GBP: "£" };
/** "₹ crore", "$ millions": the units a report prints its figures in. */
export const unitLabel = (unit: string | null, currency: string | null) =>
  unit ? `${currency ? (SIGN[currency] ?? currency) + " " : ""}${UNIT_NAMES[unit] ?? unit}` : "the report's own units";

export const plural = (n: number, one: string, many = one + "s") => `${n} ${n === 1 ? one : many}`;

const wrap = (v: number, body: string, tail = "") => (v < 0 ? `(${body})${tail}` : `${body}${tail}`);

/** A ratio in its own unit: 12.3%, 1.25×, 45 days, or money in the company's scale. */
export function ratioText(v: number, unit: "pct" | "x" | "days" | "money", currency: string | null) {
  if (unit === "pct") return wrap(v, `${Math.abs(v * 100).toFixed(1)}%`);
  if (unit === "x") return wrap(v, Math.abs(v).toFixed(2), "×");
  if (unit === "days") return wrap(v, String(Math.round(Math.abs(v))), " days");
  return money(v, currency);
}

/** An amount in words: ₹1,805 crore, $391,035 million. A negative amount gets a real minus sign. */
export function moneyWords(v: number, currency: string | null) {
  const sc = scaleFor(currency);
  const [symbol, word] = sc.label.split(" ");
  const n = Math.abs(v) / sc.divisor;
  const s = n.toLocaleString(sc.locale, { maximumFractionDigits: n >= 100 ? 0 : 1 });
  return `${v < 0 ? "−" : ""}${symbol.length > 1 ? symbol + " " : symbol}${s} ${word}`;
}

/** A change, always with its sign: +11.1, −2.4. */
export const signed = (x: number, digits = 1) => `${x > 0 ? "+" : x < 0 ? "−" : ""}${Math.abs(x).toFixed(digits)}`;

/** Axis labels: whole numbers in full below 10,000, compact above. */
/** `step` is the distance between two lines of the axis. With it, a number gets as many decimals as the step has, so lines 0.02 apart
 *  read 1.20, 1.22 and not 1.2, 1.2, and lines 2.5 apart read 2.5, 5.0, 7.5 and not 3, 5, 8. */
export function axisNumber(v: number, reach: number, step?: number) {
  const a = Math.abs(v);
  if (a === 0) return "0";
  const fine = step ? Math.min(3, (String(+step.toPrecision(6)).split(".")[1] ?? "").length) : null;
  const s = reach >= 1e6 ? `${+(a / 1e6).toFixed(1)}M` : reach >= 1e4 ? `${+(a / 1e3).toFixed(1)}K`
    : a.toLocaleString("en-US", fine == null ? { maximumFractionDigits: reach < 10 ? 1 : 0 } : { minimumFractionDigits: fine, maximumFractionDigits: fine });
  return v < 0 ? `(${s})` : s;
}
