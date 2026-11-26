"""Ask anything about a company, and keep asking.

A question is understood by rules (which figure or ratio, which year, what is wanted), the evidence is gathered
and every sum is done in Python, and the answer is assembled from blocks the screen knows how to draw.
All of that works with the AI off. When the AI is on, it is asked only for the part rules cannot do, an
explanation from the report's own pages, and each sentence it writes is checked against the evidence it cites.
"""
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.agents import scenarios
from app.agents.evidence import REASONS, find_pages, missing, needed, passage, searcher
from app.agents.glossary import BY_KEY, TERMS, TOPICS
from app.analysis import whatif
from app.analysis.costs import LEVEL, cost_shares
from app.analysis.investigate import investigate
from app.analysis.ratios import BY_RATIO
from app.analysis.claims import headline as claims_headline
from app.analysis.study import Study, management_claims
from app.analysis.trends import cagr
from app.analysis.words import money, show
from app.llm import client as llm

PROMPT = Path(__file__).parent.parent / "llm" / "prompts" / "ask.v1.txt"
TASK = "Question about a company"
PATIENCE = 20     # seconds a reader waits for a provider's limit to free up before the answer goes out without the AI part
ADVICE = "FinSight reads the accounts. It does not say whether to buy or sell."


@dataclass
class Focus:
    """What a question is about. It travels with every answer, so that "why?" knows what "it" is."""
    kind: str                  # ratio, figure, screen, concept, topic, flag, health, flags, claims, scenario (its code holds the changes)
    code: str | None = None
    year: int | None = None


@dataclass
class Reply:
    intent: str
    blocks: list[dict] = field(default_factory=list)
    focus: Focus | None = None
    suggestions: list[str] = field(default_factory=list)
    source: str = "rules"      # rules, or the AI provider that wrote part of it
    sent: str | None = None    # what left the laptop, if anything

    def say(self, text: str) -> "Reply":
        self.blocks.append({"type": "text", "text": text})
        return self


# ---- Understanding the question --------------------------------------------------------------------

_ALIASES = sorted(((a, t.kind, t.code) for t in TERMS for a in t.aliases), key=lambda x: -len(x[0]))
_PATTERNS = [(re.compile(rf"(?<![\w&]){re.escape(a)}(?![\w&])"), kind, code) for a, kind, code in _ALIASES]

WHAT_IF = re.compile(r"\bwhat if\b|\bsuppose\b|\bwhat happens if\b|\bwhat would happen\b|\bif\b.*\b(rises?|falls?|increases?|decreases?|drops?|grows?|doubles?|halves?|goes (up|down))\b")
WORKING = re.compile(r"\bhow (is|was|are|were|do you|did you|do we) .*\b(calculated?|computed?|worked out|derived?|arrived? at|measured?|get|got)\b|\bformula\b|\bcalculation\b"
                     r"|\bshow (me )?the (working|sum|maths?)\b|\bhow did you get\b")
WHY = re.compile(r"^\s*(and |but |so )?why\b|\bwhy (is|did|has|was|are|does|do)\b|\breasons? (for|behind)\b|\bwhat (caused|drove|explains|led to|is behind)\b|\bhow come\b")
TREND = re.compile(r"\btrend\b|\bover (the )?(years|time)\b|\bhistory\b|\bhow (has|have)\b|\bgrowth\b|\bgrow(n|ing)\b|\byear by year\b|\beach year\b|\bchang(e|ed|ing) over\b")
COMPARE = re.compile(r"\bcompare\b|\bversus\b|\bvs\.?\b|\bcompared (to|with)\b|\bdifference between\b")
WHERE = re.compile(r"\bwhere\b|\b(which|what) page\b|\bshow (me )?(the )?(page|source)\b|\bsource of\b|\bprinted\b")
LEARN = re.compile(r"^\s*(what is|what's|whats|what are|what does|define|explain|meaning of|tell me about|what do you mean by)\b|\bmeans?\b|\bmeaning\b|\bin (simple|plain) (words|terms)\b")
FLAGS = re.compile(r"\bred flags?\b|\bwarning signs?\b|\banything wrong\b|\bany (problems?|issues?|concerns?|worries)\b|\bmanipulat|\bfraud|\bcook(ing|ed) the books\b|\bworry about\b|\brisky\b")
MATTERS = re.compile(r"\bwhy (does|do|is|are|should) .*\b(matters?|important|care)\b|\bwhat does (it|this|that) (mean|tell|show)\b|\bis (it|this|that) (good|bad|high|low|ok|okay|healthy|normal)\b")
OWN = re.compile(r"\b(any|its|their|company's|firm's)\b|\b(does|do|did|has|have) (it|they|the company|the firm)\b|\b(are|is|were|was) there\b|\bhow (much|many|big|large)\b|\b(list|show|give) (me )?(the|all)\b")
VALUE_HINT = re.compile(r"\bwhat (is|was|are|were|'s) (the|its|their|our)\b|\bhow (much|many|big|large|high|low)\b|\bwhat (was|were)\b")
FOLLOW = re.compile(r"\b(it|its|this|that|they|them|these|those)\b|^(and|what about|how about|also|ok|okay|then|but)\b|\b(tell|say|show) (me )?(more|again)\b|^(more|again|repeat)\b")
CHEATING = re.compile(r"\bmanipulat|\bfraud|\bcook(ing|ed)? the books\b|\bfudg|\bwindow dressing\b|\bfake (profit|sales|numbers)")
DISTRESS = re.compile(r"\bbankrupt|\bgo(ing)? bust\b|\binsolven|\bfinancial distress\b|\bgo(ing)? under\b|\bsurvive\b")
HEALTH = re.compile(r"\bhow is (the|this) (company|business)\b|\bhow('s| is) it doing\b|\bhealth(y)?\b|\bgood (company|business)\b|\boverall\b|\bsummar(y|ise|ize)\b|\boverview\b"
                    r"|\bshould i (buy|invest|sell)\b|\bworth (buying|investing)\b|\bdoing well\b|\bin trouble\b|\bis it safe\b|\bstrong or weak\b")
ADVICE_ASKED = re.compile(r"\bshould i (buy|invest|sell|hold)\b|\bworth (buying|investing)\b|\bgood (buy|investment)\b|\btarget price\b|\bmultibagger\b|\b(share|stock) price\b"
                          r"|\b(this|the) (stock|share|scrip)\b.*\b(good|buy|worth|cheap|expensive|sell|hold)\b|\b(good|buy|worth|cheap|expensive|sell|hold)\b.*\b(this|the) (stock|share|scrip)\b")
# "Does what management says match the accounts?": someone speaking, and a doubt about whether it holds.
CLAIMS = re.compile(r"\b(management|chairman|ceo|md|directors?|board|company|letter|report|they)\b.*\b(says?|said|claims?|claimed|statements?|states?|stated|words?|tells?|told)\b.*"
                    r"\b(match(es)?|true|truth|right|correct|agrees?|accurate|honest|holds?( up)?|tall(y|ies)|checks? out|supported|backed)\b"
                    r"|\b(check|verify|test)(ed|ing)? (the |its |their )?(management'?s? |chairman'?s? |company'?s? )?(claims?|statements?)\b"
                    r"|\b(management|chairman|company)'?s? (claims?|statements?)\b|\bis (the )?management (honest|truthful|telling the truth|lying)\b"
                    r"|\b(are|is|do|does) (the |these |those |its |their )?(claims?|statements?)\b.*\b(true|correct|accurate|match|hold|right)\b")
RELATIVE = re.compile(r"\b(last|previous|prior) year\b|\bthe year before\b|\ba year (ago|earlier)\b|\byear earlier\b")


