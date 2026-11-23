"""Every ratio, defined once. Each result carries the figures that went into it, or the reason it is N/A.

Rules that apply everywhere:
- Return and turnover ratios use the average of opening and closing balances when last year exists.
- Revenue is never used as a stand-in for cost.
- An outcome that is a state, not a number ("Net cash", "Loss year"), is given as a label.
"""
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

from app.accounting import bridge
from app.accounting.items import BY_CODE

Values = Mapping[str, float]
_KEY_LINE = {"BS": ("total_assets", "balance sheet"), "CF": ("cfo", "cash flow statement"), "PL": ("pbt", "profit and loss statement")}


class NA(Exception):  # noqa: N818 - reads as a value, not an error
    def __init__(self, reason: str, label: str | None = None):
        super().__init__(reason)
        self.reason, self.label = reason, label


@dataclass
class Input:
    code: str
    name: str
    year: int
    value: float
    derived: bool = False


@dataclass
class Result:
    value: float | None = None
    label: str | None = None       # words shown in place of a number
    na_reason: str | None = None
    basis: str | None = None       # e.g. "on material cost"
    inputs: list[Input] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class Side:
    """One year's figures. Everything read through it is recorded as an input of the ratio."""

    def __init__(self, year: int, values: Values, ctx: "Ctx"):
        self.year, self.values, self.ctx = year, values, ctx

    def has(self, code: str) -> bool:
        return code in self.values

    def item(self, code: str) -> float:
        if code not in self.values:
            line, words = _KEY_LINE[BY_CODE[code].statement]
            if line not in self.values:
                raise NA(f"no {words} for FY{self.year} in the uploaded reports")
            raise NA(f"{BY_CODE[code].name.lower()} is not printed for FY{self.year}")
        self.ctx.record(Input(code, BY_CODE[code].name, self.year, self.values[code]))
        return self.values[code]

    def need_statement(self, statement: str) -> None:
        """Say plainly when a whole statement is missing, without counting anything as an input."""
        line, words = _KEY_LINE[statement]
        if line not in self.values:
            raise NA(f"no {words} for FY{self.year} in the uploaded reports")

    def opt(self, code: str) -> float:
        return self.item(code) if code in self.values else 0.0

    def derived(self, code: str) -> float:
        d = getattr(bridge, code)(self.values)
        if d.value is None:
            raise NA(d.na_reason or "not available")
        self.ctx.record(Input(code, d.name, self.year, d.value, derived=True))
        for n in d.notes:
            self.ctx.note(n)
        return d.value

    def cost_base(self) -> float:
        """Cost of sales if printed, else material cost. Never revenue."""
        if self.has("cogs_reported"):
            return self.item("cogs_reported")
        if self.has("materials") or self.has("purchases"):
            self.ctx.basis = "on material cost"
            self.ctx.note("Based on material cost, because the report gives no cost of sales. Not comparable with companies that print cost of sales.")
            return self.opt("materials") + self.opt("purchases") + self.opt("inventory_change")
        raise NA("the report gives no cost of sales or material cost")


class Ctx:
    def __init__(self, year: int, cur: Values, prev: Values | None, days: int):
        self.cur = Side(year, cur, self)
        self.prev = Side(year - 1, prev, self) if prev else None
        self.days = days
        self.inputs: list[Input] = []
        self.notes: list[str] = []
        self.basis: str | None = None

    def record(self, i: Input) -> None:
        if not any((x.code, x.year) == (i.code, i.year) for x in self.inputs):
            self.inputs.append(i)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def avg(self, f: Callable[[Side], float]) -> float:
        """Average of opening and closing. With no opening figure, the closing one, and say so."""
        closing = f(self.cur)
        if self.prev:
            try:
                return (closing + f(self.prev)) / 2
            except NA:
                pass
        self.note("Closing balance used: there is no opening figure for this year.")
        return closing


def _div(a: float, b: float, what: str = "the denominator") -> float:
    if b == 0:
        raise NA(f"{what} is zero")
    return a / b


def _revenue(c: Ctx) -> float:
    r = c.cur.item("revenue")
    if r <= 0:
        raise NA("revenue is zero or negative")
    return r


# ---- Profitability -------------------------------------------------------------------------------

def gross_margin(c: Ctx) -> float:
    gp = c.cur.derived("gross_profit")
    if not c.cur.has("cogs_reported"):
        c.basis = "material margin"
    return gp / _revenue(c)


def ebitda_margin(c: Ctx) -> float:
    return c.cur.derived("ebitda") / _revenue(c)


