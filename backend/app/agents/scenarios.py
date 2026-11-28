"""A what-if question in words, read into levers by rules.

"what if revenue drops 15%, or raw material costs go up 5 points, or they borrow another 500 crore at 9%?" is three scenarios.
What the rules cannot turn into a lever is handed back as it was said, so the answer can say plainly that it was not modelled.
"""
import re
from dataclasses import dataclass, field

NUM = r"\d+(?:,\d{2,3})*(?:\.\d+)?"
UP = re.compile(r"\b(?:rise[sn]?|rose|rising|go(?:es|ing)? up|went up|increase[sd]?|increasing|grow[sn]?|grew|growing|jump(?:s|ed)?|climb(?:s|ed)?|surge[sd]?|spike[sd]?|up|higher|more|gain(?:s|ed)?"
                r"|expand(?:s|ed)?|raise[sd]?|hike[sd]?|add(?:s|ed)?|extra|another|additional|longer|later|slower|doubles?|doubled|triples?|tripled|dearer|costlier)\b")
DOWN = re.compile(r"\b(?:fall[s]?|fell|fallen|falling|drop(?:s|ped)?|decline[sd]?|declining|decrease[sd]?|go(?:es|ing)? down|went down|shrink[s]?|shrank|down|lower|less|cut[s]?|slump(?:s|ed)?"
                  r"|crash(?:es|ed)?|reduce[sd]?|slash(?:es|ed)?|halve[sd]?|half|sooner|earlier|faster|quicker|shorter|dip(?:s|ped)?|weaken(?:s|ed)?|eases?|eased|cheaper)\b")
MONEY_UNIT = {"crore": 1e7, "crores": 1e7, "cr": 1e7, "lakh": 1e5, "lakhs": 1e5, "million": 1e6, "mn": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9, "thousand": 1e3}
AMOUNT = re.compile(rf"(?P<at>\bat\s+|@\s*)?(?P<cur>₹|rs\.?|inr|\$|usd)?\s*(?P<n>{NUM})\s*(?P<unit>%|percentage points?|points?|pp\b|bps\b|basis points?|days?\b|crores?\b|cr\b|lakhs?\b|million\b|mn\b|billion\b|bn\b|thousand\b)?")
WORD_PCT = [(re.compile(r"\b(?:doubles?|doubled|twice)\b"), 100.0), (re.compile(r"\b(?:triples?|tripled)\b"), 200.0), (re.compile(r"\b(?:halve[sd]?|(?:by |in )?half)\b"), 50.0),
            (re.compile(r"\ba third\b"), 100 / 3), (re.compile(r"\ba quarter\b"), 25.0), (re.compile(r"\ba tenth\b"), 10.0), (re.compile(r"\ba fifth\b"), 20.0)]
