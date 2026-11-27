"""Following a raised flag to its likely causes.

Each flag has a playbook: a list of possible explanations, each tested in Python against the figures.
A test ends one of three ways: the figures support it, the figures rule it out, or the figures cannot say,
in which case the pages that talk about it are listed with what to read. Nothing here calls the AI.
"""
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field

from app.accounting import bridge
from app.accounting.bridge import Values
from app.accounting.items import BY_CODE
from app.analysis.costs import cost_shares
from app.analysis.ratios import BY_RATIO, Result
from app.analysis.red_flags import Book, Num, Screen, _closing_days
from app.analysis.words import money

Search = Callable[..., list[dict]]   # (phrases, near=()) -> pages of the latest report, best first


@dataclass
class Finding:
    key: str
    title: str                      # the possible explanation, as a plain statement
    status: str                     # supported, ruled_out, open
    summary: str                    # what the test showed
    how: str                        # what was looked at
    numbers: list[Num] = field(default_factory=list)
    amount: float | None = None     # the money behind it, when it is a slice of the gap
    share: float | None = None      # that money as a share of the gap
    pages: list[dict] = field(default_factory=list)
    read: str | None = None         # what to read, when the figures cannot say


@dataclass
class Row:
    label: str
    value: float
    kind: str = "step"              # step, total


@dataclass
class Case:
    code: str
    question: str
    findings: list[Finding]
    verdict: str
    bridge_title: str | None = None
    bridge: list[Row] = field(default_factory=list)
    bridge_note: str | None = None
    year: int | None = None
    share_of: str = "of the gap"   # what a finding's share is a share of

    @property
    def trail(self) -> list[str]:
        return [f.how for f in self.findings]


def pc(x: float, digits: int = 0) -> str:
    return f"{abs(x) * 100:.{digits}f}%"


def signed(x: float, digits: int = 2) -> str:
    return f"{'−' if round(x, digits) < 0 else ''}{abs(x):.{digits}f}"


def on_pages(hits: list[dict]) -> str:
    nums = [str(h["page"]) for h in hits]
    return f"page {nums[0]}" if len(nums) == 1 else f"pages {', '.join(nums[:-1])} and {nums[-1]}"


BOUGHT = (["business combination", "business combinations", "acquisition of subsidiary", "acquisition of a subsidiary", "acquisition of business"],
          ("completed", "acquired", "consideration", "acquisition date"))


class X(Book):
    """The figures, plus the lookups a playbook needs."""

    def __init__(self, data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], ends: Mapping[int, str], currency: str | None,
                 search: Search | None = None, screens: list[Screen] | None = None):
        super().__init__(data, ratios, ends)
        self.cur, self.search, self.screens = currency, search, {s.code: s for s in screens or []}

    def m(self, v: float) -> str:
        return money(abs(v), self.cur)

    def get(self, year: int | None, code: str) -> float | None:
        if year not in self.data:
            return None
        v = self.data[year].get(code)
        return getattr(bridge, code)(self.data[year]).value if v is None and code in bridge.NAMES and hasattr(bridge, code) else v

    def pair(self, code: str) -> tuple[float, float] | None:
        now, was = self.get(self.t, code), self.get(self.p, code)
        return (now, was) if now is not None and was is not None else None

    def total(self, year: int | None, *codes: str) -> float | None:
        got = [v for c in codes if (v := self.get(year, c)) is not None]
        return sum(got) if got else None

    def ratio(self, code: str, year: int | None) -> float | None:
        r = self.r(code, year)
        return r.value if r else None

    def fig(self, code: str, year: int, label: str | None = None) -> Num:
        name = label or (BY_CODE[code].name if code in BY_CODE else bridge.NAMES[code])
        return Num(f"{name}, FY{year}", self.get(year, code), "money", code=code, kind="figure", year=year)

    def figs(self, code: str, label: str | None = None) -> list[Num]:
        return [self.fig(code, y, label) for y in (self.t, self.p) if self.get(y, code) is not None]

    def rats(self, code: str) -> list[Num]:
        reg = BY_RATIO[code]
        return [Num(f"{reg.name}, FY{y}", v, reg.unit, code=code, kind="ratio", year=y) for y in (self.t, self.p) if (v := self.ratio(code, y)) is not None]

    def find(self, phrases: list[str], near: tuple[str, ...] = ()) -> list[dict]:
        return self.search(phrases, near)[:3] if self.search else []

    def growth(self, code: str) -> float | None:
        pr = self.pair(code)
        return pr[0] / pr[1] - 1 if pr and pr[1] > 0 else None

    def closing(self, code: str) -> dict[int, float]:
        """A balance at the year end in days: receivables against sales, stock and payables against the cost base. The same sum the flags use."""
        if self.p is None:
            return {}
        if code == "receivables":
            return _closing_days(self, code, lambda y: self.v(y, "revenue"))
        bases = {y: self.cost_base(y) for y in (self.p, self.t)}
        return _closing_days(self, code, lambda y: bases[y][0]) if bases[self.t][1] and bases[self.t][1] == bases[self.p][1] else {}

    def day_nums(self, code: str, ratio: str, label: str) -> list[Num]:
        return [Num(f"{label}, FY{y}", v, "days", code=ratio, kind="ratio", year=y) for y, v in sorted(self.closing(code).items(), reverse=True)]


