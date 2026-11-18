"""Reads statement tables from the position of every word on the page.

The figures come straight from the PDF's own text, so they cannot be misread or invented.
"""
import re
import statistics
import unicodedata
from dataclasses import dataclass, field

import pymupdf

from app.ingest.numbers import DASHES, find_unit, is_amount, is_year, parse_number

MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_MONTH_DAY = re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?\b|\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH}\b", re.I)
_FY_RANGE = re.compile(r"^\(?(?:FY)?\s?(20\d{2})\s?[-–/]\s?(?:20)?(\d{2})\)?$", re.I)
_NOTE = re.compile(r"^\(?\d{1,2}(\.\d{1,2})?\)?(\(?[a-z]\)?|\([ivx]+\))?,?$", re.I)
_CURRENCY = {"$", "₹", "`", "Rs.", "Rs", "INR", "US$"}


@dataclass
class Word:
    x0: float
    y0: float
    x1: float
    y1: float
    text: str
    kind: str = "word"  # word / num / dash / year / pct
    prefix: str = ""  # a currency sign printed just before the figure

    @property
    def right(self) -> float:
        """Right edge of the digits. A closing bracket hangs outside the column."""
        return self.x1 - (0.33 * (self.y1 - self.y0) if self.text.endswith(")") else 0)


@dataclass
class Region:
    """A page, or one half of a two-page spread."""

    page_no: int
    width: float  # of the whole page, for turning positions into fractions
    height: float
    words: list[Word]
    lines: list[list[Word]] = field(default_factory=list)

    def line_text(self, n: int | None = None) -> list[str]:
        return [" ".join(w.text for w in ln) for ln in self.lines[:n]]


@dataclass
class Cell:
    text: str
    value: float | None
    bbox: list[float]


@dataclass
class Column:
    right: float
    left: float
    year: int | None = None
    period_end: str | None = None


@dataclass
class Row:
    label: str
    cells: dict[int, Cell]
    page_no: int
    indent: float = 0
    note_ref: str | None = None


@dataclass
class Table:
    columns: list[Column]
    rows: list[Row]
    unit: str | None
    head: str  # everything printed above the first figure


def clean_text(t: str) -> str:
    """Undo two common PDF font faults: 'fi' stored as one glyph, or as byte-swapped CJK characters."""
    if any("\u6100" <= c <= "\u7a00" for c in t):
        t = "".join(chr(ord(c) >> 8) if "\u6100" <= c <= "\u7a00" and ord(c) & 0xFF == 0 else c for c in t)
    return unicodedata.normalize("NFKC", t) if any("\ufb00" <= c <= "\ufb06" for c in t) else t


def _group_lines(words: list[Word]) -> list[list[Word]]:
    if not words:
        return []
    h = statistics.median(w.y1 - w.y0 for w in words)
    lines: list[list[Word]] = []
    mid = None
    for w in sorted(words, key=lambda w: (w.y0 + w.y1) / 2):
        m = (w.y0 + w.y1) / 2
        if mid is None or m - mid > 0.45 * h:
            lines.append([])
            mid = m
        lines[-1].append(w)
        mid = statistics.fmean((x.y0 + x.y1) / 2 for x in lines[-1])
    return [sorted(ln, key=lambda w: w.x0) for ln in lines]


def regions(page: pymupdf.Page) -> list[Region]:
    rot = page.rotation_matrix
    words = []
    # Section tabs printed sideways down the page edge would otherwise land inside table rows.
    sideways = []
    for b in page.get_text("dict", flags=0)["blocks"]:
        for ln in b.get("lines", []):
            dx, dy = ln["dir"]
            if abs(dx * rot.a + dy * rot.c) < 0.7:
                sideways.append(pymupdf.Rect(ln["bbox"]) + (-1, -1, 1, 1))
    for x0, y0, x1, y1, t, *_ in page.get_text("words"):
        r = pymupdf.Rect(x0, y0, x1, y1) * rot
        r.normalize()
        if any(sw.contains(pymupdf.Rect(x0, y0, x1, y1)) for sw in sideways):
            continue
        if t := t.strip("\u00a0\u2003\u2002\u2009 "):
            words.append(Word(r.x0, r.y0, r.x1, r.y1, clean_text(t)))
    w, h = page.rect.width, page.rect.height
    parts = [words]
    if w > 1.15 * h and words:
        # A spread has an empty gutter down the middle; a genuinely wide table does not.
        mid = w / 2
        crossing = sum(1 for x in words if x.x0 < mid + 4 and x.x1 > mid - 4)
        left, right = [x for x in words if x.x1 <= mid], [x for x in words if x.x0 >= mid]
        if crossing <= 2 and len(left) > 15 and len(right) > 15:
            parts = [left, right]
    out = []
    for p in parts:
        reg = Region(page.number + 1, w, h, p)
        reg.lines = _group_lines(p)
        out.append(reg)
    return out


