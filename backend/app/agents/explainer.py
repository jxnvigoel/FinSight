"""Explain like I'm new.

Two parts. The first is written by fixed rules from the figures, so it is always there and needs no AI.
The second (what the company does, how it makes money) is written by the AI from pages of the report,
and every number in it is checked against the page it cites.
"""
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from app.accounting import bridge
from app.agents.evidence import missing, needed
from app.analysis.health import Health
from app.analysis.ratios import Result
from app.analysis.red_flags import Flag
from app.analysis.trends import cagr
from app.analysis.words import money, per_100, sign
from app.llm import client as llm

Values = Mapping[str, float]
PROMPT = Path(__file__).parent.parent / "llm" / "prompts" / "explain_business.v1.txt"
TASK = "Company in plain words"


@dataclass
class Line:
    text: str
    kind: str | None = None   # ratio, figure or flag: what to open for the working
    code: str | None = None
    year: int | None = None


@dataclass
class Section:
    key: str
    title: str
    term: str                 # the one idea a newcomer needs for this section
    lines: list[Line] = field(default_factory=list)
    rating: str | None = None  # the colour of the matching line on the health card


def _pc(x: float) -> str:
    return f"{abs(x) * 100:.1f}%"


def _growing(data: Mapping[int, Values], run: list[int], cur: str | None) -> list[Line]:
    t = run[-1]
    rev = {y: data[y]["revenue"] for y in run if data[y].get("revenue", 0) > 0}
    if t not in rev:
        return [Line(f"The report for FY{t} has no sales figure.")]
    if len(rev) == 1:
        return [Line(f"Sales were {money(rev[t], cur)} in FY{t}. Add an earlier year to see whether they are growing.", "figure", "revenue", t)]
    y0 = min(rev)
    n, g = t - y0, rev[t] / rev[y0] - 1
    if n == 1:
        how = "about the same as" if abs(g) < 0.005 else f"{_pc(g)} {'more' if g > 0 else 'less'} than"
        return [Line(f"Sales were {money(rev[t], cur)} in FY{t}, {how} the year before.", "figure", "revenue", t)]
    rate = cagr(rev[y0], rev[t], n)
    out = [Line(f"Sales were {money(rev[t], cur)} in FY{t}, against {money(rev[y0], cur)} in FY{y0}. "
                f"That is {'growth' if rate >= 0 else 'a fall'} of about {_pc(rate)} a year.", "figure", "revenue", t)]
    years = sorted(rev)
    downs = sum(1 for a, b in zip(years, years[1:], strict=False) if rev[b] < rev[a] * 0.995)
    if downs and rate >= 0:
        out.append(Line(f"Sales fell in {downs} of those {len(years) - 1} years."))
    return out


def _profit(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], t: int, cur: str | None) -> list[Line]:
    pat, s = data[t].get("pat"), sign(cur)
    if pat is None:
        return [Line(f"There is no profit and loss statement for FY{t}.")]
    m = ratios["net_margin"][t].value
    before = ratios["net_margin"][t - 1].value if t - 1 in data else None
    out = []
    if pat <= 0:
        out.append(Line(f"The company made a loss of {money(-pat, cur)} in FY{t}" + (f": {per_100(m, cur)} lost for every {s}100 of sales." if m is not None else "."),
                        "ratio", "net_margin", t))
    elif m is not None:
        was = "" if before is None else f" The year before it {'was' if before > 0 else 'made a loss of'} {per_100(before, cur)}{'' if before > 0 else f' per {s}100'}."
        out.append(Line(f"Out of every {s}100 of sales, {per_100(m, cur)} was left as profit after all costs, interest and tax.{was}", "ratio", "net_margin", t))
    roe = ratios["roe"][t].value
    if pat > 0 and roe is not None and roe > 0:
        small = " That is unusually high: the owners' stake on the books is small, often because of share buybacks or large debt." if roe > 0.6 else ""
        out.append(Line(f"For every {s}100 the owners have in the business, it earned {per_100(roe, cur)} in the year.{small}", "ratio", "roe", t))
    return out