def ebit_margin(c: Ctx) -> float:
    return c.cur.derived("ebit") / _revenue(c)


def net_margin(c: Ctx) -> float:
    return c.cur.item("pat") / _revenue(c)


def roe(c: Ctx) -> float:
    if c.cur.has("pat_owners"):
        profit = c.cur.item("pat_owners")
        equity = c.avg(lambda s: s.item("equity_owners") if s.has("equity_owners") else s.item("total_equity") - s.opt("minority"))
    else:
        profit, equity = c.cur.item("pat"), c.avg(lambda s: s.item("total_equity"))
        if c.cur.has("minority") or c.cur.has("pat_nci"):
            c.note("Total profit and total equity used: the report does not print the owners' share of both.")
    if equity <= 0:
        raise NA("net worth is negative, so a return on it has no meaning", "Negative net worth")
    return profit / equity


def roa(c: Ctx) -> float:
    return _div(c.cur.item("pat"), c.avg(lambda s: s.item("total_assets")), "total assets")


def _ebit_for_cover(c: Ctx) -> float:
    try:
        return c.cur.derived("ebit_total")
    except NA:
        e = c.cur.derived("ebit")
        c.note("Operating EBIT used. Interest is not shown as a separate line, so other income could not be added back cleanly.")
        return e


def roce(c: Ctx) -> float:
    e = _ebit_for_cover(c)
    ce = c.avg(lambda s: s.derived("capital_employed"))
    if ce <= 0:
        raise NA("capital employed is zero or negative")
    return e / ce


# ---- Liquidity -----------------------------------------------------------------------------------

def current_ratio(c: Ctx) -> float:
    return _div(c.cur.item("total_c_assets"), c.cur.item("total_c_liab"), "current liabilities")


def quick_ratio(c: Ctx) -> float:
    return _div(c.cur.item("total_c_assets") - c.cur.opt("inventories"), c.cur.item("total_c_liab"), "current liabilities")


def cash_ratio(c: Ctx) -> float:
    liquid = c.cur.item("cash") + c.cur.opt("bank_other") + c.cur.opt("investments_c")
    return _div(liquid, c.cur.item("total_c_liab"), "current liabilities")


def working_capital(c: Ctx) -> float:
    return c.cur.derived("working_capital")


# ---- Debt ----------------------------------------------------------------------------------------

def _equity(c: Ctx) -> float:
    e = c.cur.item("total_equity")
    if e <= 0:
        raise NA("net worth is negative", "Negative net worth")
    return e


def debt_equity(c: Ctx) -> float:
    return c.cur.derived("total_debt") / _equity(c)


def net_debt_equity(c: Ctx) -> float:
    nd, e = c.cur.derived("net_debt"), _equity(c)
    if nd <= 0:
        raise NA("cash and liquid investments are larger than debt", "Net cash")
    return nd / e


def debt_assets(c: Ctx) -> float:
    return _div(c.cur.derived("total_debt"), c.cur.item("total_assets"), "total assets")


def interest_cover(c: Ctx) -> float:
    if not c.cur.has("finance_cost"):
        c.cur.need_statement("PL")
        raise NA("the report shows no separate interest or finance cost line", "No interest line")
    cost = c.cur.item("finance_cost")
    if cost <= 0:
        raise NA("there is no interest cost this year", "No interest cost")
    e = c.cur.derived("ebit_total")
    if e <= 0:
        raise NA("EBIT is negative, so interest is not covered at all", "Operating loss")
    return e / cost


def net_debt_ebitda(c: Ctx) -> float:
    nd, e = c.cur.derived("net_debt"), c.cur.derived("ebitda")
    if nd <= 0:
        raise NA("cash and liquid investments are larger than debt", "Net cash")
    if e <= 0:
        raise NA("EBITDA is negative")
    return nd / e


# ---- Cash flow -----------------------------------------------------------------------------------

def fcf(c: Ctx) -> float:
    return c.cur.derived("fcf")


def cash_conversion(c: Ctx) -> float:
    cfo, pat = c.cur.item("cfo"), c.cur.item("pat")
    if pat <= 0:
        raise NA("a loss-making year: cash flow divided by a loss has no meaning", "Loss year")
    return cfo / pat


def cash_conversion_ebitda(c: Ctx) -> float:
    cfo, e = c.cur.item("cfo"), c.cur.derived("ebitda")
    if e <= 0:
        raise NA("EBITDA is negative")
    return cfo / e


def fcf_margin(c: Ctx) -> float:
    return c.cur.derived("fcf") / _revenue(c)