def _classify(line: list[Word]) -> list[Word]:
    """Glue split brackets back on, drop currency signs, and tag each word."""
    out: list[Word] = []
    i = 0
    prefix = ""
    while i < len(line):
        w = line[i]
        t = w.text
        nxt = line[i + 1] if i + 1 < len(line) else None
        near = nxt is not None and nxt.x0 - w.x1 < 2.5 * (w.y1 - w.y0)
        if t in _CURRENCY and nxt and (is_amount(nxt.text.lstrip("(")) or nxt.text in DASHES | {"("}):
            prefix = t
            i += 1
            continue
        t2 = t.lstrip("$₹`")
        if t2 != t and (is_amount(t2) or t2 in DASHES):
            prefix, t = t[: len(t) - len(t2)], t2
        if t in {"(", "($"} and near and is_amount(nxt.text):
            w = Word(w.x0, min(w.y0, nxt.y0), nxt.x1, max(w.y1, nxt.y1), "(" + nxt.text)
            t = w.text
            i += 1
            nxt = line[i + 1] if i + 1 < len(line) else None
        else:
            w = Word(w.x0, w.y0, w.x1, w.y1, t)
        if t.startswith("(") and is_amount(t) and not t.endswith(")") and nxt and nxt.text.startswith(")"):
            w = Word(w.x0, w.y0, nxt.x1, w.y1, t + ")")
            if nxt.text.startswith(")%"):
                w.kind = "pct"
            t = w.text
            i += 1
        if w.kind != "pct":
            if is_year(t):
                w.kind = "year"
            elif is_amount(t):
                w.kind = "pct" if nxt and nxt.text == "%" else "num"
            elif t in DASHES:
                w.kind = "dash"
        w.prefix, prefix = prefix, ""
        out.append(w)
        i += 1
    return out


def _find_columns(lines: list[list[Word]]) -> tuple[list[Column], tuple[float, float] | None]:
    """Columns of figures, plus the horizontal band holding note references (if there is one)."""
    nums = sorted((w for ln in lines for w in ln if w.kind == "num"), key=lambda w: w.right)
    groups: list[list[Word]] = []
    for w in nums:
        if groups and w.right - groups[-1][-1].right <= 12:
            groups[-1].append(w)
        else:
            groups.append([w])
    if not groups:
        return [], None
    notes = None
    most = max(len(g) for g in groups)
    groups = [g for g in groups if len(g) >= max(3, 0.3 * most)]
    # Note references form their own column on the left: small, plain, never with separators.
    while len(groups) > 1 and sum(bool(_NOTE.match(w.text)) for w in groups[0]) >= 0.85 * len(groups[0]):
        rest = [w for g in groups[1:] for w in g]
        if sum(bool(_NOTE.match(w.text)) for w in rest) > 0.6 * len(rest):
            break
        g = groups.pop(0)
        notes = (min(w.x0 for w in g) - 3, max(w.x1 for w in g) + 3)
    return [Column(statistics.median(w.right for w in g), min(w.x0 for w in g)) for g in groups], notes


def _year_of(w: Word) -> int | None:
    if m := _FY_RANGE.match(w.text):
        return int(m[1][:2] + m[2])
    t = w.text.strip("(),.:*#")
    return int(t) if is_year(t) else None


def _assign_years(cols: list[Column], head: list[list[Word]]) -> None:
    """Match each column to the year printed above it, then add the day and month."""
    best: dict[int, int] = {}
    for ln in head:
        found: dict[int, int] = {}
        for w in ln:
            if (y := _year_of(w)) is None:
                continue
            centre = (w.x0 + w.x1) / 2
            i = min(range(len(cols)), key=lambda i: abs((cols[i].left + cols[i].right) / 2 - centre))
            c = cols[i]
            if c.left - 45 <= centre <= c.right + 30:
                found[i] = y
        # The line nearest the table wins ties, which skips years in the page title.
        if len(found) >= max(len(best), 1) and len(set(found.values())) == len(found):
            best = found
    text = " ".join(w.text for ln in head for w in ln)
    dates = [((m[1] or m[4])[:3].lower(), int(m[2] or m[3])) for m in _MONTH_DAY.finditer(text)]
    month, day = statistics.mode(dates) if dates else (None, None)
    own = _dates_above(cols, head)
    for i, y in best.items():
        cols[i].year = y
        mo, d = own.get(i, (month, day))
        if mo and 1 <= d <= 31:
            cols[i].period_end = f"{y}-{MONTHS.index(mo) + 1:02d}-{d:02d}"


def _dates_above(cols: list[Column], head: list[list[Word]]) -> dict[int, tuple[str, int]]:
    """The day and month printed above each column. A 52-53 week year ends on a different day each time, so each column keeps its own."""
    found: dict[int, tuple[str, int]] = {}
    for ln in head:
        for a, b in zip(ln, ln[1:], strict=False):
            m = _MONTH_DAY.fullmatch(f"{a.text} {b.text}".strip(" ,.:"))
            if not m:
                continue
            centre = (a.x0 + b.x1) / 2
            i = min(range(len(cols)), key=lambda i: abs((cols[i].left + cols[i].right) / 2 - centre))
            if cols[i].left - 45 <= centre <= cols[i].right + 30:
                found[i] = ((m[1] or m[4])[:3].lower(), int(m[2] or m[3]))
    return found