def _cash(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], t: int, cur: str | None) -> list[Line]:
    cfo, conv, s = data[t].get("cfo"), ratios["cash_conversion"][t], sign(cur)
    if cfo is None:
        return [Line(f"There is no cash flow statement for FY{t}.")]
    out = []
    if conv.value is not None and conv.value >= 0:
        out.append(Line(f"For every {s}100 of profit it reported, {per_100(conv.value, cur, 0)} of cash came in from the business.", "ratio", "cash_conversion", t))
    elif conv.value is not None:
        out.append(Line(f"It reported a profit, but running the business used up {money(-cfo, cur)} of cash.", "ratio", "cash_conversion", t))
    elif conv.label == "Loss year":
        out.append(Line(f"It made a loss, and running the business {'still brought in' if cfo >= 0 else 'used up'} {money(abs(cfo), cur)} of cash.", "figure", "cfo", t))
    fcf = bridge.fcf(data[t]).value
    if fcf is not None:
        out.append(Line(f"After paying for new plant and equipment, {money(fcf, cur)} of cash was left over." if fcf >= 0 else
                        f"After paying for new plant and equipment, it spent {money(-fcf, cur)} more cash than it brought in.", "ratio", "fcf", t))
    return out


def _safe(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], t: int, cur: str | None) -> list[Line]:
    nd, s = bridge.net_debt(data[t]).value, sign(cur)
    if nd is None:
        return [Line(f"There is no balance sheet for FY{t}.")]
    out = []
    if nd <= 0:
        none = not bridge.total_debt(data[t]).value
        out.append(Line("It has no borrowings." if none else f"It holds {money(-nd, cur)} more cash than it has borrowed, so debt is not a worry today.", "figure", "net_debt", t))
    else:
        x = ratios["net_debt_ebitda"][t].value
        out.append(Line(f"It owes {money(nd, cur)} more than the cash it holds" + (f", about {x:.1f} years of its operating earnings." if x is not None else "."),
                        "ratio" if x is not None else "figure", "net_debt_ebitda" if x is not None else "net_debt", t))
    cover = ratios["interest_cover"][t]
    if cover.value is not None:
        out.append(Line(f"Its profit before interest is {cover.value:.1f} times its interest bill.", "ratio", "interest_cover", t))
    elif cover.label == "Operating loss":
        out.append(Line("It did not earn enough to pay its interest bill.", "ratio", "interest_cover", t))
    cr = ratios["current_ratio"][t].value
    if cr is not None:
        out.append(Line(f"For every {s}100 of bills due within a year, it has {per_100(cr, cur, 0)} of cash and other assets that turn into cash within a year.",
                        "ratio", "current_ratio", t))
    return out


def _watch(flags: list[Flag]) -> list[Line]:
    raised = [f for f in flags if f.status == "flagged"]
    if not raised:
        ran, skipped = sum(f.status == "clear" for f in flags), sum(f.status == "skipped" for f in flags)
        text = f"None of the {ran} warning-sign checks that could be run was raised." if ran else "No warning-sign check could be run yet."
        return [Line(text + (f" {skipped} could not be run because figures were missing." if skipped and ran else ""))]
    out = [Line(f"{f.title}. {f.summary}", "flag", f.code) for f in raised[:3]]
    if len(raised) > 3:
        out.append(Line(f"{len(raised) - 3} more under Red flags.", "flag"))
    return out


def plain(data: Mapping[int, Values], ratios: Mapping[str, Mapping[int, Result]], health: Health | None, flags: list[Flag],
          currency: str | None, is_financial: bool = False) -> list[Section]:
    """The fixed sections, written from the figures. No AI."""
    watch = Section("watch", "What to watch", "These come from fixed rules, all listed under Red flags. A flag is a reason to read further, not proof of a problem.", _watch(flags))
    if not data or health is None:
        return []
    if is_financial:
        return [watch]
    run, t = health.window, health.window[-1]
    colour = {a.key: a.rating for a in health.areas}
    return [
        Section("growing", "Is it growing?", "Sales (also called revenue) are what customers paid for the company's goods and services. It is the first line of the profit and loss statement.",
                _growing(data, run, currency), colour.get("revenue")),
        Section("profit", "Is it making money?", "Net profit is what is left of sales after every cost, interest and tax. The share that is left is called the net margin.",
                _profit(data, ratios, t, currency), colour.get("profit")),
        Section("cash", "Does the profit turn into cash?", "Profit is an accounting figure; cash is what actually arrives in the bank. Over a few years the two should be close.",
                _cash(data, ratios, t, currency), colour.get("cash")),
        Section("safe", "Is it safe?", "A company gets into trouble when it cannot pay its interest or its bills on time. These numbers show how far it is from that.",
                _safe(data, ratios, t, currency), colour.get("debt")),
        watch,
    ]