def yes(key: str, title: str, summary: str, how: str, numbers: list[Num] | None = None, **kw) -> Finding:
    return Finding(key, title, "supported", summary, how, numbers or [], **kw)


def no(key: str, title: str, summary: str, how: str, numbers: list[Num] | None = None, **kw) -> Finding:
    return Finding(key, title, "ruled_out", summary, how, numbers or [], **kw)


def unsure(key: str, title: str, summary: str, how: str, read: str, numbers: list[Num] | None = None, pages: list[dict] | None = None) -> Finding:
    return Finding(key, title, "open", summary, how, numbers or [], pages=pages or [], read=read)


def from_text(x: X, key: str, title: str, what: str, phrases: list[str], read: str, near: tuple[str, ...] = ()) -> Finding:
    """An explanation only the notes can settle: say where the report talks about it."""
    hits = x.find(phrases, near)
    how = f"Searched the latest report for {what}."
    if hits:
        return unsure(key, title, f"The figures cannot say. The report mentions {what} on {on_pages(hits)}.", how, read, pages=hits)
    return unsure(key, title, f"The figures cannot say, and a word search of the latest report found nothing on {what}." if x.search else "The figures cannot say.", how, read)


DAYS = {"receivables": ("dso", "At the year end customers owed", "days of sales"), "inventories": ("dio", "Year-end stock was", "days of cost"),
        "payables": ("dpo", "At the year end suppliers were owed", "days of cost")}


def days_moved(x: X, code: str) -> tuple[str, float | None]:
    """The year-end balance in days, in words, and how many days it moved."""
    d = x.closing(code)
    if len(d) < 2:
        return "", None
    _, lead, unit = DAYS[code]
    return f" {lead} {d[x.t]:.0f} {unit}, against {d[x.p]:.0f} a year earlier.", d[x.t] - d[x.p]


def slice_of(x: X, key: str, code: str, name: str, takes: str, gives: str, slower: str, absorbed: float, up_uses_cash: bool) -> Finding:
    """A balance sheet line as a slice of the cash that profit did not bring in. A rise in an asset uses cash; a rise in what is owed to suppliers gives cash."""
    how = f"Compared {name} at both year ends, and against {'sales' if code == 'receivables' else 'costs'} in days."
    pr = x.pair(code)
    if not pr:
        return unsure(key, takes, f"{name.capitalize()} are not on file for both years, so this cannot be tested.", how, f"Find {name} in both balance sheets.")
    d = pr[0] - pr[1]
    used = d if up_uses_cash else -d
    nums = x.figs(code) + x.day_nums(code, DAYS[code][0], f"{name.capitalize()} in days")
    words, moved = days_moved(x, code)
    said = f"{name.capitalize()} {'rose' if d > 0 else 'fell'} by {x.m(d)} over the year"
    if used <= 0:
        return no(key, takes, f"{said}, which {gives}.{words}", how, nums, amount=used)
    share = used / absorbed if absorbed > 0 else None
    if share is not None and share < 0.1:
        return no(key, takes, f"{said}, which takes cash, but it is a small part of the whole.{words}", how, nums, amount=used, share=share)
    worse = moved is not None and (moved >= 5 if up_uses_cash else moved <= -5)
    reading = "" if moved is None else f" {slower}" if worse else " In days that is no worse than last year: it grew because the business grew." if up_uses_cash else ""
    return yes(key, takes, f"{said}, which takes cash{f': {pc(share)} of the cash absorbed' if share is not None else ''}.{words}{reading}", how, nums, amount=used, share=share)


# ---- Playbooks -----------------------------------------------------------------------------------------

