"""Two companies side by side: the same ratios for the same year, who is ahead in each area, and what makes the comparison less than fair.

Ratios and growth need no currency, so they are compared as they are. Amounts are shown each in its own money, and set against each other only
when the reader gives an exchange rate: no rate is assumed.
"""
from dataclasses import dataclass, field
from datetime import date

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.analysis.ratios import BY_RATIO, RATIOS
from app.analysis.study import Study
from app.analysis.trends import cagr, growth
from app.analysis.words import show

AREAS = {"growth": "Growth", "profitability": "Profitability", "balance": "Balance sheet", "cash": "Cash flow", "efficiency": "Efficiency"}
AREA_OF = {"profitability": "profitability", "liquidity": "balance", "debt": "balance", "cash": "cash", "efficiency": "efficiency"}
MONEY = {"working_capital", "fcf"}                       # amounts: they sit with the sizes, not with the ratios
GOOD = {"Net cash", "No interest cost"}                  # words in place of a number that beat any number
BAD = {"Negative net worth", "Operating loss", "Loss year"}
TIE = 0.05                                               # within 5% of each other is even
GROWTH = [("revenue", "Revenue growth"), ("ebitda", "EBITDA growth"), ("pat", "Net profit growth")]
SIZES = ["revenue", "ebitda", "pat", "cfo", "fcf", "total_assets", "total_equity", "total_debt", "net_debt"]
CHARTS = ["ebitda_margin", "net_margin", "roce", "debt_equity", "cash_conversion", "dso"]
STANDARD = {"IN": "Ind AS", "US": "US GAAP"}


@dataclass
class Line:
    """One measure for both companies. `winner` is a, b, tie, or None when it cannot be judged."""
    code: str
    name: str
    unit: str
    kind: str                        # ratio, growth
    better: str | None
    a: float | None = None
    b: float | None = None
    a_text: str | None = None        # words in place of a number, or why there is none
    b_text: str | None = None
    winner: str | None = None
    note: str | None = None


@dataclass
class Area:
    key: str
    name: str
    lines: list[Line] = field(default_factory=list)
    a_points: int = 0
    b_points: int = 0
    ties: int = 0
    winner: str | None = None        # a, b, tie, or None when nothing could be judged


@dataclass
class Size:
    code: str
    name: str
    a: float | None
    b: float | None
    b_in_a: float | None = None      # B's amount in A's money, when the currencies match or a rate was given
    times: float | None = None       # A's amount as a multiple of B's


def judge(better: str | None, a: float | None, b: float | None, a_label: str | None = None, b_label: str | None = None) -> str | None:
    """Who is ahead on one measure. Words such as "Net cash" beat a number; "Loss year" loses to one."""
    if better is None:
        return None
    known = lambda v, label: v is not None or label in GOOD or label in BAD      # noqa: E731
    if not (known(a, a_label) and known(b, b_label)):
        return None
    rank = lambda label: 2 if label in GOOD else 0 if label in BAD else 1        # noqa: E731
    ra, rb = rank(a_label), rank(b_label)
    if ra != rb:
        return "a" if ra > rb else "b"
    if ra != 1:
        return "tie" if ra == 2 else None                  # both in the clear: even. Both in trouble: nobody is ahead
    if abs(a - b) <= TIE * max(abs(a), abs(b)):
        return "tie"
    return "a" if (a > b) == (better == "higher") else "b"


def figure(code: str, v: dict) -> float | None:
    return v.get(code) if code in BY_CODE else getattr(bridge, code)(v).value


def name_of(code: str) -> str:
    return BY_CODE[code].name if code in BY_CODE else bridge.NAMES[code]


def month(end: str | None) -> str | None:
    return date.fromisoformat(end).strftime("%b %Y") if end else None


def pick_years(a: Study, b: Study) -> tuple[int | None, int | None]:
    """The latest year both have. If they share none, each one's own latest."""
    both = set(a.years) & set(b.years)
    return (max(both), max(both)) if both else (a.latest, b.latest)


def ratio_line(code: str, a: Study, b: Study, ya: int, yb: int) -> Line:
    r = BY_RATIO[code]
    ra, rb = a.results[code].get(ya), b.results[code].get(yb)
    line = Line(code, r.name, r.unit, "ratio", r.better, ra.value if ra else None, rb.value if rb else None,
                (ra.label or ra.na_reason) if ra and ra.value is None else None, (rb.label or rb.na_reason) if rb and rb.value is None else None)
    if ra and rb and ra.value is not None and rb.value is not None and ra.basis != rb.basis:
        line.note = "Worked out on a different cost base for each company, so the two are not set against each other."
    else:
        line.winner = judge(r.better, line.a, line.b, ra.label if ra else None, rb.label if rb else None)
    return line


