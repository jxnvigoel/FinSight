"""What management says about the year, set against the figures.

Sentences in the narrative part of the report that state a number about the company's own year
(sales grew 60%, the EBITDA margin was 14.1%, profit was ₹1,833 Mn) are picked out by rule, and each number
is compared with the figure worked out from the statements. No AI reads or judges anything here.

The reader is strict on purpose: a sentence about a segment, a quarter, a forecast or the market is left alone,
because holding it against the whole company's year would raise a false alarm.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.accounting import bridge
from app.accounting.bridge import Values
from app.accounting.items import BY_CODE
from app.analysis.ratios import BY_RATIO, Result
from app.analysis.red_flags import Num
from app.analysis.words import money, sign

Pages = list[tuple[int, int, str]]          # (document id, page number, text)

STATUS = ["differs", "close", "supported", "unchecked"]     # the order they are shown in


@dataclass
class Claim:
    document_id: int
    page: int
    quote: str                  # the sentence, with the stated number between [[ and ]]
    kind: str                   # growth, amount, change, margin, ratio, state
    metric: str                 # what it is about, in plain words
    said: str                   # the number as the report states it
    status: str = "unchecked"   # supported, close, differs, unchecked
    found: str | None = None    # the same thing worked out from the accounts
    note: str = ""
    numbers: list[Num] = field(default_factory=list)
    also_on: list[int] = field(default_factory=list)    # other pages that say the same
    key: tuple = ()


# ---- Finding the narrative and its sentences --------------------------------------------------------------

AUDIT = re.compile(r"independent auditor[’']?s[’']? report|report of independent registered public accounting firm", re.I)
OPINION = re.compile(r"basis for (?:qualified |adverse )?opinion|in our opinion|we have audited", re.I)


def narrative(pages: Pages, accounts_from: Mapping[int, int] | None = None) -> Pages:
    """The pages of each document that come before its accounts and read as prose: the letters, the board's report, the discussion of the year.

    The accounts start at the auditor's report or at the first page a statement was read from (`accounts_from`), whichever comes first.
    The notes that follow are full of numbers about parts of the business, and are not management speaking about the year.
    """
    out, closed = [], set()
    for doc, no, text in pages:
        if doc in closed:
            continue
        if (accounts_from and no >= accounts_from.get(doc, 10 ** 9)) or (AUDIT.search(text) and OPINION.search(text)):
            closed.add(doc)
            continue
        words, figures = len(re.findall(r"[A-Za-z]{3,}", text)), len(re.findall(r"\d[\d,.]*", text))
        if words >= 60 and figures < 0.6 * words:
            out.append((doc, no, text))
    return out


def sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text).strip()
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(`₹])", flat) if 30 <= len(s) <= 420]


# ---- What a sentence is about --------------------------------------------------------------------------------

# A sentence with any of these is not a plain statement about the whole company's year.
SKIP = re.compile(
    r"\b(segments?|divisions?|verticals?|business units?|exports?|domestic|overseas|order ?book|order inflows?|quarter(?:ly|s)?|Q[1-4]|H[12]|half[- ]year(?:ly)?|nine months"
    r"|CAGR|compound(?:ed)? annual|expect(?:s|ed|ing)?|will|would|shall|targets?|targeting|guidance|aims?|aiming|aspir\w+|outlook|project(?:ed|ions?)|forecasts?|estimate[sd]?"
    r"|market size|market share|industry|sector|GDP|econom(?:y|ies)|per share|EPS|dividends?|subsidiar(?:y|ies)|associates?|joint ventures?|peers?|competitors?"
    r"|last (?:three|five|ten|\d+) years|over the (?:last|past)|since (?:inception|listing|FY|20\d\d))\b", re.I)
SCOPE = re.compile(r"\b(standalone|consolidated)\b", re.I)

METRICS = [   # the longest wording first, so "EBITDA margin" is not read as "EBITDA"
    ("ebitda_margin", r"(?:operational |operating )?EBI(?:TD|DT)A margins?"), ("net_margin", r"PAT margins?|net profit margins?|net margins?"), ("gross_margin", r"gross (?:profit )?margins?(?: percentage)?"),
    ("ebit_margin", r"operating (?:profit )?margins?|EBIT margins?"),
    ("net_debt_equity", r"net debt[- ](?:to[- ])?equity(?: ratio)?"), ("debt_equity", r"debt[- ](?:to[- ])?equity(?: ratio)?|D/E ratio"),
    ("roce", r"return on capital employed(?: \(ROCE\))?|ROCE"), ("roe", r"return on (?:equity|net worth)(?: \(ROE\))?|ROE"), ("current_ratio", r"current ratio"),
    ("interest_cover", r"interest cover(?:age)?(?: ratio)?"),
    ("ebitda", r"(?:operational |operating )?EBI(?:TD|DT)A"), ("ebit", r"EBIT|operating (?:profit|income)"),
    ("pbt", r"profit before tax(?: \(PBT\))?|PBT"), ("pat", r"profit after tax(?: \(PAT\))?|PAT|net profit|net income|net earnings|bottom ?line"),
    ("cfo", r"(?:net )?cash (?:flows? )?(?:from|provided by|generated from) operati(?:ons|ng activities)|operating cash flows?"),
    ("revenue", r"revenues? from operations|(?:net )?operating revenues?|total revenues?|revenues?|net sales|sales|turnover|top ?line"),
]
_CASED = {"PAT", "PBT", "EBIT", "EBITDA", "EBIDTA", "ROCE", "ROE"}       # written in capitals: "pat" is not profit
METRIC = re.compile("|".join(f"(?P<{code}>(?<![\\w-]){pattern}(?![\\w-]))" for code, pattern in METRICS), re.I)
NAMES = {"revenue": "Revenue", "pat": "Net profit", "pbt": "Profit before tax", "ebitda": "EBITDA", "ebit": "Operating profit", "cfo": "Cash from operations",
         "ebitda_margin": "EBITDA margin", "net_margin": "Net margin", "gross_margin": "Gross margin", "ebit_margin": "Operating margin",
         "net_debt_equity": "Net debt to equity", "debt_equity": "Debt to equity", "roce": "Return on capital employed", "roe": "Return on equity",
         "current_ratio": "Current ratio", "interest_cover": "Interest cover"}
MONEY = ("revenue", "pat", "pbt", "ebitda", "ebit", "cfo")
MARGIN_OF = {"ebitda": "ebitda_margin", "pat": "net_margin", "ebit": "ebit_margin"}
LEVELS = ("ebitda_margin", "net_margin", "gross_margin", "ebit_margin", "roce", "roe")                 # stated as a percentage
TIMES = ("net_debt_equity", "debt_equity", "current_ratio", "interest_cover")                             # stated as a multiple

UP = (r"gr[eo]w(?:th|n|s|ing)?|increas(?:e|ed|es|ing)|rose|risen|ris(?:e|ing)|up|higher|jump(?:ed|ing)?|surg(?:e|ed|ing)|soar(?:ed|ing)?|skyrocket(?:ed|ing)?"
      r"|improv(?:ed|ing|ement)|expan(?:ded|ding|sion)|gain(?:ed|ing)?|climb(?:ed|ing)?")
DOWN = r"declin(?:e|ed|ing)|decreas(?:e|ed|es|ing)|fell|fall(?:en|ing)?|down|lower|drop(?:ped|ping)?|contract(?:ed|ing|ion)|de-?growth|reduc(?:ed|ing|tion)|shr[au]nk|slip(?:ped|ping)?|slid"
MOVE = re.compile(rf"\b(?:(?P<up>{UP})|(?P<down>{DOWN}))\b", re.I)
YOY = re.compile(r"\by-?o-?y\b|\byear[- ]on[- ]year\b|\byear[- ]over[- ]year\b|\bover (?:the )?(?:previous|last|prior) year\b", re.I)

# The word just before a metric. Anything else there ("iPhone net sales", "segment revenue") names a part of the company or is not the metric at all.
BEFORE_OK = set("our the total consolidated overall group its with a an and achieved reported recorded delivered posted registered clocked annual net gross operating operational "
                "higher lower record highest strong robust healthy year full-year while whereas this that both also company company's company’s their reflecting representing impressive".split())
GREW_IN = re.compile(rf"\b(?:{UP}|{DOWN})\s+in\s+(?:our |its |the |total |consolidated |overall )*$", re.I)       # "a 60% growth in revenue"
# Words that may be capitalised before a metric without naming a part of the business: the company itself, the terms of the accounts, dates.
OK_CAPS = set("FY PAT PBT EBITDA EBIDTA EBIT ROCE ROE YoY Y-o-Y YOY Mn Cr Crore Crores Million Billion INR USD Rs Company Company’s Company's Group Group’s Group's Board Financial Fiscal Year Profit "
              "After Tax Before Revenue Revenues Total Net Operating Operational Operations Income Sales Statement Report Annual We Our Your The Management Directors Cash Flows Flow "
              "Activities Results Performance Highlights Overview Review Consolidated Standalone During In For On This These It Its As At With From And Margin Margins Earnings Interest "
              "Depreciation Amortisation Amortization Turnover Return Capital Employed Equity Debt Debt-to-Equity Ratio Worth "
              "January February March April May June July August September October November December".split())
PART_AFTER = re.compile(r"^\s+(?:from|of|in|for)\s+(?:the |our )?(?!operations\b|Rs\b|INR\b|USD\b|US\$|FY|Fiscal\b|Company\b|Group\b)[A-Z]")
NOT_METRIC_AFTER = re.compile(r"^\s+(?:volumes?|expenditures?|expenses?|recognition|recogni[sz]ed|mix|streams?|model|base|growth rates?|per|teams?|force|offices?|channels?|taxes|tax)\b", re.I)
PART_OF = re.compile(r"\b(?:impacts?|effects?|percentage|share|proportion|portion|majority|part|costs?|components?|driver|drivers)\s+(?:of|on)\s+[^,;]{0,70}$", re.I)   # "the impact of X on revenue"
CAUSE = re.compile(r"\b(?:driven by|due to|on account of|owing to|led by|because of|attributable to|as a result of|supported by|aided by|backed by|offset by|impact of|helped by|thanks to)\b", re.I)
# A comma, then a new subject with its own verb: the numbers after it belong to that subject.
NEW_CLAUSE = re.compile(r"[,;]\s+(?:and\s+|while\s+|whereas\s+|but\s+)?(?:(?:our|the|its|their)\s+)?(?!\w+ing\b)[\w&’'()/-]+(?:\s+(?!\w+ing\b)[\w&’'()/-]+){0,3}?\s+"
                        r"(?:was|were|is|are|stood|dropped|grew|rose|fell|increased|decreased|declined|improved|came|remained|reached|amounted)\b", re.I)

CUR = r"(?:₹|Rs\.?|INR|`|US\$|\$|USD)"
UNIT = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "million": 1e6, "millions": 1e6, "mn": 1e6, "billion": 1e9, "billions": 1e9, "bn": 1e9,
        "trillion": 1e12, "thousand": 1e3}
NUMBER = re.compile(
    rf"(?P<cur>{CUR})?\s?(?P<n>\d[\d,]*(?:\.\d+)?)\s?(?:(?P<pct>%|per ?cent\b)|(?P<bps>bps\b|basis points\b)|(?P<x>x\b|times\b)|(?P<unit>{'|'.join(sorted(UNIT, key=len, reverse=True))})\b\.?)", re.I)
FY = re.compile(r"\b(?:FY|fiscal(?: year)?)\s*'?(\d{4}|\d{2})(?:\s?[-–/]\s?(\d{2,4}))?|\b(20\d\d)\s?[-–]\s?(\d{2})\b", re.I)

SOFT = r"(?:approximately |about |nearly |around |over |almost )?"
ADJ = r"(?:an? )?(?:[a-z-]+ ){0,2}"                         # "a healthy", "an impressive"
LEVEL_LEAD = re.compile(rf"\b(?:of|was|were|is|are|at|to|reached|reaching|touched|touching|crossed|crossing|totall?ed|totall?ing)\s+{ADJ}$", re.I)
CHANGE_LEAD = re.compile(rf"\b(?:(?:increase|decrease|decline|rise|growth|reduction|drop|fall|gain|improvement)\s+of|(?:increased|decreased|declined|rose|fell|grew|dropped|reduced|improved|up|down|higher|lower)(?:\s+by)?)\s+{SOFT}$", re.I)
BEFORE_LEAD = re.compile(rf"\b(?:compared (?:to|with)|as against|against|versus|vs\.?|from)\s+{ADJ}$", re.I)
YEAR_AFTER = re.compile(r"^\s*(?:in|for|during)\s+(?:the\s+)?(?:(?P<prev>previous|last|prior|preceding|earlier)\s+(?:financial\s+|fiscal\s+)?year|(?:financial year|fiscal(?: year)?|FY)?\s*'?(?P<y>\d{4}(?:\s?[-–]\s?\d{2})?|\d{2})\b)", re.I)
FOR_PART = re.compile(r"^\s*(?:,\s*respectively,?)?\s+for\s+(?!FY|Fiscal\b)(?:the\s+|our\s+)?[A-Z]")


def years_in(text: str) -> set[int]:
    """The fiscal years a piece of text names, by the year they end in: FY 2023-24, FY24, fiscal 2024 and 2023-24 are all 2024."""
    out = set()
    for m in FY.finditer(text):
        first, second = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        start = int(first) if len(first) == 4 else 2000 + int(first)
        if second:
            end = int(second) if len(second) == 4 else (start // 100) * 100 + int(second)
            out.add(end if end >= start else end + 100)
        else:
            out.add(start)
    return out


# Where the sentence proper starts, when a heading has been glued to its front: "Chairman's Message We achieved…"
OPENING = re.compile(r"\b(?:We|Our|Your Company|The Company|The Group|During|In FY|In fiscal|For the year|Furthermore|Notably|Overall)\b")


def names_a_part(text: str) -> bool:
    """True when the text before a metric holds a proper noun: a product, a region, a business. The first word of the sentence is capitalised anyway."""
    starts = [m.start() for m in OPENING.finditer(text)]
    words = re.findall(r"[A-Za-z][\w’'&/-]*", text[starts[-1]:] if starts else text)
    return any(w[0].isupper() and w not in OK_CAPS for w in words[1:])


@dataclass
class Mention:
    code: str
    start: int
    end: int


def mentions(s: str) -> list[Mention]:
    """The metrics a sentence names about the whole company. One that names a part of it (a product, a region, a business) is left out."""
    out = []
    for m in METRIC.finditer(s):
        code, word = m.lastgroup, m.group(0)
        if word.upper() in _CASED and word not in _CASED:
            continue                                    # "pat" and "roe" in lower case are not the metric
        lead = s[:m.start()]
        # The word right before the metric, if nothing but spaces lies between them: after a comma or a bracket a new clause starts.
        joined = re.search(r"([\w’'-]+)\s+$", lead)
        if joined and joined.group(1).lower() not in BEFORE_OK and not GREW_IN.search(lead):
            continue
        if PART_AFTER.match(s[m.end():]) or NOT_METRIC_AFTER.match(s[m.end():]) or PART_OF.search(lead) or names_a_part(lead):
            continue
        out.append(Mention(code, m.start(), m.end()))
    return out


# ---- Reading the claims out of a sentence ----------------------------------------------------------------------

@dataclass
class Stated:
    kind: str                # growth, amount, change, margin, ratio
    code: str
    value: float             # growth and margins as fractions, amounts in single rupees or dollars, ratios as they are
    said: str
    decimals: int
    start: int
    end: int
    year_back: int = 0       # 1 when the number is last year's ("from ₹X to ₹Y")
    step: float = 1.0        # the size of one unit of the last digit stated, for amounts
    unit: float = 1.0        # the unit an amount is stated in, and the word used for it: 1e6 and "Mn"
    word: str = ""


def _subject(ms: list[Mention], s: str, at: int, reach: int = 130) -> Mention | None:
    """The metric a number belongs to: the last one named before it, unless a new clause or a cause comes between them."""
    before = [m for m in ms if m.end <= at and at - m.end <= reach]
    if not before:
        return None
    subject = max(before, key=lambda m: m.end)
    between = s[subject.end:at]
    return None if CAUSE.search(between) or NEW_CLAUSE.search(between) else subject


def read(s: str, latest: int | None = None) -> list[Stated]:
    ms = mentions(s)
    if not ms:
        return []
    out = []
    for m in NUMBER.finditer(s):
        raw = m.group("n")
        n = float(raw.replace(",", ""))
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        said = re.sub(r"([₹$])\s+(?=\d)", r"\1", re.sub(r"\s+", " ", m.group(0)).strip().replace("`", "₹")).rstrip(".")       # "` 1,833 Mn" in a PDF is "₹1,833 Mn"
        at = m.start("cur") if m.group("cur") else m.start("n")       # where the number itself starts, past any space before it
        lead, after = s[:at], s[m.end():m.end() + 60]
        if FOR_PART.match(after):
            continue                                    # "…by $165 million for Corporate"
        if m.group("pct"):
            # "a 60% growth in revenue": the metric comes after the number
            ahead = re.match(rf"\s*(?:y-?o-?y |year[- ]on[- ]year )?(?P<w>{UP}|{DOWN})\s+in\s+(?:our |its |the |total |consolidated |overall )*", after, re.I)
            target = next((x for x in ms if ahead and x.start == m.end() + ahead.end()), None)
            if target and target.code in MONEY:
                out.append(Stated("growth", target.code, (-1 if re.fullmatch(DOWN, ahead.group("w"), re.I) else 1) * n / 100, said, decimals, at, m.end()))
                continue
            subject = _subject(ms, s, at)
            if not subject or re.match(r"\s*of\s+(?:our |the |total |its )?(?:revenues?|sales|turnover|income|total)", after, re.I):
                continue                                # "60% of revenue came from…" is a share, not a claim about the year
            between = s[subject.end:at]
            stated_level = LEVEL_LEAD.search(lead) is not None and not CHANGE_LEAD.search(lead)
            if subject.code in LEVELS:
                if stated_level or not MOVE.search(between):
                    out.append(Stated("margin" if "margin" in subject.code else "ratio", subject.code, n / 100, said, decimals, at, m.end()))
            elif subject.code in MARGIN_OF and re.search(r"\bmargins?\b[^,;]{0,25}$", between, re.I):
                out.append(Stated("margin", MARGIN_OF[subject.code], n / 100, said, decimals, at, m.end()))
            elif subject.code in MONEY:
                moves = list(MOVE.finditer(between)) or list(MOVE.finditer(after[:30]))
                if not moves and not YOY.search(after[:40]) and not YOY.search(between[-40:]):
                    continue                            # a percentage with nothing to say it is growth
                down = bool(moves) and moves[-1].group("down") is not None
                out.append(Stated("growth", subject.code, (-1 if down else 1) * n / 100, said, decimals, at, m.end()))
        elif m.group("x"):
            subject = _subject(ms, s, at)
            if subject and subject.code in TIMES and LEVEL_LEAD.search(lead):
                out.append(Stated("ratio", subject.code, n, said, decimals, at, m.end()))
        elif m.group("unit"):
            subject = _subject(ms, s, at)
            if not subject or subject.code not in MONEY:
                continue
            unit = UNIT[m.group("unit").lower()]
            back = 0
            when = YEAR_AFTER.match(after)
            if when and latest:
                year = latest - 1 if when.group("prev") else next(iter(years_in("FY" + when.group("y"))), None) if not re.fullmatch(r"20\d\d", when.group("y")) else int(when.group("y"))
                if year not in (latest, latest - 1):
                    continue                            # an amount for a year that is not being checked
                back = latest - year
            if CHANGE_LEAD.search(lead):
                kind = "change"
            elif BEFORE_LEAD.search(lead):
                kind, back = "amount", back or 1
            elif LEVEL_LEAD.search(lead):
                kind = "amount"
            else:
                continue                                # "sales include $7.7 billion of…": a part, not the total
            whole = raw.replace(",", "")
            zeros = len(whole) - len(whole.rstrip("0")) if not decimals and len(whole) > 1 else 0      # "1,800" is stated to the hundred
            out.append(Stated(kind, subject.code, n * unit, said, decimals, at, m.end(), back, unit * 10 ** (zeros - decimals), unit, m.group("unit")))
    return out


# ---- Holding a claim against the accounts ------------------------------------------------------------------------

def candidates(code: str, v: Values) -> list[tuple[str, float]]:
    """The figures a metric could mean, the plain reading first. Reports differ on whether other income counts."""
    def val(d) -> float | None:
        return d.value

    got: list[tuple[str, float | None]] = []
    if code == "revenue":
        got = [("revenue from operations", v.get("revenue")), ("total income, which includes other income", v.get("total_income"))]
    elif code == "pat":
        got = [("net profit", v.get("pat")), ("profit attributable to the owners", v.get("pat_owners"))]
    elif code == "pbt":
        got = [("profit before tax", v.get("pbt")), ("profit before tax and exceptional items", v.get("pbt_before_exceptional"))]
    elif code == "ebitda":
        e, t, dep = val(bridge.ebitda(v)), val(bridge.ebit_total(v)), v.get("depreciation")
        got = [("EBITDA from operations", e), ("EBITDA including other income", t + dep if t is not None and dep is not None else None)]
    elif code == "ebit":
        got = [("operating profit", val(bridge.ebit(v))), ("operating profit including other income", val(bridge.ebit_total(v)))]
    elif code == "cfo":
        got = [("cash from operations", v.get("cfo"))]
    return [(label, x) for label, x in got if x is not None]


FIGURE = {"revenue": "revenue", "pat": "pat", "pbt": "pbt", "ebitda": "ebitda", "ebit": "ebit", "cfo": "cfo"}


class Checker:
    def __init__(self, data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], currency: str | None, other: Mapping[int, Values] | None = None, other_name: str | None = None,
                 other_ratios: Mapping[str, Mapping[int, Result]] | None = None):
        """`other` and `other_ratios` are the other set of accounts (standalone when the consolidated ones are on screen). The board's report
        often speaks of that set without saying so, so a statement that does not fit the accounts on screen is tried against it before
        it is called a mismatch, whatever kind of statement it is: an amount, a change, a growth rate, a margin or a ratio."""
        self.data, self.ratios, self.cur, self.other, self.other_name = data, ratios, currency, other or {}, other_name
        self.other_ratios = other_ratios or {}
        self.t = max(data)

    @property
    def aside(self) -> str:
        return f"The {self.other_name} accounts are not the ones on screen."

    def m(self, v: float) -> str:
        return money(v, self.cur)

    def fig(self, code: str, year: int, elsewhere: bool = False) -> list[Num]:
        """One figure of the working. Taken from the other set of accounts it says so, and opens nothing: the screen shows this set."""
        name = BY_CODE[code].name if code in BY_CODE else bridge.NAMES.get(code, code)
        values = (self.other if elsewhere else self.data).get(year)
        v = None if values is None else values.get(code) if code in BY_CODE else getattr(bridge, code)(values).value
        if v is None:
            return []
        return [Num(f"{name}, FY{year} ({self.other_name} accounts)", v, "money")] if elsewhere else [Num(f"{name}, FY{year}", v, "money", code=code, kind="figure", year=year)]

    def also(self, label: str, plain: bool, year: int) -> list[Num]:
        """The line that a reading other than the plain one adds in, so the reader can do the sum."""
        return self.fig("other_income", year) if not plain and "other income" in label else []

    def best(self, options: list[tuple[str, float]], stated: float, grade) -> tuple[str, float, bool, str]:
        """The reading that fits what was stated best, whether it is the plain one, and how well it fits.

        `grade` gives supported, close or differs for one reading. When no reading fits, the plain one is shown: a far-off reading explains nothing.
        """
        graded = [(("supported", "close", "differs").index(grade(x)), abs(x - stated), i) for i, (_, x) in enumerate(options)]
        rank, _, i = min(graded)
        if rank == 2:
            i = 0
        return options[i][0], options[i][1], i == 0, ("supported", "close", "differs")[rank]

    def growth(self, c: Claim, st: Stated) -> None:
        year = self.t
        if year - 1 not in self.data:
            c.note = f"There is no FY{year - 1} figure on file to measure growth from."
            return
        def growths(data: Mapping[int, Values]) -> list[tuple[str, float]]:
            now, was = dict(candidates(st.code, data.get(year, {}))), dict(candidates(st.code, data.get(year - 1, {})))
            return [(label, now[label] / was[label] - 1) for label in now if label in was and was[label] > 0]

        options = growths(self.data)
        if not options:
            c.note = f"{NAMES[st.code]} is not on file for both years, or last year's was not positive."
            return
        slack = 0.5 * 10 ** -st.decimals + 0.2            # room for rounding to the digits stated
        if st.value < 0 and not c.said.startswith("−"):
            c.said = "−" + c.said                          # "declined 12%" is shown as −12%, the way the accounts' figure is

        def grade(actual: float) -> str:
            gap = abs(actual - st.value) * 100
            return "supported" if gap <= slack else "close" if (actual >= 0) == (st.value >= 0) and gap <= max(3.0, 0.15 * abs(st.value) * 100) else "differs"

        def shown(x: float) -> str:
            return f"{'−' if x < 0 else ''}{abs(x) * 100:.1f}%"

        label, actual, plain, c.status = self.best(options, st.value, grade)
        c.found = shown(actual)
        c.numbers = self.fig(FIGURE[st.code], year) + self.fig(FIGURE[st.code], year - 1) + self.also(label, plain, year) + self.also(label, plain, year - 1)
        using = "" if plain else f" (taking {label})"
        c.note = {"supported": f"The accounts give {c.found}{using}.", "close": f"The accounts give {c.found}{using}: near, but not the figure stated.",
                  "differs": f"The accounts give {c.found}, not {'−' if st.value < 0 else ''}{abs(st.value) * 100:.{st.decimals}f}%."}[c.status]
        if c.status != "supported" and (there := growths(self.other)):
            label, near, plain, fit = self.best(there, st.value, grade)
            if fit == "supported" or (fit == "close" and abs(near - st.value) < abs(actual - st.value)):
                taking = "" if plain else f" (taking {label})"
                c.status, c.found = fit, shown(near)
                c.numbers = self.fig(FIGURE[st.code], year, True) + self.fig(FIGURE[st.code], year - 1, True)
                c.note = (f"This is the growth in the {self.other_name} accounts{taking}. " if fit == "supported"
                          else f"This looks like the growth in the {self.other_name} accounts{taking}, which is {c.found}: near, but not the figure stated. ") + self.aside

    def amount(self, c: Claim, st: Stated) -> None:
        year = self.t - st.year_back
        if year not in self.data:
            c.note = f"There are no FY{year} figures on file."
            return
        options = candidates(st.code, self.data[year])
        if not options:
            c.note = f"{NAMES[st.code]} cannot be worked out from the FY{year} figures on file."
            return
        change = st.kind == "change"
        moved: dict[str, float] = {}             # each reading's change with its sign: the report states the size, "increased by ₹132 crore"

        def changes(data: Mapping[int, Values]) -> list[tuple[str, float]]:
            was = dict(candidates(st.code, data.get(year - 1, {})))
            return [(label, x - was[label]) for label, x in candidates(st.code, data.get(year, {})) if label in was]

        if change:
            moved = dict(changes(self.data))
            if not moved:
                c.note = f"There is no FY{year - 1} figure on file to measure the change from."
                return
            options = [(label, abs(x)) for label, x in moved.items()]
        label, actual, plain, fit = self.best(options, st.value, lambda x: "supported" if abs(x - st.value) <= 0.6 * st.step else "close" if abs(x - st.value) <= 0.05 * abs(x) else "differs")
        gap = abs(actual - st.value)

        def u(x: float) -> str:         # in the unit the report used, so the two numbers can be read side by side
            return f"{sign(self.cur)}{x / st.unit:,.{st.decimals}f} {st.word}"

        fell = change and moved[label] < 0
        c.numbers = self.fig(FIGURE[st.code], year) + (self.fig(FIGURE[st.code], year - 1) if change else []) + (self.also(label, plain, year) if fit != "differs" else [])
        what = ("a fall of " if fell else "a rise of ") if change else ""
        c.found = f"a fall of {u(actual)}" if fell else u(actual)       # the report states the size of a change; a fall in the accounts is said as one
        using = "" if plain else f" (taking {label})"
        if fit == "supported":
            c.status, c.note = "supported", f"The accounts give {what}{u(actual)} for FY{year}{using}."
            return
        # The board's report often speaks of the other set of accounts without saying so ("Your Company achieved…").
        elsewhere = [(lb, abs(x)) for lb, x in changes(self.other)] if change else candidates(st.code, self.other.get(year, {}))
        there, near = min(elsewhere, key=lambda o: abs(o[1] - st.value), default=(None, None))
        taking = f" (taking {there})" if elsewhere and there != elsewhere[0][0] else ""
        thing = "change" if change else "figure"
        from_there = self.fig(FIGURE[st.code], year, True) + (self.fig(FIGURE[st.code], year - 1, True) if change else [])
        if near is not None and abs(near - st.value) <= 0.6 * st.step:
            c.status, c.found, c.numbers = "supported", u(near), from_there
            c.note = f"This is the {self.other_name} {thing} for FY{year}{taking}. {self.aside}"
        elif near is not None and abs(near - st.value) < gap and abs(near - st.value) <= 0.05 * abs(near):
            c.status, c.found, c.numbers = "close", u(near), from_there
            c.note = f"This looks like the {self.other_name} {thing} for FY{year}{taking}, which is {u(near)}: near, but not the figure stated. {self.aside}"
        elif fit == "close":
            c.status, c.note = "close", f"The accounts give {what}{u(actual)} for FY{year}{using}: near, but not the figure stated."
        else:
            c.status, c.note = "differs", f"The accounts give {what}{u(actual)} for FY{year}."

    def level(self, c: Claim, st: Stated) -> None:
        year = self.t

        def levels(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]]) -> list[tuple[str, float]]:
            v = data.get(year, {})
            if st.code in ("ebitda_margin", "net_margin", "ebit_margin") and v.get("revenue"):
                base = {"ebitda_margin": "ebitda", "net_margin": "pat", "ebit_margin": "ebit"}[st.code]
                return [(label, x / v["revenue"]) for label, x in candidates(base, v)]
            r = ratios.get(st.code, {}).get(year)
            return [(BY_RATIO[st.code].name.lower(), r.value)] if r is not None and r.value is not None else []

        options = levels(self.data, self.ratios)
        if not options:
            reason = self.ratios[st.code][year].na_reason if st.code in self.ratios and year in self.ratios[st.code] else None
            c.note = f"{NAMES[st.code]} cannot be worked out: {reason}." if reason else f"{NAMES[st.code]} cannot be worked out from the figures on file."
            return
        pct = st.kind != "ratio" or st.code in LEVELS
        slack = 0.5 * 10 ** -st.decimals + (0.1 if pct else 0.02)

        def grade(actual: float) -> str:
            gap = abs(actual - st.value) * (100 if pct else 1)
            return "supported" if gap <= slack else "close" if gap <= (1.5 if pct else 0.25) else "differs"

        def shown(x: float) -> str:
            return f"{'−' if x < 0 else ''}{abs(x) * 100:.1f}%" if pct else f"{'−' if x < 0 else ''}{abs(x):.2f}×"

        label, actual, plain, c.status = self.best(options, st.value, grade)
        c.found = shown(actual)
        c.numbers = [Num(f"{BY_RATIO[st.code].name}, FY{year}", self.ratios[st.code][year].value, BY_RATIO[st.code].unit, code=st.code, kind="ratio", year=year)] if st.code in self.ratios and year in self.ratios[st.code] else []
        c.numbers += self.also(label, plain, year) + (self.fig("revenue", year) if not plain and "other income" in label else [])
        using = "" if plain else f" (taking {label})"
        loose = st.code in ("roce", "roe", "net_debt_equity", "debt_equity", "interest_cover", "current_ratio")
        method = " Companies work this ratio out in different ways, so a gap can be a difference of method." if loose else ""
        c.note = {"supported": f"The accounts give {c.found}{using}.", "close": f"The accounts give {c.found}{using}: near, but not the figure stated.{method}",
                  "differs": f"The accounts give {c.found}.{method}"}[c.status]
        if c.status != "supported" and (there := levels(self.other, self.other_ratios)):
            label, near, plain, fit = self.best(there, st.value, grade)
            if fit == "supported" or (fit == "close" and abs(near - st.value) < abs(actual - st.value)):
                taking = "" if plain else f" (taking {label})"
                c.status, c.found = fit, shown(near)
                c.numbers = [Num(f"{BY_RATIO[st.code].name}, FY{year} ({self.other_name} accounts)", near, BY_RATIO[st.code].unit)]
                c.note = (f"This is the {self.other_name} figure for FY{year}{taking}. " if fit == "supported"
                          else f"This looks like the {self.other_name} figure for FY{year}{taking}, which is {c.found}: near, but not the figure stated. ") + self.aside

    def check(self, c: Claim, st: Stated) -> Claim:
        {"growth": self.growth, "amount": self.amount, "change": self.amount, "margin": self.level, "ratio": self.level}[st.kind](c, st)
        return c


# ---- Statements without a number ------------------------------------------------------------------------------------

_RECORD = r"(?:highest[- ]ever|all[- ]time[- ]high|(?<!we )(?<!to )(?<!and )(?<!will )record(?:[- ]high)?)\s+(?:annual |ever |consolidated |total |operating |yearly )?"
STATES = [
    ("debt_free", "Debt", re.compile(r"\b(?:debt[- ]free|zero[- ]debt|free of debt)\b", re.I)),
    ("net_cash", "Net cash", re.compile(r"\bnet[- ]cash (?:positive|company|surplus)\b|\bnet cash[- ]positive\b", re.I)),
    ("record_revenue", "Revenue", re.compile(rf"\b{_RECORD}(?:revenues?|sales|turnover|top ?line)\b|\b(?:revenues?|sales|turnover)\b[^.;,]{{0,25}}\b(?:highest[- ]ever|all[- ]time[- ]high)\b", re.I)),
    ("record_profit", "Net profit", re.compile(rf"\b{_RECORD}(?:net )?(?:profits?(?: after tax)?|PAT|net income|earnings)\b|\b(?:profits?(?: after tax)?|PAT|net income)\b[^.;,]{{0,25}}\b(?:highest[- ]ever|all[- ]time[- ]high)\b", re.I)),
    ("strong_cash", "Cash from operations", re.compile(r"\b(?:strong|robust|healthy|solid)\s+(?:operating cash flows?|cash flows? from operations|cash generation|cash flows?)\b(?!\s+(?:monitoring|management|system|planning|forecast|statement))", re.I)),
]
_DENIED = re.compile(r"\b(?:not|never|no longer|aim|aims|plan|plans|become|becoming|towards|goal|target|will|would|expect)\b[^.;]{0,40}$", re.I)


def state(ch: Checker, code: str, c: Claim) -> None:
    t, v = ch.t, ch.data[ch.t]
    if code in ("debt_free", "net_cash"):
        debt, net = bridge.total_debt(v).value, bridge.net_debt(v).value
        if debt is None or net is None:
            c.note = "Debt cannot be worked out from the figures on file."
            return
        c.numbers = ch.fig("total_debt", t) + ch.fig("net_debt", t)
        if code == "debt_free":
            c.found = "no debt" if debt <= 0 else f"debt of {ch.m(debt)}"
            c.status, c.note = (("supported", "The balance sheet shows no borrowings or lease liabilities.") if debt <= 0
                                else ("close", f"The balance sheet shows debt of {ch.m(debt)}, but cash and investments are larger: net of them the company has no debt.") if net <= 0
                                else ("differs", f"The balance sheet shows debt of {ch.m(debt)}, and {ch.m(net)} of it is left after taking away cash and investments."))
        else:
            c.found = f"net cash of {ch.m(-net)}" if net < 0 else f"net debt of {ch.m(net)}"
            c.status, c.note = ("supported", f"Cash and investments are {ch.m(-net)} more than debt.") if net < 0 else ("differs", f"Debt is {ch.m(net)} more than cash and investments.")
    elif code in ("record_revenue", "record_profit"):
        item = "revenue" if code == "record_revenue" else "pat"
        series = {y: d[item] for y, d in ch.data.items() if item in d}
        if t not in series or len(series) < 2:
            c.note = "It takes at least two years of figures to say whether a year is the highest."
            return
        top = max(series, key=series.get)
        c.numbers = [n for y in sorted(series, reverse=True)[:3] for n in ch.fig(item, y)]
        c.found = f"highest of the {len(series)} years on file" if top == t else f"FY{top} was higher"
        c.status, c.note = (("supported", f"FY{t} is the highest of the {len(series)} years on file. Earlier years are not on file, so “ever” cannot be checked.") if top == t
                            else ("differs", f"FY{top} was higher: {ch.m(series[top])} against {ch.m(series[t])} in FY{t}."))
    elif code == "strong_cash":
        cfo, pat = v.get("cfo"), v.get("pat")
        if cfo is None or pat is None or pat <= 0:
            c.note = "This needs cash from operations and a profit for the year."
            return
        share = cfo / pat
        c.numbers = ch.fig("cfo", t) + ch.fig("pat", t)
        c.found = f"{share * 100:.0f}% of net profit" if cfo >= 0 else "cash was used"
        c.status, c.note = (("supported", f"Cash from operations was {ch.m(cfo)}, {share * 100:.0f}% of net profit.") if share >= 0.8
                            else ("close", f"Cash from operations was {ch.m(cfo)}, {share * 100:.0f}% of net profit: positive, but well short of the profit.") if share >= 0.5
                            else ("differs", f"Cash from operations was {ch.m(cfo)}, only {share * 100:.0f}% of net profit." if cfo >= 0 else f"Operations used {ch.m(-cfo)} of cash in the year."))


# ---- The whole check ---------------------------------------------------------------------------------------------------

def mark(s: str, start: int, end: int) -> str:
    return s[:start] + "[[" + s[start:end] + "]]" + s[end:]


def find_claims(pages: Pages, data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], currency: str | None, scope: str | None = None,
                other: Mapping[int, Values] | None = None, other_name: str | None = None, accounts_from: Mapping[int, int] | None = None,
                other_ratios: Mapping[str, Mapping[int, Result]] | None = None) -> list[Claim]:
    """Every checkable statement in the narrative pages, each one once, the ones that do not match first."""
    if not data or not pages:
        return []
    ch = Checker(data, ratios, currency, other, other_name, other_ratios)
    found: dict[tuple, Claim] = {}

    def rupee(quote: str) -> str:
        # Many Indian reports print the rupee sign in a font whose text comes out as a backtick.
        return re.sub(r"`(?=\s?[\d\[])", "₹", quote) if currency == "INR" else quote

    def keep(c: Claim) -> None:
        first = found.get(c.key)
        if first is None:
            found[c.key] = c
        elif c.page != first.page and c.page not in first.also_on:
            first.also_on.append(c.page)

    for doc, page, text in narrative(pages, accounts_from):
        for s in sentences(text):
            named = {w.lower() for w in SCOPE.findall(s)}
            if SKIP.search(s) or len(named) > 1 or (named and scope and scope not in named):
                continue                                   # about a part, a forecast, the market, or the other set of accounts
            years = years_in(s)
            if years and ch.t not in years:
                continue                                   # about another year
            for st in read(s, ch.t):
                c = Claim(doc, page, rupee(mark(s, st.start, st.end)), st.kind, NAMES[st.code], st.said, key=(st.kind, st.code, round(st.value, 6), st.year_back))
                keep(ch.check(c, st))
            for code, metric, pattern in STATES:
                m = pattern.search(s)
                if m and not _DENIED.search(s[:m.start()]) and not names_a_part(s[:m.start()]):
                    c = Claim(doc, page, rupee(mark(s, m.start(), m.end())), "state", metric, m.group(0), key=("state", code))
                    state(ch, code, c)
                    keep(c)
    return sorted(found.values(), key=lambda c: (STATUS.index(c.status), c.page))


def tally(claims: list[Claim]) -> dict[str, int]:
    return {s: sum(c.status == s for c in claims) for s in ("supported", "close", "differs", "unchecked")}


def headline(claims: list[Claim]) -> str:
    n = tally(claims)
    if not claims:
        return "No statement with a number that can be held against the accounts was found in the report's narrative pages."
    parts = [f"{n['supported']} match the accounts" if n["supported"] != 1 else "1 matches the accounts"] if n["supported"] else []
    parts += [f"{n['close']} {'is' if n['close'] == 1 else 'are'} close but not exact"] if n["close"] else []
    parts += [f"{n['differs']} {'does' if n['differs'] == 1 else 'do'} not match"] if n["differs"] else []
    parts += [f"{n['unchecked']} could not be checked"] if n["unchecked"] else []
    total = len(claims)
    return f"{total} statement{'' if total == 1 else 's'} by management {'was' if total == 1 else 'were'} held against the accounts: " + ", ".join(parts) + "."


__all__ = ["Claim", "find_claims", "headline", "tally", "narrative", "sentences", "read", "years_in", "mentions", "sign"]