def profit_not_cash(x: X) -> Case:
    t = x.t
    pat, cfo = x.get(t, "pat"), x.get(t, "cfo")
    dep = x.get(t, "depreciation") or x.get(t, "cf_depreciation") or 0
    expected = pat + dep
    gap = expected - cfo
    others = ("other_assets_c", "other_fin_assets_c", "loans_c")
    now, was = x.total(t, *others), x.total(x.p, *others)
    moves = {c: (pr[0] - pr[1]) if (pr := x.pair(c)) else None for c in ("receivables", "inventories", "payables")}
    moves["other"] = now - was if now is not None and was is not None else None
    took = {"receivables": moves["receivables"], "inventories": moves["inventories"], "payables": -moves["payables"] if moves["payables"] is not None else None, "other": moves["other"]}
    known = sum(v for v in took.values() if v is not None)
    rest = gap - known                                    # what the balance sheet lines above do not explain
    absorbed = sum(v for v in took.values() if v is not None and v > 0) + max(rest, 0)
    rows = [Row("Net profit", pat), Row("Depreciation added back (no cash leaves)", dep), Row("Cash you would expect", expected, "total")]
    for key, up, down in (("receivables", "More owed by customers", "Less owed by customers"), ("inventories", "More held in stock", "Less held in stock"),
                          ("payables", "Suppliers paid down", "More owed to suppliers"), ("other", "More in advances and other current assets", "Less in advances and other current assets")):
        if took[key]:
            rows.append(Row(up if took[key] > 0 else down, -took[key]))
    rows += [Row("Everything else (tax and interest timing, items with no cash)", -rest), Row("Cash from operations, as reported", cfo, "total")]
    out = [
        slice_of(x, "receivables", "receivables", "trade receivables", "More cash is tied up in what customers owe", "released cash", "Customers are also taking longer to pay.", absorbed, True),
        slice_of(x, "inventories", "inventories", "inventories", "More cash is tied up in stock", "released cash", "Stock is also selling more slowly.", absorbed, True),
        slice_of(x, "payables", "payables", "trade payables", "Suppliers were paid down", "added cash: suppliers funded part of the year", "Suppliers are also being paid sooner.", absorbed, False),
    ]
    how = "Added up the other current assets (advances, contract assets, other receivables) at both year ends."
    title = "Cash went into advances and other current assets"
    if moves["other"] is not None:
        d = moves["other"]
        nums = [Num(f"Other current assets, FY{y}", v, "money") for y, v in ((t, now), (x.p, was))]
        share = d / absorbed if absorbed > 0 else None
        if d > 0 and share is not None and share >= 0.1:
            out.append(yes("other_assets", title, f"Other current assets rose by {x.m(d)}: {pc(share)} of the cash absorbed.", how, nums, amount=d, share=share,
                           pages=x.find(["contract assets", "contract asset", "unbilled revenue", "advances to suppliers", "advance to suppliers", "balances with government authorities"])))
        else:
            out.append(no("other_assets", title, "Other current assets did not change." if not d else f"Other current assets {'rose' if d > 0 else 'fell'} by {x.m(d)}, too little to matter here.", how, nums, amount=d))
    else:
        out.append(from_text(x, "other_assets", title, "contract assets and advances", ["contract assets", "unbilled revenue", "advances to suppliers"], "In the balance sheet, compare other current assets with last year."))
    if absorbed > 0 and rest / absorbed >= 0.25:
        out.append(Finding("rest", "Part of the gap is not in receivables, stock or payables", "open",
                           f"{x.m(rest)} of the gap ({pc(rest / absorbed)} of the cash absorbed) is not explained by the balance sheet lines above.",
                           "Took the changes in receivables, stock, payables and other current assets away from the gap.", [Num("Not explained by those lines", rest, "money")], amount=rest, share=rest / absorbed,
                           read="Read the cash flow statement from profit down to cash from operations: look for income with no cash behind it, provisions released, tax paid and other adjustments."))
    oi, pbt = x.get(t, "other_income"), x.get(t, "pbt")
    how = "Set other income against profit before tax."
    if oi is not None and pbt and pbt > 0:
        nums = [x.fig("other_income", t), x.fig("pbt", t)]
        out.append(yes("other_income", "Part of the profit is not from operations", f"Other income was {x.m(oi)}, {pc(oi / pbt)} of profit before tax. Interest and gains on investments "
                       "are counted in profit, but their cash is shown under investing, not operations.", how, nums, amount=0) if oi / pbt >= 0.2
                   else no("other_income", "Part of the profit is not from operations", f"Other income was only {pc(oi / pbt)} of profit before tax.", how, nums))
    paid, charged = x.get(t, "tax_paid"), x.get(t, "tax")
    if paid is not None and charged is not None:
        extra = abs(paid) - charged
        how = "Compared the tax paid in cash with the tax charged against profit."
        nums = [x.fig("tax_paid", t), x.fig("tax", t)]
        out.append(yes("tax", "More tax was paid than was charged", f"Tax paid was {x.m(paid)}, {x.m(extra)} more than the charge for the year.", how, nums, amount=0) if extra > 0 and gap > 0 and extra / gap >= 0.1
                   else no("tax", "More tax was paid than was charged", f"Tax paid ({x.m(paid)}) was {'close to' if extra > 0 else 'no more than'} the charge for the year ({x.m(charged)}).", how, nums))
    out.append(from_text(x, "acquisition", "A business was bought during the year", "a business combination", BOUGHT[0],
                         "If a business was bought, its receivables and stock arrive on the balance sheet without passing through this year's sales.", BOUGHT[1]))
    return Case("PROFIT_NOT_CASH", f"Why did FY{t}'s profit not arrive as cash?", out, "", f"From profit to cash, FY{t}", rows,
                f"The gap is {x.m(gap)}. The lines that took cash add up to {x.m(absorbed)}; a share is a share of that." if absorbed > 0 else None, t, "of the cash absorbed")


