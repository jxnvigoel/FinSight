"""Everything the investor summary shows, gathered once and already in words. The PDF and the workbook only lay it out.
Rules and arithmetic only: nothing here asks the AI, and nothing leaves the laptop."""
import re
from datetime import date

from sqlalchemy.orm import Session

from app.agents import explainer
from app.agents.evidence import searcher
from app.analysis import whatif
from app.analysis.claims import headline, tally
from app.analysis.investigate import PLAYBOOKS, investigate
from app.analysis.ratios import GROUPS, RATIOS
from app.analysis.study import Study, management_claims
from app.analysis.trends import build_series, insights
from app.analysis.words import _indian, show, sign
from app.db.models import Company, RawRow

YEARS = 5                  # the most years set side by side
CLAIMS_SHOWN = 14          # the most statements by management written out in full
OWN_CASES, CASES = 4, 5    # what-if cases set side by side: the reader's own first, then the standard ones, as far as the page is wide
TABLE = ["revenue", "ebitda", "pat", "cfo", "fcf", "total_debt", "net_debt"]
MARGINS = ["gross_margin", "ebitda_margin", "net_margin", "roe", "roce"]
RATING = {"green": "Fine", "yellow": "Watch", "red": "Weak", None: "Not rated"}
SEVERITY = {"critical": 0, "high": 1, "medium": 2, "low": 3}
CLAIM_ORDER = {"differs": 0, "close": 1, "unchecked": 2, "supported": 3}
CLAIM_WORD = {"supported": "Matches", "close": "Close", "differs": "Does not match", "unchecked": "Not checked"}
FINDING_WORD = {"supported": "The figures support this", "ruled_out": "Ruled out", "open": "Cannot be told from the figures"}


def signed(x: float, digits: int = 1) -> str:
    return f"{'+' if x > 0 else '−' if x < 0 else ''}{abs(x):.{digits}f}"


def fact_text(f, cur: str | None) -> str:
    """A fact in its own unit, worded as the screens word it. Growth and changes keep their sign."""
    if f.value is None or f.unit in ("count", "text"):
        return f.text if f.text is not None else ("—" if f.value is None else f"{f.value:g}")
    if f.unit == "pct":
        return f"{signed(f.value * 100)}%" if re.search(r"growth|change", f.label, re.I) else show(f.value, "pct", cur)
    if f.unit == "pp":
        return f"{signed(f.value)} points"
    if f.unit in ("x", "days", "money"):
        return show(f.value, f.unit, cur)
    return f"{'−' if f.value < 0 else ''}{abs(f.value):.2f}"


def scale(cur: str | None) -> tuple[float, str]:
    """What a table of money is counted in: crore of rupees, millions of anything else."""
    return (1e7, f"{sign(cur)} crore") if cur == "INR" else (1e6, f"{sign(cur).strip()} million")


def table_money(v: float | None, cur: str | None) -> str:
    """A figure for a table whose heading names the unit. A negative goes in brackets, as accounts print it."""
    if v is None:
        return "—"
    n = round(abs(v) / scale(cur)[0])
    text = _indian(n) if cur == "INR" else f"{n:,}"
    return f"({text})" if v < 0 and n else text


def on_paper(text: str | None) -> str | None:
    """A sentence written for the screen, said the way a printed page needs it."""
    return text and text.replace("are not the ones on screen", "are not the ones this report is built on").replace(" (below)", "")


def result_text(r, unit: str, cur: str | None) -> str:
    return show(r.value, unit, cur) if r.value is not None else (r.label or "—")


