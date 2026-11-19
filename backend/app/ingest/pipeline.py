"""Upload -> pages -> statements -> rows -> standard items -> checks. Each document runs once, in order."""
import logging
import re
import threading
from pathlib import Path

import pymupdf
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounting.items import SectionTracker, clean_label, is_total, match, row_kind
from app.accounting.rebuild import rebuild_company
from app.config import settings
from app.db.models import Company, Document, LabelMap, Page, RawCell, RawRow
from app.db.session import session
from app.ingest.detect import detect
from app.ingest.finder import Found, find_statements
from app.ingest.layout import clean_text, read_table, regions
from app.ingest.numbers import UNITS, parse_number
from app.ingest.sheets import read_workbook
from app.llm import tasks
from app.llm.client import AiUnavailable, available

log = logging.getLogger("finsight")
_one_at_a_time = threading.Lock()


class CannotRead(Exception):
    """A problem with the file itself. The message is shown to the user."""


def path_of(doc: Document) -> Path:
    return settings.uploads / f"{doc.id}{doc.ext}"


def company_key(name: str) -> str:
    n = re.sub(r"[^a-z0-9 ]", "", name.lower())
    return re.sub(r"\b(the|limited|ltd|inc|incorporated|corporation|corp|company|co|plc|llc)\b", "", n).replace(" ", "")


def process(document_id: int) -> None:
    with _one_at_a_time:
        try:
            with session() as s:
                d = s.get(Document, document_id)
                if not d:
                    return
                d.status, d.error, d.warnings = "processing", None, []
            _run(document_id)
        except CannotRead as e:
            _fail(document_id, str(e))
        except Exception:
            log.exception("processing document %s failed", document_id)
            _fail(document_id, "Something went wrong while reading this file. The details are in the backend log.")


def _fail(document_id: int, message: str) -> None:
    with session() as s:
        if d := s.get(Document, document_id):
            d.status, d.error, d.step = "failed", message, None


def _step(document_id: int, name: str, progress: float) -> None:
    with session() as s:
        if d := s.get(Document, document_id):
            d.step, d.progress = name, progress


def _run(document_id: int) -> None:
    with session() as s:
        doc = s.get(Document, document_id)
        path, ext, override, filename = path_of(doc), doc.ext, doc.unit_override, doc.filename
        kept = _corrections(doc)
        doc.rows.clear()
        doc.pages.clear()
        s.execute(text("DELETE FROM pages_fts WHERE document_id = :d"), {"d": document_id})
    warnings: list[str] = []
    read = _read_pdf if ext == ".pdf" else _read_sheet
    rows = read(document_id, path, filename, override, warnings)

    _step(document_id, "Matching lines to standard items", 0.8)
    _map_rows(rows, document_id, warnings)
    _step(document_id, "Checking the figures agree", 0.92)
    with session() as s:
        doc = s.get(Document, document_id)
        _restore(rows, kept)
        for n, r in enumerate(rows):
            r.order_no = n
        doc.rows.extend(rows)
        doc.fiscal_year = max((c.fiscal_year for r in rows for c in r.cells), default=None)
        doc.warnings, doc.status, doc.step, doc.progress = warnings, "ready", None, 1.0
        s.flush()
        rebuild_company(s, doc.company_id)


# ---- PDF -----------------------------------------------------------------------------------------


def _read_pdf(document_id: int, path: Path, filename: str, override: str | None, warnings: list[str]) -> list[RawRow]:
    _step(document_id, "Reading every page", 0.05)
    try:
        pdf = pymupdf.open(path)
    except (pymupdf.FileDataError, RuntimeError) as e:
        raise CannotRead("This PDF is damaged and cannot be opened.") from e
    if pdf.needs_pass:
        raise CannotRead("This PDF is password protected. Save an unlocked copy and upload that.")
    all_regions, texts = [], []
    for n, page in enumerate(pdf):
        regs = regions(page)
        all_regions += regs
        texts.append(clean_text(page.get_text()))
        if n % 20 == 0:
            _step(document_id, f"Reading page {n + 1} of {len(pdf)}", 0.05 + 0.4 * n / len(pdf))
    scanned = sum(len(t) < 40 for t in texts) > 0.5 * len(texts)
    with session() as s:
        doc = s.get(Document, document_id)
        doc.page_count, doc.is_scanned = len(pdf), scanned
        doc.pages.extend(Page(page_no=n + 1, text=t) for n, t in enumerate(texts))
        s.execute(text("INSERT INTO pages_fts (text, document_id, page_no) VALUES (:t, :d, :p)"),
                  [{"t": t, "d": document_id, "p": n + 1} for n, t in enumerate(texts)])
    if scanned:
        raise CannotRead("This PDF is a scan: its pages are pictures with no text. Scanned reports are not supported yet. "
                         "Most companies publish a text version on their investor page.")

    _step(document_id, "Finding the financial statements", 0.5)
    front = "\n".join(texts[:12])
    default = "consolidated" if re.search(r"SECURITIES AND EXCHANGE COMMISSION", front, re.I) else "standalone"
    found = find_statements(all_regions, default)
    meta = detect(texts, [texts[r.page_no - 1] for f in found for r in f.regions], filename)
    _apply_meta(document_id, meta, warnings)
    if not found:
        raise CannotRead("No balance sheet, profit and loss or cash flow statement was found in this PDF.")

    _step(document_id, "Reading the statements", 0.58)
    tables = {id(r): read_table(r) for f in found for r in f.regions}
    units = [t.unit for t in tables.values() if t and t.unit]
    common = max(set(units), key=units.count) if units else None
    if not common and not override:
        warnings.append("The report does not say whether figures are in crore, lakh or millions. Set the unit to get correct amounts.")
    rows: list[RawRow] = []
    per_statement: list[tuple[Found, list[RawRow]]] = []
    for f in found:
        got = _statement_rows(f, tables, override, common or "one", meta.country, warnings)
        rows += got
        per_statement.append((f, got))
    names = {f.statement for f in found}
    for st, label in tasks.STATEMENT_NAMES.items():
        if st not in names:
            warnings.append(f"No {label} was found.")
    with session() as s:
        doc = s.get(Document, document_id)
        doc.unit, doc.currency, doc.doc_type = override or common, meta.currency, meta.doc_type
    if meta.doc_type == "quarterly":
        warnings.append("This looks like a quarterly report. Only full-year columns are handled so far, so check the years below.")
    _second_opinion(document_id, pdf, per_statement, warnings)
    return rows