def receivables_surge(x: X) -> Case:
    t = x.t
    out = []
    rec, rev = x.growth("receivables"), x.growth("revenue")
    how = "Compared the growth in trade receivables with the growth in revenue, and the year-end balance in days of sales."
    nums = x.figs("receivables") + x.figs("revenue") + x.day_nums("receivables", "dso", "Receivables in days of sales")
    words, moved = days_moved(x, "receivables")
    if rec is not None and rev is not None:
        grew = f"Receivables {'grew' if rec >= 0 else 'fell'} {pc(rec)} while revenue {'grew' if rev >= 0 else 'fell'} {pc(rev)}."
        out.append(yes("credit", "Customers are being given longer to pay", f"{grew}{words}", how, nums) if moved is not None and moved >= 5
                   else no("credit", "Customers are being given longer to pay", f"{grew}{words} In days of sales the balance has hardly moved.", how, nums))
    out.append(unsure("year_end", "Sales were bunched near the year end", "Annual figures cannot show when in the year the sales were made.",
                      "Annual figures hold no dates within the year.", "Look at the quarterly results: a last quarter far larger than the others would explain receivables that are high at the year end."))
    out.append(from_text(x, "doubtful", "Some of the money owed may not be collected", "doubtful debts and expected credit loss", ["expected credit loss", "allowance for doubtful", "credit impaired", "provision for doubtful"],
                         "Read the ageing table in the receivables note: how much is more than six months old, and how much has been provided for.", ("receivables", "receivable", "debts")))
    out.append(from_text(x, "related", "Money is owed by related parties", "receivables from related parties", ["receivable from related parties", "receivables from related parties", "dues from related parties", "due from related parties"],
                         "In the related party note, see how much of the receivables is owed by group companies or by the owners' other businesses."))
    out.append(from_text(x, "acquisition", "A business was bought during the year", "a business combination", BOUGHT[0],
                         "A business bought late in the year brings its receivables but only a few months of its sales.", BOUGHT[1]))
    return Case("RECEIVABLES_SURGE", "Why are receivables growing faster than sales?", out, "", year=t)


def inventory_buildup(x: X) -> Case:
    t = x.t
    out = []
    inv, rev = x.growth("inventories"), x.growth("revenue")
    how = "Compared the growth in inventories with the growth in revenue, and year-end stock in days of cost."
    nums = x.figs("inventories") + x.figs("revenue") + x.day_nums("inventories", "dio", "Inventory in days of cost")
    words, moved = days_moved(x, "inventories")
    if inv is not None and rev is not None:
        grew = f"Inventories {'grew' if inv >= 0 else 'fell'} {pc(inv)} while revenue {'grew' if rev >= 0 else 'fell'} {pc(rev)}."
        out.append(yes("slow", "Stock is selling more slowly", f"{grew}{words}", how, nums) if moved is not None and moved >= 5
                   else no("slow", "Stock is selling more slowly", f"{grew}{words}{' In days of cost it has hardly moved.' if moved is not None else ''}", how, nums))
        how = "Looked at whether sales are growing fast enough to need more stock."
        out.append(yes("growth", "Stock was built up for growing sales", f"Revenue grew {pc(rev)}. A business growing this fast has to carry more stock; whether it is too much shows in next year's sales.", how, x.figs("revenue"))
                   if rev >= 0.25 else no("growth", "Stock was built up for growing sales", f"Revenue {'grew only' if rev >= 0 else 'fell'} {pc(rev)}, which does not call for this much more stock.", how, x.figs("revenue")))
    out.append(from_text(x, "writedown", "Some stock may be worth less than its cost", "inventory write-downs", ["net realisable value", "write-down of inventories", "write down of inventories", "slow moving", "obsolete inventory", "obsolescence"],
                         "Read the inventories note: the split between raw materials and finished goods, and any write-down to net realisable value."))
    return Case("INVENTORY_BUILDUP", "Why is stock building up?", out, "", year=t)