# What a part of the question is about. The first family that matches a stretch of text takes it: "interest rates" is not about "rates of tax", "raw material costs" not about costs in general.
FAMILIES = [
    ("dso", r"receivable days|debtor days|collection (?:period|days)|days sales outstanding|\bdso\b|customers?(?: are)? (?:pay|pays|paying|take|takes|taking)|receivables|debtors"),
    ("dio", r"inventory days|stock days|days of (?:stock|inventory)|\bdio\b|inventor(?:y|ies)|stock is held|\bstocks?\b(?! price)"),
    ("dpo", r"payable days|creditor days|\bdpo\b|suppliers?|payables|creditors"),
    ("interest", r"interest rates?|borrowing costs?|cost of (?:debt|borrowing)|interest costs?|\brepo\b|\brates\b"),
    ("tax", r"tax rates?|\btax(?:es)?\b"),
    ("capex", r"capex|capital expenditure|capital spending|spending on (?:plant|machinery|equipment)|investment in (?:plant|capacity)"),
    ("employee", r"employee (?:costs?|expenses?)|wages?|salar(?:y|ies)|wage bill|staff costs?|payroll"),
    ("rnd", r"r&d|research"),
    ("sga", r"sg&a|selling costs?|admin\w* costs?"),
    ("part", r"power(?: costs?)?|fuel|freight|\brent\b|marketing|advertising|electricity"),      # parts of a line the statements do not print on their own
    ("other", r"other expenses|overheads?"),
    ("cost", r"raw materials?|materials?(?: costs?| prices?)?|input (?:costs?|prices?)|cost of goods(?: sold)?|\bcogs\b|cost of sales|commodit(?:y|ies)(?: prices?)?|\bcosts?\b|expenses"),
    ("debt", r"\bdebts?\b|borrowings?|loans?|borrow(?:s|ed|ing)?|repay(?:s|ing)?|pay(?:s|ing)? (?:off|down|back)|prepay|leverage"),
    ("revenue", r"revenues?|sales|turnover|top ?line|demand|volumes?|orders"),
]
TAIL = r"(?:\s+(?:costs?|expenses?|spending|spend|bills?|charges?))?"       # "freight costs" is one thing, not freight and then costs
FAMILY = re.compile("|".join(f"(?P<{k}>(?:{p}){'' if k == 'cost' else TAIL})" for k, p in FAMILIES))
PCT_LEVER = {"revenue": "revenue_pct", "cost": "cost_pct", "employee": "employee_pct", "other": "other_expenses_pct", "sga": "sga_pct", "rnd": "rnd_pct", "capex": "capex_pct", "debt": "debt_pct"}
DAYS_LEVER = {"dso": "dso_days", "dio": "dio_days", "dpo": "dpo_days"}
REPAY = re.compile(r"\b(?:repay(?:s|ing)?|pay(?:s|ing)? (?:off|down|back)|prepay|retire[sd]?|clear(?:s|ed)?)\b")
ALL_DEBT = re.compile(r"\bdebt[- ]free\b|\b(?:repay|repays|pay off|pays off|clear|clears)\b.*\ball\b|\bno debt\b|\ball (?:of )?(?:its|the|their) (?:debt|borrowings|loans)\b")
LEAD = re.compile(r"^(?:(?:and|also|then|now|but|ok|okay|so|plus)\b[\s,]*)*(?:what if|suppose|say|imagine|what happens if|what would happen if|how about if|what about if|what about|how about|if|with)?\b\s*")
RESET = re.compile(r"\b(?:start (?:again|over)|reset|from scratch|clear (?:the |this )?scenario|forget (?:that|the scenario)|go back to (?:the )?(?:real|actual) figures)\b")
HOW_FAR = re.compile(r"\bhow (?:far|much|low|high|long|many)\b(?P<lever>.*?)\b(?:before|until|without)\b(?P<line>.*)")
# What a "how far" question can watch, the more exact names first.
WATCH = [("net_margin", r"net (?:profit )?margin", "pct"), ("ebitda_margin", r"ebitda margin|operating margin|\bmargins?\b", "pct"), ("net_debt_ebitda", r"net debt.{1,4}ebitda", "x"),
         ("interest_cover", r"interest cover(?:age)?|cover(?:s|ing)? (?:its|the) interest", "x"), ("fcf", r"free cash flow|\bfcf\b", "money"),
         ("cfo", r"cash from operations|operating cash flow", "money"), ("debt_equity", r"debt.{1,4}equity|\bd/e\b|gearing", "x"), ("current_ratio", r"current ratio", "x"),
         ("roce", r"\broce\b|return on capital", "pct"), ("ebitda", r"\bebitda\b", "money"), ("pat", r"loss|net profit|\bprofits?\b|break.?even|in the red|\bpat\b", "money")]
ABOVE = re.compile(r"\b(?:above|over|exceeds?|more than|higher than|past|beyond)\b")
SOLVE_LEVER = {"revenue": "revenue_pct", "cost": "cost_pct", "employee": "employee_pct", "other": "other_expenses_pct", "interest": "interest_rate_pp", "debt": "debt_pct",
               "capex": "capex_pct", "dso": "dso_days", "dio": "dio_days", "dpo": "dpo_days"}