@dataclass
class Understood:
    intent: str
    subjects: list[Focus]
    years: list[int]
    topic: str | None = None
    words: list[str] = field(default_factory=list)   # what to search the pages for
    follow_up: bool = False


def subjects_in(q: str) -> list[Focus]:
    """Every glossary term the question names, longest name first so that "net profit margin" is not read as "profit"."""
    taken: list[tuple[int, int, Focus]] = []
    for pattern, kind, code in _PATTERNS:
        for m in pattern.finditer(q):
            if not any(m.start() < e and s < m.end() for s, e, _ in taken):
                taken.append((m.start(), m.end(), Focus(kind, code)))
    seen, out = set(), []
    for _, _, f in sorted(taken, key=lambda x: x[0]):
        if (f.kind, f.code) not in seen:
            seen.add((f.kind, f.code))
            out.append(f)
    return out


def years_in(q: str, latest: int | None, anchor: int | None = None) -> list[int]:
    found = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", q)]
    found += [2000 + int(y) for y in re.findall(r"\bfy\s?'?(\d\d)\b", q)]
    if RELATIVE.search(q) and (anchor or latest):
        found.append((anchor or latest) - 1)
    if re.search(r"\b(this|latest|current|most recent) year\b|\bnow\b|\blatest\b", q) and latest:
        found.append(latest)
    return list(dict.fromkeys(found))