def _statement_rows(f: Found, tables: dict, override: str | None, fallback_unit: str, country: str | None, warnings: list[str]) -> list[RawRow]:
    out: list[RawRow] = []
    track = SectionTracker(f.statement)
    years: list[tuple[int, str]] = []
    for reg in f.regions:
        t = tables[id(reg)]
        if not t:
            continue
        unit = UNITS[override or t.unit or fallback_unit]  # what the user set beats what the page says
        cols = [(i, c.year, c.period_end) for i, c in enumerate(t.columns) if c.year]
        if cols:
            years = [(y, end or f"{y}-{'12-31' if country == 'US' else '03-31'}") for _, y, end in cols]
            idx = [i for i, _, _ in cols]
        elif years and len(t.columns) == len(years):  # a continuation page without its own header
            idx = list(range(len(years)))
        else:
            warnings.append(f"Page {reg.page_no}: could not tell which years the columns belong to, so it was skipped.")
            continue
        for r in t.rows:
            if not r.cells:
                track.heading(r.label)
            hit = match(r.label, f.statement, track.section, track.parent) if r.cells else None
            code, rank = hit or (None, 0)
            kind = row_kind(r.label, track.parent, code)
            m = unit if kind == "money" else 1
            row = RawRow(
                statement=f.statement, scope=f.scope, page_no=r.page_no, label=r.label, section=track.section, parent=track.parent,
                note_ref=r.note_ref, indent=r.indent, is_total=is_total(r.label), kind=kind,
                item_code=code, map_method="rule" if code else None, map_rank=rank, reader="layout",
            )
            for i, (y, end) in zip(idx, years, strict=True):
                if c := r.cells.get(i):
                    row.cells.append(RawCell(fiscal_year=y, period_end=end, text=c.text, bbox=c.bbox,
                                             value=None if c.value is None else c.value * m))
            out.append(row)
            track.after(code)
    return out


def _second_opinion(document_id: int, pdf: pymupdf.Document, statements: list[tuple[Found, list[RawRow]]], warnings: list[str]) -> None:
    if not available():
        return
    bad = 0
    for n, (f, rows) in enumerate(statements):
        if f.scope == "standalone" and any(g.scope == "consolidated" for g, _ in statements):
            continue  # consolidated figures drive the analysis; save the free quota for them
        _step(document_id, f"AI second reading: {tasks.STATEMENT_NAMES[f.statement]}", 0.62 + 0.16 * n / len(statements))
        pages = [r.page_no for r in f.regions]
        images = [pdf[p - 1].get_pixmap(dpi=150).tobytes("png") for p in dict.fromkeys(pages)]
        try:
            bad += tasks.compare([r for r in rows if r.cells], tasks.second_read(f.statement, images, pages, document_id))
        except AiUnavailable as e:
            warnings.append(f"The AI second reading was skipped. {e}")
            return
    if bad:
        warnings.append(f"The AI second reading saw {bad} figure{'s' if bad > 1 else ''} differently. They are marked for review.")


# ---- Spreadsheets --------------------------------------------------------------------------------