def debt_outpacing(x: X) -> Case:
    t = x.t
    debt = x.pair("total_debt")
    rise = debt[0] - debt[1] if debt else 0
    cfo, capex, paid = x.get(t, "cfo"), x.get(t, "capex"), x.get(t, "dividends_paid")
    rows, out = [], []
    if cfo is not None and capex is not None:
        left = cfo - abs(capex) - abs(paid or 0)
        rows = [Row("Cash from operations", cfo), Row("Spent on plant and equipment", -abs(capex))] + ([Row("Dividends paid", -abs(paid))] if paid else []) + [
            Row("Left over" if left >= 0 else "Short by", left, "total")]
    how = "Compared spending on plant and equipment with the cash operations brought in."
    title = "Plant spending was more than operations brought in"
    if cfo is not None and capex is not None:
        over = abs(capex) - cfo
        nums = [x.fig("capex", t), x.fig("cfo", t)]
        out.append(yes("capex", title, f"Spending on plant and equipment was {x.m(capex)}, {x.m(over)} more than operations brought in ({x.m(cfo) if cfo >= 0 else 'which used cash'}). The difference had to be borrowed or taken from savings.",
                       how, nums, amount=over) if over > 0
                   else no("capex", title, f"Operations brought in {x.m(cfo)}, enough to cover the {x.m(capex)} spent on plant and equipment.", how, nums))
    else:
        out.append(unsure("capex", title, "There is no cash flow statement for the year, so this cannot be tested.", how, "Find capital expenditure and cash from operations in the cash flow statement."))
    if paid and cfo is not None and capex is not None:
        how = "Compared dividends paid with the cash left after spending on plant."
        fcf = cfo - abs(capex)
        nums = [x.fig("dividends_paid", t), x.fig("fcf", t)]
        out.append(yes("payout", "Dividends were paid while cash was short", f"Dividends of {x.m(paid)} were paid although the cash left after plant spending was {'negative' if fcf < 0 else 'only ' + x.m(fcf)}.", how, nums, amount=abs(paid) - max(fcf, 0))
                   if abs(paid) > max(fcf, 0) else no("payout", "Dividends were paid while cash was short", f"The cash left after plant spending ({x.m(fcf)}) covered the dividends ({x.m(paid)}).", how, nums))
    how = "Added up the change in receivables and inventories, less the change in payables."
    wc = [x.pair(c) for c in ("receivables", "inventories", "payables")]
    if all(wc):
        need = (wc[0][0] - wc[0][1]) + (wc[1][0] - wc[1][1]) - (wc[2][0] - wc[2][1])
        nums = x.figs("receivables") + x.figs("inventories") + x.figs("payables")
        title = "Receivables and stock held back the cash from operations"
        out.append(yes("working_capital", title, f"Receivables and inventories, less what is owed to suppliers, took {x.m(need)} more than a year ago. That cash never reached the bank, so more had to be borrowed.", how, nums, amount=need)
                   if rise > 0 and need / rise >= 0.15 else no("working_capital", title, f"Receivables and inventories, less payables, {'took only' if need > 0 else 'released'} {x.m(need)}.", how, nums))
    liquid = ("cash", "bank_other", "investments_c")
    now, was = x.total(t, *liquid), x.total(x.p, *liquid)
    if now is not None and was is not None:
        d = now - was
        how = "Compared cash, bank balances and current investments at both year ends."
        nums = [Num(f"Cash and current investments, FY{y}", v, "money") for y, v in ((t, now), (x.p, was))]
        title = "Some of the borrowed money is still in the bank"
        out.append(yes("unspent", title, f"Cash and current investments rose by {x.m(d)} over the year: part of the new debt has not been spent.", how, nums, amount=d) if rise > 0 and d / rise >= 0.25
                   else no("unspent", title, f"Cash and current investments {'rose by only' if d > 0 else 'fell by'} {x.m(d)}.", how, nums))
    how = "Looked for a rise in goodwill and other intangible assets, the mark a purchase leaves."
    bought = [x.pair(c) for c in ("goodwill", "intangibles")]
    grew = sum(p[0] - p[1] for p in bought if p)
    if any(bought) and rise > 0 and grew / rise >= 0.15:
        out.append(yes("acquisition", "A business was bought", f"Goodwill and intangible assets rose by {x.m(grew)}, which is what buying a business leaves on the balance sheet.", how,
                       x.figs("goodwill") + x.figs("intangibles"), amount=grew))
    else:
        out.append(from_text(x, "acquisition", "A business was bought", "a business combination", BOUGHT[0], "A purchase paid for with debt shows as goodwill or investments on the balance sheet.", BOUGHT[1]))
    pat = x.get(t, "pat")
    if pat is not None and pat < 0:
        out.append(yes("losses", "Losses are being funded with debt", f"The company lost {x.m(pat)} in the year.", "Looked at whether the year made a loss.", [x.fig("pat", t)], amount=abs(pat)))
    return Case("DEBT_OUTPACING", "What was the new debt used for?", out, "", f"Cash in and out, FY{t}" if rows else None, rows,
                (f"Debt {'rose' if rise >= 0 else 'fell'} by {x.m(rise)} over the year. " if debt else "")
                + "Debt also pays for things not shown here: buying businesses and investments, interest, and cash kept in hand." if rows else None, t)


def low_coverage(x: X) -> Case:
    t = x.t
    out = []
    how = "Compared operating profit (before interest and tax) in both years."
    e = x.pair("ebit_total") or x.pair("ebit")
    code = "ebit_total" if x.pair("ebit_total") else "ebit"
    if e:
        fell = e[0] < e[1]
        out.append((yes if fell and e[1] > 0 and (e[1] - e[0]) / e[1] >= 0.05 else no)(
            "profit", "Profit before interest fell", f"Profit before interest and tax {'fell' if fell else 'rose'} from {x.m(e[1])} to {x.m(e[0])}.", how, x.figs(code)))
    how = "Compared the interest bill in both years."
    i = x.pair("finance_cost")
    if i:
        up = i[0] > i[1] * 1.05
        out.append((yes if up else no)("interest", "The interest bill rose", f"Finance costs {'rose' if i[0] > i[1] else 'fell'} from {x.m(i[1])} to {x.m(i[0])}.", how, x.figs("finance_cost")))
    d = x.pair("total_debt")
    if d:
        how = "Compared total debt in both years."
        up = d[0] > d[1] * 1.05
        out.append((yes if up else no)("more_debt", "There is more debt to pay interest on", f"Total debt {'rose' if d[0] > d[1] else 'fell'} from {x.m(d[1])} to {x.m(d[0])}.", how, x.figs("total_debt")))
    if i and d and d[0] > 0 and d[1] > 0:
        how = "Divided the interest bill by debt at the year end, in both years."
        now, was = i[0] / d[0], i[1] / d[1]
        nums = [Num(f"Finance costs ÷ debt, FY{t}", now, "pct"), Num(f"Finance costs ÷ debt, FY{x.p}", was, "pct")]
        out.append((yes if now - was >= 0.01 else no)("rate", "Borrowing became more expensive", f"Finance costs were {pc(now, 1)} of year-end debt, against {pc(was, 1)} a year earlier. "
                                                       "This is a rough rate: it uses the year-end balance and includes lease interest and bank charges.", how, nums))
    return Case("LOW_COVERAGE", "Why is profit thin beside the interest bill?", out, "", year=t)