def understand(question: str, latest: int | None, given: Focus | None = None, prior: Focus | None = None, prior_intent: str | None = None) -> Understood:
    """`given` is what the reader was looking at when they asked. `prior` is what the last answer was about."""
    q = re.sub(r"\s+", " ", question.lower().replace("’", "'")).strip(" ?!.")
    subjects = subjects_in(q)
    topic = next((k for k, (_, names, _) in TOPICS.items() if any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", q) for n in names)), None)
    words = [w for w in re.findall(r"[a-z][a-z'&-]{2,}", q) if w not in STOP]
    base = given or prior
    wanted = ("working" if WORKING.search(q) else "learn" if MATTERS.search(q) else "why" if WHY.search(q) else "where" if WHERE.search(q) else "compare" if COMPARE.search(q)
              else "trend" if TREND.search(q) else "learn" if LEARN.search(q) and not VALUE_HINT.search(q) else None)
    named = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", q)] or re.findall(r"\bfy\s?'?\d\d\b", q) or RELATIVE.search(q)
    # A question that names nothing of its own is about what came before: "why?", "and in 2023?", "how is it calculated?"
    follow = base is not None and not subjects and not topic and bool(FOLLOW.search(q) or ((wanted or named) and not [w for w in words if w not in INTENT_WORDS]))
    years = years_in(q, latest, base.year if follow else None)

    def out(intent: str, subs: list[Focus] | None = None) -> Understood:
        return Understood(intent, subs if subs is not None else subjects, years, topic, words, follow)

    in_scenario = any(f is not None and f.kind == "scenario" for f in (given, prior))
    if WHAT_IF.search(q) or scenarios.asks_how_far(q) or (in_scenario and wanted is None and not VALUE_HINT.search(q) and scenarios.continues(q)):
        return out("what_if")
    if ADVICE_ASKED.search(q):                         # before anything else: "this stock" is not about inventory
        return out("health", [])
    if CLAIMS.search(q) and not topic:                 # "does what management says about revenue match?" is about the statements, not revenue
        return out("claims", [])
    if wanted in (None, "learn") and not any(f.kind == "screen" for f in subjects):
        if CHEATING.search(q):
            return out("learn", [Focus("screen", "BENEISH")])
        if DISTRESS.search(q):
            return out("learn", [Focus("screen", "ALTMAN")])
    real = [f for f in subjects if f.kind != "concept"]
    if subjects:
        if not real:                                   # "why does going concern matter?" is still a definition
            if topic and wanted != "why" and not MATTERS.search(q) and (VALUE_HINT.search(q) or OWN.search(q)):
                return out("lookup")                   # "what are the contingent liabilities?", "any related party deals?": this company's own, not the meaning of the words
            return out("learn")
        if topic and wanted in (None, "learn", "where") and all(f.kind == "figure" for f in real):
            return out("lookup")                       # "what does the auditor say about receivables?" is about the text
        return out(wanted or "value", real)
    if topic:
        return out("lookup")
    if FLAGS.search(q):
        return out("flags")
    if HEALTH.search(q):
        return out("health")
    if follow:
        if base.kind in ("health", "flags", "claims"):
            return out(base.kind)
        if base.kind == "scenario":                    # "tell me more", "why?": the same scenario again, with what it assumes
            return out("what_if")
        if base.kind == "flag":
            return out("flag", [Focus("flag", base.code)])
        if base.kind == "topic":                       # "why does this matter?" after the auditor's pages asks what the thing is
            idea = TOPIC_IDEA.get(base.code or "") if wanted == "learn" else None
            return out("learn", [Focus("concept", idea)]) if idea else Understood("lookup", [], years, base.code, words, True)
        again = prior_intent if years and prior_intent in ("working", "why", "where") else None
        return out(wanted or again or "value", [Focus(base.kind, base.code)])
    return out("unknown")


TOPIC_IDEA = {"auditor": "audit_opinion", "contingent": "contingent_liabilities", "related_party": "related_party"}
INTENT_WORDS = set("why trend history calculated calculate computed formula calculation working explain meaning mean means define printed page source compare versus growth "
                   "change changed changing matter matters important happened last previous prior before earlier ago again more".split())
STOP = set("the a an of to in is are was were be been it its this that these those and or but for with on at by from as about into over what which who whom how why when where "
           "does do did has have had can could would should will shall may might much many more most very company companys company's business report reports year years "
           "tell me show give please say says said any there their they them than then so if not no yes you your i we our us also just like get got".split())


# ---- Looking things up -------------------------------------------------------------------------------

def name_of(f: Focus) -> str:
    if (f.kind, f.code) in BY_KEY:
        return BY_KEY[(f.kind, f.code)].name
    if f.kind == "ratio":
        return BY_RATIO[f.code].name
    return BY_CODE[f.code].name if f.code in BY_CODE else bridge.NAMES.get(f.code, f.code or "")


def soft(name: str) -> str:
    """A name as it reads in the middle of a sentence: "Net margin" becomes "net margin", "EBITDA margin" stays."""
    return name if name.split()[0].isupper() else name[0].lower() + name[1:]


def plural(name: str) -> bool:
    """"Inventory days were", "Trade receivables were", but "Cost of sales was" and "Cash from operations was"."""
    return name.endswith("s") and " of " not in name and " from " not in name and not name.endswith(("ss", "us", "is"))


def unit_of(f: Focus) -> str:
    if f.kind == "ratio":
        return BY_RATIO[f.code].unit
    return "money" if f.code not in BY_CODE or BY_CODE[f.code].kind == "money" else "number"


def value_of(st: Study, f: Focus, year: int) -> float | None:
    if year not in st.data:
        return None
    if f.kind == "ratio":
        return st.results[f.code][year].value
    if f.code in st.data[year]:
        return st.data[year][f.code]
    return getattr(bridge, f.code)(st.data[year]).value if f.code in bridge.NAMES and hasattr(bridge, f.code) else None


def missing_because(st: Study, f: Focus, year: int) -> str:
    """Why there is no number, in words."""
    if year not in st.data:
        return f"FY{year} is not in the uploaded reports"
    if f.kind == "ratio":
        return st.results[f.code][year].na_reason or "it cannot be worked out from the uploaded reports"
    if f.code in bridge.NAMES and hasattr(bridge, f.code):
        return getattr(bridge, f.code)(st.data[year]).na_reason or "it cannot be worked out from the uploaded reports"
    return "it is not printed in the uploaded reports"


def fact(label: str, value: float | None, unit: str, f: Focus | None = None, year: int | None = None, text: str | None = None) -> dict:
    kind = None if f is None else "ratio" if f.kind == "ratio" else "figure" if f.kind == "figure" else None
    return {"label": label, "value": value, "unit": unit, "text": text, "code": f.code if kind else None, "kind": kind, "year": year}


def series(st: Study, f: Focus) -> list[tuple[int, float]]:
    return [(y, v) for y in sorted(st.data) if (v := value_of(st, f, y)) is not None]


def pct(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


def moved(now: float, before: float, unit: str, cur: str | None) -> str:
    """How a figure moved, in words that suit its unit."""
    if unit == "pct":
        d = (now - before) * 100
        return "was unchanged" if abs(d) < 0.05 else f"{'rose' if d > 0 else 'fell'} {abs(d):.1f} percentage points"
    if unit in ("x", "days", "number") or before <= 0 or now <= 0:
        d = now - before
        size = show(abs(d), unit, cur) if unit != "money" else money(abs(d), cur)
        return "was unchanged" if d == 0 else f"{'rose' if d > 0 else 'fell'} by {size}"
    g = now / before - 1
    return "was unchanged" if abs(g) < 0.0005 else f"{'rose' if g > 0 else 'fell'} {pct(g)}"


# ---- Answers written by rules -------------------------------------------------------------------------

def _working(st: Study, f: Focus, year: int) -> dict | None:
    """The sum behind a ratio or a calculated figure, with this company's numbers in it."""
    cur = st.company.currency
    if f.kind == "ratio":
        r, reg = st.results[f.code][year], BY_RATIO[f.code]
        rows = []
        for i in r.inputs:
            sub = Focus("ratio" if i.code in BY_RATIO else "figure", i.code)
            rows.append({"label": f"{i.name}, FY{i.year}", "text": show(i.value, unit_of(sub), cur), "code": i.code, "kind": sub.kind, "year": i.year})
        result = show(r.value, reg.unit, cur) if r.value is not None else (r.label or "Not available")
        return {"type": "working", "title": f"{reg.name}, FY{year}", "formula": reg.formula, "inputs": rows, "result": result,
                "basis": r.basis, "notes": list(r.notes),
                "code": f.code, "kind": "ratio", "year": year}
    if f.code in bridge.NAMES:
        d = getattr(bridge, f.code)(st.data[year])
        rows = [{"label": f"{'−' if p.sign < 0 else '+'} {BY_CODE[p.code].name}", "text": money(p.value, cur), "code": p.code, "kind": "figure", "year": year} for p in d.parts]
        return {"type": "working", "title": f"{d.name}, FY{year}", "formula": d.formula, "inputs": rows, "result": money(d.value, cur) if d.value is not None else "Not available",
                "basis": None, "notes": list(d.notes), "code": f.code, "kind": "figure", "year": year}
    return None


def _trend_block(st: Study, f: Focus) -> dict | None:
    pts = series(st, f)
    return {"type": "trend", "name": name_of(f), "unit": unit_of(f), "code": f.code, "kind": f.kind, "points": [{"year": y, "value": v} for y, v in pts]} if len(pts) >= 2 else None


def _year(st: Study, u: Understood, given: Focus | None, prior: Focus | None) -> tuple[int, str | None]:
    """The year the answer is for, and a note if the year asked for is not on file."""
    base = given or prior
    asked = u.years[0] if u.years else (base.year if u.follow_up and base else None)
    if asked is None or asked in st.data:
        return asked or st.latest, None
    have = ", ".join(f"FY{y}" for y in sorted(st.data))
    return st.latest, f"FY{asked} is not in the uploaded reports (on file: {have}), so this is for FY{st.latest}."


def value(st: Study, f: Focus, year: int, r: Reply) -> None:
    cur, unit, name = st.company.currency, unit_of(f), name_of(f)
    v, before = value_of(st, f, year), value_of(st, f, year - 1)
    res = st.results[f.code][year] if f.kind == "ratio" and year in st.data else None
    if v is None and res and res.label:                       # "Net cash", "Loss year": a word stands in for the number
        r.say(f"{name}, FY{year}: {res.label.lower()}. {missing_because(st, f, year).capitalize()}.")
    elif v is None:
        r.say(f"{name} {'are' if plural(name) else 'is'} not available for FY{year}: {missing_because(st, f, year)}.")
    else:
        line = f"{name} {'were' if plural(name) else 'was'} {show(v, unit, cur)} in FY{year}"
        if before is not None:
            line += f", against {show(before, unit, cur)} in FY{year - 1}. {'They' if plural(name) else 'It'} {moved(v, before, unit, cur)}"
        r.say(line + ".")
    w = _working(st, f, year) if year in st.data else None
    if w and (v is not None or w["inputs"] or w["notes"]):
        r.blocks.append(w)
    elif v is not None:
        r.blocks.append({"type": "facts", "facts": [fact(f"{name}, FY{y}", x, unit, f, y) for y, x in reversed(series(st, f)[-4:])]})
    if f.kind == "ratio":
        r.say(BY_RATIO[f.code].meaning)


def learn(st: Study, f: Focus, year: int, r: Reply) -> None:
    term = BY_KEY.get((f.kind, f.code))
    r.blocks.append({"type": "definition", "term": name_of(f), "text": term.text if term else BY_RATIO[f.code].meaning, "thumb": term.thumb if term else None})
    cur = st.company.currency
    if f.kind == "screen":
        s = next((x for x in st.screens if x.code == f.code), None)
        if s and s.value is not None:
            r.say(f"For {st.company.name} in FY{st.latest} the score is {show(s.value, 'number', cur)}. {s.verdict}.")
            r.blocks.append({"type": "link", "text": "See the score part by part", "tab": "flags", "hash": f"score-{s.code}"})
        elif s:
            r.say(f"For {st.company.name} the score {s.na_reason}.")
        return
    if f.kind == "concept" or not st.data:
        return
    v = value_of(st, f, year)
    if v is not None:
        r.say(f"For {st.company.name}, {soft(name_of(f))} {'were' if plural(name_of(f)) else 'was'} {show(v, unit_of(f), cur)} in FY{year}.")
    elif year in st.data:
        r.say(f"For {st.company.name} it is not available for FY{year}: {missing_because(st, f, year)}.")
    if (w := _working(st, f, year)) and (v is not None or w["inputs"]):
        r.blocks.append(w)
    if t := _trend_block(st, f):
        r.blocks.append(t)


def working(st: Study, f: Focus, year: int, r: Reply) -> None:
    w = _working(st, f, year)
    if w:
        r.say(f"{name_of(f)} is worked out as: {w['formula']}." + (f" With the FY{year} figures:" if w["inputs"] else f" For FY{year} it is not available: {missing_because(st, f, year)}."))
        r.blocks.append(w)
        return
    line = st.lines.get((year, f.code))
    r.say(f"{name_of(f)} is not calculated: it is read straight from the report." if line else f"{name_of(f)} is read straight from the report, but it is not printed for FY{year}.")
    where(st, f, year, r, quiet=True)


def trend(st: Study, f: Focus, r: Reply) -> None:
    cur, unit, name, pts = st.company.currency, unit_of(f), name_of(f), series(st, f)
    if len(pts) < 2:
        r.say(f"Only one year of {soft(name)} is on file" + (f" ({show(pts[0][1], unit, cur)} in FY{pts[0][0]})" if pts else "") + ". Add another year's report to see the trend.")
        return
    (y0, a), (y1, b) = pts[0], pts[-1]
    line = f"{name} went from {show(a, unit, cur)} in FY{y0} to {show(b, unit, cur)} in FY{y1}: {'they' if plural(name) else 'it'} {moved(b, a, unit, cur)}"
    if unit == "money" and y1 - y0 > 1 and (rate := cagr(a, b, y1 - y0)) is not None:
        line += f", about {pct(rate)} a year"
    r.say(line + ".")
    if len(pts) > 2:
        ups = sum(1 for (_, p), (_, q) in zip(pts, pts[1:], strict=False) if q > p)
        r.say(f"{'They' if plural(name) else 'It'} rose in {ups} of the {len(pts) - 1} years.")
    r.blocks.append(_trend_block(st, f))


def compare(st: Study, f: Focus, years: list[int], r: Reply) -> None:
    cur, unit, name = st.company.currency, unit_of(f), name_of(f)
    have = [y for y in years if y in st.data][:2]
    a, b = (sorted(have) if len(have) == 2 else (st.latest - 1, st.latest))
    va, vb = value_of(st, f, a), value_of(st, f, b)
    if va is None or vb is None:
        gone = a if va is None else b
        r.say(f"{name} is not available for FY{gone}, so the two years cannot be compared.")
        return
    r.say(f"{name}: {show(va, unit, cur)} in FY{a} and {show(vb, unit, cur)} in FY{b}. {'They' if plural(name) else 'It'} {moved(vb, va, unit, cur)}.")
    r.blocks.append({"type": "facts", "facts": [fact(f"{name}, FY{b}", vb, unit, f, b), fact(f"{name}, FY{a}", va, unit, f, a)]})


def where(st: Study, f: Focus, year: int, r: Reply, s: Session | None = None, quiet: bool = False) -> None:
    line = st.lines.get((year, f.code)) if f.kind == "figure" else None
    if not line:
        if not quiet:
            w = _working(st, f, year)
            r.say(f"{name_of(f)} is not printed in the report. It is worked out from the figures below; open any of them to see its page." if w
                  else f"{name_of(f)} for FY{year} is not in the uploaded reports.")
            if w:
                r.blocks.append(w)
        return
    if not quiet:
        r.say(f"{name_of(f)} for FY{year} is read from the report. Open it to see the figure highlighted on its page.")
    r.blocks.append({"type": "link", "text": f"Open {soft(name_of(f))} on its page", "tab": "figures", "pick": f.code, "year": year})


def share(x: float) -> str:
    return f"{'−' if x < 0 else ''}{abs(x) * 100:.1f}%"


def _cost_lines(st: Study, f: Focus, year: int) -> list[dict]:
    return cost_shares(st.data[year], st.data[year - 1], LEVEL[f.code])


TOUCHES = {"PROFIT_NOT_CASH": ("cfo", "cash_conversion", "pat"), "RECEIVABLES_SURGE": ("receivables", "dso"), "INVENTORY_BUILDUP": ("inventories", "dio"),
           "DEBT_OUTPACING": ("total_debt", "net_debt", "debt_equity"), "LOW_COVERAGE": ("interest_cover", "finance_cost"), "LIQUIDITY_TIGHT": ("current_ratio", "quick_ratio", "working_capital"),
           "NEG_FCF_PROFITABLE": ("fcf", "capex"), "MARGIN_SQUEEZE": ("ebitda_margin", "ebit_margin", "gross_margin"), "OTHER_INCOME_HEAVY": ("other_income",),
           "EXCEPTIONAL_REPEAT": ("exceptional_items",)}


def why(st: Study, f: Focus, year: int, r: Reply) -> list[str]:
    """What moved behind a figure, from the figures themselves. Returns the facts used, as evidence for the AI."""
    cur, unit, name = st.company.currency, unit_of(f), name_of(f)
    v, before = value_of(st, f, year), value_of(st, f, year - 1)
    used: list[str] = []
    if v is None or before is None:
        if v is None:
            r.say(f"{name} is not available for FY{year}: {missing_because(st, f, year)}.")
        else:
            r.say(f"{name} {'were' if plural(name) else 'was'} {show(v, unit, cur)} in FY{year}. There is no FY{year - 1} figure on file to compare with, so the figures cannot say what changed.")
            used.append(f"{name} FY{year} = {show(v, unit, cur)}")
        return used
    r.say(f"{name} {moved(v, before, unit, cur)}: from {show(before, unit, cur)} in FY{year - 1} to {show(v, unit, cur)} in FY{year}.")
    used += [f"{name} FY{year} = {show(v, unit, cur)}", f"{name} FY{year - 1} = {show(before, unit, cur)}", f"{name} {moved(v, before, unit, cur)} from FY{year - 1} to FY{year}"]

    if f.code in LEVEL and (rows := _cost_lines(st, f, year)):
        rev_now, rev_was = st.data[year]["revenue"], st.data[year - 1]["revenue"]
        rev = Focus("figure", "revenue")
        if unit == "money":                                  # a profit in money: sales moved, and so did the share of sales kept
            a, b = before / rev_was, v / rev_now
            pace = "was unchanged" if abs(b - a) < 0.0005 else f"went from {share(a)} to {share(b)}"
            r.say(f"Revenue {moved(rev_now, rev_was, 'money', cur)}, and {soft(name)} as a share of sales {pace}.")
            used.append(f"{name} as a share of sales: {share(a)} in FY{year - 1}, {share(b)} in FY{year}")
        else:
            r.say(f"Revenue {moved(rev_now, rev_was, 'money', cur)} over the same year.")
        top = rows[0]
        r.say(f"The line that moved most: {soft(top['label'].replace(' (adds to profit)', ''))} {'was' if top['code'] == 'other_income' else 'took'} {share(top['after'])} of sales, "
              f"against {share(top['before'])} the year before.")
        r.blocks.append({"type": "table", "title": "Each line as a share of sales", "columns": ["", f"FY{year - 1}", f"FY{year}", "Effect on the margin"],
                         "rows": [[x["label"], share(x["before"]), share(x["after"]), f"{'+' if x['effect'] > 0 else '−'}{abs(x['effect']):.1f} points"] for x in rows[:6]],
                         "note": "A cost that takes a bigger share of sales lowers the margin by the same number of points."})
        used += [f"{x['label']} as a share of sales: {share(x['before'])} in FY{year - 1}, {share(x['after'])} in FY{year}" for x in rows[:6]]
        used.append(f"Revenue FY{year} = {money(rev_now, cur)}; FY{year - 1} = {money(rev_was, cur)}")
        r.blocks.append({"type": "facts", "facts": [fact(f"Revenue, FY{year}", rev_now, "money", rev, year), fact(f"Revenue, FY{year - 1}", rev_was, "money", rev, year - 1)]})
    elif f.kind == "ratio":
        res = st.results[f.code][year]
        parts, facts = [], []
        for code in dict.fromkeys(i.code for i in res.inputs):
            sub = Focus("ratio" if code in BY_RATIO else "figure", code)
            a, b = value_of(st, sub, year - 1), value_of(st, sub, year)
            if a is None or b is None:
                continue
            parts.append(f"{soft(name_of(sub))} {moved(b, a, unit_of(sub), cur)}")
            facts += [fact(f"{name_of(sub)}, FY{year}", b, unit_of(sub), sub, year), fact(f"{name_of(sub)}, FY{year - 1}", a, unit_of(sub), sub, year - 1)]
            used.append(f"{name_of(sub)} FY{year} = {show(b, unit_of(sub), cur)}; FY{year - 1} = {show(a, unit_of(sub), cur)}")
        if parts:
            r.say("Behind it: " + "; ".join(parts) + ".")
            r.blocks.append({"type": "facts", "facts": facts})
    elif f.code != "revenue" and "revenue" in st.data[year] and "revenue" in st.data[year - 1] and unit == "money":
        r.say(f"Over the same year revenue {moved(st.data[year]['revenue'], st.data[year - 1]['revenue'], 'money', cur)}.")
        used.append(f"Revenue FY{year} = {money(st.data[year]['revenue'], cur)}; FY{year - 1} = {money(st.data[year - 1]['revenue'], cur)}")
    linked = [x for x in st.flags if x.status == "flagged" and (f.code in TOUCHES.get(x.code, ()) or any(n.code == f.code for n in x.numbers))]
    for x in linked[:1]:
        r.say(f"A red flag touches this: {x.title.lower()}. {x.summary}")
        r.blocks.append({"type": "link", "text": "Open the flag", "tab": "flags", "pick": x.code})
    return used


AUDIT = {"AUDITOR_QUAL": "a qualified, adverse or disclaimed opinion", "GOING_CONCERN": "doubt about going concern", "AUDITOR_EOM": "an emphasis of matter"}


def audit_checks(st: Study, r: Reply, found: bool) -> None:
    """What FinSight's own reading of the auditor's report found. Phrase matching, so it says what it looked for."""
    ran = [f for f in st.flags if f.code in AUDIT and f.status != "skipped"]
    raised = [f for f in ran if f.status == "flagged"]
    for f in raised:
        r.say(f"{f.title}. {f.summary}")
        if f.pages:
            r.blocks.append({"type": "pages", "title": "Where the report says it", "hits": [{"document_id": p["document_id"], "page": p["page"], "filename": None, "snippet": p["snippet"]} for p in f.pages]})
    clear = [AUDIT[f.code] for f in ran if f.status == "clear"]
    if clear and found:                                       # with no auditor's report in the file, "found none" would mislead
        listed = clear[0] if len(clear) == 1 else ", ".join(clear[:-1]) + " or " + clear[-1]
        r.say(f"FinSight searched the latest report for the wording of {listed} and found {'none' if len(clear) > 1 else 'nothing'}. This is a search for set phrases, not a reading of the whole report.")


def flags(st: Study, r: Reply) -> None:
    raised = [f for f in st.flags if f.status == "flagged"]
    ran = sum(f.status != "skipped" for f in st.flags)
    if not raised:
        r.say(f"None of the {ran} warning-sign checks that could be run was raised for FY{st.latest}." if ran else "No check could be run yet.")
    else:
        r.say(f"{len(raised)} of the {ran} checks raised a flag for FY{st.latest}. A flag is a reason to read further, not proof of a problem.")
        r.blocks.append({"type": "flags", "flags": [{"code": f.code, "title": f.title, "severity": f.severity, "summary": f.summary} for f in raised]})
    r.blocks.append({"type": "link", "text": "See every check", "tab": "flags"})


def flag(s: Session, st: Study, code: str, r: Reply) -> None:
    f = next((x for x in st.flags if x.code == code), None)
    if not f:
        r.say("That check is not among the ones run for this company.")
        return
    lead = {"flagged": f"{f.title}. {f.summary}", "clear": f"This check was clear. {f.summary}", "skipped": f.summary if f.pages else f"This check could not be run. {f.summary}"}[f.status]
    r.say(lead)
    if f.numbers:
        r.blocks.append({"type": "facts", "facts": [asdict(n) for n in f.numbers]})
    r.say(f"Why it matters: {f.why}")
    r.say(f"What to check: {f.check}")
    if f.pages:
        r.blocks.append({"type": "pages", "title": "Where the report says it", "hits": [{"document_id": p["document_id"], "page": p["page"], "filename": None, "snippet": p["snippet"]} for p in f.pages]})
    case = investigate(code, st.data, st.results, st.ends, st.company.currency, searcher(s, st.company.id, [d.id for d in st.docs]), st.screens) if f.status == "flagged" else None
    if case:
        r.say(f"Looking into it: {case.verdict}")
        top = [x for x in case.findings if x.status == "supported"][:3]
        if top:
            r.blocks.append({"type": "points", "title": case.question, "points": [{"title": x.title, "text": x.summary} for x in top]})
        r.blocks.append({"type": "link", "text": "See every explanation that was tested", "tab": "flags", "pick": code, "case": True})


def claims(s: Session, st: Study, r: Reply) -> None:
    """What management says in the report, against the accounts: the count, the ones that do not hold, and the way to the rest."""
    found, read = management_claims(s, st)
    r.say(claims_headline(found))
    if not found:
        r.say("Only sentences that state a number about the whole company for the year are checked, and only in the pages before the statements." if read
              else "The latest report has no pages of letters or discussion before its statements, so there was nothing to read.")
        return
    off = [c for c in found if c.status in ("differs", "close")]
    if off:
        r.blocks.append({"type": "points", "title": "The ones to look at", "points": [
            {"title": f"{c.metric}, page {c.page}: the report says {c.said}" + (f", the accounts give {c.found}" if c.found else ""), "text": c.note} for c in off[:4]]})
        if len(off) > 4:
            r.say(f"{len(off) - 4} more are on the Claims page.")
    r.say("These are checked by fixed rules, with no AI. A gap is a reason to read the sentence on its page: a report may measure an item in its own way.")
    r.blocks.append({"type": "link", "text": "See every statement that was checked", "tab": "claims"})


# ---- What if ----------------------------------------------------------------------------------------------

WHAT_IF_ASK = "What if revenue falls 15%?"
HOW_FAR_ASK = "How far can revenue fall before it makes a loss?"
# For a money row watched for the point it runs out: how reaching nothing is said, and what lies past it.
LINE = {"pat": ("Net profit falls to about nothing", "the year ends in a loss"), "fcf": ("Free cash flow falls to about nothing", "it turns negative"),
        "cfo": ("Cash from operations falls to about nothing", "it turns negative"), "ebitda": ("EBITDA falls to about nothing", "it turns negative")}


def _moved_table(base: whatif.Setup, runs: list[dict]) -> dict | None:
    """The rows that moved in any of the scenarios, as they are now and after each one."""
    rows = [(i, x) for i, x in enumerate(whatif.rows_out(base)) if any(run["rows"][i]["moved"] for run in runs)]
    if not rows:
        return None
    if len(runs) == 1:
        return {"type": "table", "title": f"FY{base.year}, as it is and after", "columns": ["", "Now", "After", "Change"],
                "rows": [[x["name"], x["shown"], runs[0]["rows"][i]["shown"], runs[0]["rows"][i]["change"] or "—"] for i, x in rows]}
    return {"type": "table", "title": f"FY{base.year}, as it is and in each case", "columns": ["", "Now", *[f"Case {n + 1}" for n in range(len(runs))]],
            "rows": [[x["name"], x["shown"], *[run["rows"][i]["shown"] for run in runs]] for i, x in rows]}


def _open_link(sets: list[dict[str, float]]) -> dict:
    """The way to the What-if page with these changes loaded: one goes on the sliders, several are pinned side by side."""
    return {"type": "link", "text": "Open this in What if, and move the sliders", "tab": "whatif", "query": ("d=" if len(sets) == 1 else "s=") + scenarios.encode(sets)}


def how_far(base: whatif.Setup, ask: dict, r: Reply) -> None:
    """The other way round: where the line is."""
    cur, row = base.currency, ask["row"]
    kind = next(k for k, c, _ in whatif.ROWS if c == row)
    name, unit = whatif.row_name(kind, row), ask["unit"]
    target = show(ask["target"], unit, cur)
    found = whatif.solve(base, ask["lever"], row, ask["target"], ask["below"], ask["side"])
    now = whatif.cell_text(base.before[row], unit, cur)
    if not found["found"]:
        lever = whatif.BY_LEVER[ask["lever"]]
        if found.get("already"):
            r.say(f"That line is already crossed today: {soft(name)} is {now} in FY{base.year}.")
        elif ask["lever"] not in base.can or base.before[row]["value"] is None:
            r.say(found["why"] if ask["lever"] not in base.can else f"{name} has no number in FY{base.year} ({now.lower()}), so there is no line to cross.")
        else:
            ends = [lever.low] if ask["side"] < 0 else [lever.high] if ask["side"] > 0 else [lever.low, lever.high]
            tried = [f"with {whatif.describe({lever.key: e}, cur)[0]}, {soft(name)} would be {whatif.run(base, {lever.key: e})['rows'][[c for _, c, _ in whatif.ROWS].index(row)]['shown']}" for e in ends]
            r.say(f"It does not come to that in this model: {soft(name)} is {now} today, and even {' and '.join(tried)}.")
        r.suggestions = [WHAT_IF_ASK, "Are there any red flags?", "How is the company doing?"]
        return
    run = found["scenario"]
    if unit == "money" and ask["below"] and row in LINE:
        r.say(f"{LINE[row][0]} with {run['described'][0]}. Any further and {LINE[row][1]}. {name} is {now} today.")
    else:
        r.say(f"{name} reaches {target} with {run['described'][0]}. Any further and it is {'below' if ask['below'] else 'above'} that line. It is {now} today.")
    r.say("At that point: " + run["effect"])
    table = _moved_table(base, [run])
    if table:
        r.blocks.append(table)
    for note in run["notes"]:
        r.blocks.append({"type": "note", "text": note})
    r.blocks.append({"type": "note", "text": f"Found by trying the change again and again on the FY{base.year} figures, with everything else held as it was. It is a rough line, not a forecast."})
    r.blocks.append(_open_link([run["changes"]]))
    r.focus = Focus("scenario", scenarios.encode([run["changes"]]))
    r.suggestions = ["And if interest rates also rise 2 points?" if "interest_rate_pp" in base.can and ask["lever"] != "interest_rate_pp" else "And if costs also rise 5%?",
                     "Start again", "Are there any red flags?"]


def what_if(st: Study, question: str, prior: Focus | None, years: list[int], r: Reply) -> None:
    """A scenario asked in words: read into changes by rule, worked on the latest year by the same model as the What-if page. No AI."""
    base = whatif.setup(st)
    if base is None:
        r.say(whatif.why_not(st))
        r.suggestions = STARTERS[:3]
        return
    v, prev, cur = base.data[base.year], base.data.get(base.year - 1), base.currency
    p = scenarios.read(question, whatif.base_rate(v, prev), whatif.base_tax(v))
    if p.solve:
        how_far(base, p.solve, r)
        return
    before = scenarios.decode(prior.code) if prior and prior.kind == "scenario" and not p.reset else []
    sets = [x.changes for x in p.scenarios]
    q = scenarios.tidy(question)
    if before and sets and scenarios.BUILDS_ON.search(q):          # "and if costs also rise 5%?": on top of what was there
        sets = [{**old, **new} for old in before for new in sets]
    elif before and not sets:
        sets = scenarios.carried(question, before) or []
        if sets:
            p.unknown = []
        if not sets and scenarios.BARE.match(q):                   # "what about 30%?" after two things were changed
            r.say("Which one should change to that? Say it in full, for example “what if revenue falls 30%”.")
            r.focus, r.suggestions = prior, [WHAT_IF_ASK, "Start again"]
            return
        if not sets and not scenarios.families(q) and not scenarios.AMOUNT.search(q):       # "why?", "tell me more": how the last answer was reached
            was = [whatif.run(base, ch) for ch in before[:4]]
            r.say(f"Those figures come from taking FY{base.year} as it is, making the {'change' if len(was) == 1 else 'changes'} "
                  f"({'; or '.join(whatif._list(x['described']) for x in was if x['described'])}), and working everything else out again by fixed rules.")
            r.blocks.append({"type": "list", "title": "What the model assumes", "items": whatif.assumptions(base)})
            r.blocks.append(_open_link([x["changes"] for x in was]))
            r.focus, r.suggestions = prior, [HOW_FAR_ASK, "Start again", "Are there any red flags?"]
            return
    extra = len(sets) > 4
    tried = [whatif.run(base, ch) for ch in sets[:4]]
    runs = [x for x in tried if x["changes"]]
    if tried and not runs:                                         # every change was one this company's figures cannot take
        r.say(" ".join(dict.fromkeys(n for x in tried for n in x["notes"])) or "Nothing would change.")
        r.focus, r.suggestions = (prior if before else None), [WHAT_IF_ASK, HOW_FAR_ASK, "Are there any red flags?"]
        return
    if not runs:
        if p.reset:
            r.say(f"Back to the figures of FY{base.year} as they are. What would you like to change?")
        else:
            r.say(p.hint or "I could not turn that into a change I can work out." + (f" I did not follow: “{p.unknown[0]}”." if p.unknown else ""))
            r.say(scenarios.CAN_MODEL + " For example: “what if revenue falls 15%”, or “what if they borrow 500 crore at 9%”.")
            r.focus = prior if before else None
        r.suggestions = [WHAT_IF_ASK, "What if interest rates rise 2 points?" if "interest_rate_pp" in base.can else "What if costs rise 5%?", HOW_FAR_ASK]
        return
    if len(runs) == 1:
        r.say(runs[0]["summary"])
    else:
        r.say(f"{len(runs)} cases, each worked on the FY{base.year} figures on its own.")
        r.blocks.append({"type": "points", "title": "Each case", "points": [{"title": f"Case {i + 1}: {x['name'][:1].lower() + x['name'][1:]}", "text": x["effect"]} for i, x in enumerate(runs)]})
        profit = [(x["after"]["pat"]["value"], i) for i, x in enumerate(runs) if x["after"]["pat"]["value"] is not None]
        if len(profit) == len(runs) and max(profit)[0] - min(profit)[0] > 1e-6 * abs(max(profit)[0] or 1):
            worst = min(profit)[1]
            r.say(f"Case {worst + 1} is the hardest on profit: net profit would be {money(runs[worst]['after']['pat']['value'], cur)}, against {money(base.before['pat']['value'], cur)} today.")
    table = _moved_table(base, runs)
    if table:
        r.blocks.append(table)
    for note in dict.fromkeys(n for x in runs for n in x["notes"]):
        r.blocks.append({"type": "note", "text": note})
    if p.unknown:
        r.blocks.append({"type": "note", "text": "Not worked out: " + "; ".join(f"“{x}”" for x in dict.fromkeys(p.unknown)) + ". " + scenarios.CAN_MODEL})
    if extra:
        r.blocks.append({"type": "note", "text": "Only the first four cases are worked out."})
    if any(y != base.year for y in years):
        r.blocks.append({"type": "note", "text": f"A what-if always starts from the latest year, FY{base.year}."})
    r.blocks.append({"type": "note", "text": f"This reworks FY{base.year} with simple rules: only the cost of goods moves with sales, and everything not named stays as it was. "
                                             "It shows the direction and the rough size of an effect. It is not a forecast."})
    used = [x["changes"] for x in runs]
    r.blocks.append(_open_link(used))
    r.focus = Focus("scenario", scenarios.encode(used))
    one = used[0] if len(used) == 1 else {}
    more = ("And if interest rates also rise 2 points?" if "interest_rate_pp" in base.can and "interest_rate_pp" not in one
            else "And if costs also rise 5%?" if "cost_pct" in base.can and "cost_pct" not in one else "And if revenue also falls 10%?")
    r.suggestions = [more, HOW_FAR_ASK, "Start again"] if len(used) == 1 else [HOW_FAR_ASK, "Start again", "Are there any red flags?"]


def health(st: Study, r: Reply, advice: bool) -> None:
    h = st.health
    if advice:
        r.say(ADVICE + " Here is what the accounts show.")
    if not h or not h.areas:
        r.say(h.headline if h else "There are no figures yet.")
        return
    r.say(f"{h.label}. {h.headline}")
    r.blocks.append({"type": "areas", "areas": [{"name": a.name, "rating": a.rating, "headline": a.headline} for a in h.areas]})
    raised = [f for f in st.flags if f.status == "flagged"]
    if raised:
        r.say(f"{len(raised)} red {'flag is' if len(raised) == 1 else 'flags are'} raised. The most serious: {raised[0].title.lower()}.")


# ---- The part the AI writes: an answer from the report's own pages ------------------------------------

class Cited(BaseModel):
    text: str
    cites: list[str] = []


class Written(BaseModel):
    sentences: list[Cited]


KEY = [("figure", "revenue"), ("figure", "ebitda"), ("figure", "pat"), ("figure", "cfo"), ("ratio", "fcf"), ("figure", "net_debt"), ("ratio", "ebitda_margin"),
       ("ratio", "net_margin"), ("ratio", "roe"), ("ratio", "roce"), ("ratio", "debt_equity"), ("ratio", "interest_cover"), ("ratio", "current_ratio"), ("ratio", "cash_conversion")]


def key_figures(st: Study) -> list[str]:
    """The handful of figures any answer may need, for the latest two years."""
    out, cur = [], st.company.currency
    for kind, code in KEY:
        f = Focus(kind, code)
        got = [f"FY{y} = {show(v, unit_of(f), cur)}" for y in st.years[:2] if (v := value_of(st, f, y)) is not None]
        if got:
            out.append(f"{name_of(f)}: " + "; ".join(got))
    return out


def check(sentence: Cited, figures: list[str], pages: list[dict]) -> dict:
    """A sentence stands only if what it cites was given, and every number in it is found there."""
    text = sentence.text.strip()
    out = {"text": text, "verified": True, "note": None, "pages": [], "interpretation": text.lower().startswith("interpretation:")}
    sources, unknown = [], []
    for c in sentence.cites:
        c = c.strip().strip("[]")
        if m := re.fullmatch(r"E(\d+)", c, re.I):
            i = int(m.group(1)) - 1
            (sources.append(figures[i]) if 0 <= i < len(figures) else unknown.append(c))
        elif m := re.fullmatch(r"(?:p\.?|page)\s?(\d+)", c, re.I):
            hit = next((p for p in pages if p["page"] == int(m.group(1))), None)
            if hit:
                sources.append(hit["text"])
                out["pages"].append({"document_id": hit["document_id"], "page": hit["page"]})
            else:
                unknown.append(c)
        else:
            unknown.append(c)
    if unknown:
        return out | {"verified": False, "note": f"Cites something that was not given to the AI: {', '.join(unknown)}."}
    if needed(text) and not sources:
        return out | {"verified": False, "note": "Has numbers but cites nothing to check them against."}
    if gone := missing(text, *sources):
        return out | {"verified": False, "note": f"Not found in what it cites: {', '.join(gone)}."}
    return out


def written(s: Session, st: Study, question: str, figures: list[str], hits: list[dict], phrases: list[str], history: str, r: Reply, near: tuple[str, ...] = ()) -> None:
    """Ask the AI to answer from the figures and pages gathered. Adds a block, or a line saying why not."""
    figures = list(dict.fromkeys(figures))
    pages = [{"document_id": h["document_id"], "page": h["page"], "text": passage(s, h["document_id"], h["page"], phrases, near)} for h in hits[:3]]
    pages = [p for p in pages if len(p["text"]) > 200]
    prompt = PROMPT.read_text().format(
        company=st.company.name, question=question.strip(), history=history or "(nothing yet)",
        figures="\n".join(f"[E{i + 1}] {x}" for i, x in enumerate(figures)) or "(none)",
        pages="\n\n".join(f"[p.{p['page']}]\n{p['text']}" for p in pages) or "(none)")
    nos = [str(p["page"]) for p in pages]
    sent = f"Your question, {len(figures)} figures" + (f" and part of the text of page{'s' if len(nos) > 1 else ''} {', '.join(nos[:-1]) + ' and ' + nos[-1] if len(nos) > 1 else nos[0]}" if nos else "")
    try:
        got = llm.ask(TASK, prompt, Written, sent=sent, document_id=pages[0]["document_id"] if pages else None, patience=PATIENCE)
    except llm.AiUnavailable as e:
        r.blocks.append({"type": "note", "text": "The AI could not add an explanation. " + str(e).removeprefix("AI could not answer. ")})
        return
    r.blocks.append({"type": "ai", "sentences": [check(x, figures, pages) for x in got.data.sentences if x.text.strip()], "provider": got.provider})
    r.source, r.sent = got.provider, sent


# ---- Putting it together -------------------------------------------------------------------------------

RELATED = {"roe": "What is ROCE?", "roce": "What is the return on equity?", "net_margin": "What is the EBITDA margin?", "ebitda_margin": "What is the net margin?",
           "gross_margin": "What is the EBITDA margin?", "dso": "What are inventory days?", "dio": "What are payable days?", "dpo": "What is the cash conversion cycle?",
           "debt_equity": "What is the interest cover?", "interest_cover": "What is net debt to EBITDA?", "cash_conversion": "What is the free cash flow?",
           "current_ratio": "What is the quick ratio?", "revenue": "Why did net profit change?", "pat": "What is the cash conversion?", "cfo": "What is the free cash flow?",
           "total_debt": "What is the interest cover?", "net_debt": "What is debt to equity?", "fcf": "What is the capex intensity?"}
CLAIMS_ASK = "Does what management says match the accounts?"
STARTERS = ["How is the company doing?", "Are there any red flags?", "Why did net profit change?", "What is ROCE?", "What does the auditor say?"]
BY_FLAG = {"PROFIT_NOT_CASH": "Why did cash from operations change?", "RECEIVABLES_SURGE": "Why did receivable days change?", "INVENTORY_BUILDUP": "Why did inventory days change?",
           "DEBT_OUTPACING": "Why did total debt change?", "LOW_COVERAGE": "Why did the interest cover change?", "LIQUIDITY_TIGHT": "Why did the current ratio change?",
           "NEG_FCF_PROFITABLE": "Why did free cash flow change?", "MARGIN_SQUEEZE": "Why did the EBITDA margin change?", "OTHER_INCOME_HEAVY": "Show the trend of other income",
           "BENEISH": "What is the Beneish M-score?", "ALTMAN": "What is the Altman Z-score?", "AUDITOR_QUAL": "What does the auditor say?", "AUDITOR_EOM": "What does the auditor say?",
           "GOING_CONCERN": "What is going concern?", "EXCEPTIONAL_REPEAT": "Show the trend of exceptional items", "POLICY_CHANGE": "What does the auditor say?"}


def about(st: Study, f: Focus | None) -> str | None:
    """What a focus is called on screen: "Receivable days · FY2024"."""
    if f is None:
        return None
    if f.kind in ("health", "flags", "claims", "scenario"):
        return {"health": "Financial health", "flags": "Red flags", "claims": "What management says", "scenario": "What if"}[f.kind]
    if f.kind == "flag":
        return next((x.title for x in st.flags if x.code == f.code), None)
    if f.kind == "topic":
        return TOPICS[f.code][0].capitalize() if f.code in TOPICS else None
    return name_of(f) + (f" · FY{f.year}" if f.year and f.kind in ("ratio", "figure") else "")


def starters(st: Study, given: Focus | None) -> list[str]:
    """What to offer before anything has been asked, shaped by what the reader was looking at."""
    if given and given.kind == "flag":
        return [q for q in dict.fromkeys(["Why does this matter?", BY_FLAG.get(given.code or ""), "Are there other red flags?"]) if q]
    if given and given.kind in ("ratio", "figure"):
        return [f"What does {soft(name_of(given))} mean?", "How is it calculated?" if given.kind == "ratio" or given.code in bridge.NAMES else "Where is it printed?", "Why did it change?", "Show the trend"]
    if given and given.kind == "health":
        return ["How is the company doing?", "Are there any red flags?", "Why did net profit change?"]
    if given and given.kind == "claims":
        return [CLAIMS_ASK, "Are there any red flags?", "How is the company doing?"]
    if given and given.kind == "scenario":
        return [WHAT_IF_ASK, "What if they borrow more, or interest rates rise 2 points?", HOW_FAR_ASK]
    raised = [f for f in st.flags if f.status == "flagged"]
    return [*STARTERS[:2], *([BY_FLAG[raised[0].code]] if raised and raised[0].code in BY_FLAG else []), *STARTERS[2:]][:5]


def _next(u_intent: str, f: Focus | None, st: Study) -> list[str]:
    if f and f.kind in ("ratio", "figure"):
        calc = "How is it calculated?" if f.kind == "ratio" or f.code in bridge.NAMES else "Where is it printed?"
        pool = {"value": ["Why did it change?", "Show the trend", calc], "learn": ["Why did it change?", "Show the trend", calc], "working": ["Why did it change?", "Show the trend"],
                "why": ["Show the trend", calc, "Are there any red flags?"], "trend": ["Why did it change?", calc], "compare": ["Why did it change?", "Show the trend"],
                "where": ["Why did it change?", "Show the trend"]}.get(u_intent, [])
        return [*pool, *([RELATED[f.code]] if f.code in RELATED else [])][:3]
    if u_intent == "flags":
        return [q for q in dict.fromkeys(BY_FLAG.get(x.code) for x in st.flags if x.status == "flagged") if q][:2] + ["How is the company doing?"]
    if u_intent == "flag" and f:
        return [q for q in [BY_FLAG.get(f.code or ""), "Are there other red flags?", "How is the company doing?"] if q]
    if u_intent == "health":
        return ["Are there any red flags?", CLAIMS_ASK, "Why did net profit change?"]
    if u_intent == "claims":
        return ["Are there any red flags?", "How is the company doing?", "What does the auditor say?"]
    if u_intent == "learn":
        return ["How is the company doing?", "Are there any red flags?"]
    return STARTERS[:3]


def answer(s: Session, st: Study, question: str, given: Focus | None = None, prior: Focus | None = None, prior_intent: str | None = None,
           history: str = "", use_ai: bool = True) -> Reply:
    """One question, one reply. `s` is used only to search the pages and to read passages for the AI."""
    u = understand(question, st.latest, given, prior, prior_intent)
    r = Reply(u.intent)
    ai = use_ai and llm.available()
    if not st.data and u.intent not in ("learn", "lookup", "unknown"):
        return r.say("There are no figures for this company yet. Add a report first, then ask again.")
    if u.intent == "what_if":
        what_if(st, question, prior, u.years, r)
        return r

    subject = u.subjects[0] if u.subjects else None
    year, note = _year(st, u, given, prior) if st.data else (None, None)
    if note:
        r.blocks.append({"type": "note", "text": note})
    if subject:
        r.focus = Focus(subject.kind, subject.code, year)

    if u.intent == "health":
        health(st, r, bool(ADVICE_ASKED.search(question.lower())))
        r.focus = Focus("health")
    elif u.intent == "flags":
        flags(st, r)
        r.focus = Focus("flags")
    elif u.intent == "claims":
        claims(s, st, r)
        r.focus = Focus("claims")
    elif u.intent == "flag":
        flag(s, st, subject.code, r)
    elif u.intent == "learn" or (subject and subject.kind in ("concept", "screen") and u.intent != "lookup"):
        r.intent = "learn"
        learn(st, subject, year, r)
    elif u.intent == "value":
        for f in u.subjects[:2]:
            value(st, f, year, r)
    elif u.intent == "working":
        working(st, subject, year, r)
    elif u.intent == "trend":
        trend(st, subject, r)
    elif u.intent == "compare":
        if len(u.subjects) >= 2 and len(u.years) < 2:           # two things, one year
            for f in u.subjects[:2]:
                value(st, f, year, r)
        else:
            compare(st, subject, u.years, r)
    elif u.intent == "where":
        where(st, subject, year, r)
    elif u.intent == "why":
        figures = why(st, subject, year, r)
        term = BY_KEY.get((subject.kind, subject.code))
        phrases = list(term.aliases[:3]) if term else [name_of(subject).lower()]
        docs = [d.id for d in st.docs] or None
        hits = find_pages(s, st.company.id, phrases, 4, docs, near=REASONS) or find_pages(s, st.company.id, phrases, 4, docs)
        if hits:
            r.blocks.append({"type": "pages", "title": "Where the report talks about it", "hits": hits})
        if ai and hits:
            written(s, st, question, figures + key_figures(st), hits, phrases, history, r, near=REASONS)
        elif hits:
            r.blocks.append({"type": "note", "text": "The figures show what moved, not management's reasons. Those are on the pages above."
                                                     + ("" if llm.available() else " With AI on, FinSight can read them and write the explanation.")})
    else:                                                        # lookup, or a question the rules do not recognise
        title, _, phrases = TOPICS[u.topic] if u.topic else (None, (), ())
        phrases = list(phrases) or [" ".join(u.words[:6]), *u.words[:6]]
        r.focus = Focus("topic", u.topic) if u.topic else r.focus
        hits = find_pages(s, st.company.id, phrases, 6, [d.id for d in st.docs] or None) if any(phrases) else []
        if u.topic == "auditor":
            audit_checks(st, r, found=bool(hits))
        if hits:
            r.say(f"The latest report covers {title} on these pages." if title else "These pages of the latest report mention the words in your question.")
            r.blocks.append({"type": "pages", "title": f"Pages on {title}" if title else "Pages that mention it", "hits": hits})
            if ai:
                written(s, st, question, key_figures(st), hits, phrases, history, r)
            elif not llm.available():
                r.blocks.append({"type": "note", "text": "With AI on, FinSight can read these pages and answer in words. For now, open a page to read it."})
        else:
            r.say(("The latest report has no page that mentions " + title + ".") if title else
                  "I could not find that in the figures or in the pages of the reports. Try naming a figure or a ratio, such as revenue, net profit, debt or ROCE.")
        if ADVICE_ASKED.search(question.lower()):
            r.say(ADVICE)
    r.suggestions = _next(r.intent, r.focus, st)
    return r
