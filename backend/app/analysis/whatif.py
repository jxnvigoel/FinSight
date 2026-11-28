"""What if: change an assumption about the latest year and see what follows.

The scenario is the latest year's own figures with a few of them moved. Every ratio and every flag is then worked out from the moved figures
by the same code that works them out from the real ones, so "after" with nothing moved is exactly "before".
It is a first-order model: it shows direction and rough size. It is not a forecast, and it says so.
"""
from dataclasses import dataclass, field

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.analysis.ratios import BY_RATIO, compute_all, period_days
from app.analysis.red_flags import RULES, Book
from app.analysis.words import money, show

Values = dict[str, float]


@dataclass(frozen=True)
class Lever:
    key: str
    name: str
    unit: str            # pct (a change in per cent), pp (percentage points), days, rate (a level, in per cent), money
    low: float
    high: float
    step: float
    group: str
    help: str
    slider: bool = True  # False: only reachable from a question in words


SALES, DEBT, TAX, WC = "Sales and costs", "Debt and interest", "Tax and investment", "Working capital"
LEVERS = [
    Lever("revenue_pct", "Revenue", "pct", -90, 200, 1, SALES, "Sales for the year, up or down."),
    Lever("cost_pct", "Cost of goods", "pct", -50, 100, 1, SALES, "What the goods cost for each unit of sales. It also moves with sales."),
    Lever("cost_ratio_pp", "Cost of goods, share of sales", "pp", -40, 40, 0.5, SALES, "The same, said in points of sales.", slider=False),
    Lever("employee_pct", "Employee costs", "pct", -60, 150, 1, SALES, "The wage bill. It does not move with sales unless you move it."),
    Lever("other_expenses_pct", "Other expenses", "pct", -60, 150, 1, SALES, "Power, freight, rent and the rest."),
    Lever("sga_pct", "Selling and admin costs", "pct", -60, 150, 1, SALES, "Selling, general and administrative costs."),
    Lever("rnd_pct", "Research and development", "pct", -60, 150, 1, SALES, "Research spending."),
    Lever("debt_pct", "Total debt", "pct", -100, 300, 5, DEBT, "Borrow more, or pay debt down. Borrowed money stays in cash."),
    Lever("debt_abs", "Debt added or repaid", "money", -1e15, 1e15, 1, DEBT, "An amount borrowed (or repaid, if negative).", slider=False),
    Lever("debt_rate", "Rate on the debt added", "rate", 0, 40, 0.25, DEBT, "The interest rate on debt that is added.", slider=False),
    Lever("interest_rate_pp", "Interest rate", "pp", -10, 15, 0.25, DEBT, "The rate paid on all debt, in points."),
    Lever("tax_rate", "Tax rate", "rate", 0, 60, 1, TAX, "The share of profit before tax that goes in tax."),
    Lever("capex_pct", "Capital spending", "pct", -100, 300, 5, TAX, "Money spent on plant and equipment."),
    Lever("dso_days", "Customers pay later by", "days", -90, 180, 1, WC, "Days of sales waiting to be paid. More days tie up cash."),
    Lever("dio_days", "Stock is held longer by", "days", -90, 180, 1, WC, "Days of stock on hand. More days tie up cash."),
    Lever("dpo_days", "Suppliers are paid later by", "days", -90, 180, 1, WC, "Days taken to pay suppliers. More days free cash."),
]
BY_LEVER = {x.key: x for x in LEVERS}
RATE_CAP = 0.20
LINES = {"employee_pct": "employee_cost", "other_expenses_pct": "other_expenses", "sga_pct": "sga", "rnd_pct": "rnd"}
PRESETS = [("recession", "Recession", "Sales fall 15%", {"revenue_pct": -15.0}), ("cost_spike", "Cost spike", "Goods cost 10% more", {"cost_pct": 10.0}),
           ("rate_hike", "Rate hike", "Interest rates up 2 points", {"interest_rate_pp": 2.0})]
# What is shown before and after: (kind, code, which way is better)
ROWS = [("figure", "revenue", "higher"), ("figure", "ebitda", "higher"), ("ratio", "ebitda_margin", "higher"), ("figure", "pat", "higher"), ("ratio", "net_margin", "higher"),
        ("ratio", "interest_cover", "higher"), ("figure", "cfo", "higher"), ("figure", "fcf", "higher"), ("figure", "total_debt", "lower"), ("figure", "net_debt", "lower"),
        ("ratio", "debt_equity", "lower"), ("ratio", "net_debt_ebitda", "lower"), ("ratio", "roce", "higher"), ("ratio", "current_ratio", "higher"), ("ratio", "cash_conversion", "higher")]