_CONNECTOR = re.compile(r"(\b(and|of|for|in|the|from|to|than|on|by|with|or|other|net)|,|-|–)$", re.I)


_END = re.compile(
    r"^(summary of|see accompanying|(the )?accompanying|as per our|refer to notes|in terms of|"
    r"for and on behalf|notes?( to|:?$)|(significant|material) accounting|for [A-Z][\w. &]+ (llp|co))",
    re.I,
)


def read_table(reg: Region) -> Table | None:
    lines = [_classify(ln) for ln in reg.lines]
    cols, notes = _find_columns(lines)
    if not cols:
        return None

    def column_of(w: Word) -> int | None:
        i = min(range(len(cols)), key=lambda i: abs(cols[i].right - w.right))
        return i if abs(cols[i].right - w.right) <= 14 else None

    first = None
    for n, ln in enumerate(lines):
        hits = {column_of(w) for w in ln if w.kind == "num" and not re.fullmatch(r"\d{1,2}", w.text)} - {None}
        if hits and any(re.search(r"[A-Za-z]{3}", w.text) for w in ln):
            first = n
            break
    if first is None:
        return None
    # Section headings such as "ASSETS" sit above the first figure but belong to the table.
    start = first
    last_year_line = max((n for n in range(first) if any(_year_of(w) for w in lines[n])), default=None)
    if last_year_line is not None:
        start = last_year_line + 1
    _assign_years(cols, lines[:start] if start else lines[:first])

    if any(c.year for c in cols):
        # A leading column with no year above it, next to columns that have one, holds note references.
        while cols[0].year is None:
            c = cols.pop(0)
            notes = (c.left - 3, c.right + 6)
    label_edge = cols[0].left - 2
    height = statistics.median(w.y1 - w.y0 for ln in lines for w in ln)
    margin = min((w.x0 for ln in lines[start:] for w in ln), default=0)
    rows: list[Row] = []
    pending: tuple[str, float, str | None] | None = None  # label waiting for its figures: text, indent, note
    prev_y = None

    def flush() -> None:
        nonlocal pending
        if pending:
            rows.append(Row(pending[0], {}, reg.page_no, pending[1], pending[2]))
            pending = None

    for ln in lines[start:]:
        cells: dict[int, Cell] = {}
        rest: list[Word] = []
        for w in ln:
            i = column_of(w) if w.kind in {"num", "dash", "year"} else None
            if i is not None and w.x0 > label_edge - 6 and i not in cells:
                box = [w.x0 / reg.width, w.y0 / reg.height, w.x1 / reg.width, w.y1 / reg.height]
                cells[i] = Cell(w.text, parse_number(w.text), [round(v, 5) for v in box])
            elif w.x0 < label_edge:
                rest.append(w)
        note = None
        if notes:
            in_band = [w for w in rest if w.x0 >= notes[0] - 8 and w.x1 <= notes[1] + 20 and _NOTE.match(w.text)]
            if in_band:
                note = " ".join(w.text for w in in_band)
                rest = [w for w in rest if w not in in_band]
        for k in range(len(rest) - 1, 0, -1):  # "Inventories ........ 11"
            if rest[k].x0 - rest[k - 1].x1 > 2 * height:
                tail = " ".join(w.text for w in rest[k:])
                if not note and all(_NOTE.match(w.text) or w.text in {"&", "and", ",", "to"} for w in rest[k:]):
                    note, rest = tail, rest[:k]
                break
        label = " ".join(w.prefix + w.text for w in rest).strip()
        y = statistics.fmean((w.y0 + w.y1) / 2 for w in ln)
        close = prev_y is not None and y - prev_y < 1.9 * height
        prev_y = y
        indent = round((rest[0].x0 - margin) / reg.width, 4) if rest else 0
        wraps = bool(label) and (label[0].islower() or label[0] in "()") and not re.match(r"^\(?([ivx]+|[a-z])\)", label)

        if not cells:
            if not label or re.fullmatch(r"[\d\W]+", label):
                continue
            if _END.match(label):
                break
            if close and wraps:
                if pending:
                    pending = (f"{pending[0]} {label}", pending[1], pending[2] or note)
                elif rows and rows[-1].cells:
                    rows[-1].label += " " + label
                continue
            flush()
            pending = (label, indent, note)
            continue
        if _END.match(label):
            break
        if pending:
            joins = not label or wraps or _CONNECTOR.search(pending[0]) or pending[0].count("(") > pending[0].count(")")
            if joins and close:
                label, indent, note = f"{pending[0]} {label}".strip(), pending[1], note or pending[2]
                pending = None
            else:
                flush()
        if label:  # figures with no label are unlabelled subtotals or page numbers
            rows.append(Row(label, cells, reg.page_no, indent, note))
    flush()
    head = " ".join(w.text for ln in lines[:start] for w in ln)
    return Table(cols, rows, find_unit(head), head)