def growth_line(code: str, name: str, a: Study, b: Study, ya: int, yb: int) -> Line:
    line = Line(f"{code}_growth", name, "pct", "growth", "higher")
    for side, st, y in (("a", a, ya), ("b", b, yb)):
        now, before = figure(code, st.data[y]), figure(code, st.data[y - 1]) if y - 1 in st.data else None
        if now is None or before is None:
            setattr(line, f"{side}_text", f"no FY{y - 1} figure to measure from" if now is not None else "not on file")
        else:
            g, words = growth(now, before)
            setattr(line, side, g)
            setattr(line, f"{side}_text", words if g is None else None)
    line.winner = judge("higher", line.a, line.b)
    return line


def cagr_line(a: Study, b: Study, ya: int, yb: int) -> Line | None:
    """Revenue growth a year over the longest run of years that both have, when that is more than one step."""
    if ya != yb:
        return None
    steps = 0
    while ya - steps - 1 in a.data and ya - steps - 1 in b.data:
        steps += 1
    if steps < 2:
        return None
    line = Line("revenue_cagr", f"Revenue growth a year, FY{ya - steps} to FY{ya}", "pct", "growth", "higher")
    for side, st in (("a", a), ("b", b)):
        start, end = st.data[ya - steps].get("revenue"), st.data[ya].get("revenue")
        setattr(line, side, cagr(start, end, steps) if start is not None and end is not None else None)
    line.winner = judge("higher", line.a, line.b)
    return line


def compare(a: Study, b: Study, rate: float | None = None, rate_from: str | None = None) -> dict:
    """`rate` is how many units of the other currency one unit of `rate_from` buys. It is used only to set amounts side by side."""
    ca, cb = a.company, b.company
    ya, yb = pick_years(a, b)
    out: dict = {"year_a": ya, "year_b": yb, "same_year": ya == yb, "areas": [], "sizes": [], "charts": [], "health": [], "verdict": None, "caveats": []}
    if ya is None or yb is None:
        return out

    # ---- measure by measure, area by area
    areas = {k: Area(k, n) for k, n in AREAS.items()}
    areas["growth"].lines = [growth_line(code, name, a, b, ya, yb) for code, name in GROWTH]
    if (line := cagr_line(a, b, ya, yb)) is not None:
        areas["growth"].lines.append(line)
    for r in RATIOS:
        if r.code not in MONEY:
            areas[AREA_OF[r.group]].lines.append(ratio_line(r.code, a, b, ya, yb))
    for area in areas.values():
        area.a_points, area.b_points, area.ties = (sum(x.winner == w for x in area.lines) for w in ("a", "b", "tie"))
        judged = area.a_points + area.b_points + area.ties
        area.winner = None if not judged else "a" if area.a_points > area.b_points else "b" if area.b_points > area.a_points else "tie"
    out["areas"] = list(areas.values())

    # ---- sizes: each in its own money, and side by side only with one currency or a rate
    same = ca.currency == cb.currency
    into_a = 1.0 if same else None
    if not same and rate and rate > 0 and rate_from in (ca.currency, cb.currency):
        into_a = rate if rate_from == cb.currency else 1 / rate
    for code in SIZES:
        va, vb = figure(code, a.data[ya]), figure(code, b.data[yb])
        if va is None and vb is None:
            continue
        size = Size(code, name_of(code), va, vb)
        if into_a is not None and vb is not None:
            size.b_in_a = vb * into_a
            if va is not None and va > 0 and size.b_in_a > 0:
                size.times = va / size.b_in_a
        out["sizes"].append(size)
    out["currency"] = {"same": same, "a": ca.currency, "b": cb.currency, "rate": rate if into_a is not None and not same else None,
                       "rate_from": rate_from if into_a is not None and not same else None}

    # ---- the same ratio through the years, for both
    years = sorted(set(a.years) | set(b.years))
    for code in CHARTS:
        va = [a.results[code][y].value if y in a.results[code] else None for y in years]
        vb = [b.results[code][y].value if y in b.results[code] else None for y in years]
        if sum(v is not None for v in va) + sum(v is not None for v in vb) >= 3 and any(v is not None for v in va) and any(v is not None for v in vb):
            out["charts"].append({"code": code, "name": BY_RATIO[code].name, "unit": BY_RATIO[code].unit, "years": years, "a": va, "b": vb})

    # ---- the health cards, line by line
    if a.health and b.health:
        theirs = {x.key: x for x in b.health.areas}
        out["health"] = [{"key": x.key, "name": x.name, "a": {"rating": x.rating, "headline": x.headline},
                          "b": {"rating": theirs[x.key].rating, "headline": theirs[x.key].headline}} for x in a.health.areas if x.key in theirs]

    out["verdict"] = verdict(out["areas"], ca.name, cb.name, ya, yb)
    out["caveats"] = caveats(a, b, ya, yb, out["sizes"], into_a)
    return out


def short(name: str) -> str:
    """A company's name without its legal ending, for use inside a sentence."""
    words = name.split()
    while len(words) > 1 and words[-1].rstrip(".").lower() in {"limited", "ltd", "inc", "co", "corp", "corporation", "company", "plc", "india", "technology"}:
        words.pop()
    return " ".join(words)


def names(a: str, b: str) -> tuple[str, str]:
    """Short names for the two, unless shortening makes them the same."""
    na, nb = short(a), short(b)
    return (na, nb) if na.lower() != nb.lower() else (a, b)