SHORT = {"ebitda": "EBITDA", "pat": "Net profit", "cfo": "Cash from operations", "fcf": "Free cash flow", "total_debt": "Total debt", "net_debt": "Net debt"}


# ---- The company as it is ---------------------------------------------------------------------------------------------

def cost_codes(v: Values) -> list[str]:
    """The lines that make up the cost of goods: cost of sales if printed, else materials, purchases and the change in stock."""
    if "cogs_reported" in v:
        return ["cogs_reported"]
    return [c for c in ("materials", "purchases", "inventory_change") if c in v] if "materials" in v or "purchases" in v else []


def cost_of(v: Values) -> float | None:
    codes = cost_codes(v)
    return sum(v[c] for c in codes) if codes else None


def debt_of(v: Values) -> float:
    return bridge.total_debt(v).value or 0.0


def base_rate(v: Values, prev: Values | None) -> float | None:
    """Interest as a share of the debt it was paid on: the year's finance cost over the average of opening and closing debt."""
    fin, debt = v.get("finance_cost"), debt_of(v)
    if fin is None or debt <= 0:
        return None
    opening = debt_of(prev) if prev and "total_assets" in prev else 0.0
    rate = fin / ((debt + opening) / 2 if opening > 0 else debt)
    return rate if 0 < rate <= RATE_CAP else None          # above this it is not a rate: the finance cost holds other charges, or debt was repaid in the year


def base_tax(v: Values) -> float | None:
    pbt, tax = v.get("pbt"), v.get("tax")
    return tax / pbt if pbt and pbt > 0 and tax is not None and 0 <= tax <= 0.6 * pbt else None


def available(v: Values, prev: Values | None) -> dict[str, dict]:
    """The levers this company's own statements allow, each with where it stands today."""
    rev, cost, debt = v.get("revenue"), cost_of(v), debt_of(v)
    out: dict[str, dict] = {}
    if not rev or rev <= 0:
        return out
    out["revenue_pct"] = {"now": rev, "now_unit": "money"}
    if cost:
        out["cost_pct"] = out["cost_ratio_pp"] = {"now": cost / rev, "now_unit": "pct"}
    for key, code in LINES.items():
        if v.get(code):
            out[key] = {"now": v[code], "now_unit": "money"}
    if "total_assets" in v:
        if debt > 0:
            out["debt_pct"] = {"now": debt, "now_unit": "money"}
        out["debt_abs"] = {"now": debt, "now_unit": "money"}
        out["debt_rate"] = {"now": base_rate(v, prev), "now_unit": "pct"}
    if v.get("finance_cost") is not None and debt > 0:
        out["interest_rate_pp"] = {"now": base_rate(v, prev), "now_unit": "pct"}
    if v.get("pbt") is not None and v.get("tax") is not None:
        out["tax_rate"] = {"now": base_tax(v), "now_unit": "pct"}
    if v.get("capex"):
        out["capex_pct"] = {"now": abs(v["capex"]), "now_unit": "money"}
    return out


def available_days(v: Values, days: int, out: dict[str, dict]) -> None:
    rev, cost = v.get("revenue"), cost_of(v)
    if v.get("receivables") and rev:
        out["dso_days"] = {"now": v["receivables"] / rev * days, "now_unit": "days"}
    if v.get("inventories") and cost:
        out["dio_days"] = {"now": v["inventories"] / cost * days, "now_unit": "days"}
    if v.get("payables") and cost:
        out["dpo_days"] = {"now": v["payables"] / cost * days, "now_unit": "days"}


NEEDS = {"cost_pct": "a cost of goods line", "cost_ratio_pp": "a cost of goods line", "employee_pct": "an employee cost line", "other_expenses_pct": "an other expenses line",
         "sga_pct": "a selling and admin line", "rnd_pct": "a research line", "debt_pct": "some debt", "debt_abs": "a balance sheet", "debt_rate": "a balance sheet",
         "interest_rate_pp": "a finance cost line and some debt", "tax_rate": "profit before tax and a tax line", "capex_pct": "a capital spending line",
         "dso_days": "money owed by customers", "dio_days": "stock and a cost of goods line", "dpo_days": "money owed to suppliers and a cost of goods line"}


