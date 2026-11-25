"""Red flags: fixed rules over the figures and the report's text. Each rule says what it found, why it matters and what to check.

Every rule is reported, raised or not, so the reader can see what was looked at:
flagged (with a severity), clear, or skipped (with the reason it could not be run).
Year-on-year comparisons use closing balances for both years, so like is compared with like.
"""
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.analysis.ratios import Result, period_days
from app.analysis.trends import growth

Values = Mapping[str, float]
SEVERITY = ["critical", "high", "medium", "low"]


@dataclass
class Num:
    label: str
    value: float | None = None
    unit: str = "text"        # pct, pp, x, days, money, text
    text: str | None = None
    code: str | None = None   # ratio or figure to open
    kind: str | None = None   # ratio or figure
    year: int | None = None


@dataclass
class Flag:
    code: str
    title: str
    why: str                  # why it matters
    check: str                # what to look at next
    status: str = "clear"     # flagged, clear, skipped
    severity: str | None = None
    summary: str = ""         # what was found, or why the rule was skipped
    numbers: list[Num] = field(default_factory=list)
    pages: list[dict] = field(default_factory=list)   # for text rules: document_id, page, snippet

    def raise_(self, severity: str, summary: str, numbers: list[Num] | None = None) -> "Flag":
        self.status, self.severity, self.summary, self.numbers = "flagged", severity, summary, numbers or []
        return self

    def clear(self, summary: str, numbers: list[Num] | None = None) -> "Flag":
        self.status, self.summary, self.numbers = "clear", summary, numbers or []
        return self

    def skip(self, reason: str) -> "Flag":
        self.status, self.summary = "skipped", reason
        return self


class Book:
    """The figures of one company and scope, with the small lookups the rules need."""

    def __init__(self, data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], ends: Mapping[int, str]):
        self.data, self.ratios, self.ends = data, ratios, ends
        self.t = max(data)
        self.p = self.t - 1 if self.t - 1 in data else None

    def v(self, year: int | None, code: str) -> float | None:
        return self.data[year].get(code) if year in self.data else None

    def d(self, year: int | None, code: str) -> float | None:
        return getattr(bridge, code)(self.data[year]).value if year in self.data else None

    def r(self, code: str, year: int | None) -> Result | None:
        return self.ratios[code].get(year) if year is not None else None

    def days(self, year: int) -> int:
        return period_days(self.ends.get(year), self.ends.get(year - 1))

    def last(self, n: int = 3) -> list[int]:
        """The latest year and the ones just before it, with no gap."""
        run = [self.t]
        while run[0] - 1 in self.data and len(run) < n:
            run.insert(0, run[0] - 1)
        return run

    def cost_base(self, year: int) -> tuple[float | None, str | None]:
        v = self.data[year]
        if "cogs_reported" in v:
            return v["cogs_reported"], "cost of sales"
        if "materials" in v or "purchases" in v:
            return v.get("materials", 0) + v.get("purchases", 0) + v.get("inventory_change", 0), "material cost"
        return None, None


