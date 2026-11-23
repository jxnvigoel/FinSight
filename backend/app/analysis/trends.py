"""How the main figures moved over the years on file, and line-by-line changes since last year."""
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.analysis.ratios import BY_RATIO, Result

Values = Mapping[str, float]

# (code, name, where it comes from, unit)
SERIES = [
    ("revenue", "Revenue", "item", "money"), ("ebitda", "EBITDA", "derived", "money"), ("ebit", "EBIT", "derived", "money"),
    ("pat", "Net profit", "item", "money"), ("cfo", "Cash from operations", "item", "money"), ("fcf", "Free cash flow", "derived", "money"),
    ("total_debt", "Total debt", "derived", "money"), ("net_debt", "Net debt", "derived", "money"),
    ("gross_margin", "Gross margin", "ratio", "pct"), ("ebitda_margin", "EBITDA margin", "ratio", "pct"),
    ("ebit_margin", "Operating margin", "ratio", "pct"), ("net_margin", "Net margin", "ratio", "pct"),
    ("roe", "Return on equity", "ratio", "pct"), ("roce", "Return on capital employed", "ratio", "pct"),
]


@dataclass
class Move:
    year: int
    pct: float | None = None      # growth on the year before, as a fraction
    pp: float | None = None       # for margins: change in percentage points
    words: str | None = None      # when a percentage would mislead


@dataclass
class Series:
    code: str
    name: str
    unit: str
    points: list[tuple[int, float | None]]
    moves: list[Move] = field(default_factory=list)
    cagr: float | None = None
    cagr_from: int | None = None
    cagr_to: int | None = None
    direction: str | None = None  # rising, falling, mixed, stable
    up_years: int = 0             # how many of the year-on-year steps went up
    change_pp: float | None = None


def growth(now: float, before: float) -> tuple[float | None, str | None]:
    """Growth as a fraction, or words when the sign flips or the base is zero."""
    if before == 0:
        return None, "from nil" if now else None
    if before < 0 <= now:
        return None, "turned positive"
    if before > 0 > now:
        return None, "turned negative"
    if before < 0 and now < 0:
        return None, "less negative" if now > before else "more negative" if now < before else None
    return (now - before) / abs(before), None


def cagr(start: float, end: float, years: int) -> float | None:
    if years < 1 or start <= 0 or end <= 0:
        return None
    return (end / start) ** (1 / years) - 1


def build_series(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]]) -> list[Series]:
    years = sorted(data)
    out = []
    for code, name, kind, unit in SERIES:
        def at(y: int, code=code, kind=kind) -> float | None:
            if kind == "item":
                return data[y].get(code)
            if kind == "derived":
                return getattr(bridge, code)(data[y]).value
            return ratios[code][y].value
        s = Series(code, name, unit, [(y, at(y)) for y in years])
        have = [(y, v) for y, v in s.points if v is not None]
        for (y0, v0), (y1, v1) in zip(have, have[1:], strict=False):
            if y1 - y0 != 1:
                continue
            if unit == "pct":
                s.moves.append(Move(y1, pp=(v1 - v0) * 100))
            else:
                pct, words = growth(v1, v0)
                s.moves.append(Move(y1, pct=pct, words=words))
        s.up_years = sum(1 for m in s.moves if (m.pp or m.pct or 0) > 0 or m.words in {"turned positive", "less negative", "from nil"})
        if len(have) >= 2:
            (y0, v0), (y1, v1) = have[0], have[-1]
            if unit == "pct":
                s.change_pp = (v1 - v0) * 100
                steps = [m.pp for m in s.moves if m.pp is not None]
                flat, tiny = 0.5, 0.1  # percentage points
            else:
                if y1 - y0 >= 2:
                    s.cagr, s.cagr_from, s.cagr_to = cagr(v0, v1, y1 - y0), y0, y1
                steps = [m.pct * 100 for m in s.moves if m.pct is not None]
                flat, tiny = 3.0, 0.5  # per cent
            if steps and len(steps) == len(s.moves):
                # Stable: every step is small. Rising: no step down at all (a step under `tiny` counts as level). Otherwise mixed.
                s.direction = ("stable" if all(abs(x) < flat for x in steps) else "rising" if all(x > -tiny for x in steps)
                               else "falling" if all(x < tiny for x in steps) else "mixed")
        out.append(s)
    return out


@dataclass
class Insight:
    tone: str  # good, bad, neutral
    text: str
    codes: list[str]