def check(changes: dict[str, float], can: dict[str, dict]) -> tuple[dict[str, float], list[str]]:
    """Keep the changes this company can take, each inside its range. Say what was dropped or pulled back."""
    ok, said = {}, []
    for key, value in changes.items():
        lever = BY_LEVER.get(key)
        if lever is None:
            said.append(f"“{key}” is not something that can be moved.")
        elif key not in can:
            said.append(f"{lever.name} cannot be moved here: it needs {NEEDS.get(key, 'a line')}, which these figures do not show.")
        elif value != value or value in (float("inf"), float("-inf")):
            said.append(f"{lever.name} was not given as a number.")
        elif not lever.low <= value <= lever.high:
            ok[key] = min(max(value, lever.low), lever.high)
            said.append(f"{lever.name} can go from {lever.low:g} to {lever.high:g}; {value:g} was taken as {ok[key]:g}.")
        elif value != 0 or lever.unit == "rate":
            ok[key] = float(value)
    if "debt_rate" in ok and not (ok.get("debt_abs") or ok.get("debt_pct")):
        del ok["debt_rate"]                                # a rate for new debt means nothing without new debt
    return ok, said


# ---- The model --------------------------------------------------------------------------------------------------------

def apply(v: Values, prev: Values | None, days: int, ch: dict[str, float], interest_in_cfo: bool, currency: str | None = None) -> tuple[Values, list[str]]:
    """The year's figures with the changes worked through: profit and loss, working capital, cash flow, and the balance sheet kept in balance."""
    out, notes = dict(v), []
    g = lambda key: ch.get(key, 0.0)                                              # noqa: E731

    def add(code: str, delta: float, create: bool = False) -> None:
        if delta and (code in out or create):
            out[code] = out.get(code, 0.0) + delta

    # sales and the cost of goods, which moves with them
    r0 = v["revenue"]
    r1 = r0 * (1 + g("revenue_pct") / 100)
    c0 = cost_of(v)
    c1 = c0
    if c0 and (ch.get("revenue_pct") or ch.get("cost_pct") or ch.get("cost_ratio_pp")):
        c1 = max(0.0, r1 * (c0 / r0 * (1 + g("cost_pct") / 100) + g("cost_ratio_pp") / 100))
        for code in cost_codes(v):
            out[code] = v[code] * c1 / c0
    d_rev, d_cost = r1 - r0, (c1 - c0) if c0 else 0.0
    d_lines = 0.0
    for key, code in LINES.items():
        if g(key) and code in v:
            out[code] = v[code] * (1 + g(key) / 100)
            d_lines += out[code] - v[code]
    d_ebitda = d_rev - d_cost - d_lines

    # debt, and the interest on it
    debt0 = debt_of(v)
    debt1 = max(0.0, debt0 * (1 + g("debt_pct") / 100) + g("debt_abs"))
    d_debt = debt1 - debt0
    fin0, rate0, pp = v.get("finance_cost"), base_rate(v, prev), g("interest_rate_pp") / 100
    d_int = 0.0
    if fin0 is not None:
        if d_debt < 0 and debt0 > 0:                       # debt repaid takes its share of the interest bill with it
            on_debt = (fin0 / debt0 + pp) * d_debt
        else:
            on_new = ch["debt_rate"] / 100 if "debt_rate" in ch else rate0 + pp if rate0 is not None else None
            if d_debt and on_new is None:
                notes.append("The year's interest does not give a usable rate for new debt, so its interest is not counted. Give a rate, such as “at 9%”.")
            on_debt = d_debt * (on_new or 0.0)
        d_int = max(0.0, fin0 + debt0 * pp + on_debt) - fin0
    elif d_debt or pp:
        notes.append("The report shows no finance cost line, so interest is not counted.")

    # profit before tax, tax, net profit
    d_pbt, d_tax = d_ebitda - d_int, 0.0
    pbt0, tax0 = v.get("pbt"), v.get("tax")
    if pbt0 is not None and tax0 is not None:
        rate = ch["tax_rate"] / 100 if "tax_rate" in ch else base_tax(v)
        if rate is None and d_pbt:
            notes.append("The year's tax does not give a usable rate (a loss, or a one-off), so tax is left as it was. Set a tax rate to change that.")
        elif rate is not None and (d_pbt or "tax_rate" in ch):
            d_tax = max(pbt0 + d_pbt, 0.0) * rate - tax0
    d_pat = d_pbt - d_tax

    add("revenue", d_rev)
    add("total_income", d_rev)
    add("gross_profit_reported", d_rev - d_cost)
    add("total_expenses", d_cost + d_lines + d_int)
    add("operating_income", d_ebitda)
    add("finance_cost", d_int)
    add("pbt", d_pbt)
    add("pbt_before_exceptional", d_pbt)
    add("tax", d_tax)
    add("current_tax", d_tax)
    owners = v["pat_owners"] / v["pat"] if v.get("pat") and "pat_owners" in v and 0 < v["pat_owners"] / v["pat"] <= 1 else 1.0
    add("pat", d_pat)
    add("pat_owners", d_pat * owners)
    add("pat_nci", d_pat * (1 - owners))
    add("tci", d_pat)

    # working capital: balances move with sales and with the days levers
    by_cost = c1 / c0 if c0 else r1 / r0
    recv0, inv0, pay0 = v.get("receivables", 0.0), v.get("inventories", 0.0), v.get("payables", 0.0)
    recv1 = max(0.0, recv0 * r1 / r0 + g("dso_days") * r1 / days) if "receivables" in v else 0.0
    inv1 = max(0.0, inv0 * by_cost + g("dio_days") * (c1 or 0.0) / days) if "inventories" in v else 0.0
    pay1 = max(0.0, pay0 * by_cost + g("dpo_days") * (c1 or 0.0) / days) if "payables" in v else 0.0
    d_recv, d_inv, d_pay = recv1 - recv0, inv1 - inv0, pay1 - pay0
    d_wc = d_recv + d_inv - d_pay

    # cash flow
    d_cfo = d_ebitda - d_tax - d_wc - (d_int if interest_in_cfo else 0.0)
    d_capex = abs(v["capex"]) * g("capex_pct") / 100 if "capex" in v else 0.0
    add("cfo", d_cfo)
    if d_capex:
        out["capex"] = v["capex"] * (1 + g("capex_pct") / 100)
    d_cash = d_debt + d_cfo - d_capex - (0.0 if interest_in_cfo else d_int)
    liquid = [c for c in ("cash", "bank_other", "investments_c") if c in v]
    short = max(0.0, -(sum(max(v[c], 0.0) for c in liquid) + d_cash))
    if short > 0:
        notes.append(f"Cash and liquid investments would run out: {money(short, currency)} more would have to be borrowed. It is added to short-term debt, and the interest on it is not counted.")
        d_cash += short

    # the balance sheet, kept in balance: assets move by the same amount as debt, payables and retained profit together
    add("receivables", d_recv)
    add("inventories", d_inv)
    add("payables", d_pay)
    if d_cash >= 0 or not liquid:
        add("cash", d_cash, create=bool(d_cash))
    else:                                                  # money going out is taken from cash first, then bank balances, then liquid investments
        left = -d_cash
        for code in liquid:
            cut = min(left, max(out[code], 0.0))
            out[code] -= cut
            left -= cut
    add("ppe", d_capex)
    grow_nc = grow_c = 0.0
    if d_debt > 0:
        code = "borrowings_nc" if "borrowings_nc" in v or "borrowings_c" not in v else "borrowings_c"
        add(code, d_debt, create=True)
        grow_nc, grow_c = (d_debt, 0.0) if code == "borrowings_nc" else (0.0, d_debt)
    elif d_debt < 0:
        left = -d_debt
        for code in ("borrowings_nc", "borrowings_c", "lease_nc", "lease_c"):
            cut = min(left, max(out.get(code, 0.0), 0.0))
            if cut:
                out[code] -= cut
                left -= cut
                grow_nc, grow_c = (grow_nc - cut, grow_c) if code.endswith("_nc") else (grow_nc, grow_c - cut)
    add("borrowings_c", short, create=True)
    grow_c += short
    d_assets = d_recv + d_inv + d_cash + d_capex
    add("total_c_assets", d_recv + d_inv + d_cash)
    add("total_nc_assets", d_capex)
    add("total_assets", d_assets)
    add("total_c_liab", d_pay + grow_c)
    add("total_nc_liab", grow_nc)
    add("total_liabilities", d_pay + grow_nc + grow_c)
    add("total_equity", d_pat)
    add("equity_owners", d_pat * owners)
    add("minority", d_pat * (1 - owners))
    add("other_equity" if "other_equity" in v else "retained_earnings", d_pat * owners)
    add("total_equity_liab", d_assets)
    return out, notes