CAN_MODEL = "I can model changes to revenue, costs, debt, the interest rate, the tax rate, capital spending and the days customers, stock and suppliers take."
BUILDS_ON = re.compile(r"^(?:and|also|plus|then|now|but|on top|what about|how about)\b|\b(?:also|as well|too|on top of that|in addition|at the same time|together with that)\b")
BARE = re.compile(rf"^(?:(?:and|or|what about|how about|make it|try|now|then|what if|if)\s+)*(?:it (?:is|was|were) )?(?:at |by |with |to )?(?:just |only )?(?P<n>{NUM})\s*(?P<unit>%|points?|days?|bps)?(?:\s+instead)?$")


@dataclass
class Scenario:
    said: str
    changes: dict[str, float] = field(default_factory=dict)


@dataclass
class Parsed:
    scenarios: list[Scenario] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)       # parts that could not be turned into a lever, as they were said
    solve: dict | None = None                              # {lever, row, target, below, unit, side}
    reset: bool = False
    hint: str | None = None                                # what to say when the question was nearly one that can be answered


def tidy(q: str) -> str:
    q = re.sub(r"\s+", " ", q.lower().replace("’", "'").replace("per cent", "%").replace("percent", "%")).strip(" ?!.")
    for long, short in (("research and development", "r&d"), ("selling, general and administrative", "sg&a"), ("selling and administrative", "sg&a"), ("selling and admin", "sg&a"),
                        ("power and fuel", "power costs"), ("plant and equipment", "plant"), ("plant and machinery", "plant")):
        q = q.replace(long, short)
    return q


def number(text: str) -> float:
    return float(text.replace(",", ""))


def direction(part: str) -> int:
    """+1 for up, −1 for down, 0 when the part does not say. The word nearest the end wins: "costs go from high to lower"."""
    up, down = [m.start() for m in UP.finditer(part)], [m.start() for m in DOWN.finditer(part)]
    if not up and not down:
        return -1 if re.search(r"(?:^|\s)[-−]\s?\d", part) else 1 if re.search(r"(?:^|\s)\+\s?\d", part) else 0
    return 1 if (max(up) if up else -1) > (max(down) if down else -1) else -1


def one_part(part: str, subjects: list[str], base_rate: float | None, base_tax: float | None) -> dict[str, float]:
    """The levers one part of a sentence moves. `subjects` are the families it is about."""
    out: dict[str, float] = {}
    amounts = [(m.group("at"), m.group("cur"), number(m.group("n")), (m.group("unit") or "").strip()) for m in AMOUNT.finditer(part)]
    word_pct = next((v for rx, v in WORD_PCT if rx.search(part)), None)
    way = direction(part)
    pct = next((n for at, _, n, u in amounts if u == "%" and not at), word_pct)
    points = next((n for at, _, n, u in amounts if u in ("point", "points", "pp", "percentage point", "percentage points") and not at), None)
    bps = next((n for _, _, n, u in amounts if u in ("bps", "basis point", "basis points")), None)
    days = next((n for _, _, n, u in amounts if u in ("day", "days")), None)
    cash = next((n * MONEY_UNIT.get(u, 1.0) for _, cur, n, u in amounts if u in MONEY_UNIT or (cur and not u)), None)
    at_rate = next((n for at, _, n, u in amounts if at and u in ("%", "")), None)
    bare = next((n for at, cur, n, u in amounts if not u and not at and not cur), None)
    for fam in subjects:
        if fam in DAYS_LEVER:
            d = days if days is not None else bare
            if d is not None and way:
                out[DAYS_LEVER[fam]] = way * d
        elif fam == "interest":
            p = points if points is not None else bps / 100 if bps is not None else pct if pct is not None and word_pct is None else None
            if p is None and word_pct is not None and base_rate is not None:
                p = base_rate * word_pct                    # "rates double": as many points again as today's rate
            if p is not None and way:
                out["interest_rate_pp"] = way * p
        elif fam == "tax":
            to = re.search(rf"\b(?:to|at|of|is|becomes?|be)\s+({NUM})\s*%", part)
            if to:
                out["tax_rate"] = number(to.group(1))
            elif (points if points is not None else pct) is not None and way and base_tax is not None:
                out["tax_rate"] = base_tax * 100 + way * (points if points is not None else pct)
        elif fam == "debt":
            if ALL_DEBT.search(part):
                out["debt_pct"] = -100.0
            elif cash is not None:
                out["debt_abs"] = -cash if REPAY.search(part) or (way < 0 and not re.search(r"\bborrow", part)) else cash
                if at_rate is not None:
                    out["debt_rate"] = at_rate
            elif pct is not None and (way or REPAY.search(part)):
                out["debt_pct"] = (-1 if REPAY.search(part) else way) * pct
                if at_rate is not None:
                    out["debt_rate"] = at_rate
        elif fam == "cost" and points is not None and way:
            out["cost_ratio_pp"] = way * points
        elif fam in PCT_LEVER and pct is not None and way:
            out[PCT_LEVER[fam]] = way * pct
    return out


