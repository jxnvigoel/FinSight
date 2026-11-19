"""Reads statements from Excel and CSV files, including several statements stacked on one sheet."""
import csv
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

import openpyxl
from openpyxl.utils import get_column_letter

from app.accounting.items import clean_label
from app.ingest.finder import KEYS, TITLES
from app.ingest.layout import MONTHS
from app.ingest.numbers import find_unit, parse_number


@dataclass
class SheetRow:
    label: str
    cells: list[tuple[int, str, str, float | None, str]]  # fiscal year, period end, printed text, value, sheet!cell


@dataclass
class SheetTable:
    statement: str
    sheet: str
    rows: list[SheetRow] = field(default_factory=list)


def _period(v: object) -> tuple[int, str | None] | None:
    if isinstance(v, datetime | date):
        return v.year, v.strftime("%Y-%m-%d")
    t = str(v).strip() if v is not None else ""
    if m := re.fullmatch(r"(?:FY)?\s?(20\d{2})\s?[-–/]\s?(?:20)?(\d{2})", t, re.I):
        return int(m[1][:2] + m[2]), None
    if m := re.fullmatch(r"(?:FY\s?)?((?:19|20)\d{2})(?:\.0)?[AE]?", t, re.I):
        return int(m[1]), None
    if m := re.fullmatch(r"FY\s?'?(\d{2})[AE]?", t, re.I):
        return 2000 + int(m[1]), None
    if m := re.search(r"\b([A-Za-z]{3})[a-z]*[\s\-,']*(?:\d{1,2},?\s+)?((?:20)?\d{2})$", t):
        if m[1].lower() in MONTHS:
            y, mo = int(m[2]) if len(m[2]) == 4 else 2000 + int(m[2]), MONTHS.index(m[1].lower()) + 1
            last = [31, 29 if y % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1]
            return y, f"{y}-{mo:02d}-{last:02d}"
    return None


def _title(label: str) -> str | None:
    if len(label) > 90:
        return None
    return next((st for st, rx in TITLES.items() if re.search(rx, label, re.I)), "CF" if re.fullmatch(r"cash flows?:?", label.strip(), re.I) else None)


def _guess(rows: list[SheetRow]) -> str | None:
    labels = [clean_label(r.label) for r in rows]
    score = {st: sum(any(re.fullmatch(k, lb) for lb in labels) for k in ks) for st, ks in KEYS.items()}
    st = max(score, key=score.get)
    return st if score[st] >= 2 else None


def _load(path: Path) -> list[tuple[str, list[list[object]]]]:
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as f:
            return [("CSV", [list(r) for r in csv.reader(f)])]
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb]


def read_workbook(path: Path) -> tuple[list[SheetTable], str | None, str]:
    """Returns the tables found, the unit if the file states one, and all its text."""
    tables: list[SheetTable] = []
    text: list[str] = []
    for name, grid in _load(path):
        text.append(name)
        current: SheetTable | None = None
        periods: dict[int, tuple[int, str]] = {}
        label_col = 0

        def close() -> None:
            nonlocal current
            if current and sum(bool(r.cells) for r in current.rows) >= 3:
                current.statement = current.statement or _guess(current.rows) or ""
                if current.statement:
                    tables.append(current)
            current = None

        for rn, raw in enumerate(grid, 1):
            row = [None if v is None or (isinstance(v, str) and not v.strip()) else v for v in raw]
            text += [v for v in row if isinstance(v, str)]
            found = {i: p for i, v in enumerate(row) if v is not None and (p := _period(v))}
            words = [(i, v) for i, v in enumerate(row) if isinstance(v, str) and i not in found]
            if len(found) >= 2 or (len(found) == 1 and not any(isinstance(v, int | float) and i not in found for i, v in enumerate(row)) and not periods):
                periods = {i: (y, end or "") for i, (y, end) in found.items()}
                if current is None or any(r.cells for r in current.rows):
                    close()
                    current = SheetTable(_title(name) or "", name)
                continue
            label = str(words[0][1]).strip() if words else ""
            if words and not any(isinstance(v, int | float) for v in row) and (st := _title(label)):
                close()
                current = SheetTable(st, name)
                continue
            if not periods or not words:
                continue
            label_col = words[0][0]
            if current is None:
                current = SheetTable(_title(name) or "", name)
            cells = []
            for i, (y, end) in periods.items():
                if i >= len(row) or i == label_col or row[i] is None:
                    continue
                v = float(row[i]) if isinstance(row[i], int | float) else parse_number(str(row[i]))
                if v is not None:
                    cells.append((y, end, str(row[i]), v, f"{name}!{get_column_letter(i + 1)}{rn}"))
            current.rows.append(SheetRow(label, cells))
        close()
    joined = "\n".join(text)
    return tables, find_unit(joined), joined