def _pc(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


def _grew(x: float) -> str:
    return f"{'grew' if x >= 0 else 'fell'} {_pc(x)}"


def profit_not_cash(b: Book) -> Flag:
    f = Flag("PROFIT_NOT_CASH", "Profit is not turning into cash",
             "Profit that does not arrive as cash can mean customers are slow to pay, stock is piling up, or income is being booked early.",
             "In the cash flow statement, see which line absorbed the cash: receivables, inventories or other assets. Then read the note on that line.")
    years = [y for y in b.last() if b.v(y, "cfo") is not None and (b.v(y, "pat") or 0) > 0]
    if not years:
        return f.skip("Needs a profitable year with a cash flow statement.")
    conv = {y: b.v(y, "cfo") / b.v(y, "pat") for y in years}
    nums = [Num(f"Cash from operations ÷ net profit, FY{y}", conv[y], "x", code="cash_conversion", kind="ratio", year=y) for y in reversed(years)]
    low = [y for y in years if conv[y] < 0.7]
    said = " and ".join(f"only {conv[y] * 100:.0f}% of net profit in FY{y}" if conv[y] >= 0 else f"negative in FY{y}" for y in reversed(low))
    if len(low) >= 2:
        return f.raise_("critical" if conv[b.t] < 0.3 else "high", f"Cash from operations was {said}.", nums)
    if low == [b.t]:
        return f.raise_("high" if conv[b.t] < 0.3 else "medium", f"Cash from operations was {said}. One year so far.", nums)
    return f.clear(f"Cash from operations was at least 70% of net profit in {len(years) - len(low)} of the last {len(years)} profitable years.", nums)


def _closing_days(b: Book, code: str, base: Callable[[int], float | None]) -> dict[int, float]:
    out = {}
    for y in (b.p, b.t):
        bal, den = b.v(y, code), base(y) if y is not None else None
        if bal is not None and den and den > 0:
            out[y] = bal / den * b.days(y)
    return out


def _outgrew(b: Book, code: str) -> tuple[float | None, float | None]:
    """Growth of a balance and of revenue over the last year, as fractions."""
    if b.p is None or None in (b.v(b.t, code), b.v(b.p, code), b.v(b.t, "revenue"), b.v(b.p, "revenue")):
        return None, None
    return growth(b.v(b.t, code), b.v(b.p, code))[0], growth(b.v(b.t, "revenue"), b.v(b.p, "revenue"))[0]


def receivables_surge(b: Book) -> Flag:
    f = Flag("RECEIVABLES_SURGE", "Customers are taking longer to pay",
             "Receivables that grow faster than sales can mean looser credit terms to win sales, customers in trouble, or sales booked before they are earned.",
             "Read the trade receivables note: the ageing table and the allowance for doubtful debts. Check whether a few customers make up most of the balance.")
    g, rev = _outgrew(b, "receivables")
    days = _closing_days(b, "receivables", lambda y: b.v(y, "revenue"))
    if g is None or rev is None or len(days) < 2:
        return f.skip("Needs trade receivables and revenue for two years in a row.")
    up = days[b.t] - days[b.p]
    nums = [Num(f"Receivables in days of sales, FY{b.t}", days[b.t], "days", code="dso", kind="ratio", year=b.t),
            Num(f"Receivables in days of sales, FY{b.p}", days[b.p], "days", code="dso", kind="ratio", year=b.p),
            Num("Receivables growth", g, "pct", code="receivables", kind="figure", year=b.t), Num("Revenue growth", rev, "pct", code="revenue", kind="figure", year=b.t)]
    slower, faster = up > 15, g - rev > 0.15
    said = f"Receivables {_grew(g)} while revenue {_grew(rev)}. At the year end customers owed {days[b.t]:.0f} days of sales, against {days[b.p]:.0f} a year earlier."
    if slower or faster:
        return f.raise_("high" if slower and faster else "medium", said, nums)
    return f.clear(said, nums)


def inventory_buildup(b: Book) -> Flag:
    f = Flag("INVENTORY_BUILDUP", "Stock is piling up",
             "Inventory that grows faster than sales ties up cash and may have to be written down if it does not sell.",
             "Read the inventories note: the split between raw materials and finished goods, and any write-down. Ask whether the build-up is for a launch or new capacity.")
    if b.v(b.t, "inventories") is None and b.v(b.t, "total_assets") is not None:
        return f.clear("The balance sheet shows no inventories.")
    g, rev = _outgrew(b, "inventories")
    if g is None or rev is None:
        return f.skip("Needs inventories and revenue for two years in a row.")
    bases = {y: b.cost_base(y) for y in (b.p, b.t)}
    same = bases[b.t][1] and bases[b.t][1] == bases[b.p][1]
    days = _closing_days(b, "inventories", lambda y: bases[y][0]) if same else {}
    nums = [Num("Inventory growth", g, "pct", code="inventories", kind="figure", year=b.t), Num("Revenue growth", rev, "pct", code="revenue", kind="figure", year=b.t)]
    said = f"Inventories {_grew(g)} while revenue {_grew(rev)}."
    longer = False
    if len(days) == 2:
        longer = days[b.t] - days[b.p] > 20
        nums = [Num(f"Inventory in days of {bases[b.t][1]}, FY{b.t}", days[b.t], "days", code="dio", kind="ratio", year=b.t),
                Num(f"Inventory in days of {bases[b.t][1]}, FY{b.p}", days[b.p], "days", code="dio", kind="ratio", year=b.p), *nums]
        said += f" Year-end stock was {days[b.t]:.0f} days of {bases[b.t][1]}, against {days[b.p]:.0f} a year earlier."
    if longer or g - rev > 0.20:
        return f.raise_("medium", said, nums)
    return f.clear(said, nums)


def debt_outpacing(b: Book) -> Flag:
    f = Flag("DEBT_OUTPACING", "Debt is growing faster than the business",
             "Borrowing that rises faster than sales has to be serviced from the same business. It is fine when it funds capacity that will earn, and a risk when it funds losses.",
             "Read the borrowings note: what the new loans are for, the interest rates and when they fall due. Compare with capital expenditure in the cash flow statement.")
    debt_t, debt_p = b.d(b.t, "total_debt"), b.d(b.p, "total_debt")
    rev_t, rev_p = b.v(b.t, "revenue"), b.v(b.p, "revenue")
    if None in (debt_t, debt_p, rev_t, rev_p) or not rev_p:
        return f.skip("Needs the balance sheet and revenue for two years in a row.")
    de, net = b.r("debt_equity", b.t), b.d(b.t, "net_debt")
    if debt_t <= 0:
        return f.clear("The company has no borrowings.")
    if debt_p <= 0:
        g = None
    else:
        g = growth(debt_t, debt_p)[0]
    rev = growth(rev_t, rev_p)[0]
    nums = [Num("Debt growth", g, "pct", text=None if g is not None else "from nil", code="total_debt", kind="figure", year=b.t),
            Num("Revenue growth", rev, "pct", code="revenue", kind="figure", year=b.t),
            Num("Debt to equity", de.value, "x", text=de.label, code="debt_equity", kind="ratio", year=b.t)]
    said = f"Total debt {_grew(g) if g is not None else 'was taken on for the first time'} while revenue {_grew(rev)}."
    small = (net is not None and net <= 0) or (de.value is not None and de.value < 0.1)
    if small:
        return f.clear(said + " Debt is small against equity or is covered by cash, so this is not raised.", nums)
    if g is None or g - rev > 0.20:
        return f.raise_("high" if de.value is not None and de.value > 1.5 else "medium", said, nums)
    return f.clear(said, nums)


def low_coverage(b: Book) -> Flag:
    f = Flag("LOW_COVERAGE", "Profit barely covers the interest bill",
             "When profit before interest is less than about twice the interest, a bad year can leave the company unable to pay its lenders.",
             "Read the borrowings note for repayments due in the next year, and look for covenant breaches or waivers in the notes.")
    c = b.r("interest_cover", b.t)
    num = [Num("Interest cover", c.value, "x", text=c.label, code="interest_cover", kind="ratio", year=b.t)]
    if c.label == "Operating loss":
        return f.raise_("critical", f"There was no operating profit in FY{b.t} to pay the interest.", num)
    if c.value is None:
        return f.clear(f"There is no interest cost in FY{b.t}.", num) if c.label == "No interest cost" else f.skip((c.na_reason or "interest cover is not available").capitalize() + ".")
    if c.value < 2:
        return f.raise_("critical" if c.value < 1 else "high", f"Profit before interest and tax covered the interest bill only {c.value:.1f} times in FY{b.t}.", num)
    return f.clear(f"Profit before interest and tax covered the interest bill {c.value:.1f} times in FY{b.t}.", num)


def liquidity_tight(b: Book) -> Flag:
    f = Flag("LIQUIDITY_TIGHT", "Short-term bills are larger than short-term assets",
             "A current ratio under 1 means the company depends on fresh borrowing or steady cash flow to pay what falls due within a year. "
             "Some strong businesses run this way on purpose, because customers pay them before they pay suppliers.",
             "Look at what makes up current liabilities (payables, short-term debt, customer advances) and at cash from operations.")
    c, before = b.r("current_ratio", b.t), b.r("current_ratio", b.p)
    if c.value is None:
        return f.skip((c.na_reason or "the current ratio is not available").capitalize() + ".")
    nums = [Num(f"Current ratio, FY{b.t}", c.value, "x", code="current_ratio", kind="ratio", year=b.t)]
    if before and before.value is not None:
        nums.append(Num(f"Current ratio, FY{b.p}", before.value, "x", code="current_ratio", kind="ratio", year=b.p))
    said = f"Current assets were {c.value:.2f} times current liabilities at the end of FY{b.t}"
    if c.value < 1:
        falling = before is not None and before.value is not None and c.value < before.value
        return f.raise_("high" if c.value < 0.8 and falling else "medium", said + (f", down from {before.value:.2f}." if falling else "."), nums)
    return f.clear(said + ".", nums)


def neg_fcf_profitable(b: Book) -> Flag:
    f = Flag("NEG_FCF_PROFITABLE", "Profitable on paper, but spending more cash than it brings in",
             "A company that reports profit yet has negative free cash flow year after year must keep raising debt or equity. It is normal during a heavy build-out and a concern if it never ends.",
             "Compare capital expenditure with depreciation, and see how the gap was funded in the financing section of the cash flow statement.")
    years = [y for y in b.last() if b.d(y, "fcf") is not None and b.v(y, "pat") is not None]
    if len(years) < 2:
        return f.skip("Needs the cash flow statement for two years in a row.")
    nums = [Num(f"Free cash flow, FY{y}", b.d(y, "fcf"), "money", code="fcf", kind="ratio", year=y) for y in reversed(years)]
    if all(b.d(y, "fcf") < 0 < b.v(y, "pat") for y in years):
        span = "both years on file" if len(years) == 2 else f"all {len(years)} of the last years"
        return f.raise_("medium", f"Free cash flow was negative in {span} while the company reported a profit.", nums)
    return f.clear(f"Free cash flow was positive in {sum(1 for y in years if b.d(y, 'fcf') >= 0)} of the last {len(years)} years.", nums)


def margin_squeeze(b: Book) -> Flag:
    f = Flag("MARGIN_SQUEEZE", "Margins are being squeezed",
             "A falling EBITDA margin means costs are rising faster than prices. If it continues, growth in sales stops adding to profit.",
             "See which cost line grew fastest against revenue: materials, employee cost or other expenses. Read what management says about prices and input costs.")
    now = b.r("ebitda_margin", b.t)
    base_year = next((y for y in (b.t - 2, b.t - 1) if (r := b.r("ebitda_margin", y if y in b.data else None)) and r.value is not None), None)
    if now.value is None or base_year is None:
        return f.skip("Needs EBITDA for two years.")
    before = b.r("ebitda_margin", base_year).value
    drop = (before - now.value) * 100
    nums = [Num(f"EBITDA margin, FY{b.t}", now.value, "pct", code="ebitda_margin", kind="ratio", year=b.t),
            Num(f"EBITDA margin, FY{base_year}", before, "pct", code="ebitda_margin", kind="ratio", year=base_year), Num("Change", -drop, "pp")]
    said = f"The EBITDA margin went from {before * 100:.1f}% in FY{base_year} to {now.value * 100:.1f}% in FY{b.t}."
    return f.raise_("medium", said, nums) if drop > 3 else f.clear(said, nums)


def other_income_heavy(b: Book) -> Flag:
    f = Flag("OTHER_INCOME_HEAVY", "A large share of profit is not from the main business",
             "Other income (interest, gains on investments, one-off sales) can vanish next year. Profit that leans on it says less about the business itself.",
             "Read the other income note to see what it is made of, and whether it repeats every year.")
    pbt = b.v(b.t, "pbt")
    other = b.v(b.t, "other_income")
    if other is None and (b.v(b.t, "other_income_net") or 0) > 0:
        other = b.v(b.t, "other_income_net")
    if pbt is None:
        return f.skip(f"No profit and loss statement for FY{b.t}.")
    if other is None or pbt <= 0:
        return f.clear("No other income line to speak of." if other is None else "The company made a loss before tax, so the share is not meaningful.")
    share = other / pbt
    nums = [Num("Other income ÷ profit before tax", share, "pct"), Num("Other income", other, "money", code="other_income" if b.v(b.t, "other_income") is not None else "other_income_net", kind="figure", year=b.t),
            Num("Profit before tax", pbt, "money", code="pbt", kind="figure", year=b.t)]
    said = f"Other income was {share * 100:.0f}% of profit before tax in FY{b.t}."
    return f.raise_("medium" if share > 0.40 else "low", said, nums) if share > 0.25 else f.clear(said, nums)


def exceptional_repeat(b: Book) -> Flag:
    f = Flag("EXCEPTIONAL_REPEAT", "“One-off” items keep coming back",
             "Items called exceptional are left out when people judge the underlying profit. If they appear most years, they are part of the business.",
             "Read the exceptional items note for each year and ask whether similar costs are likely again.")
    years = b.last()
    if all(b.v(y, "pbt") is None for y in years):
        return f.skip("No profit and loss statement.")
    hit = [y for y in years if b.v(y, "exceptional_items")]
    nums = [Num(f"Exceptional items, FY{y}", b.v(y, "exceptional_items"), "money", code="exceptional_items", kind="figure", year=y) for y in reversed(hit)]
    if len(hit) >= 2:
        return f.raise_("low", f"Exceptional items appear in {len(hit)} of the last {len(years)} years.", nums)
    return f.clear("No exceptional items." if not hit else f"Exceptional items appear only in FY{hit[0]}.", nums)


# ---- Screens: Beneish M-score and Altman Z″ -----------------------------------------------------

@dataclass
class Part:
    code: str
    name: str
    formula: str
    value: float | None
    weight: float
    neutral: float            # the value that means "no change" (1 for an index, 0 for accruals)
    note: str | None = None
    missing: str | None = None


@dataclass
class Screen:
    code: str
    name: str
    value: float | None
    zone: str | None          # flag, grey, clear
    verdict: str
    parts: list[Part]
    caveat: str
    na_reason: str | None = None
    driver: str | None = None


def _first(v: Values, *codes: str) -> float | None:
    return next((v[c] for c in codes if c in v), None)


def _plain(code: str) -> str:
    """A missing figure by its name, not its code: "property, plant and equipment is"."""
    name = BY_CODE[code].name.lower() if code in BY_CODE else code
    return f"{name} {'are' if name.endswith('s') and not name.endswith('ss') else 'is'}"


def beneish(b: Book) -> Screen:
    """Eight-variable M-score. No variable is ever replaced by a neutral 1: if one cannot be worked out, there is no score."""
    name, caveat = "Beneish M-score", ("A screen, not a verdict. The model was fitted on US companies of the 1980s and 1990s; "
                                       "fast growth or a big acquisition can push the score up for honest reasons.")
    if b.p is None:
        return Screen("BENEISH", name, None, None, "Not available", [], caveat, "needs two years in a row")
    t, p = b.data[b.t], b.data[b.p]
    parts: list[Part] = []

    def add(code: str, label: str, formula: str, weight: float, fn: Callable[[], tuple[float, str | None]], neutral: float = 1.0) -> None:
        try:
            value, note = fn()
            parts.append(Part(code, label, formula, value, weight, neutral, note))
        except (KeyError, ZeroDivisionError, ValueError) as e:
            what = f"{_plain(e.args[0])} not in the reports" if isinstance(e, KeyError) else str(e) or "a denominator is zero"
            parts.append(Part(code, label, formula, None, weight, neutral, missing=what))

    def ppe(v: Values) -> float:
        return v["ppe"] + v.get("cwip", 0) + v.get("rou", 0)

    def dsri():
        return (t["receivables"] / t["revenue"]) / (p["receivables"] / p["revenue"]), None

    def gmi():
        (ct, kt), (cp, kp) = b.cost_base(b.t), b.cost_base(b.p)
        if ct is None or cp is None or kt != kp:
            raise ValueError("no cost of sales or material cost on the same basis for both years")
        gm_t, gm_p = (t["revenue"] - ct) / t["revenue"], (p["revenue"] - cp) / p["revenue"]
        if gm_t <= 0 or gm_p <= 0:
            raise ValueError("gross margin is zero or negative in one of the years")
        return gm_p / gm_t, None if kt == "cost of sales" else "Gross margin built from material cost: the report prints no cost of sales."

    def aqi():
        now, was = 1 - (t["total_c_assets"] + ppe(t)) / t["total_assets"], 1 - (p["total_c_assets"] + ppe(p)) / p["total_assets"]
        if was <= 0:
            raise ValueError("last year has no assets beyond current assets and plant")
        return now / was, None

    def depi():
        dt, dp = _first(t, "depreciation", "cf_depreciation"), _first(p, "depreciation", "cf_depreciation")
        if dt is None or dp is None:
            raise KeyError("depreciation")
        return (dp / (dp + ppe(p))) / (dt / (dt + ppe(t))), None

    def sgai():
        if "sga" in t and "sga" in p:
            return (t["sga"] / t["revenue"]) / (p["sga"] / p["revenue"]), None
        now, was = t["employee_cost"] + t["other_expenses"], p["employee_cost"] + p["other_expenses"]
        return (now / t["revenue"]) / (was / p["revenue"]), "The report has no selling and admin line: employee cost plus other expenses stand in for it."

    def lvgi():
        def lev(v):
            return (v["total_c_liab"] + v.get("borrowings_nc", 0) + v.get("lease_nc", 0)) / v["total_assets"]
        return lev(t) / lev(p), None

    add("DSRI", "Receivables against sales", "(Receivables ÷ Sales) this year ÷ the same last year", 0.920, dsri)
    add("GMI", "Gross margin, last year against this", "Gross margin last year ÷ Gross margin this year", 0.528, gmi)
    add("AQI", "Assets other than current assets and plant", "[1 − (Current assets + Plant) ÷ Total assets] this year ÷ the same last year", 0.404, aqi)
    add("SGI", "Sales growth", "Sales this year ÷ Sales last year", 0.892, lambda: (t["revenue"] / p["revenue"], None))
    add("DEPI", "Depreciation rate, last year against this", "[Depreciation ÷ (Depreciation + Plant)] last year ÷ the same this year", 0.115, depi)
    add("SGAI", "Selling and admin cost against sales", "(Selling and admin ÷ Sales) this year ÷ the same last year", -0.172, sgai)
    add("TATA", "Profit not backed by cash, against assets", "(Net profit − Cash from operations) ÷ Total assets", 4.679, lambda: ((t["pat"] - t["cfo"]) / t["total_assets"], None), 0.0)
    add("LVGI", "Leverage", "[(Current liabilities + Long-term debt) ÷ Total assets] this year ÷ the same last year", -0.327, lvgi)

    missing = [x for x in parts if x.value is None]
    if missing:
        return Screen("BENEISH", name, None, None, "Not available", parts, caveat,
                      "cannot be worked out: " + "; ".join(f"{x.code} ({x.missing})" for x in missing))
    m = -4.84 + sum(x.weight * x.value for x in parts)
    push = max(parts, key=lambda x: x.weight * (x.value - x.neutral))
    zone = "flag" if m > -1.78 else "grey" if m > -2.22 else "clear"
    verdict = {"flag": "Above −1.78: the pattern the model links with manipulated earnings", "grey": "Between −2.22 and −1.78: a grey zone",
               "clear": "Below −2.22: no sign of manipulation by this model"}[zone]
    return Screen("BENEISH", name, m, zone, verdict, parts, caveat, driver=push.code if push.weight * (push.value - push.neutral) > 0 else None)


def altman(b: Book) -> Screen:
    """Altman Z″: the version that needs no share price and suits non-manufacturers and emerging markets."""
    name, caveat = "Altman Z″-score", "A screen for financial distress, not a prediction. It uses book values only and says nothing about banks or finance companies."
    v = b.data[b.t]
    parts: list[Part] = []
    ta = v.get("total_assets")
    liabilities = v.get("total_liabilities")
    lnote = None
    if liabilities is None and "total_nc_liab" in v and "total_c_liab" in v:
        liabilities = v["total_nc_liab"] + v["total_c_liab"]
    if liabilities is None and ta is not None and "total_equity" in v:
        liabilities, lnote = ta - v["total_equity"], "Total liabilities taken as total assets less total equity: the balance sheet does not print them as one figure."
    wc = b.d(b.t, "working_capital")
    retained, note = (v["retained_earnings"], None) if "retained_earnings" in v else (v.get("other_equity"), "Other equity is used: the balance sheet does not print retained earnings alone. It is a wider figure." if "other_equity" in v else None)
    e, enote = b.d(b.t, "ebit_total"), None
    if e is None:
        e, enote = b.d(b.t, "ebit"), "Operating EBIT used: the report has no separate interest line."

    def part(code, label, formula, weight, top, bottom, why, note=None):
        ok = top is not None and bottom not in (None, 0)
        parts.append(Part(code, label, formula, top / bottom if ok else None, weight, 0.0, note if ok else None, None if ok else why))

    part("X1", "Working capital against assets", "Working capital ÷ Total assets", 6.56, wc, ta, "needs current assets, current liabilities and total assets")
    part("X2", "Retained earnings against assets", "Retained earnings ÷ Total assets", 3.26, retained, ta, "retained earnings are not printed", note)
    part("X3", "Profit before interest and tax against assets", "EBIT ÷ Total assets", 6.72, e, ta, "EBIT could not be worked out", enote)
    part("X4", "Equity against liabilities", "Total equity ÷ Total liabilities", 1.05, v.get("total_equity"), liabilities, "total equity or total liabilities are not printed", lnote)
    missing = [x for x in parts if x.value is None]
    if missing:
        return Screen("ALTMAN", name, None, None, "Not available", parts, caveat, "cannot be worked out: " + "; ".join(f"{x.code} ({x.missing})" for x in missing))
    z = sum(x.weight * x.value for x in parts)
    zone = "flag" if z < 1.1 else "grey" if z < 2.6 else "clear"
    verdict = {"flag": "Below 1.1: the distress zone", "grey": "Between 1.1 and 2.6: a grey zone", "clear": "Above 2.6: the safe zone"}[zone]
    return Screen("ALTMAN", name, z, zone, verdict, parts, caveat, driver=min(parts, key=lambda x: x.weight * x.value).code)


def _score(x: float) -> str:
    return f"{x:.2f}".replace("-", "−")    # a real minus sign, not a hyphen


def _screen_flag(s: Screen, title: str, why: str, check: str, flagged: str, grey: str) -> Flag:
    f = Flag(s.code, title if s.zone != "grey" else f"The {s.name} is in its grey zone", why, check)
    if s.value is None:
        return f.skip(f"The {s.name} {s.na_reason}.")
    num = [Num(s.name, s.value, "score", code=s.code, kind="screen")]
    if s.zone == "flag":
        return f.raise_("high", flagged.format(_score(s.value)), num)
    if s.zone == "grey":
        return f.raise_("low", grey.format(_score(s.value)), num)
    return f.clear(f"{s.name} is {_score(s.value)}. {s.verdict}.", num)


# ---- Text rules ----------------------------------------------------------------------------------

_NEGATED = re.compile(r"\b(no|not|nor|without|neither|any|whether|if|unless|none|absence|free from|un|in case of|in the event of)\b[^.;:]{0,70}$", re.I)
_NONE_AFTER = re.compile(r"^[\s:–—-]{0,6}(nil|none|not applicable|n\.?a\.?)\b", re.I)      # "Resignation of auditors: Nil"
TEXT_RULES = [
    ("AUDITOR_QUAL", "critical", "The auditor did not give a clean opinion",
     re.compile(r"basis for (?:qualified|adverse|disclaimer of) opinion|\b(?:qualified|adverse) opinion\b|\bdisclaimer of opinion\b", re.I),
     "A qualified or adverse opinion, or a disclaimer, means the auditor could not agree that the accounts give a true and fair view. The figures in question may be wrong.",
     "Read the “Basis for” paragraph in the auditor's report: it names the figures the auditor disputes and, often, by how much."),
    ("GOING_CONCERN", "critical", "Doubt about the company's ability to keep going",
     re.compile(r"material uncertainty related to going concern|substantial doubt about (?:its|our|the (?:company|group)[’']?s?) ability to continue as a going concern", re.I),
     "The auditor or management is saying the company may not be able to pay its way over the next year without new money.",
     "Read the going concern paragraph and the note it points to: the cash needed, and what management plans to do about it."),
    ("AUDITOR_EOM", "high", "The auditor draws attention to a matter",
     re.compile(r"\bemphasis of matters?\b", re.I),
     "An emphasis of matter is the auditor pointing at something in the notes that readers must not miss, such as a lawsuit, a restatement or an uncertain claim.",
     "Read the emphasis of matter paragraph and the note it refers to."),
    ("AUDITOR_CHANGE", "high", "The auditor left before its term was over",
     re.compile(r"\bresignation (?:of|by) (?:the |its |our )?(?:statutory |independent |joint )?auditors?\b|\b(?:statutory |independent )?auditors? (?:has|have|had) (?:tendered (?:its|their) resignation|resigned)\b"
                r"|\bresigned as (?:the |its |our )?(?:statutory |independent )?auditors?\b|\bcasual vacancy\b[^.]{0,80}\bauditors?\b|\bauditors?\b[^.]{0,80}\bcasual vacancy\b"
                r"|\bdismiss(?:ed|al of)\b[^.]{0,80}\bindependent registered public accounting firm\b", re.I),
     "An auditor that resigns or is removed in the middle of its term, and not at the planned rotation, sometimes leaves over a disagreement or because it could not get what it asked for.",
     "Read the reason given for the change and whether the outgoing auditor raised any concern. A planned change at the end of a term is normal and is not what this looks for."),
    ("POLICY_CHANGE", "low", "An accounting policy or method changed",
     re.compile(r"\bchanged (?:its|the|their) accounting polic(?:y|ies)\b|\bchange in accounting policy\b|\bchange in (?:the )?method of (?:depreciation|valuation|inventory)", re.I),
     "A change in how something is accounted for can lift or cut profit without any change in the business, and makes years harder to compare.",
     "Read the note on the change: what was changed, why, and how much profit would have differed under the old method."),
]


def text_flags(pages: list[tuple[int, int, str]]) -> list[Flag]:
    """`pages` is (document_id, page number, text) for the latest year's reports."""
    out = []
    for code, severity, title, pattern, why, check in TEXT_RULES:
        f = Flag(code, title, why, check)
        if not pages:
            out.append(f.skip("The latest report has no readable text (a spreadsheet, perhaps)."))
            continue
        hits = []
        for doc, page, text in pages:
            flat = re.sub(r"\s+", " ", text)
            for m in pattern.finditer(flat):
                if _NEGATED.search(flat[max(0, m.start() - 90):m.start()]) or _NONE_AFTER.search(flat[m.end():m.end() + 30]):
                    continue  # "does not contain any qualified opinion", "whether there is substantial doubt…"
                hits.append({"document_id": doc, "page": page, "phrase": m.group(0),
                             "snippet": ("… " + flat[max(0, m.start() - 110):m.start()] + "[[" + m.group(0) + "]]" + flat[m.end():m.end() + 150] + " …")})
                break
        if hits:
            words = sorted({h["phrase"].lower() for h in hits})
            f.raise_(severity, f"The report uses the words “{words[0]}” on page {', '.join(str(h['page']) for h in hits[:5])}"
                               f"{' and elsewhere' if len(hits) > 5 else ''}. Read the passage: wording alone does not prove a problem.")
            f.pages = hits[:5]
        else:
            f.clear("These words do not appear in the latest report.")
        out.append(f)
    return out


# ---- Notes to read by hand -----------------------------------------------------------------------
# The amounts in these two notes sit in tables that differ from report to report, so they are not read as figures.
# The check finds the note and gives the yardstick to hold its total against.

NOTES = [
    ("CONTINGENT_LARGE", "Claims the company may have to pay",
     re.compile(r"contingent liabilit(?:y|ies)|commitments(?: and|,) contingencies|\bcontingencies\b", re.I),
     re.compile(r"not acknowledged as debts?|claims against|disputed|guarantees?|demands? raised|under appeal|legal proceedings|litigation|indemnif\w+|purchase obligations", re.I),
     "Contingent liabilities are claims that are not on the balance sheet: tax demands under dispute, lawsuits, guarantees given for others. If they are lost, they become real debts.",
     "Add up the claims in the note and compare the total with net worth. Above 20% is large; then see how old the disputes are and whether any provision was made.",
     "total_equity", 0.20, "20% of net worth", False),
    ("RPT_LARGE", "Dealings with the owners and their other companies",
     re.compile(r"related part(?:y|ies)", re.I),
     re.compile(r"key manag\w+ personnel|sale of goods|purchase of goods|loans? given|remuneration|rent paid|outstanding balances?|holding company|entities? (?:under|over) which", re.I),
     "Sales, purchases and loans between a company and its owners' other businesses may not be at fair prices, and are a common way for value to leave a company.",
     "In the related party note, add up sales, purchases and loans to related parties and compare them with revenue. Above 10% is large; then ask whether the terms look like those given to outsiders.",
     "revenue", 0.10, "10% of revenue", True),      # the tables of this note run over pages that repeat only its name
]


def note_flags(pages: list[tuple[int, int, str]], latest: Values | None, year: int | None) -> list[Flag]:
    out = []
    for code, title, heading, detail, why, check, base, share, label, by_name in NOTES:
        f = Flag(code, title, why, check)
        scored = []
        for doc, page, body in pages or []:
            flat = re.sub(r"\s+", " ", body)
            heads = list(heading.finditer(flat))
            if not heads:
                continue
            found = [m.lower() for m in detail.findall(flat)]
            details = len(set(found))
            figures = len(re.findall(r"\d[\d,]*\.\d+|\d{1,3}(?:,\d{2,3})+", flat))
            # The note itself, with its table, and not a passing mention or a policy.
            if ((details >= 2 or len(found) >= 3) and figures >= 6) or (by_name and len(heads) >= 2 and figures >= 10):
                m = heads[0]
                scored.append((min(len(heads), 4) + details * 2 + min(figures, 40) / 10, {
                    "document_id": doc, "page": page, "phrase": m.group(0),
                    "snippet": "… " + flat[max(0, m.start() - 110):m.start()] + "[[" + m.group(0) + "]]" + flat[m.end():m.end() + 150] + " …"}))
        hits = [h for _, h in sorted(scored, key=lambda x: -x[0])[:3]]
        yard = latest.get(base) if latest else None
        f.numbers = [Num(f"{BY_CODE[base].name}, FY{year}", yard, "money", code=base, kind="figure", year=year), Num(label.capitalize(), yard * share, "money")] if yard and yard > 0 else []
        if hits:
            f.pages = hits
            nums = [str(h["page"]) for h in hits]
            f.skip(f"This is a note to read: its amounts are not picked up as figures. It looks to be on {'page ' + nums[0] if len(nums) == 1 else 'pages ' + ', '.join(nums[:-1]) + ' and ' + nums[-1]}. "
                   f"Compare its total with {label}{' (below)' if f.numbers else ''}.")
        else:
            f.skip("No such note was found in the latest report." if pages else "The latest report has no readable text (a spreadsheet, perhaps).")
        f.numbers = f.numbers if hits else []
        out.append(f)
    return out


RULES = [profit_not_cash, receivables_surge, inventory_buildup, debt_outpacing, low_coverage, liquidity_tight, neg_fcf_profitable,
         margin_squeeze, other_income_heavy, exceptional_repeat]


def scan(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], ends: Mapping[int, str],
         pages: list[tuple[int, int, str]] | None = None, is_financial: bool = False) -> tuple[list[Flag], list[Screen]]:
    """All rules, most serious first, then the clear ones, then those that could not be run."""
    if not data:
        return [], []
    flags: list[Flag] = []
    screens: list[Screen] = []
    if not is_financial:
        b = Book(data, ratios, ends)
        flags = [rule(b) for rule in RULES]
        m, z = beneish(b), altman(b)
        screens = [m, z]
        flags.append(_screen_flag(
            m, "The accounts match a pattern linked with manipulated earnings",
            "The Beneish model looks for a mix of signs seen in past cases: receivables and other assets swelling, margins slipping, profit running ahead of cash.",
            "Open the score to see which of the eight parts pushes it up, then read the notes behind that part.",
            "The Beneish M-score is {}, above the −1.78 line. This is a prompt to look closer, not proof of anything.",
            "The Beneish M-score is {}, in the grey zone between −2.22 and −1.78."))
        flags.append(_screen_flag(
            z, "The balance sheet looks like those of companies in distress",
            "The Altman model sets working capital, retained profit, earnings and equity against assets and liabilities. A low score means little cushion.",
            "Open the score to see which of the four parts is weakest.",
            "The Altman Z″-score is {}, below 1.1: the distress zone.",
            "The Altman Z″-score is {}, in the grey zone between 1.1 and 2.6."))
    if pages is not None:
        flags += text_flags(pages) + note_flags(pages, data[max(data)], max(data))
    rank = {"flagged": 0, "clear": 1, "skipped": 2}
    flags.sort(key=lambda f: (rank[f.status], SEVERITY.index(f.severity) if f.severity else 9))
    return flags, screens