def families(part: str) -> list[str]:
    return list(dict.fromkeys(m.lastgroup for m in FAMILY.finditer(part)))


def alternatives(body: str) -> list[str]:
    """The cases a question sets side by side: split on "or", and on a list of bare sizes ("falls 10%, 20% or 30%")."""
    out: list[str] = []
    for clause in re.split(r"\s*[,;]?\s+or\s+(?:what if\s+|if\s+)?|\s*;\s*", body):
        clause = LEAD.sub("", clause).strip(" ,.;")
        kept: list[str] = []
        for piece in re.split(r",\s+(?:and\s+)?", clause) if clause else []:
            if kept and BARE.match(piece.strip()):
                out += [", ".join(kept), piece.strip()]
                kept = []
            else:
                kept.append(piece)
        if kept:
            out.append(", ".join(kept))
    return out[:6]


def swap(earlier: str, clause: str) -> str:
    """"…borrow 500 crore at 9%" with "at 12%" gives "…borrow 500 crore at 12%": the new amount takes the place of the one of its own kind."""
    rate = clause.startswith(("at ", "@"))
    for m in AMOUNT.finditer(earlier):
        if bool(m.group("at")) == rate:
            return f"{earlier[:m.start()].rstrip()} {clause} {earlier[m.end():].lstrip()}".strip()
    return clause


def one_scenario(clause: str, base_rate: float | None, base_tax: float | None) -> tuple[dict[str, float], list[str]]:
    """A clause such as "revenue falls 10% and costs rise 5%": its changes, and the parts that gave none."""
    parts = [p.strip() for p in re.split(r",\s+(?:and\s+)?|\s+and\s+(?:also\s+|if\s+)?|\s+while\s+|\s+but\s+|\s+plus\s+", clause) if p.strip()]
    changes, missed, waiting, waiting_text = {}, [], [], []
    for part in parts:
        subjects = families(part)
        has_amount = bool(AMOUNT.search(part)) or any(rx.search(part) for rx, _ in WORD_PCT) or bool(ALL_DEBT.search(part))
        if subjects and not has_amount:                    # "revenue and costs both rise 10%": the first part waits for the amount
            waiting += subjects
            waiting_text.append(part)
            continue
        got = one_part(part, list(dict.fromkeys(waiting + subjects)), base_rate, base_tax)
        if got:
            changes.update(got)
        else:
            missed += [*waiting_text, part]
        waiting, waiting_text = [], []
    return changes, missed + waiting_text