def capex_intensity(c: Ctx) -> float:
    return abs(c.cur.item("capex")) / _revenue(c)


# ---- Efficiency ----------------------------------------------------------------------------------

def asset_turnover(c: Ctx) -> float:
    return _div(_revenue(c), c.avg(lambda s: s.item("total_assets")), "total assets")


def _days(c: Ctx, balance: float, flow: float, what: str) -> float:
    if flow <= 0:
        raise NA(f"{what} is zero or negative")
    d = balance / flow * c.days
    if d < 0 or d > 730:
        c.note("Looks unusual: check the figures that went into it.")
    return d


def dso(c: Ctx) -> float:
    return _days(c, c.avg(lambda s: s.item("receivables")), c.cur.item("revenue"), "revenue")


def _has_inventories(c: Ctx) -> bool:
    return c.cur.has("inventories") or bool(c.prev and c.prev.has("inventories"))


def dio(c: Ctx) -> float:
    if not _has_inventories(c):
        c.cur.need_statement("BS")
        raise NA("the balance sheet shows no inventories", "Not applicable")
    return _days(c, c.avg(lambda s: s.item("inventories")), c.cur.cost_base(), "the cost base")


def dpo(c: Ctx) -> float:
    def payables(s: Side) -> float:
        if s.has("payables"):
            return s.item("payables")
        v = s.item("payables_accrued") if s.has("payables_accrued") else s.item("payables")
        c.note("Payables include accrued expenses: the report does not show trade payables alone. This makes payable days look longer.")
        c.basis = "payables include accrued expenses" if c.basis is None else c.basis
        return v
    return _days(c, c.avg(payables), c.cur.cost_base(), "the cost base")


def cash_cycle(c: Ctx) -> float:
    if not _has_inventories(c) and c.cur.has("total_assets"):
        c.note("Receivable days less payable days: the company holds no inventories.")
        days = dso(c) - dpo(c)
        c.basis = "no inventories" if c.basis is None else f"no inventories, {c.basis}"
        return days
    return dso(c) + dio(c) - dpo(c)


@dataclass(frozen=True)
class Ratio:
    code: str
    name: str
    group: str
    unit: str            # pct (a fraction), x, days, money
    formula: str
    better: str | None   # higher, lower, or None when neither direction is simply good
    fn: Callable[[Ctx], float]
    meaning: str         # one plain sentence


GROUPS = {"profitability": "Profitability", "liquidity": "Liquidity", "debt": "Debt and solvency", "cash": "Cash flow", "efficiency": "Efficiency"}

