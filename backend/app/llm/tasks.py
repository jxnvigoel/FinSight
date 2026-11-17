"""The AI jobs used during extraction. Each one states in plain words what it sends."""
import difflib
from pathlib import Path

from pydantic import BaseModel

from app.accounting.items import BY_CODE, ITEMS, clean_label
from app.ingest.numbers import parse_number
from app.llm.client import ask

PROMPTS = Path(__file__).parent / "prompts"
STATEMENT_NAMES = {"BS": "balance sheet", "PL": "profit and loss statement", "CF": "cash flow statement"}


class ReadRow(BaseModel):
    label: str
    values: list[str]


class ReadTable(BaseModel):
    periods: list[int]
    rows: list[ReadRow]


class LabelMatch(BaseModel):
    id: int
    code: str | None


class LabelMatches(BaseModel):
    matches: list[LabelMatch]


def second_read(statement: str, images: list[bytes], pages: list[int], document_id: int) -> ReadTable:
    prompt = (PROMPTS / "second_read.v1.txt").read_text().format(statement=STATEMENT_NAMES[statement])
    where = ", ".join(map(str, sorted(set(pages))))
    return ask("Second reading", prompt, ReadTable, images=images, document_id=document_id,
               sent=f"Picture of page {where} ({STATEMENT_NAMES[statement]})").data


def map_labels(labels: list[tuple[str, str, str | None]], document_id: int) -> dict[int, str]:
    """labels: (statement, label, section). Only wording is sent, never figures."""
    used = {st for st, _, _ in labels}
    catalog = "\n".join(f"[{st}] " + "; ".join(f"{i.code}: {i.name}" for i in dict.fromkeys(BY_CODE[x.code] for x in ITEMS if x.statement == st))
                        for st in sorted(used))
    listing = "\n".join(f"{n}. [{st}] {label} (section: {section or 'unknown'})" for n, (st, label, section) in enumerate(labels))
    prompt = (PROMPTS / "map_labels.v1.txt").read_text().format(catalog=catalog, labels=listing)
    res = ask("Label matching", prompt, LabelMatches, document_id=document_id, sent=f"{len(labels)} line labels, no figures").data
    return {m.id: m.code for m in res.matches
            if m.code in BY_CODE and 0 <= m.id < len(labels) and BY_CODE[m.code].statement == labels[m.id][0]}


def compare(rows: list, read: ReadTable) -> int:
    """Mark each cell with whether the second reader saw the same figure. Returns the number of disagreements."""
    labels = [clean_label(r.label) for r in read.rows]
    used: set[int] = set()
    cursor = bad = 0
    for row in rows:
        want = clean_label(row.label)
        best, score = None, 0.75
        # Statements are read in order, so look near where the last match was found first.
        for i in sorted(range(len(labels)), key=lambda i: abs(i - cursor)):
            if i in used:
                continue
            s = difflib.SequenceMatcher(None, want, labels[i]).ratio() - 0.005 * abs(i - cursor)
            if s > score:
                best, score = i, s
        if best is None:
            continue
        used.add(best)
        cursor = best + 1
        seen = dict(zip(read.periods, read.rows[best].values, strict=False))
        for c in row.cells:
            if (t := seen.get(c.fiscal_year)) is None or t == "":
                continue
            c.second_text = t
            c.second_agrees = parse_number(t) == parse_number(c.text)
            bad += not c.second_agrees
    return bad