def read(question: str, base_rate: float | None = None, base_tax: float | None = None) -> Parsed:
    q = tidy(question)
    out = Parsed(reset=bool(RESET.search(q)))
    if (m := HOW_FAR.search(q)) is not None:
        fam = next((f for f in families(m.group("lever")) if f in SOLVE_LEVER), None)
        watch = next(((row, unit) for row, rx, unit in WATCH if re.search(rx, m.group("line"))), None)
        if fam and watch:
            row, unit = watch
            line = m.group("line")
            above = bool(ABOVE.search(line))
            found = re.search(rf"(?:below|under|above|over|to|at|past|than|beyond|exceeds?)\s+({NUM})", line)
            if unit != "money" and not found:
                out.hint = "Say where the line is, for example “how far can revenue fall before interest cover drops below 2?”"
                return out
            target = number(found.group(1)) / (100 if unit == "pct" else 1) if found and unit != "money" else 0.0
            out.solve = {"lever": SOLVE_LEVER[fam], "row": row, "target": target, "below": not above, "unit": unit, "side": direction(m.group("lever"))}
            return out
        out.hint = "Ask it as: how far can one thing move (revenue, costs, interest rates, debt) before a measure crosses a line (a loss, interest cover below 2, a margin below 10%)?"
        return out
    body = LEAD.sub("", RESET.sub("", q)).strip(" ,.;")
    if not body:
        return out
    earlier = None
    for clause in alternatives(body):
        if earlier and not families(clause) and BARE.match(clause):        # "revenue rises 10% or 20%": the second takes its words from the first
            clause = swap(earlier, clause)
        earlier = clause
        changes, missed = one_scenario(clause, base_rate, base_tax)
        if changes:
            out.scenarios.append(Scenario(clause, changes))
        out.unknown += missed if changes else [clause]
    return out


def asks_how_far(q: str) -> bool:
    """True for "how far can revenue fall before…": a question about where a line is, with something to move and something to watch."""
    m = HOW_FAR.search(tidy(q))
    return bool(m and any(f in SOLVE_LEVER for f in families(m.group("lever"))) and any(re.search(rx, m.group("line")) for _, rx, _ in WATCH))


def continues(q: str) -> bool:
    """True when, in the middle of a what-if, the next line goes on with it: a new change, a bare "20%", or "start again"."""
    t = tidy(q)
    return bool(RESET.search(t) or BARE.match(t) or read(q).scenarios)


def carried(q: str, before: list[dict[str, float]]) -> list[dict[str, float]] | None:
    """"What about 20%?" after "revenue falls 10%": the same lever, the same way, the new size. None when it is not that."""
    m = BARE.match(tidy(q))
    if not m or len(before) != 1:
        return None
    levers = [k for k in before[0] if k not in ("debt_rate", "debt_abs")]
    if len(levers) != 1:
        return None
    key, size = levers[0], number(m.group("n")) / (100 if m.group("unit") == "bps" else 1)
    return [{**before[0], key: size if key == "tax_rate" else (-size if before[0][key] < 0 else size)}]


def plain(v: float) -> str:
    """A number with no exponent and no stray zeros, so it survives a web address: 5000000000, -15, 2.5."""
    return str(int(v)) if v == int(v) else f"{v:.4f}".rstrip("0").rstrip(".")


def encode(scenarios: list[dict[str, float]]) -> str:
    """Scenarios as text small enough to travel with an answer or in a web address: "revenue_pct:-15,cost_pct:5;debt_abs:5000000000"."""
    return ";".join(",".join(f"{k}:{plain(v)}" for k, v in ch.items()) for ch in scenarios)


def decode(code: str | None) -> list[dict[str, float]]:
    out = []
    for chunk in (code or "").split(";"):
        ch = {}
        for pair in chunk.split(","):
            key, _, value = pair.partition(":")
            try:
                ch[key] = float(value)
            except ValueError:
                continue
            if ch[key] != ch[key] or abs(ch[key]) == float("inf"):
                del ch[key]
        if ch:
            out.append(ch)
    return out