def liquidity_tight(x: X) -> Case:
    t = x.t
    out = []
    ccc, conv = x.ratio("cash_cycle", t), x.ratio("cash_conversion", t)
    how = "Looked at the cash conversion cycle and at how much of profit arrived as cash."
    if ccc is not None and conv is not None:
        nums = x.rats("cash_cycle")[:1] + x.rats("cash_conversion")[:1]
        out.append(yes("by_design", "The business runs this way on purpose", f"The company collects from customers {abs(ccc):.0f} days before it pays its suppliers, and operations brought in {conv:.1f} times its profit in cash. "
                       "A business like this can run with short-term bills above short-term assets.", how, nums) if ccc < 0 and conv >= 1
                   else no("by_design", "The business runs this way on purpose", f"The cash cycle is {ccc:.0f} days{'' if ccc < 0 else ': the company pays suppliers before customers pay it'}, "
                           f"and operations brought in {conv:.2f} times profit in cash. That is not a business that can lean on its suppliers.", how, nums))
    for code, key, title, up_is_bad, word in (("borrowings_c", "short_debt", "Short-term borrowing rose", True, "Short-term borrowings"),
                                               ("payables", "payables", "Suppliers are being paid later", True, "Trade payables"), ("cash", "cash", "Cash was run down", False, "Cash")):
        pr = x.pair(code)
        if not pr:
            continue
        d = pr[0] - pr[1]
        bad = (d > 0) == up_is_bad and abs(d) >= 0.1 * max(abs(pr[1]), 1)
        tail = days_moved(x, "payables")[0] if code == "payables" else ""
        out.append((yes if bad else no)(key, title, f"{word} {'rose' if d > 0 else 'fell'} by {x.m(d)}, from {x.m(pr[1])} to {x.m(pr[0])}.{tail}", f"Compared {word.lower()} in both years.", x.figs(code)))
    cfo, capex, short = x.get(t, "cfo"), x.get(t, "capex"), x.pair("borrowings_c")
    if cfo is not None and capex is not None and short:
        how = "Checked whether plant was bought while short-term borrowing rose."
        mismatch = abs(capex) > cfo and short[0] > short[1]
        out.append((yes if mismatch else no)("mismatch", "Long-lived assets are funded with short-term money", f"Spending on plant ({x.m(capex)}) was {'more' if abs(capex) > cfo else 'less'} than operations brought in "
                                             f"({x.m(cfo)}) and short-term borrowings {'rose' if short[0] > short[1] else 'did not rise'}.", how, [x.fig("capex", t), x.fig("cfo", t)] + x.figs("borrowings_c")))
    return Case("LIQUIDITY_TIGHT", "Why are short-term bills larger than short-term assets?", out, "", year=t)


def neg_fcf_profitable(x: X) -> Case:
    t = x.t
    out = []
    cfo, capex, pat, rev, dep = (x.get(t, c) for c in ("cfo", "capex", "pat", "revenue", "depreciation"))
    rows = [Row("Cash from operations", cfo), Row("Spent on plant and equipment", -abs(capex)), Row("Free cash flow", cfo - abs(capex), "total")]
    how = "Set capital spending against sales and against the year's depreciation."
    nums = [x.fig("capex", t)] + x.rats("capex_intensity")
    if dep:
        big = abs(capex) >= 1.5 * dep
        out.append((yes if big else no)("expansion", "The company is building new capacity", f"It spent {x.m(capex)} on plant and equipment, {abs(capex) / dep:.1f} times the year's depreciation"
                                        f"{f' and {pc(abs(capex) / rev)} of sales' if rev else ''}. {'Spending well above depreciation is expansion, not upkeep.' if big else 'That is close to upkeep, not expansion.'}",
                                        how, nums + [x.fig("depreciation", t)]))
    how = "Compared cash from operations with net profit."
    weak = pat and pat > 0 and cfo / pat < 0.7
    out.append((yes if weak else no)("weak_cfo", "Operations brought in too little cash", f"Cash from operations was {x.m(cfo) if cfo >= 0 else 'negative'}, "
                                     f"{pc(cfo / pat) + ' of net profit' if pat and pat > 0 and cfo >= 0 else 'against a profit of ' + x.m(pat or 0)}."
                                     + (" See the flag on profit not turning into cash." if weak else ""), how, [x.fig("cfo", t), x.fig("pat", t)] + x.rats("cash_conversion")[:1]))
    wip = x.pair("cwip")
    if wip:
        up = wip[0] > wip[1]
        out.append((yes if up else no)("in_progress", "Projects are still being built", f"Capital work-in-progress {'rose' if up else 'fell'} from {x.m(wip[1])} to {x.m(wip[0])}"
                                       f"{': plant that is paid for but not yet earning.' if up else '.'}", "Compared capital work-in-progress in both years.", x.figs("cwip")))
    return Case("NEG_FCF_PROFITABLE", "Why is free cash flow negative in a profitable year?", out, "", f"Free cash flow, FY{t}", rows, None, t)


