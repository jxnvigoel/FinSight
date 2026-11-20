"""Derived figures, each built from a written-down bridge of printed lines.

Every result says which lines went in, with what sign, and what was left out. When a line that
matters is missing the result is N/A with the reason; a rough substitute is never used silently.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

Values = Mapping[str, float]


@dataclass
class Part:
    code: str
    sign: int
    value: float


@dataclass
class Derived:
    code: str
    name: str
    value: float | None
    formula: str
    parts: list[Part] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    na_reason: str | None = None


NAMES = {
    "gross_profit": "Gross profit", "ebit": "EBIT (operating)", "ebitda": "EBITDA (operating)",
    "ebit_total": "EBIT including other income", "adjusted_pat": "Net profit before exceptional items",
    "total_debt": "Total debt", "net_debt": "Net debt", "working_capital": "Working capital",
    "capital_employed": "Capital employed", "fcf": "Free cash flow",
}


def _close(a: float, b: float, scale: float) -> bool:
    return abs(a - b) <= max(0.0005 * abs(scale), 1e-9)


def _sum(code: str, formula: str, parts: list[Part], notes=()) -> Derived:
    return Derived(code, NAMES[code], sum(p.sign * p.value for p in parts), formula, parts, list(notes))


def _na(code: str, formula: str, reason: str) -> Derived:
    return Derived(code, NAMES[code], None, formula, na_reason=reason)


def below_the_line(v: Values) -> tuple[float, float, str | None]:
    """How much of PBT is (exceptional items, share of associates), signed as they affect PBT.

    Reports print exceptional items with either sign, and put associates before or after PBT.
    Rather than trust the label, find the combination that makes the printed totals add up.
    """
    exc, assoc, pbt = v.get("exceptional_items", 0.0), v.get("associates_share", 0.0), v.get("pbt")
    if pbt is None or (not exc and not assoc):
        return 0.0, 0.0, None
    if "total_income" in v and "total_expenses" in v:
        base = v["total_income"] - v["total_expenses"]
    elif "pbt_before_exceptional" in v:
        base = v["pbt_before_exceptional"]
    else:
        note = "Sign of exceptional items taken as printed; the report has no subtotal to confirm it."
        return exc, assoc, note if exc else None
    for e in dict.fromkeys((exc, -exc)):
        for a in dict.fromkeys((assoc, 0.0)):
            if _close(base + e + a, pbt, pbt or base):
                return e, a, None
    return exc, assoc, "Exceptional items and associates do not reconcile to profit before tax. Check these lines."


def ebit(v: Values) -> Derived:
    """Operating EBIT: excludes other income, exceptional items and associates."""
    if "operating_income" in v:
        d = _sum("ebit", "Operating income as printed", [Part("operating_income", 1, v["operating_income"])])
        d.notes.append("US-style operating income can include restructuring or impairment charges.")
        return d
    if "revenue" in v and "total_expenses" in v:
        f = "Revenue − (Total expenses − Finance costs)"
        parts = [Part("revenue", 1, v["revenue"]), Part("total_expenses", -1, v["total_expenses"])]
        notes = []
        if "finance_cost" in v:
            parts.append(Part("finance_cost", 1, v["finance_cost"]))
        else:
            notes.append("No finance cost line is printed, so none was added back.")
        d = _sum("ebit", f, parts, notes)
        if "pbt" in v:  # the long way round must land on the same number
            e, a, _ = below_the_line(v)
            other = v["pbt"] - e - a - v.get("other_income", 0.0) + v.get("finance_cost", 0.0)
            if not _close(d.value, other, v["revenue"]):
                d.notes.append("Working down from revenue and up from PBT give different answers. Check the P&L lines.")
        return d
    if "pbt" in v and "finance_cost" in v:
        e, a, note = below_the_line(v)
        parts = [Part("pbt", 1, v["pbt"]), Part("finance_cost", 1, v["finance_cost"])]
        for code, x in (("other_income", v.get("other_income")), ("other_income_net", v.get("other_income_net")),
                        ("interest_income", v.get("interest_income")), ("exceptional_items", e), ("associates_share", a)):
            if x:
                parts.append(Part(code, -1, x))
        return _sum("ebit", "PBT + Finance costs − Other income − Exceptional items − Share of associates", parts, [note] if note else [])
    return _na("ebit", "Revenue − (Total expenses − Finance costs)", "needs operating income, or revenue with total expenses")


def ebitda(v: Values) -> Derived:
    f, base = "EBIT + Depreciation and amortisation", ebit(v)
    if base.value is None:
        return _na("ebitda", f, base.na_reason)
    dep = "depreciation" if "depreciation" in v else "cf_depreciation" if "cf_depreciation" in v else None
    if not dep:
        return _na("ebitda", f, "depreciation is not printed in the P&L or the cash flow statement")
    notes = list(base.notes)
    if dep == "cf_depreciation":
        notes.append("Depreciation taken from the cash flow statement; the P&L does not show it separately.")
    return _sum("ebitda", f, [*base.parts, Part(dep, 1, v[dep])], notes)


def ebit_total(v: Values) -> Derived:
    """Profit available to pay interest: includes other income, excludes one-offs and associates."""
    f = "PBT + Finance costs − Exceptional items − Share of associates"
    if "pbt" not in v:
        return _na("ebit_total", f, "profit before tax not found")
    if "finance_cost" not in v:
        return _na("ebit_total", f, "finance costs are not shown as a separate line")
    e, a, note = below_the_line(v)
    parts = [Part("pbt", 1, v["pbt"]), Part("finance_cost", 1, v["finance_cost"])]
    parts += [Part(c, -1, x) for c, x in (("exceptional_items", e), ("associates_share", a)) if x]
    return _sum("ebit_total", f, parts, [note] if note else [])


def gross_profit(v: Values) -> Derived:
    if "revenue" not in v:
        return _na("gross_profit", "Revenue − Cost of sales", "revenue not found")
    rev = Part("revenue", 1, v["revenue"])
    if "cogs_reported" in v:
        return _sum("gross_profit", "Revenue − Cost of sales", [rev, Part("cogs_reported", -1, v["cogs_reported"])])
    f = "Revenue − (Materials + Purchases + Change in inventories)"
    used = [c for c in ("materials", "purchases", "inventory_change") if c in v]
    if not {"materials", "purchases"} & set(used):
        return _na("gross_profit", f, "the report gives no cost of goods sold or materials figure")
    return _sum("gross_profit", f, [rev, *(Part(c, -1, v[c]) for c in used)],
                ["Material cost only. Factory wages and power sit in other lines, so this is not comparable with US gross margin."])


def total_debt(v: Values) -> Derived:
    f = "Borrowings (long + short term) + Lease liabilities"
    if "total_assets" not in v:
        return _na("total_debt", f, "balance sheet not found for this year")
    parts = [Part(c, 1, v[c]) for c in ("borrowings_nc", "borrowings_c", "lease_nc", "lease_c") if c in v]
    notes = [] if any(p.code.startswith("borrow") for p in parts) else ["No borrowings line is printed on the balance sheet."]
    if not any(p.code.startswith("lease") for p in parts):
        notes.append("Lease liabilities are not shown on the face of the balance sheet, so they are not included.")
    return _sum("total_debt", f, parts, notes)


def net_debt(v: Values) -> Derived:
    f, base = "Total debt − Cash − Bank balances − Current investments", total_debt(v)
    if base.value is None or "cash" not in v:
        return _na("net_debt", f, base.na_reason or "cash not found")
    return _sum("net_debt", f, [*base.parts, *(Part(c, -1, v[c]) for c in ("cash", "bank_other", "investments_c") if c in v)], base.notes)


def working_capital(v: Values) -> Derived:
    f = "Current assets − Current liabilities"
    if miss := [c for c in ("total_c_assets", "total_c_liab") if c not in v]:
        return _na("working_capital", f, "total current assets not found" if "assets" in miss[0] else "total current liabilities not found")
    return _sum("working_capital", f, [Part("total_c_assets", 1, v["total_c_assets"]), Part("total_c_liab", -1, v["total_c_liab"])])


def capital_employed(v: Values) -> Derived:
    f, debt = "Total equity + Total debt", total_debt(v)
    if debt.value is None or "total_equity" not in v:
        return _na("capital_employed", f, debt.na_reason or "total equity not found")
    return _sum("capital_employed", f, [Part("total_equity", 1, v["total_equity"]), *debt.parts], debt.notes)


def fcf(v: Values) -> Derived:
    """Capex is stored as a positive amount spent, whatever sign the report printed."""
    f = "Cash from operations − Capital expenditure"
    if "cfo" not in v:
        return _na("fcf", f, "cash from operations not found")
    if "capex" not in v:
        return _na("fcf", f, "no capital expenditure line found in the cash flow statement")
    return _sum("fcf", f, [Part("cfo", 1, v["cfo"]), Part("capex", -1, abs(v["capex"]))], ["Sale proceeds from old assets are not netted off."])


ALL: list[Callable[[Values], Derived]] = [
    gross_profit, ebitda, ebit, ebit_total, total_debt, net_debt, working_capital, capital_employed, fcf,
]


def derive(v: Values) -> list[Derived]:
    return [f(v) for f in ALL]
