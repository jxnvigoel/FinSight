"""Health scorecard: five areas, each green, amber or red by fixed rules. No AI chooses a colour.

The thresholds are the constants below. An area with too few figures is left unrated, with the reason.
"""
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.accounting import bridge
from app.analysis.ratios import Result
from app.analysis.trends import cagr

Values = Mapping[str, float]
ORDER = {"red": 0, "yellow": 1, "green": 2}

GROWTH_GOOD = {"INR": 0.10}  # growth a year that counts as strong: 10% where prices rise faster (India), 6% elsewhere
GROWTH_GOOD_ELSEWHERE = 0.06
PROFIT_SLUMP = -0.20        # profit falling faster than this a year is red whatever the margin did
MARGIN_SLIP, MARGIN_DROP = 1.0, 3.0   # percentage points lost over the window: amber above the first, red above the second
ND_EBITDA_OK, ND_EBITDA_HIGH = 1.5, 3.0
DE_OK, DE_HIGH = 0.5, 1.5   # used only when net debt to EBITDA cannot be worked out
COVER_OK, COVER_LOW = 5.0, 2.0
CONVERSION_OK, CONVERSION_LOW = 0.9, 0.6


@dataclass
class Fact:
    label: str
    value: float | None = None
    unit: str = "text"           # pct, pp, x, days, money, count, text
    text: str | None = None      # shown as is when there is no number
    code: str | None = None      # the ratio or figure to open
    kind: str | None = None      # ratio or figure
    year: int | None = None


@dataclass
class Area:
    key: str
    name: str
    rating: str | None           # green, yellow, red, or None when it cannot be rated
    headline: str
    rule: str
    facts: list[Fact] = field(default_factory=list)


@dataclass
class Health:
    rating: str | None
    label: str
    headline: str
    areas: list[Area]
    window: list[int]