def margin_squeeze(x: X) -> Case:
    t = x.t
    out = []
    base = next((y for y in (t - 2, t - 1) if x.ratio("ebitda_margin", y if y in x.data else None) is not None), None)   # as the flag picks it
    rows = cost_shares(x.data[t], x.data[base], 2) if base else []
    for r in rows:
        nums = [Num(f"{r['label']} as a share of sales, FY{t}", r["after"], "pct", code=r["code"], kind="figure", year=t),
                Num(f"{r['label']} as a share of sales, FY{base}", r["before"], "pct", code=r["code"], kind="figure", year=base)]
        took = f"{r['label']} took {pc(r['after'], 1)} of sales in FY{t}, against {pc(r['before'], 1)} in FY{base}"
        how = f"Set {r['label'].lower()} against sales in both years."
        out.append(yes(r["code"], f"{r['label']} took a bigger share of sales", f"{took}: {abs(r['effect']):.1f} points off the margin.", how, nums, amount=-r["effect"]) if r["effect"] <= -0.5
                   else no(r["code"], f"{r['label']} took a bigger share of sales", f"{took}{': it helped the margin.' if r['effect'] > 0.05 else ': hardly a change.'}", how, nums))
    was = x.get(base, "revenue") if base else None
    g = x.get(t, "revenue") / was - 1 if was and was > 0 else None
    if g is not None:
        how = "Looked at whether sales fell, which leaves fixed costs spread over fewer sales."
        out.append((yes if g < -0.02 else no)("volume", "Sales fell, so fixed costs weigh more", f"Revenue {'fell' if g < 0 else 'grew'} {pc(g, 1)} from FY{base} to FY{t}."
                                              + (" Costs such as salaries and rent do not fall with sales, so each takes a bigger share." if g < -0.02 else ""), how,
                                              [x.fig("revenue", t), x.fig("revenue", base)]))
    hits = x.find(["margin", "margins"], ("pressure", "due", "lower", "decline", "declined", "impacted", "higher"))
    if hits:
        out.append(unsure("said", "What the report gives as the reason", f"The report talks about margins on {on_pages(hits)}.",
                          "Searched the latest report for sentences that explain the margin.", "Read these passages for management's own reasons: prices, input costs, product mix.", pages=hits))
    return Case("MARGIN_SQUEEZE", f"Which costs squeezed the margin between FY{base} and FY{t}?" if base else "Which costs squeezed the margin?", out, "", year=t)


def other_income_heavy(x: X) -> Case:
    t = x.t
    out = []
    oi = x.get(t, "other_income")
    liquid = x.total(t, "cash", "bank_other", "investments_c", "investments_nc")
    how = "Set other income against cash and investments, to see if it looks like interest and gains on them."
    if oi and liquid and liquid > 0:
        y = oi / liquid
        nums = [x.fig("other_income", t), Num(f"Cash and investments, FY{t}", liquid, "money")]
        out.append((yes if 0.02 <= y <= 0.15 else no)("treasury", "It is income on a large pile of cash and investments", f"The company holds {x.m(liquid)} of cash and investments; other income is {pc(y, 1)} of that. "
                                                       + ("That is what interest and investment gains would give, and it should recur while the cash is there." if 0.02 <= y <= 0.15
                                                          else "That is more than interest alone would give, so part of it is something else." if y > 0.15 else "That is too little to be the main source."), how, nums))
    out.append(from_text(x, "one_off", "It includes one-off gains", "gains on sale and fair value gains", ["gain on sale", "profit on sale", "fair value gain", "liabilities no longer required written back", "insurance claim"],
                         "Read the other income note line by line: interest recurs; a gain on selling an asset or a write-back does not."))
    return Case("OTHER_INCOME_HEAVY", "What is the other income made of?", out, "", year=t)


def exceptional_repeat(x: X) -> Case:
    years = [y for y in sorted(x.data, reverse=True) if x.data[y].get("exceptional_items")]
    nums = [x.fig("exceptional_items", y) for y in years]
    out = [yes("pattern", "The items come back year after year", f"Exceptional items were reported in {len(years)} of the years on file: {', '.join(f'FY{y}' for y in years)}. "
               "A cost that recurs is part of the business, whatever it is called.", "Listed the years that show exceptional items.", nums),
           from_text(x, "nature", "What the items were", "exceptional items", ["exceptional items", "exceptional item"], "Read the note on exceptional items for each year: the same kind of item twice is not exceptional.")]
    return Case("EXCEPTIONAL_REPEAT", "Are the exceptional items really one-offs?", out, "", year=x.t)


BENEISH_SAYS = {   # part: (when above 1, when below 1, what was worked out)
    "DSRI": ("Receivables grew faster than sales", "Receivables grew more slowly than sales", "receivables against sales, this year over last"),
    "GMI": ("The gross margin slipped", "The gross margin improved", "last year's gross margin over this year's"),
    "AQI": ("Assets other than plant and current assets swelled", "Assets other than plant and current assets shrank", "the share of assets that are neither current nor plant, this year over last"),
    "SGI": ("Sales grew", "Sales fell", "sales, this year over last"),
    "DEPI": ("Depreciation is being charged more slowly", "Depreciation is being charged faster", "last year's rate of depreciation over this year's"),
    "SGAI": ("Overheads grew faster than sales", "Overheads grew more slowly than sales", "overheads against sales, this year over last"),
    "TATA": ("Profit ran ahead of cash", "Cash ran ahead of profit", "profit less cash from operations, against total assets"),
    "LVGI": ("Debt rose against assets", "Debt fell against assets", "debt against total assets, this year over last"),
}