def gather(s: Session, c: Company, scope: str | None = None, scenarios: list[dict[str, float]] | None = None) -> dict:
    """`scenarios` are the reader's own what-if cases (the changes of each), set ahead of the standard ones."""
    st = Study(s, c, scope)
    cur, latest = c.currency, st.latest
    out: dict = {"company": c.name, "country": c.country, "currency": cur, "scope": st.scope, "year": latest, "is_financial": c.is_financial,
                 "made": date.today().strftime("%-d %B %Y"), "ready": latest is not None,
                 "reason": None if latest is not None else "There are no figures for this company yet. Add a report first."}
    if latest is None:
        return out
    years = sorted(st.years)[-YEARS:]
    out |= {"years": years, "period_end": st.ends.get(latest), "unit": scale(cur)[1]}

    h = st.health
    out["health"] = h and {"rating": h.rating, "word": RATING[h.rating], "label": h.label, "headline": h.headline, "window": h.window,
                           "areas": [{"name": a.name, "rating": a.rating, "word": RATING[a.rating], "headline": a.headline,
                                      "facts": [(f.label, fact_text(f, cur)) for f in a.facts]} for a in h.areas]}
    out["sections"] = [{"title": x.title, "rating": x.rating, "lines": [ln.text for ln in x.lines]}
                       for x in explainer.plain(st.data, st.results, h, st.flags, cur, c.is_financial)]

    series = build_series(st.data, st.results)
    by_code = {x.code: x for x in series}
    out["takeaways"] = [{"tone": i.tone, "text": i.text} for i in insights(series, c.is_financial)][:6]
    out["series"] = {x.code: {"name": x.name, "unit": x.unit, "points": [(y, v) for y, v in x.points if y in years]} for x in series}

    def row(code: str) -> dict:
        x = by_code[code]
        at = dict(x.points)
        return {"code": code, "name": x.name, "unit": x.unit, "values": [at.get(y) for y in years],
                "cells": [table_money(at.get(y), cur) if x.unit == "money" else ("—" if at.get(y) is None else show(at[y], x.unit, cur)) for y in years]}
    out["table"] = [row(code) for code in TABLE]
    out["margins"] = [row(code) for code in MARGINS]
    out["groups"] = [{"name": label, "ratios": [{"code": r.code, "name": r.name, "formula": r.formula, "unit": r.unit,
                                                 "values": [st.results[r.code][y].value for y in years],
                                                 "cells": [result_text(st.results[r.code][y], r.unit, cur) for y in years]} for r in RATIOS if r.group == g]}
                     for g, label in GROUPS.items()]

    # ---- Red flags, each raised one followed to its likely causes
    names = {d.id: d.filename for d in c.documents}
    cited: dict[int, set[int]] = {}

    def cite(pages: list[dict]) -> list[dict]:
        seen = []
        for p in pages or []:
            if p.get("document_id") in names and p.get("page"):
                cited.setdefault(p["document_id"], set()).add(p["page"])
                seen.append({"file": names[p["document_id"]], "page": p["page"], "snippet": p.get("snippet")})
        return seen

    search = searcher(s, c.id, [d.id for d in st.docs])
    raised = []
    for f in sorted((f for f in st.flags if f.status == "flagged"), key=lambda f: SEVERITY.get(f.severity or "low", 9)):
        case = investigate(f.code, st.data, st.results, st.ends, cur, search, st.screens) if f.code in PLAYBOOKS else None
        raised.append({"code": f.code, "title": f.title, "severity": f.severity, "summary": f.summary, "why": f.why, "check": f.check,
                       "numbers": [(n.label, fact_text(n, cur)) for n in f.numbers], "pages": cite(f.pages),
                       "case": case and {"question": case.question, "verdict": case.verdict,
                                         "findings": [{"title": x.title, "status": x.status, "word": FINDING_WORD[x.status], "summary": x.summary,
                                                       "read": x.read, "pages": cite(x.pages)} for x in case.findings]}})
    out["flags"] = {"raised": raised, "clear": [f.title for f in st.flags if f.status == "clear"],
                    "all": [{"title": f.title, "status": f.status, "severity": f.severity, "summary": on_paper(f.summary), "why": f.why, "check": f.check} for f in st.flags],
                    "skipped": [(f.title, on_paper(f.summary)) for f in st.flags if f.status == "skipped"], "checked": len(st.flags)}
    out["screens"] = [{"code": x.code, "name": x.name, "value": None if x.value is None else f"{'−' if x.value < 0 else ''}{abs(x.value):.2f}", "zone": x.zone,
                       "verdict": x.verdict, "caveat": x.caveat, "na_reason": x.na_reason} for x in st.screens]

    # ---- What management says, held against the accounts
    found, read = management_claims(s, st)
    found = sorted(found, key=lambda x: (CLAIM_ORDER[x.status], x.page))
    out["claims"] = {"headline": headline(found), "counts": tally(found), "pages_read": read, "total": len(found),
                     "rows": [{"status": x.status, "word": CLAIM_WORD[x.status], "quote": x.quote, "metric": x.metric, "said": x.said, "found": x.found, "note": on_paper(x.note),
                               "file": names.get(x.document_id), "page": x.page} for x in found[:CLAIMS_SHOWN]]}
    for x in found:
        cited.setdefault(x.document_id, set()).add(x.page)

    # ---- The latest year reworked under a few standard strains, and any the reader kept
    base = whatif.setup(st)
    out["whatif"] = {"ready": base is not None, "reason": whatif.why_not(st), "year": latest, "cases": []}
    if base is not None:
        before = whatif.rows_out(base)
        asked = [(f"Your case {n}" if len(scenarios) > 1 else "Your case", ch, None) for n, ch in enumerate(scenarios or [], 1)][:OWN_CASES]
        asked += [(p["name"], p["changes"], p["says"]) for p in whatif.presets_out(base)]
        for name, ch, says in asked:
            r = whatif.run(base, ch, name)
            if not r["changes"] or len(out["whatif"]["cases"]) == CASES:
                continue
            out["whatif"]["cases"].append({
                "name": name, "says": says or ", ".join(r["described"]), "summary": r["summary"], "notes": r["notes"],
                "rows": [{"name": b["name"], "now": b["shown"], "after": a["shown"], "change": a["change"], "good": a["good"], "moved": a["moved"]}
                         for b, a in zip(before, r["rows"], strict=True)],
                "flags_on": [f["title"] for f in r["flags_on"]], "flags_off": [f["title"] for f in r["flags_off"]]})
        out["whatif"]["assumptions"] = whatif.assumptions(base)

    # ---- Where every figure and passage came from
    docs = [d for d in c.documents if d.status == "ready" and (d.fiscal_year is None or d.fiscal_year >= years[0])]
    read_from = {}
    for doc_id, page in s.query(RawRow.document_id, RawRow.page_no).filter(RawRow.document_id.in_([d.id for d in docs]), RawRow.scope == st.scope).distinct():
        if page:
            read_from.setdefault(doc_id, set()).add(page)
    out["sources"] = [{"file": d.filename, "year": d.fiscal_year, "pages": d.page_count, "kind": "report" if d.ext == ".pdf" else "spreadsheet",
                       "statements": sorted(read_from.get(d.id, ())), "cited": sorted(cited.get(d.id, ()))} for d in docs]
    return out


def spans(pages: list[int]) -> str:
    """Page numbers as a person lists them: 129–131, 196, 198."""
    out, i = [], 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        out.append(str(pages[i]) if i == j else f"{pages[i]}–{pages[j]}")
        i = j + 1
    return ", ".join(out)