# ---- What the company does: written by the AI from the report's own pages --------------------------

PAGE_CHARS, TOTAL_CHARS, MAX_PAGES = 3500, 12000, 4
_ITEM_1 = re.compile(r"(?im)^[ \t]*item\s+1\.[ \t]*(?:business)?[ \t]*$")          # the heading of the business section in a US annual report
_ITEM_ANY = re.compile(r"(?im)^[ \t]*item\s+\d+[a-c]?\.")
_ITEM_NEXT = re.compile(r"(?im)^[ \t]*item\s+1a\.")
_DOES = re.compile(r"principal activit(?:y|ies) of the (?:company|group)|\bthe (?:company|group)\b[^.]{0,80}?\b(?:is|are) (?:primarily |principally |mainly )?engaged in", re.I)
_SEGMENTS = re.compile(r"\b(?:reportable|operating|business) segments?\b[^.]{0,120}?\b(?:are|is|comprises?|includes?|consists?)\b", re.I)
HEADINGS = ("company overview", "business overview", "about us", "about the company", "who we are", "what we do", "our business", "business segments",
            "an overview of our business", "nature of operations", "nature of business", "operating segments")


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _prose(text: str) -> bool:
    return len(text) >= 400 and sum(ch.isdigit() for ch in text) / len(text) < 0.18