def _pc(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


LENDER_NOTE = ("Margins, cash from operations and debt are left out here. For a bank or finance company the money it lends and the money "
               "it borrows are the business itself, so lending more shows up as cash going out, and the usual reading would mislead.")


def insights(series: list[Series], is_financial: bool = False) -> list[Insight]:
    """Plain facts the figures support. Nothing here is a judgement call.
    For a bank or finance company only the lines on revenue and profit are kept, and a line says what was left out and why."""
    s = {x.code: x for x in series}
    out: list[Insight] = []

    def span(code: str) -> tuple[int, float, int, float] | None:
        have = [(y, v) for y, v in s[code].points if v is not None]
        return (*have[0], *have[-1]) if len(have) >= 2 else None

    if r := span("revenue"):
        y0, v0, y1, v1 = r
        g, _ = growth(v1, v0)
        if g is not None:
            per_year = cagr(v0, v1, y1 - y0)
            rate = f", {_pc(per_year)} a year" if y1 - y0 >= 2 and per_year is not None else ""
            out.append(Insight("good" if g > 0.03 else "bad" if g < -0.03 else "neutral",
                               f"Revenue {'rose' if g > 0 else 'fell'} {_pc(g)} from FY{y0} to FY{y1}{rate}.", ["revenue"]))
    if (m := s["ebitda_margin"]).change_pp is not None and (r := span("ebitda_margin")):
        y0, v0, y1, v1 = r
        if abs(m.change_pp) >= 0.5:
            out.append(Insight("good" if m.change_pp > 0 else "bad",
                               f"EBITDA margin {'widened' if m.change_pp > 0 else 'narrowed'} from {v0 * 100:.1f}% to {v1 * 100:.1f}% "
                               f"({abs(m.change_pp):.1f} percentage points) between FY{y0} and FY{y1}.", ["ebitda_margin"]))
        rev = span("revenue")
        if rev and rev[3] > rev[1] and m.change_pp <= -2:
            out.append(Insight("bad", "Sales grew but the margin fell by more than 2 points: costs grew faster than revenue.", ["revenue", "ebitda_margin"]))
    if r := span("pat"):
        y0, v0, y1, v1 = r
        g, words = growth(v1, v0)
        if g is not None and abs(g) >= 0.03:
            out.append(Insight("good" if g > 0 else "bad", f"Net profit {'rose' if g > 0 else 'fell'} {_pc(g)} from FY{y0} to FY{y1}.", ["pat"]))
        elif words:
            said = {"turned positive": "The company moved from a loss to a profit", "turned negative": "The company moved from a profit to a loss",
                    "less negative": "The net loss narrowed", "more negative": "The net loss widened"}.get(words)
            if said:
                out.append(Insight("good" if words in {"turned positive", "less negative"} else "bad", f"{said} between FY{y0} and FY{y1}.", ["pat"]))
    pat, cfo = dict(s["pat"].points), dict(s["cfo"].points)
    last = max((y for y in pat if pat[y] is not None and cfo.get(y) is not None), default=None)
    if last and pat[last] > 0:
        ratio = cfo[last] / pat[last]
        if ratio < 0.7:
            out.append(Insight("bad", f"In FY{last} only {ratio * 100:.0f}% of net profit arrived as cash from operations.", ["cfo", "pat"]))
        elif ratio >= 1:
            out.append(Insight("good", f"In FY{last} cash from operations was {ratio:.1f} times net profit.", ["cfo", "pat"]))
    fcf = dict(s["fcf"].points)
    if last and fcf.get(last) is not None and fcf[last] < 0 < pat[last]:
        out.append(Insight("bad", f"Free cash flow was negative in FY{last} although the company made a profit: capital expenditure was larger than cash from operations.", ["fcf"]))
    if (r := span("net_debt")) and (rev := span("revenue")):
        y0, v0, y1, v1 = r
        if v0 > 0 and v1 > 0:
            g, _ = growth(v1, v0)
            rg, _ = growth(rev[3], rev[1])
            if g is not None and rg is not None and g - rg > 0.2:
                out.append(Insight("bad", f"Net debt grew {_pc(g)} from FY{y0} to FY{y1} while revenue {'grew' if rg >= 0 else 'fell'} {_pc(rg)}.", ["net_debt", "revenue"]))
        elif v0 > 0 >= v1:
            out.append(Insight("good", f"The company moved from net debt in FY{y0} to net cash in FY{y1}.", ["net_debt"]))
        elif v0 <= 0 < v1:
            out.append(Insight("bad", f"The company moved from net cash in FY{y0} to net debt in FY{y1}.", ["net_debt"]))
    if is_financial:
        out = [i for i in out if set(i.codes) <= {"revenue", "pat"}] + [Insight("neutral", LENDER_NOTE, [])]
    return out


@dataclass
class Change:
    code: str
    name: str
    statement: str        # PL, BS, CF or calc
    before: float
    after: float
    change: float
    pct: float | None
    words: str | None
    material: bool
    share: float          # size of the change against revenue (P&L, cash flow) or total assets (balance sheet)


_CALC = ["gross_profit", "ebitda", "ebit", "total_debt", "net_debt", "working_capital", "capital_employed", "fcf"]


def changes(cur: Values, prev: Values) -> list[Change]:
    """Every line present in both years. Material means it moved more than 10% and by more than 1% of revenue or total assets."""
    out = []
    base = {"PL": abs(cur.get("revenue", 0)) or None, "CF": abs(cur.get("revenue", 0)) or None, "BS": abs(cur.get("total_assets", 0)) or None}
    rows = [(c, BY_CODE[c].name, BY_CODE[c].statement, cur[c], prev[c]) for c in cur if c in prev and BY_CODE[c].kind == "money"]
    for code in _CALC:
        a, b = getattr(bridge, code)(cur), getattr(bridge, code)(prev)
        if a.value is not None and b.value is not None:
            rows.append((code, a.name, "calc", a.value, b.value))
    for code, name, st, after, before in rows:
        pct, words = growth(after, before)
        scale = base.get(st) or base["PL"] or base["BS"]
        if st == "calc" and code in {"total_debt", "net_debt", "working_capital", "capital_employed"}:
            scale = base["BS"] or scale
        share = abs(after - before) / scale if scale else 0.0
        material = share > 0.01 and (words is not None or (pct is not None and abs(pct) > 0.10))
        out.append(Change(code, name, st, before, after, after - before, pct, words, material, share))
    return out