def by_parts(x: X, code: str, question: str) -> Case:
    """For the two scores: which parts push the score the wrong way, and by how much."""
    s = x.screens.get(code)
    out = []
    m = code == "BENEISH"                                        # a high M-score is bad, a low Z-score is bad
    for p in s.parts if s else []:
        says = BENEISH_SAYS.get(p.code) if m else None
        how = f"Worked out {says[2] if says else p.name.lower()}: {p.formula}."
        if p.value is None:
            out.append(unsure(p.code, says[0] if says else f"{p.name} is weak", f"This part could not be worked out: {p.missing}.", how, "Add the missing figure on the Figures tab to complete the score."))
            continue
        push = p.weight * (p.value - p.neutral)
        num = [Num(p.name, p.value, "number", code=code, kind="screen")]
        if m:
            title = says[0] if p.value > p.neutral else says[1]
            bad = push > 0.05
            told = (f"{p.name} is {signed(p.value)} ({'1 means no change' if p.neutral else '0 means profit and cash match'}), which moves the score by {'+' if push >= 0 else '−'}{abs(push):.2f}."
                    + (" In this model a fall here pushes the score up." if bad and p.weight < 0 else ""))
        else:
            title, bad = (f"{p.name} is negative" if p.value < 0 else f"{p.name} is low"), p.value < 0
            told = f"{p.name} is {signed(p.value)}, which adds {signed(push)} to the score."
        out.append((yes if bad else no)(p.code, title, told + (f" {p.note}" if p.note else ""), how, num, amount=push if m else -push))
    up = sorted((f for f in out if f.status == "supported"), key=lambda f: -(f.amount or 0))
    more, rest = max(len(up) - 3, 0), len(out) - len(up)
    way = "push it up" if m else "pull it down"
    verdict = ((f"The score is {'pushed up' if m else 'pulled down'} mostly by: " + "; ".join(soft(f.title) for f in up[:3]) + ".") if up else f"No single part {'pushes the score up' if m else 'pulls the score down'}.") \
        + (f" {more} more {way} by less." if more else "") + (f" The remaining {rest} do not {way}." if rest and up else "")
    return Case(code, question, out, verdict, year=x.t)


def soft(title: str) -> str:
    return title if title.split()[0].isupper() else title[0].lower() + title[1:]


PLAYBOOKS: dict[str, Callable[[X], Case]] = {
    "PROFIT_NOT_CASH": profit_not_cash, "RECEIVABLES_SURGE": receivables_surge, "INVENTORY_BUILDUP": inventory_buildup, "DEBT_OUTPACING": debt_outpacing,
    "LOW_COVERAGE": low_coverage, "LIQUIDITY_TIGHT": liquidity_tight, "NEG_FCF_PROFITABLE": neg_fcf_profitable, "MARGIN_SQUEEZE": margin_squeeze,
    "OTHER_INCOME_HEAVY": other_income_heavy, "EXCEPTIONAL_REPEAT": exceptional_repeat,
    "BENEISH": lambda x: by_parts(x, "BENEISH", "Which parts push the M-score up?"), "ALTMAN": lambda x: by_parts(x, "ALTMAN", "Which parts pull the Z-score down?"),
}


def conclude(findings: list[Finding], share_of: str = "of the gap") -> str:
    """One paragraph, by rule: what the figures point to, what they rule out, what is left to read."""
    sup = sorted((f for f in findings if f.status == "supported"), key=lambda f: -(f.share if f.share is not None else f.amount if f.amount is not None else 0))
    ruled, left = [f for f in findings if f.status == "ruled_out"], [f for f in findings if f.status == "open"]
    if sup:
        lead = "The figures point to: " + "; ".join(soft(f.title) + (f" ({pc(f.share)} {share_of})" if f.share is not None else "") for f in sup[:3]) + "."
    else:
        lead = "The figures do not point to a single cause."
    parts = [lead]
    big = max((f for f in left if f.share), key=lambda f: f.share, default=None)
    if big and big.share >= 0.4:
        parts.append(f"But {pc(big.share)} {share_of} is not explained by them, so the notes matter more than usual here.")
    if ruled:
        parts.append(f"{len(ruled)} possible {'explanation is' if len(ruled) == 1 else 'explanations are'} ruled out by the figures.")
    if left:
        parts.append(f"{len(left)} cannot be settled from the figures and {'needs' if len(left) == 1 else 'need'} the notes to be read.")
    return " ".join(parts)


def investigate(code: str, data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], ends: Mapping[int, str], currency: str | None,
                search: Search | None = None, screens: list[Screen] | None = None) -> Case | None:
    """The playbook for one flag, run on the figures. None when the flag has no playbook (the wording flags: there the passage is the evidence)."""
    if code not in PLAYBOOKS or not data:
        return None
    x = X(data, ratios, ends, currency, search, screens)
    case = PLAYBOOKS[code](x)
    order = {"supported": 0, "open": 1, "ruled_out": 2}
    case.findings.sort(key=lambda f: (order[f.status], -(f.share if f.share is not None else f.amount if f.amount is not None else 0)))
    case.verdict = case.verdict or conclude(case.findings, case.share_of)
    return case


def case_out(case: Case) -> dict:
    return {**asdict(case), "trail": case.trail}