def business_pages(pages: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """The few passages most likely to say what the company does. `pages` is (document_id, page number, text).

    A US annual report has a business section ("Item 1"): that and the two pages after it are used, and nothing else.
    Otherwise: the sentence in the notes that states what the company is engaged in, a page that opens with a heading
    such as "Company overview", and the note that names the business segments.
    """
    picked: dict[tuple[int, int], str] = {}

    def add(doc: int, no: int, text: str) -> None:
        room = TOTAL_CHARS - sum(map(len, picked.values()))
        cut = text[:min(PAGE_CHARS, room)]
        if len(picked) < MAX_PAGES and (doc, no) not in picked and _prose(cut):
            picked[(doc, no)] = cut

    for i, (doc, no, text) in enumerate(pages):
        m = _ITEM_1.search(text or "")
        if not m or len(_ITEM_ANY.findall(text)) >= 4:     # four item lines on one page is a table of contents
            continue
        add(doc, no, _flat(text[m.start():]))
        for doc2, no2, text2 in pages[i + 1:i + 3]:
            if doc2 != doc or _ITEM_NEXT.search(text2 or ""):
                break
            add(doc2, no2, _flat(text2))
        return [(doc, no, text) for (doc, no), text in sorted(picked.items())]

    stated = []
    for doc, no, text in pages:
        flat = _flat(text)
        if m := _DOES.search(flat):
            near = flat[m.start():m.end() + 200].lower()
            stated.append((("group" in near or "subsidiar" in near) + ("principal activit" in near), -no, doc, no, flat[max(0, m.start() - 200):]))
    if stated:
        _, _, doc, no, text = max(stated)                  # the group's own statement if there is one, else the first
        add(doc, no, text)

    for doc, no, text in pages:
        top = [ln.strip().lower() for ln in (text or "").splitlines() if ln.strip()][:3]
        if any(ln.startswith(h) and len(ln) < 60 for ln in top for h in HEADINGS):
            add(doc, no, _flat(text))

    named = []
    for doc, no, text in pages:
        flat = _flat(text)
        m = _SEGMENTS.search(flat)
        if m and "component of" in flat[m.start():m.end() + 80]:
            continue                                       # the textbook definition of a segment, not this company's segments
        if m and _prose(flat[max(0, m.start() - 100):m.start() + 1500]):
            named.append((-no, doc, no, flat[max(0, m.start() - 100):m.start() + 1500]))
    if named:
        _, doc, no, text = min(named, key=lambda x: (x[0] if "group" in x[3].lower() else 0, -x[0]))   # the group's segment note, else the earliest
        add(doc, no, text)
    return [(doc, no, text) for (doc, no), text in sorted(picked.items())]


class Said(BaseModel):
    text: str
    page: int | None = None


class Business(BaseModel):
    what_it_does: list[Said]
    how_it_makes_money: list[Said]


def _prompt(company: str, chosen: list[tuple[int, int, str]]) -> str:
    return PROMPT.read_text().format(company=company, pages="\n\n".join(f"[page {no}]\n{text}" for _, no, text in chosen))


_WORD = re.compile(r"[a-z][a-z'&-]{3,}")
_COMMON = frozenset("that this with from have such also which their there these those other into over more most than them they then when were will your about including".split())


def locate(sentence: str, chosen: list[tuple[int, int, str]]) -> int | None:
    """The page a sentence most plainly rests on, when the AI named none: the one that prints the largest share of its words. None if no page prints most of them."""
    words = {w for w in _WORD.findall(sentence.lower().replace("‑", "-")) if w not in _COMMON}
    if len(words) < 4:
        return None
    share, no = max((len(words & set(_WORD.findall(text.lower().replace("‑", "-")))) / len(words), -no) for _, no, text in chosen)
    return -no if share >= 0.6 else None


def check(sentence: Said, chosen: list[tuple[int, int, str]]) -> dict:
    """A sentence stands only if it rests on a page we sent and every number in it is printed on that page."""
    by_page = {no: (doc, text) for doc, no, text in chosen}
    out = {"text": sentence.text.strip(), "page": sentence.page, "document_id": None, "verified": True, "note": None}
    if sentence.page is not None and sentence.page not in by_page:
        return out | {"page": None, "verified": False, "note": "Cites a page that was not given to the AI."}
    if sentence.page is None:
        found = locate(sentence.text, chosen)             # the AI named no page: look for the one its words come from
        if found is None:
            return out | {"verified": False, "note": "Has numbers but names no page to check them on." if needed(sentence.text)
                          else "Names no page, and its words do not match any page that was sent closely enough to point to one."}
        out["page"] = found
    doc, text = by_page[out["page"]]
    out["document_id"] = doc
    if gone := missing(sentence.text, text):
        out |= {"verified": False, "note": f"Not found on page {out['page']}: {', '.join(gone)}."}
    return out


def _shape(answer: llm.Answer[Business], chosen: list[tuple[int, int, str]]) -> dict:
    parts = [("what", "What the company does", answer.data.what_it_does), ("money", "How it makes money", answer.data.how_it_makes_money)]
    return {"sections": [{"key": k, "title": t, "sentences": [check(x, chosen) for x in said if x.text.strip()]} for k, t, said in parts],
            "provider": answer.provider, "pages": [{"document_id": d, "page": n} for d, n, _ in chosen]}


def business_saved(company: str, pages: list[tuple[int, int, str]]) -> dict | None:
    """What an earlier run wrote, if these same pages were already explained. Never calls the AI."""
    chosen = business_pages(pages)
    hit = llm.cached(TASK, _prompt(company, chosen), Business) if chosen else None
    return _shape(hit, chosen) if hit else None


def business(company: str, pages: list[tuple[int, int, str]], document_id: int | None = None, fresh: bool = False) -> dict:
    chosen = business_pages(pages)
    if not chosen:
        raise llm.AiUnavailable("No page in the report reads like a description of the business, so there is nothing to send.")
    answer = llm.ask(TASK, _prompt(company, chosen), Business, document_id=document_id, fresh=fresh, patience=45,
                     sent=f"Text of page {', '.join(str(n) for _, n, _ in chosen)} (about the business)")
    return _shape(answer, chosen)
