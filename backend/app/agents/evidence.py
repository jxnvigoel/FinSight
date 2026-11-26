"""What an AI answer may rest on, and the check that it really does.

A sentence written by the AI stands only if every number in it is found in the evidence it cites.
The same rule is used everywhere the AI writes prose.
"""
import re

from sqlalchemy import text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.db.models import Page

_NUMBER = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def _norm(n: str) -> str:
    n = n.replace(",", "").rstrip(".")
    return n.rstrip("0").rstrip(".") if "." in n else n     # 40.0 and 40 are the same number


def numbers(s: str) -> set[str]:
    return {_norm(m.group(0)) for m in _NUMBER.finditer(s)}


def needed(sentence: str) -> set[str]:
    """The numbers a sentence must be able to show a source for.

    Let through: a lone digit, which is usually a count ("3 segments") that the source spells out in words, unless it carries a % sign;
    and a plain year ("in 2024"), which names a period and is not a figure.
    """
    out = set()
    for m in _NUMBER.finditer(sentence):
        raw, n = m.group(0).rstrip(","), _norm(m.group(0))
        percent = sentence[m.end():m.end() + 2].lstrip().startswith("%")
        if re.fullmatch(r"(19|20)\d\d", raw) and not percent:
            continue
        if len(n) > 1 or percent:
            out.add(n)
    return out


def missing(sentence: str, *sources: str) -> list[str]:
    have = set().union(*(numbers(s) for s in sources)) if sources else set()
    return sorted(needed(sentence) - have)


REASONS = ("increased", "decreased", "due", "account", "driven", "higher", "lower", "growth", "declined", "mainly", "primarily")


def _quoted(p: str) -> str:
    return '"' + p.replace('"', "") + '"'


def find_pages(s: Session, company_id: int, phrases: list[str], limit: int = 6, doc_ids: list[int] | None = None, near: tuple[str, ...] = ()) -> list[dict]:
    """Pages of the company's reports that mention any of the phrases, best first (full-text index, BM25).

    With `near`, a page counts only where a phrase sits within a dozen words of one of those words,
    which is how a sentence that explains a change is told from one that only prints the figure.
    """
    clean = [re.sub(r"[^\w\s&'’-]", " ", p).strip() for p in phrases]
    clean = [p for p in dict.fromkeys(clean) if p]
    if not clean:
        return []
    q = " OR ".join(_quoted(p) for p in clean)
    if near:   # "(Increase)/Decrease in trade receivables" is a line of the cash flow statement, not an explanation: leave those pages out
        q = "(" + " OR ".join(f"NEAR({_quoted(p)} {_quoted(w)}, 12)" for p in clean for w in near) + ') NOT "increase decrease" NOT "decrease increase"'
    only = f"AND f.document_id IN ({', '.join(str(int(i)) for i in doc_ids)})" if doc_ids else ""
    sql = ("SELECT f.document_id, f.page_no, {}, d.filename FROM pages_fts f "
           f"JOIN documents d ON d.id = f.document_id WHERE pages_fts MATCH :q AND d.company_id = :c {only} ORDER BY bm25(pages_fts) LIMIT :n")
    args = {"q": q, "c": company_id, "n": limit}
    try:
        found = s.execute(text(sql.format("snippet(pages_fts, 0, '[[', ']]', ' … ', 28)")), args).all()
    except DatabaseError:
        # SQLite's snippet() gives up (with a misleading "disk image is malformed") when two phrases stem to the same words
        # and overlap, as "business combination" and "business combinations" do. The search itself is fine: cut the snippet here.
        found = [(doc, page, _snippet(body, clean), name) for doc, page, body, name in s.execute(text(sql.format("f.text")), args)]
    return [{"document_id": doc, "page": page, "filename": name, "snippet": re.sub(r"\s+", " ", snip)} for doc, page, snip, name in found]


def _snippet(body: str, phrases: list[str], around: int = 110) -> str:
    """A cut of the page around the first phrase found, marked the way the search engine marks it."""
    flat = re.sub(r"\s+", " ", body or "").strip()
    hit = min((m for p in phrases if (m := re.search(re.escape(p), flat, re.I))), key=lambda m: m.start(), default=None)
    if not hit:
        return flat[:2 * around] + " …"
    return f"… {flat[max(0, hit.start() - around):hit.start()]}[[{hit.group(0)}]]{flat[hit.end():hit.end() + around]} …"


def passage(s: Session, document_id: int, page: int, phrases: list[str], near: tuple[str, ...] = (), size: int = 2500) -> str:
    """The part of a page to send to the AI: around the first place a phrase is found, with one of the `near` words close by if there is such a place."""
    row = s.query(Page).filter_by(document_id=document_id, page_no=page).first()
    flat = re.sub(r"\s+", " ", row.text or "").strip() if row else ""
    low = flat.lower()
    spots = sorted(m.start() for p in phrases if p for m in re.finditer(re.escape(p.lower()), low))
    at = next((i for i in spots if any(w in low[max(0, i - 120):i + 160] for w in near)), spots[0] if spots else 0)
    start = max(0, at - size // 4)
    return flat[start:start + size]


def searcher(s: Session, company_id: int, doc_ids: list[int]):
    """A page search tied to a set of reports, in the shape the flag investigation asks for."""
    def search(phrases: list[str], near: tuple[str, ...] = ()) -> list[dict]:
        return find_pages(s, company_id, phrases, 3, doc_ids, near) if doc_ids else []
    return search