RATIOS = [
    Ratio("gross_margin", "Gross margin", "profitability", "pct", "Gross profit ÷ Revenue", "higher", gross_margin,
          "What is left from each unit of sales after the direct cost of the goods."),
    Ratio("ebitda_margin", "EBITDA margin", "profitability", "pct", "EBITDA ÷ Revenue", "higher", ebitda_margin,
          "Operating profit before depreciation, per unit of sales. Other income is left out."),
    Ratio("ebit_margin", "Operating margin (EBIT)", "profitability", "pct", "EBIT ÷ Revenue", "higher", ebit_margin,
          "Operating profit after depreciation, per unit of sales."),
    Ratio("net_margin", "Net margin", "profitability", "pct", "Net profit ÷ Revenue", "higher", net_margin,
          "What is left for shareholders from each unit of sales, after everything."),
    Ratio("roe", "Return on equity", "profitability", "pct", "Net profit to owners ÷ Average owners' equity", "higher", roe,
          "Profit earned on the shareholders' own money."),
    Ratio("roa", "Return on assets", "profitability", "pct", "Net profit ÷ Average total assets", "higher", roa,
          "Profit earned on everything the company owns."),
    Ratio("roce", "Return on capital employed", "profitability", "pct", "EBIT including other income ÷ Average (Equity + Debt)", "higher", roce,
          "Profit before interest and tax, earned on all long-term money in the business, borrowed or owned."),
    Ratio("current_ratio", "Current ratio", "liquidity", "x", "Current assets ÷ Current liabilities", "higher", current_ratio,
          "Whether what will turn into cash within a year covers what must be paid within a year."),
    Ratio("quick_ratio", "Quick ratio", "liquidity", "x", "(Current assets − Inventories) ÷ Current liabilities", "higher", quick_ratio,
          "The same, without counting stock that still has to be sold."),
    Ratio("cash_ratio", "Cash ratio", "liquidity", "x", "(Cash + Bank balances + Current investments) ÷ Current liabilities", "higher", cash_ratio,
          "How much of the next year's bills could be paid from cash and near-cash today."),
    Ratio("working_capital", "Working capital", "liquidity", "money", "Current assets − Current liabilities", None, working_capital,
          "The cushion between short-term assets and short-term bills."),
    Ratio("debt_equity", "Debt to equity", "debt", "x", "Total debt ÷ Total equity", "lower", debt_equity,
          "Borrowed money for each unit of the shareholders' own money."),
    Ratio("net_debt_equity", "Net debt to equity", "debt", "x", "(Total debt − Cash and liquid investments) ÷ Total equity", "lower", net_debt_equity,
          "The same, after setting cash against the debt."),
    Ratio("debt_assets", "Debt to assets", "debt", "pct", "Total debt ÷ Total assets", "lower", debt_assets,
          "The share of the company's assets paid for with borrowed money."),
    Ratio("interest_cover", "Interest cover", "debt", "x", "EBIT including other income ÷ Finance costs", "higher", interest_cover,
          "How many times over the year's profit pays the year's interest."),
    Ratio("net_debt_ebitda", "Net debt to EBITDA", "debt", "x", "Net debt ÷ EBITDA", "lower", net_debt_ebitda,
          "Roughly how many years of operating profit it would take to repay the debt."),
    Ratio("fcf", "Free cash flow", "cash", "money", "Cash from operations − Capital expenditure", "higher", fcf,
          "Cash left after running the business and paying for plant and equipment."),
    Ratio("cash_conversion", "Cash conversion", "cash", "x", "Cash from operations ÷ Net profit", "higher", cash_conversion,
          "How much of the reported profit arrived as cash. Near or above 1 is healthy."),
    Ratio("cash_conversion_ebitda", "Cash conversion (pre-tax)", "cash", "x", "Cash from operations ÷ EBITDA", "higher", cash_conversion_ebitda,
          "How much of operating profit arrived as cash, before the effect of interest and one-off items."),
    Ratio("fcf_margin", "Free cash flow margin", "cash", "pct", "Free cash flow ÷ Revenue", "higher", fcf_margin,
          "Free cash generated from each unit of sales."),
    Ratio("capex_intensity", "Capex intensity", "cash", "pct", "Capital expenditure ÷ Revenue", None, capex_intensity,
          "How much of sales is ploughed back into plant and equipment."),
    Ratio("asset_turnover", "Asset turnover", "efficiency", "x", "Revenue ÷ Average total assets", "higher", asset_turnover,
          "Sales generated by each unit of assets."),
    Ratio("dso", "Receivable days", "efficiency", "days", "Average trade receivables ÷ Revenue × days in the year", "lower", dso,
          "How long customers take to pay, on average."),
    Ratio("dio", "Inventory days", "efficiency", "days", "Average inventories ÷ Cost base × days in the year", "lower", dio,
          "How long stock sits before it is sold, on average."),
    Ratio("dpo", "Payable days", "efficiency", "days", "Average trade payables ÷ Cost base × days in the year", None, dpo,
          "How long the company takes to pay its suppliers, on average."),
    Ratio("cash_cycle", "Cash conversion cycle", "efficiency", "days", "Receivable days + Inventory days − Payable days", "lower", cash_cycle,
          "Days between paying suppliers and collecting from customers."),
]
BY_RATIO = {r.code: r for r in RATIOS}


def period_days(end: str | None, prev_end: str | None) -> int:
    """Length of the financial year in days, so a 15-month or 9-month year does not distort days ratios."""
    try:
        n = (date.fromisoformat(end) - date.fromisoformat(prev_end)).days
    except (TypeError, ValueError):
        return 365
    return n if 150 <= n <= 560 else 365


def compute(ratio: Ratio, year: int, cur: Values, prev: Values | None, days: int = 365) -> Result:
    c = Ctx(year, cur, prev, days)
    try:
        return Result(value=ratio.fn(c), basis=c.basis, inputs=c.inputs, notes=c.notes)
    except NA as e:
        return Result(label=e.label, na_reason=e.reason, basis=c.basis, inputs=c.inputs if e.label else [], notes=c.notes if e.label else [])


def compute_all(data: Mapping[int, Values], ends: Mapping[int, str]) -> dict[str, dict[int, Result]]:
    """`data` is fiscal year -> item code -> value, for one company and scope."""
    out: dict[str, dict[int, Result]] = {}
    for r in RATIOS:
        out[r.code] = {y: compute(r, y, data[y], data.get(y - 1), period_days(ends.get(y), ends.get(y - 1))) for y in data}
    return out