# ---- Before and after ---------------------------------------------------------------------------------------------------

def figure(code: str, v: Values) -> float | None:
    return v.get(code) if code in BY_CODE else getattr(bridge, code)(v).value


def measures(data: dict[int, Values], ends: dict[int, str], year: int) -> tuple[dict[str, dict], dict]:
    """Every row's value for one set of figures: a number, or the words that stand in for it."""
    ratios = compute_all(data, ends)
    got = {}
    for kind, code, _ in ROWS:
        if kind == "figure":
            got[code] = {"value": figure(code, data[year]), "text": None}
        else:
            r = ratios[code][year]
            got[code] = {"value": r.value, "text": r.label or (None if r.value is not None else "not available")}
    return got, ratios


def raised(data: dict[int, Values], ratios: dict, ends: dict[int, str]) -> dict[str, dict]:
    """The flags on the figures that are up. The two scores are left out: a model fed by a model says little."""
    book = Book(data, ratios, ends)
    return {f.code: {"code": f.code, "title": f.title, "severity": f.severity, "summary": f.summary} for f in (rule(book) for rule in RULES) if f.status == "flagged"}


def n(x: float) -> str:
    return f"{abs(x):g}"


def describe(ch: dict[str, float], currency: str | None) -> list[str]:
    """Each change in a few plain words, in the order of the levers."""
    way = lambda x, up, down: up if x > 0 else down                               # noqa: E731
    said = {
        "revenue_pct": lambda x: f"revenue {n(x)}% {way(x, 'higher', 'lower')}",
        "cost_pct": lambda x: f"cost of goods {n(x)}% {way(x, 'higher', 'lower')} for each unit of sales",
        "cost_ratio_pp": lambda x: f"cost of goods {n(x)} {'point' if abs(x) == 1 else 'points'} of sales {way(x, 'higher', 'lower')}",
        "employee_pct": lambda x: f"employee costs {n(x)}% {way(x, 'higher', 'lower')}",
        "other_expenses_pct": lambda x: f"other expenses {n(x)}% {way(x, 'higher', 'lower')}",
        "sga_pct": lambda x: f"selling and admin costs {n(x)}% {way(x, 'higher', 'lower')}",
        "rnd_pct": lambda x: f"research spending {n(x)}% {way(x, 'higher', 'lower')}",
        "debt_pct": lambda x: "all debt repaid" if x <= -100 else f"debt {n(x)}% {way(x, 'higher', 'lower')}",
        "debt_abs": lambda x: f"{money(abs(x), currency)} {way(x, 'more debt', 'of debt repaid')}",
        "interest_rate_pp": lambda x: f"interest rates {n(x)} {'point' if abs(x) == 1 else 'points'} {way(x, 'higher', 'lower')}",
        "tax_rate": lambda x: f"a tax rate of {n(x)}%",
        "capex_pct": lambda x: f"capital spending {n(x)}% {way(x, 'higher', 'lower')}",
        "dso_days": lambda x: f"customers paying {n(x)} {'day' if abs(x) == 1 else 'days'} {way(x, 'later', 'sooner')}",
        "dio_days": lambda x: f"stock held {n(x)} {'day' if abs(x) == 1 else 'days'} {way(x, 'longer', 'less')}",
        "dpo_days": lambda x: f"suppliers paid {n(x)} {'day' if abs(x) == 1 else 'days'} {way(x, 'later', 'sooner')}",
    }
    out = []
    for lever in LEVERS:
        if lever.key in ch and lever.key in said:
            text = said[lever.key](ch[lever.key])
            if lever.key in ("debt_abs", "debt_pct") and "debt_rate" in ch:
                text += f" at {n(ch['debt_rate'])}%"
            out.append(text)
    return out