def _names(keys: list[str]) -> str:
    names = [AREAS[k].lower() for k in keys]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def verdict(areas: list[Area], name_a: str, name_b: str, ya: int, yb: int) -> dict:
    """Who is ahead where, and the three widest gaps. Written from the table alone."""
    na, nb = names(name_a, name_b)
    won_a, won_b = [x.key for x in areas if x.winner == "a"], [x.key for x in areas if x.winner == "b"]
    even = [x.key for x in areas if x.winner == "tie"]
    judged = len(won_a) + len(won_b) + len(even)
    when = f"FY{ya}" if ya == yb else f"FY{ya} for {na} and FY{yb} for {nb}"
    if not judged:
        headline = f"Nothing could be set side by side for {when}: the measures need figures that one of the two does not have."
    elif len(won_a) == len(won_b):
        headline = f"On the figures of {when} the two are level: " + (f"each is ahead in {len(won_a)} of the {judged} areas." if won_a else "no area goes clearly to either.")
    else:
        lead, n_lead, n_trail, trail = (na, len(won_a), len(won_b), nb) if len(won_a) > len(won_b) else (nb, len(won_b), len(won_a), na)
        headline = f"On the figures of {when}, {lead} is ahead in {n_lead} of the {judged} areas" + (f" and {trail} in {n_trail}." if n_trail else f"; {trail} is ahead in none.")
    points = []
    if won_a:
        points.append(f"{na} is ahead on {_names(won_a)}.")
    if won_b:
        points.append(f"{nb} is ahead on {_names(won_b)}.")
    if even:
        points.append(f"{_names(even).capitalize()} {'is' if len(even) == 1 else 'are'} even.")

    def gap(x: Line) -> float:
        return abs(x.a - x.b) / max(abs(x.a), abs(x.b), 1e-9)
    # The widest gap of each area, then the three widest of those: three growth lines would otherwise crowd the rest out.
    tops = [max(found, key=gap) for area in areas if (found := [x for x in area.lines if x.winner in ("a", "b") and x.a is not None and x.b is not None])]
    wide = sorted(tops, key=gap, reverse=True)[:3]
    differences = [{"code": x.code, "kind": x.kind, "name": x.name, "winner": x.winner,
                    "text": f"{show(x.a, x.unit, None)} for {na} against {show(x.b, x.unit, None)} for {nb}."} for x in wide]
    return {"headline": headline, "points": points, "differences": differences}


def caveats(a: Study, b: Study, ya: int, yb: int, sizes: list[Size], into_a: float | None) -> list[str]:
    """What makes the comparison less than like for like. Said plainly, before the reader leans on the score."""
    ca, cb, out = a.company, b.company, []
    na, nb = names(ca.name, cb.name)
    if ca.is_financial or cb.is_financial:
        who = "Both are" if ca.is_financial and cb.is_financial else f"{na if ca.is_financial else nb} is a"
        out.append(f"{who} bank{'s' if ca.is_financial and cb.is_financial else ''} or finance compan{'ies' if ca.is_financial and cb.is_financial else 'y'}: these ratios do not fit its statements, so the score means little.")
    if ya != yb:
        out.append(f"The two have no year in common on file, so FY{ya} of {na} is set against FY{yb} of {nb}.")
    else:
        newer = [f"{n} also has FY{st.latest}" for n, st in ((na, a), (nb, b)) if st.latest > ya]
        if newer:
            out.append(f"FY{ya} is the latest year both have. {newer[0]} on file, which is not used here.")
    ea, eb = a.ends.get(ya), b.ends.get(yb)
    if ea and eb and ea[5:7] != eb[5:7]:
        out.append(f"The years do not cover the same months: FY{ya} ends in {month(ea)} for {na} and in {month(eb)} for {nb}.")
    if a.scope != b.scope:
        out.append(f"The figures of {na} are {a.scope} and those of {nb} are {b.scope}: one set includes subsidiaries and the other does not.")
    if ca.country != cb.country and ca.country and cb.country:
        sa, sb = STANDARD.get(ca.country), STANDARD.get(cb.country)
        out.append(f"The accounts follow different rules ({sa} and {sb}), which treat leases, other income and some costs differently." if sa and sb
                   else "The accounts follow the rules of different countries, which can treat the same item differently.")
    if ca.currency != cb.currency and into_a is None:
        out.append(f"Amounts are in {ca.currency} and {cb.currency}. They are set side by side only once an exchange rate is entered: none is assumed. Ratios and growth need no rate.")
    rev = next((s for s in sizes if s.code == "revenue"), None)
    if rev and rev.times and (rev.times >= 10 or rev.times <= 0.1):
        big, small, t = (na, nb, rev.times) if rev.times > 1 else (nb, na, 1 / rev.times)
        out.append(f"{big} is about {t:,.0f} times the size of {small} by revenue. Ratios still compare, but size brings its own advantages and limits.")
    out.append("A point is given for each measure where one is ahead by more than 5%. Every measure counts the same, which no investor would agree with: read the lines, not only the score.")
    return out