def _pc(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


def _window(data: Mapping[int, Values], steps: int = 3) -> list[int]:
    """The latest year and up to three before it, as long as no year is missing in between."""
    latest = max(data)
    run = [latest]
    while run[0] - 1 in data and len(run) <= steps:
        run.insert(0, run[0] - 1)
    return run


def _worst(*ratings: str | None) -> str | None:
    have = [r for r in ratings if r]
    return min(have, key=ORDER.__getitem__) if have else None


def _span(run: list[int]) -> str:
    return f"from FY{run[0]} to FY{run[-1]}"


def _of(n: int, m: int) -> str:
    return "both years" if n == m == 2 else f"all {m} years" if n == m else f"{n} of the {m} years"


def revenue(data: Mapping[int, Values], run: list[int], bar: float) -> Area:
    rule = f"Green: sales grew {bar * 100:.0f}% a year or more and never fell. Amber: slower growth, or a year that fell. Red: sales are lower than at the start."
    years = [y for y in run if data[y].get("revenue", 0) > 0]
    if len(years) < 2 or years[-1] != run[-1]:
        return Area("revenue", "Revenue", None, "Needs two years of revenue to judge growth.", rule)
    first, last = data[years[0]]["revenue"], data[years[-1]]["revenue"]
    n = years[-1] - years[0]
    g = cagr(first, last, n)
    downs = sum(1 for a, b in zip(years, years[1:], strict=False) if data[b]["revenue"] < data[a]["revenue"] * 0.995)
    rating = "red" if g < 0 else "green" if g >= bar and downs == 0 else "yellow"
    rate = f"{_pc(g)}{' a year' if n > 1 else ''}"
    head = f"Sales {'grew' if g >= 0 else 'fell'} {rate} {_span(years)}"
    if downs and g >= 0 and len(years) > 2:
        head += f", but fell in {_of(downs, len(years) - 1)}"
    return Area("revenue", "Revenue", rating, head + ".", rule, [
        Fact("Growth a year" if n > 1 else "Growth", g, "pct", code="revenue", kind="figure", year=years[-1]),
        Fact("Years that fell", downs, "count", text=f"{downs} of {len(years) - 1}"),
    ])


def profit(data: Mapping[int, Values], run: list[int], ratios: Mapping[str, Mapping[int, Result]], bar: float) -> Area:
    rule = (f"Green: profit grew {bar * 100:.0f}% a year or more and the net margin held (lost under 1 point). "
            "Amber: slower growth, or a margin 1 to 3 points lower. Red: a loss, profit falling more than 20% a year, or a margin more than 3 points lower.")
    t = run[-1]
    pat = data[t].get("pat")
    if pat is None:
        return Area("profit", "Profit", None, f"No profit and loss statement for FY{t}.", rule)
    margin = ratios["net_margin"][t].value
    facts = [Fact("Net margin", margin, "pct", code="net_margin", kind="ratio", year=t)]
    if pat <= 0:
        return Area("profit", "Profit", "red", f"The company made a loss in FY{t}.", rule, facts)
    years = [y for y in run if "pat" in data[y] and ratios["net_margin"][y].value is not None]
    if len(years) < 2:
        return Area("profit", "Profit", None, "Needs two years of profit to judge the direction.", rule, facts)
    y0 = years[0]
    n = t - y0
    g = cagr(data[y0]["pat"], pat, n)
    lost = (ratios["net_margin"][y0].value - margin) * 100    # points of margin lost
    slump = g is not None and g < PROFIT_SLUMP
    rating = "red" if lost > MARGIN_DROP or slump else "green" if (g is None or g >= bar) and lost < MARGIN_SLIP else "yellow"
    if g is None:
        move = "The company moved from a loss to a profit"
    else:
        move = f"Net profit {'grew' if g >= 0 else 'fell'} {_pc(g)}{' a year' if n > 1 else ''}"
        facts.insert(0, Fact("Profit growth a year" if n > 1 else "Profit growth", g, "pct", code="pat", kind="figure", year=t))
    held = "held" if abs(lost) < 0.5 else f"{'fell' if lost > 0 else 'rose'} from {ratios['net_margin'][y0].value * 100:.1f}% to {margin * 100:.1f}%"
    facts.append(Fact("Margin change", -lost, "pp"))
    return Area("profit", "Profit", rating, f"{move} {_span(years)} and the net margin {held}.", rule, facts)


def debt(data: Mapping[int, Values], run: list[int], ratios: Mapping[str, Mapping[int, Result]]) -> Area:
    rule = ("Green: more cash than debt, or net debt under 1.5 years of EBITDA, and profit covers interest more than 5 times. "
            "Amber: net debt of 1.5 to 3 years of EBITDA, or interest covered 2 to 5 times. Red: above 3 years, or covered less than twice.")
    t = run[-1]
    nd = bridge.net_debt(data[t]).value
    if nd is None:
        return Area("debt", "Debt", None, f"No balance sheet for FY{t}.", rule)
    ebitda, de, cover = bridge.ebitda(data[t]).value, ratios["debt_equity"][t], ratios["interest_cover"][t]
    facts = []
    if nd <= 0:
        lev, said = "green", "The company holds more cash than debt"
        facts.append(Fact("Net debt", text="Net cash", code="net_debt", kind="figure", year=t))
    elif ebitda is not None:
        x = nd / ebitda if ebitda > 0 else None
        lev = "red" if x is None or x > ND_EBITDA_HIGH else "green" if x < ND_EBITDA_OK else "yellow"
        said = f"Net debt is {x:.1f} times a year's EBITDA" if x is not None else "The company has net debt and negative EBITDA"
        facts.append(Fact("Net debt to EBITDA", x, "x", text=None if x is not None else "EBITDA is negative", code="net_debt_ebitda", kind="ratio", year=t))
    elif de.value is not None:
        lev = "red" if de.value > DE_HIGH else "green" if de.value < DE_OK else "yellow"
        said = f"Debt is {de.value:.2f} times equity"
        facts.append(Fact("Debt to equity", de.value, "x", code="debt_equity", kind="ratio", year=t))
    else:
        lev, said = ("red", "Net worth is negative") if de.label == "Negative net worth" else (None, "Debt could not be set against earnings")
    if cover.value is not None:
        cov = "red" if cover.value < COVER_LOW else "green" if cover.value > COVER_OK else "yellow"
        said += f" and profit covers the interest bill {cover.value:.1f} times"
        facts.append(Fact("Interest cover", cover.value, "x", code="interest_cover", kind="ratio", year=t))
    elif cover.label == "Operating loss":
        cov = "red"
        said += " and there is no operating profit to pay the interest"
        facts.append(Fact("Interest cover", text="Operating loss", code="interest_cover", kind="ratio", year=t))
    else:
        cov = None
        if cover.label:
            facts.append(Fact("Interest cover", text=cover.label, code="interest_cover", kind="ratio", year=t))
    rating = _worst(lev, cov)
    return Area("debt", "Debt", rating, said + f" (FY{t})." if rating else "Not enough figures to judge the debt.", rule, facts)


def cash(data: Mapping[int, Values], run: list[int]) -> Area:
    rule = ("Green: cash from operations is at least 90% of net profit on average and free cash flow was never negative. "
            "Amber: 60% to 90%, or free cash flow negative in one year. Red: under 60%, or negative in two or more years.")
    years = [y for y in run[-3:] if "cfo" in data[y] and "pat" in data[y]]
    t = run[-1]
    if not years or years[-1] != t:
        return Area("cash", "Cash", None, f"No cash flow statement for FY{t}.", rule)
    fcf = {y: bridge.fcf(data[y]).value for y in years}
    negative = [y for y in years if fcf[y] is not None and fcf[y] < 0]
    facts = [Fact("Free cash flow negative", len(negative), "count", text=f"{len(negative)} of {len(years)} {'year' if len(years) == 1 else 'years'}", code="fcf", kind="ratio", year=t)]
    conv = [data[y]["cfo"] / data[y]["pat"] for y in years if data[y]["pat"] > 0]
    period = f"in FY{t}" if len(years) == 1 else f"over FY{years[0]} to FY{t}"
    burn = (f"free cash flow was negative in {_of(len(negative), len(years))}" if len(years) > 1 and negative
            else "free cash flow was negative" if negative else "free cash flow stayed positive")
    if data[t]["pat"] <= 0 or not conv:
        rating = "red" if data[t]["cfo"] < 0 or len(negative) >= 2 else "yellow"
        return Area("cash", "Cash", rating, f"A loss-making year: operations {'used' if data[t]['cfo'] < 0 else 'still brought in'} cash, and {burn}.", rule, facts)
    avg = sum(conv) / len(conv)
    rating = "red" if avg < CONVERSION_LOW or len(negative) >= 2 else "green" if avg >= CONVERSION_OK and not negative else "yellow"
    facts.insert(0, Fact("Cash from operations ÷ net profit", avg, "x", code="cash_conversion", kind="ratio", year=t))
    used = [y for y in years if data[y]["pat"] > 0 and data[y]["cfo"] < 0]
    if used:   # an average hides a year in which operations swallowed cash
        when = f"in {_of(len(used), len(years))}" if len(years) > 1 else f"in FY{t}"
        return Area("cash", "Cash", rating, f"Operations used up cash {when} although the company reported a profit, and {burn}.", rule, facts)
    share = f"{avg:.1f} times net profit" if avg >= 1 else f"{avg * 100:.0f}% of net profit"
    return Area("cash", "Cash", rating, f"Cash from operations was {share} {period}, and {burn}.", rule, facts)


def margins(run: list[int], ratios: Mapping[str, Mapping[int, Result]]) -> Area:
    rule = ("Green: the EBITDA margin held (lost under 1 point). Amber: 1 to 3 points lower. Red: more than 3 points lower, or negative. "
            "The level itself is not judged, because typical margins differ by industry.")
    years = [y for y in run if ratios["ebitda_margin"][y].value is not None]
    t = run[-1]
    if not years or years[-1] != t:
        return Area("margins", "Margins", None, f"EBITDA could not be worked out for FY{t}.", rule)
    now = ratios["ebitda_margin"][t].value
    facts = [Fact("EBITDA margin", now, "pct", code="ebitda_margin", kind="ratio", year=t)]
    if now <= 0:
        return Area("margins", "Margins", "red", f"The business lost money before interest, tax and depreciation in FY{t}.", rule, facts)
    if len(years) < 2:
        return Area("margins", "Margins", None, "Needs two years to judge the direction of margins.", rule, facts)
    before = ratios["ebitda_margin"][years[0]].value
    lost = (before - now) * 100
    rating = "red" if lost > MARGIN_DROP else "yellow" if lost >= MARGIN_SLIP else "green"
    facts.append(Fact("Margin change", -lost, "pp"))
    moved = "held at about" if abs(lost) < 0.5 else f"{'narrowed' if lost > 0 else 'widened'} from {before * 100:.1f}% to"
    return Area("margins", "Margins", rating, f"The EBITDA margin {moved} {now * 100:.1f}% {_span(years)}.", rule, facts)


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def scorecard(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], is_financial: bool = False, currency: str | None = None) -> Health | None:
    if not data:
        return None
    run = _window(data)
    if is_financial:
        return Health(None, "Not rated", "Banks and finance companies are not rated: their statements have a different shape.", [], run)
    bar = GROWTH_GOOD.get(currency or "", GROWTH_GOOD_ELSEWHERE)
    areas = [revenue(data, run, bar), profit(data, run, ratios, bar), debt(data, run, ratios), cash(data, run), margins(run, ratios)]
    rated = [a for a in areas if a.rating]
    if len(rated) < 3:
        return Health(None, "Not rated", "Too few figures for an overall view. Add another year or the missing statements.", areas, run)
    red = [a.name.lower() for a in rated if a.rating == "red"]
    amber = [a.name.lower() for a in rated if a.rating == "yellow"]
    green = [a.name.lower() for a in rated if a.rating == "green"]
    # Two red areas, or a red in debt or cash with another weak spot, make the whole card red. One red or two ambers make it amber.
    money_red = any(a.rating == "red" for a in rated if a.key in {"debt", "cash"})
    rating = "red" if len(red) >= 2 or (money_red and amber) else "green" if not red and len(amber) <= 1 else "yellow"
    label = {"green": "Sound", "yellow": "Mixed", "red": "Under pressure"}[rating]
    def said(names: list[str], one: str, many: str) -> str:
        return f"{_list(names)} {one if len(names) == 1 and not names[0].endswith('s') else many}"   # "margins are", not "margins is"

    parts = []
    if red:
        parts.append(said(red, "is weak", "are weak"))
    if amber:
        parts.append(said(amber, "needs watching", "need watching"))
    if green:
        parts.append(said(green, "looks fine", "look fine"))
    head = "; ".join(parts)
    return Health(rating, label, head[0].upper() + head[1:] + ".", areas, run)