def _read_sheet(document_id: int, path: Path, filename: str, override: str | None, warnings: list[str]) -> list[RawRow]:
    _step(document_id, "Reading the spreadsheet", 0.2)
    try:
        tables, unit, words = read_workbook(path)
    except Exception as e:  # openpyxl raises many unrelated types for bad files
        raise CannotRead("This spreadsheet could not be opened. Save it again as .xlsx or .csv and retry.") from e
    if not tables:
        raise CannotRead("No statements were found. Each one needs a column of line names and a row of years (2024, FY24 or Mar-24).")
    meta = detect([words.replace("\n", " | ")], [], filename)  # keep cells apart: a sheet called "Balance Sheet" is not part of the name
    meta.doc_type = "spreadsheet"
    _apply_meta(document_id, meta, warnings)
    unit = override or unit
    if not unit:
        warnings.append("The file does not say what unit the figures are in. Set the unit to get correct amounts.")
    scope = "standalone" if re.search("standalone", words, re.I) else "consolidated"
    if not re.search("standalone|consolidated", words, re.I):
        warnings.append("The file does not say consolidated or standalone. It was treated as consolidated.")
    with session() as s:
        doc = s.get(Document, document_id)
        doc.unit, doc.currency, doc.doc_type, doc.page_count = unit, meta.currency, "spreadsheet", 0
    rows = []
    for t in tables:
        track = SectionTracker(t.statement)
        for r in t.rows:
            if not r.cells:
                track.heading(r.label)
            hit = match(r.label, t.statement, track.section, track.parent) if r.cells else None
            code, rank = hit or (None, 0)
            kind = row_kind(r.label, track.parent, code)
            m = UNITS[unit or "one"] if kind == "money" else 1
            row = RawRow(statement=t.statement, scope=scope, page_no=0, label=r.label, section=track.section, parent=track.parent,
                         is_total=is_total(r.label), kind=kind, item_code=code, map_method="rule" if code else None, map_rank=rank, reader="sheet")
            row.cells = [RawCell(fiscal_year=y, period_end=end or f"{y}-{'12-31' if meta.country == 'US' else '03-31'}", text=txt, value=v * m, source_ref=ref)
                         for y, end, txt, v, ref in r.cells]
            rows.append(row)
            track.after(code)
    return rows


# ---- Shared --------------------------------------------------------------------------------------


def _apply_meta(document_id: int, meta, warnings: list[str]) -> None:
    """Attach the document to the right company, renaming or merging the temporary one."""
    with session() as s:
        doc = s.get(Document, document_id)
        co = doc.company
        if meta.name and co.is_placeholder:
            twin = next((c for c in s.query(Company).filter(Company.id != co.id, Company.is_placeholder.is_(False))
                         if company_key(c.name) == company_key(meta.name)), None)
            if twin:
                doc.company = twin
                s.flush()
                s.refresh(co)
                if not co.documents:
                    s.delete(co)
                co = twin
            else:
                co.name, co.is_placeholder = meta.name, False
        elif meta.name and company_key(meta.name) != company_key(co.name):
            warnings.append(f"This report looks like it is from {meta.name}, not {co.name}. Check it is in the right workspace.")
        co.country = co.country or meta.country
        co.currency = co.currency or meta.currency
        if meta.is_financial:
            co.is_financial = True
            warnings.append("This looks like a bank or finance company. Ratios such as current ratio and EBITDA do not apply to it.")


def _map_rows(rows: list[RawRow], document_id: int, warnings: list[str]) -> None:
    """Saved choices first (yours, then earlier AI answers), then ask the AI about what is left."""
    with session() as s:
        saved = {(m.label, m.statement, m.section): m for m in s.query(LabelMap)}
    unknown: dict[tuple[str, str, str], list[RawRow]] = {}
    for r in rows:
        if not r.cells:
            continue
        key = (clean_label(r.label), r.statement, r.section or "")
        m = saved.get(key)
        if m and (m.method == "user" or not r.item_code):
            r.item_code, r.map_method, r.map_rank = m.item_code, m.method, -1 if m.method == "user" else 50
        elif not r.item_code and not r.is_total and r.kind == "money" and key[0]:
            unknown.setdefault(key, []).append(r)
    if not unknown or not available():
        return
    keys = list(unknown)[:80]
    try:
        answers = tasks.map_labels([(st, unknown[(lb, st, sec)][0].label, sec) for lb, st, sec in keys], document_id)
    except AiUnavailable as e:
        warnings.append(f"Some lines were left unmatched. {e}")
        return
    with session() as s:
        for n, key in enumerate(keys):
            code = answers.get(n)
            s.add(LabelMap(label=key[0], statement=key[1], section=key[2], item_code=code, method="ai"))
            if code:
                for r in unknown[key]:
                    r.item_code, r.map_method, r.map_rank = code, "ai", 50


def _cell_key(r: RawRow, c: RawCell) -> tuple:
    return r.statement, r.scope, r.page_no, clean_label(r.label), r.section, c.fiscal_year


def _corrections(doc: Document) -> dict[tuple, tuple[float | None, bool]]:
    return {_cell_key(r, c): (c.corrected_value, c.confirmed) for r in doc.rows for c in r.cells if c.corrected_value is not None or c.confirmed}


def _restore(rows: list[RawRow], kept: dict[tuple, tuple[float | None, bool]]) -> None:
    for r in rows:
        for c in r.cells:
            if k := kept.get(_cell_key(r, c)):
                c.corrected_value, c.confirmed = k


def reparse_value(doc: Document, row: RawRow, typed: str) -> float | None:
    """A correction is typed in the same unit the page uses."""
    v = parse_number(typed)
    if v is None:
        return None
    return v * (UNITS[doc.unit_override or doc.unit or "one"] if row.kind == "money" else 1)