def parts(ch: dict[str, float], currency: str | None) -> list[dict]:
    """The same, each with the lever it belongs to, so that a screen can take one change away. A rate on new debt goes with its debt."""
    rate = {"debt_rate": ch["debt_rate"]} if "debt_rate" in ch else {}
    return [{"key": x.key, "text": describe({x.key: ch[x.key], **(rate if x.key in ("debt_abs", "debt_pct") else {})}, currency)[0]}
            for x in LEVERS if x.key in ch and x.key != "debt_rate"]


# Words that stand in for a ratio, as they read at the end of "goes from 6.60× to …"
WORDS = {"Operating loss": "no cover at all (an operating loss)", "No interest cost": "no interest left to cover", "Net cash": "net cash", "Loss year": "a loss year",
         "Negative net worth": "negative net worth", "No interest line": "no interest line"}


def _list(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def moved(name: str, before: dict, after: dict, unit: str, cur: str | None, pct: bool = True) -> str | None:
    """"EBITDA goes from ₹254 crore to ₹158 crore (down 38%)", or None when it did not move."""
    b, a = before["value"], after["value"]
    said = lambda x: show(x["value"], unit, cur) if x["value"] is not None else WORDS.get(x["text"], (x["text"] or "not available").lower())     # noqa: E731
    if said(before) == said(after):
        return None
    tail = f" ({'up' if a > b else 'down'} {abs(a - b) / abs(b) * 100:.0f}%)" if pct and b and a is not None and b > 0 and a > 0 else ""
    return f"{name} goes from {said(before)} to {said(after)}{tail}"


def summary(ch: dict[str, float], before: dict, after: dict, on: list[dict], off: list[dict], cur: str | None) -> str:
    if not ch:
        return "Nothing is changed, so these are the year's own figures."
    lead = _list(describe(ch, cur))
    lead = "With " + lead + ": "
    profit = [x for x in (moved("EBITDA", before["ebitda"], after["ebitda"], "money", cur), moved("net profit", before["pat"], after["pat"], "money", cur)) if x]
    out = [lead + (_list(profit) + "." if profit else "profit does not move.")]
    if after["pat"]["value"] is not None and after["pat"]["value"] < 0 <= (before["pat"]["value"] or 0):
        out.append("The year would end in a loss.")
    rest = [x for x in (moved("Interest cover", before["interest_cover"], after["interest_cover"], "x", cur, pct=False),
                        moved("Free cash flow", before["fcf"], after["fcf"], "money", cur, pct=False),
                        moved("Debt to equity", before["debt_equity"], after["debt_equity"], "x", cur, pct=False)) if x]
    out += [x + "." for x in rest[:2]]
    if on:
        out.append(f"{'A flag' if len(on) == 1 else f'{len(on)} flags'} would be raised: {_list([f['title'].lower() for f in on])}.")
    if off:
        out.append(f"{'A flag' if len(off) == 1 else f'{len(off)} flags'} would clear: {_list([f['title'].lower() for f in off])}.")
    return " ".join(out)


@dataclass
class Setup:
    """What a scenario starts from: the company's years, and what can be moved."""
    data: dict[int, Values]
    ends: dict[int, str]
    year: int
    days: int
    currency: str | None
    interest_in_cfo: bool
    can: dict[str, dict]
    before: dict[str, dict]
    flags: dict[str, dict]
    cache: dict = field(default_factory=dict)


def why_not(st) -> str | None:
    """Why no scenario can be built for this company, or None when one can."""
    if st.latest is None:
        return "There are no figures for this company yet. Add a report first."
    if st.company.is_financial:
        return "What-if is not built for banks and lenders. Their sales are interest and their debt is their raw material, so these levers do not fit."
    if not st.data[st.latest].get("revenue") or st.data[st.latest]["revenue"] <= 0:
        return f"The figures for FY{st.latest} have no revenue line, so there is nothing to move."
    return None


def setup(st) -> Setup | None:
    """None when there is nothing to build a scenario on: no figures, no revenue, or a bank."""
    if why_not(st):
        return None
    year, v, prev = st.latest, st.data[st.latest], st.data.get(st.latest - 1)
    days = period_days(st.ends.get(year), st.ends.get(year - 1))
    can = available(v, prev)
    available_days(v, days, can)
    before, ratios = measures(st.data, st.ends, year)
    # US reports count interest paid inside cash from operations; Indian ones show it under financing.
    return Setup(dict(st.data), dict(st.ends), year, days, st.company.currency, st.company.country == "US", can, before, raised(st.data, ratios, st.ends))


def run(base: Setup, changes: dict[str, float], name: str | None = None) -> dict:
    """One scenario: the changes that were taken, every row after them, the flags that switch, and a sentence that says it."""
    ch, said = check(changes, base.can)
    moved_values, notes = apply(base.data[base.year], base.data.get(base.year - 1), base.days, ch, base.interest_in_cfo, base.currency)
    data = {**base.data, base.year: moved_values}
    after, ratios = measures(data, base.ends, base.year)
    flags = raised(data, ratios, base.ends)
    on, off = [f for c, f in flags.items() if c not in base.flags], [f for c, f in base.flags.items() if c not in flags]
    cash0, cash1 = base.before["cfo"]["value"], after["cfo"]["value"]
    if ch.get("revenue_pct", 0) < 0 and cash0 is not None and cash1 is not None and cash1 > cash0:
        notes.append("Cash from operations rises although sales fall: a smaller business ties up less stock and less money owed by customers. That cash comes free once, not every year.")
    words = describe(ch, base.currency)
    text = summary(ch, base.before, after, on, off, base.currency)
    effect = text[len("With " + _list(words) + ": "):] if words else text
    return {"name": name or (_list(words).capitalize() if words else "No change"), "changes": ch, "described": words, "parts": parts(ch, base.currency), "after": after,
            "effect": effect[:1].upper() + effect[1:],
            "rows": [row_out(kind, code, better, base.before[code], after[code], base.currency) for kind, code, better in ROWS],
            "flags_on": on, "flags_off": off, "notes": said + notes, "summary": text}


def unit_of(kind: str, code: str) -> str:
    return BY_RATIO[code].unit if kind == "ratio" else "money"


def cell_text(cell: dict, unit: str, cur: str | None) -> str:
    return show(cell["value"], unit, cur) if cell["value"] is not None else cell["text"] or "Not available"


def change(before: dict, after: dict, unit: str, cur: str | None) -> str | None:
    """How far a row moved, in the words its unit calls for: a percentage for money, points for a margin, a plain gap for the rest."""
    b, a = before["value"], after["value"]
    if b is None or a is None or cell_text(before, unit, cur) == cell_text(after, unit, cur):
        return None
    up = "+" if a > b else "−"
    if unit == "money":
        return f"{up}{abs(a - b) / abs(b) * 100:.0f}%" if b > 0 and a > 0 else f"{up}{money(abs(a - b), cur)}"
    if unit == "pct":
        return f"{up}{abs(a - b) * 100:.1f} points"
    return f"{up}{show(abs(a - b), unit, cur)}"


GOOD, BAD = {"Net cash", "No interest cost"}, {"Negative net worth", "Operating loss", "Loss year"}


def verdict(before: dict, after: dict, better: str) -> bool | None:
    """True when the row moved the right way, False the wrong way, None when it did not move or cannot be said."""
    b, a = before["value"], after["value"]
    if b is not None and a is not None:
        return None if abs(a - b) <= 1e-9 * max(abs(a), abs(b), 1.0) else (a > b) == (better == "higher")
    if before["text"] == after["text"]:
        return None
    return True if after["text"] in GOOD or before["text"] in BAD else False if after["text"] in BAD or before["text"] in GOOD else None


def row_out(kind: str, code: str, better: str, before: dict, after: dict, cur: str | None) -> dict:
    unit = unit_of(kind, code)
    return {"code": code, "value": after["value"], "text": after["text"], "shown": cell_text(after, unit, cur), "change": change(before, after, unit, cur),
            "good": verdict(before, after, better), "moved": cell_text(before, unit, cur) != cell_text(after, unit, cur)}


def assumptions(base: Setup) -> list[str]:
    v, prev = base.data[base.year], base.data.get(base.year - 1)
    rate, tax = base_rate(v, prev), base_tax(v)
    return [
        "Only the cost of goods moves with sales. Staff costs, other costs and depreciation stay as they are unless a lever moves them." if cost_of(v)
        else "The report prints no cost of goods, so no cost moves with sales: a change in revenue falls straight through to profit, which overstates it.",
        "Other income, one-off items and the share of associates stay as they were.",
        "Stock, money owed by customers and money owed to suppliers grow or shrink in step with sales.",
        f"Tax is charged at {tax * 100:.1f}%, the rate of FY{base.year}. No tax comes back on a loss." if tax is not None else "Tax is left as it was unless a tax rate is set.",
        (f"New debt costs {rate * 100:.1f}%, today's rate, unless a rate is given." if rate is not None
         else "The year's interest does not give a usable rate, so interest on new debt is counted only when a rate is given.") + " Debt that is repaid takes its share of the interest bill with it.",
        "Borrowed money stays in cash. Money that goes out is taken from cash, then bank balances, then liquid investments. If those run out, the gap is covered by short-term borrowing.",
        "This is a first-order model of one year. It shows the direction and the rough size of an effect. It is not a forecast.",
    ]


def stands(now: float | None, unit: str, key: str, cur: str | None) -> str | None:
    """Where a lever stands today, in words: "₹1,805 crore", "73.7% of sales", "72 days"."""
    if now is None:
        return None
    return show(now, unit, cur) + (" of sales" if key in ("cost_pct", "cost_ratio_pp") else "")


def levers_out(base: Setup) -> list[dict]:
    return [{"key": x.key, "name": x.name, "unit": x.unit, "low": x.low, "high": x.high, "step": x.step, "group": x.group, "help": x.help, "slider": x.slider,
             **base.can[x.key], "now_shown": stands(base.can[x.key]["now"], base.can[x.key]["now_unit"], x.key, base.currency)} for x in LEVERS if x.key in base.can]


def row_name(kind: str, code: str) -> str:
    return SHORT.get(code) or (BY_RATIO[code].name if kind == "ratio" else BY_CODE[code].name if code in BY_CODE else bridge.NAMES[code])


def rows_out(base: Setup) -> list[dict]:
    return [{"code": code, "kind": kind, "name": row_name(kind, code), "unit": unit_of(kind, code), "better": better, "before": base.before[code],
             "shown": cell_text(base.before[code], unit_of(kind, code), base.currency)} for kind, code, better in ROWS]


def base_out(base: Setup) -> dict:
    """Everything the screen needs before a lever is touched."""
    return {"year": base.year, "currency": base.currency, "levers": levers_out(base), "rows": rows_out(base), "presets": presets_out(base),
            "assumptions": assumptions(base), "flags": list(base.flags.values())}


def presets_out(base: Setup) -> list[dict]:
    return [{"key": key, "name": name, "says": says, "changes": ch} for key, name, says, ch in PRESETS if all(k in base.can for k in ch)]


# ---- The other way round: how far can it go? ------------------------------------------------------------------------------

def solve(base: Setup, lever: str, row: str, target: float, below: bool = True, side: int = 0) -> dict:
    """How far one lever can move before a measure crosses a line. Found by halving the range, 40 times. `side` −1 looks only at falls, +1 only at rises."""
    spec = BY_LEVER.get(lever)
    if spec is None or row not in base.before:
        return {"found": False, "why": "That is not something this model can move or watch."}
    start = base.before[row]["value"]
    if lever not in base.can:
        return {"found": False, "why": f"{spec.name} cannot be moved for this company: the report does not print the line it needs."}
    if start is None:
        return {"found": False, "why": "The measure has no number today, so there is no line to cross."}
    crossed = (lambda x: x is None or x < target) if below else (lambda x: x is not None and x > target)       # noqa: E731
    if crossed(start):
        return {"found": False, "already": True, "why": "It is already past that line today."}
    at = lambda value: run(base, {lever: value})["after"][row]["value"]                                         # noqa: E731
    ends = [e for e in (spec.low, spec.high) if (not side or (e > 0) == (side > 0)) and crossed(at(e))]
    if not ends:
        reach = f"{spec.low:g} and {spec.high:g}" if not side else f"0 and {spec.high if side > 0 else spec.low:g}"
        return {"found": False, "why": f"It does not cross that line anywhere between {reach}."}
    safe, past = 0.0, min(ends, key=abs)                   # the nearer end at which the line is crossed
    for _ in range(40):
        mid = (safe + past) / 2
        safe, past = (safe, mid) if crossed(at(mid)) else (mid, past)
    told = min(max(round(past, 1), spec.low), spec.high)                       # to one decimal: the measure then stands at the line, to the precision it is shown at
    return {"found": True, "value": past, "told": told, "scenario": run(base, {lever: told})}
