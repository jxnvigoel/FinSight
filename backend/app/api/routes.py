import hashlib
import re
from collections import Counter, defaultdict
from dataclasses import asdict
from functools import lru_cache
from typing import Annotated

import pymupdf
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, text
from sqlalchemy.orm import Session, selectinload

from app.accounting.bridge import NAMES, derive
from app.accounting.items import BY_CODE, ITEMS, clean_label
from app.accounting.rebuild import FOOT, rebuild_company
from app.agents import ask, explainer, scenarios
from app.agents.evidence import searcher
from app.analysis.claims import headline, tally
from app.analysis.compare import compare as compare_studies
from app.analysis.compare import names as short_names
from app.analysis.investigate import PLAYBOOKS, case_out, investigate
from app.analysis.ratios import GROUPS, RATIOS
from app.analysis.study import Study, management_claims
from app.analysis import whatif
from app.analysis.trends import build_series, changes, insights
from app.api.schemas import CellPatch, ChatIn, CompanyIn, DocumentPatch, RowPatch, SolveIn, WhatIfIn
from app.config import settings
from app.db.models import ChatMessage, ChatThread, Check, Company, Document, LabelMap, LineItem, LlmCall, Page, RawCell, RawRow
from app.db.session import get_db
from app.ingest.numbers import UNITS
from app.ingest.pipeline import path_of, process, reparse_value
from app.llm import client as llm
from app.report import excel as report_excel
from app.report import pdf as report_pdf
from app.report.gather import gather

router = APIRouter(prefix="/api")
# scope="function": commit before the response goes out. Otherwise the browser's refetch,
# sent the moment it hears "ok", can arrive before the change is saved and show the old figures.
Db = Annotated[Session, Depends(get_db, scope="function")]
TYPES = {".pdf", ".xlsx", ".xlsm", ".csv"}


def _get[M](s: Session, model: type[M], id_: int, what: str) -> M:
    if not (obj := s.get(model, id_)):
        raise HTTPException(404, f"{what} not found")
    return obj


# ---- AI status and privacy log -------------------------------------------------------------------


@router.get("/ai/status")
def ai_status():
    def one(p: str):
        lim = llm.limiters[p]
        return {"name": p, "model": llm.model_of(p), "has_key": llm.has_key(p), "refused": llm.refused.get(p) if llm.has_key(p) else None,
                "spent": llm._spent_words(p) if llm.has_key(p) and llm.out_for_today(p) else None,      # the provider said its own allowance for the day is used up
                "used_today": lim.used_today(), "daily_limit": lim.rpd}

    return {"enabled": settings.ai_enabled, "ready": llm.available(), "providers": [one("gemini"), one("groq")]}


class _Ping(BaseModel):
    answer: int


@router.post("/ai/test/{provider}")
def ai_test(provider: str):
    if provider not in llm.PROVIDERS:
        raise HTTPException(404, "Unknown provider")
    if not settings.ai_enabled:
        raise HTTPException(409, "AI is switched off in .env (AI_ENABLED=false).")
    if not llm.has_key(provider):
        raise HTTPException(409, f"Add {provider.upper()}_API_KEY to the .env file, then restart the backend.")
    try:
        llm._attempt(provider, "Reply with JSON: the sum of 2 and 3 in the field 'answer'.", [], _Ping,
                     task="Connection test", sent="The question 2 + 3", document_id=None)
    except llm.ProviderError as e:
        raise HTTPException(502, str(e)) from e
    return {"ok": True}


@router.get("/ai/log")
def ai_log(s: Db):
    calls = s.query(LlmCall).order_by(LlmCall.id.desc()).limit(200).all()
    names = dict(s.query(Document.id, Document.filename).all())
    return [{"id": c.id, "at": c.at, "provider": c.provider, "model": c.model, "task": c.task, "sent": c.sent,
             "document": names.get(c.document_id), "ok": c.ok, "error": c.error,
             "why": None if c.ok or not c.error else llm._plain(f"{c.provider}: {c.error}")} for c in calls]


# ---- Companies -----------------------------------------------------------------------------------


def _doc_out(d: Document) -> dict:
    return {
        "id": d.id, "company_id": d.company_id, "company_name": d.company.name, "filename": d.filename, "doc_type": d.doc_type,
        "fiscal_year": d.fiscal_year, "currency": d.currency, "unit": d.unit_override or d.unit, "unit_confirmed": bool(d.unit_override),
        "page_count": d.page_count, "status": d.status, "step": d.step, "progress": d.progress, "error": d.error,
        "warnings": d.warnings, "uploaded_at": d.uploaded_at, "is_pdf": d.ext == ".pdf",
    }


def _company_out(s: Session, c: Company) -> dict:
    items = s.query(LineItem).filter(LineItem.company_id == c.id, LineItem.is_active, LineItem.item_code.in_(["revenue", "pat"])).all()
    scopes = {i.scope for i in items}
    scope = "consolidated" if "consolidated" in scopes else next(iter(scopes), None)
    years = defaultdict(dict)
    for i in items:
        if i.scope == scope:
            years[i.fiscal_year][i.item_code] = i.value
    low = s.query(Check).filter_by(company_id=c.id, status="fail").count()
    all_scopes = sorted(x for (x,) in s.query(LineItem.scope).filter(LineItem.company_id == c.id, LineItem.is_active).distinct())
    return {
        "id": c.id, "name": c.name, "country": c.country, "currency": c.currency, "is_financial": c.is_financial,
        "documents": len(c.documents), "busy": any(d.status in {"queued", "processing"} for d in c.documents), "failed_checks": low, "scopes": all_scopes,
        "series": [{"year": y, "revenue": v.get("revenue"), "pat": v.get("pat")} for y, v in sorted(years.items())],
    }


@router.get("/companies")
def companies(s: Db):
    return [_company_out(s, c) for c in s.query(Company).order_by(Company.name)]


@router.post("/companies", status_code=201)
def create_company(body: CompanyIn, s: Db):
    c = Company(name=body.name.strip())
    s.add(c)
    s.flush()
    return _company_out(s, c)


@router.get("/companies/{cid}")
def company(cid: int, s: Db):
    c = _get(s, Company, cid, "Company")
    return _company_out(s, c) | {"document_list": [_doc_out(d) for d in c.documents]}


@router.patch("/companies/{cid}")
def rename_company(cid: int, body: CompanyIn, s: Db):
    c = _get(s, Company, cid, "Company")
    c.name, c.is_placeholder = body.name.strip(), False
    return _company_out(s, c)


@router.delete("/companies/{cid}", status_code=204)
def delete_company(cid: int, s: Db):
    c = _get(s, Company, cid, "Company")
    for d in list(c.documents):
        _remove_document(s, d)
    s.delete(c)


# ---- Documents -----------------------------------------------------------------------------------


@router.post("/documents", status_code=201)
async def upload(file: UploadFile, tasks: BackgroundTasks, s: Db, company_id: Annotated[int | None, Form()] = None):
    name = (file.filename or "report").replace("\\", "/").split("/")[-1][:200]
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in TYPES:
        raise HTTPException(415, "Upload a PDF, Excel (.xlsx) or CSV file." + (" Save old .xls files as .xlsx first." if ext == ".xls" else ""))
    limit = settings.max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"This file is larger than {settings.max_upload_mb} MB.")
    if ext == ".pdf" and b"%PDF" not in data[:1024]:
        raise HTTPException(415, "This file is named .pdf but is not a PDF.")
    sha = hashlib.sha256(data).hexdigest()
    if twin := s.query(Document).filter_by(sha256=sha).first():
        raise HTTPException(409, f"This file is already uploaded, under {twin.company.name}.")
    if company_id is None:
        c = Company(name=re.sub(r"[_-]+", " ", name.rsplit(".", 1)[0]).strip() or "New company", is_placeholder=True)
        s.add(c)
        s.flush()
    else:
        c = _get(s, Company, company_id, "Company")
    d = Document(company=c, filename=name, ext=ext, sha256=sha, status="queued", step="Waiting to start")
    s.add(d)
    s.flush()
    path_of(d).write_bytes(data)
    s.commit()
    tasks.add_task(process, d.id)
    return _doc_out(d)


@router.get("/documents/{did}")
def document(did: int, s: Db):
    return _doc_out(_get(s, Document, did, "Document"))


@router.patch("/documents/{did}")
def set_unit(did: int, body: DocumentPatch, tasks: BackgroundTasks, s: Db):
    d = _get(s, Document, did, "Document")
    d.unit_override = body.unit
    return _requeue(s, d, tasks)


@router.post("/documents/{did}/retry")
def retry(did: int, tasks: BackgroundTasks, s: Db):
    return _requeue(s, _get(s, Document, did, "Document"), tasks)


def _requeue(s: Session, d: Document, tasks: BackgroundTasks) -> dict:
    if d.status in {"queued", "processing"}:
        raise HTTPException(409, "This report is already being processed.")
    d.status, d.step, d.progress, d.error = "queued", "Waiting to start", 0, None
    s.commit()
    tasks.add_task(process, d.id)
    return _doc_out(d)


def _remove_document(s: Session, d: Document) -> None:
    path, cid = path_of(d), d.company_id
    s.execute(text("DELETE FROM pages_fts WHERE document_id = :d"), {"d": d.id})
    s.delete(d)
    s.flush()
    path.unlink(missing_ok=True)
    s.expire_all()
    rebuild_company(s, cid)


@router.delete("/documents/{did}", status_code=204)
def delete_document(did: int, s: Db):
    d = _get(s, Document, did, "Document")
    if d.status == "processing":
        raise HTTPException(409, "Wait for this report to finish processing, then delete it.")
    _remove_document(s, d)


@lru_cache(maxsize=48)
def _render(path: str, page_no: int, _mtime: float) -> bytes:
    with pymupdf.open(path) as pdf:
        if not 1 <= page_no <= len(pdf):
            raise HTTPException(404, "No such page")
        return pdf[page_no - 1].get_pixmap(dpi=130).tobytes("png")


@router.get("/documents/{did}/pages/{n}.png")
def page_image(did: int, n: int, s: Db):
    d = _get(s, Document, did, "Document")
    if d.ext != ".pdf":
        raise HTTPException(404, "Spreadsheets have no page picture")
    p = path_of(d)
    return Response(_render(str(p), n, p.stat().st_mtime), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---- Statements: what was printed, and what we made of it ----------------------------------------


@router.get("/documents/{did}/statements")
def statements(did: int, s: Db):
    d = _get(s, Document, did, "Document")
    rows = (s.query(RawRow).filter_by(document_id=did).options(selectinload(RawRow.cells)).order_by(RawRow.order_no).all())
    checks = s.query(Check).filter_by(document_id=did).all()
    tied: dict[tuple[str, int], set[str]] = defaultdict(set)  # item codes and sections proven by a passing check
    broken: dict[tuple[str, int], set[str]] = defaultdict(set)
    section_of = {v: k for k, v in FOOT.items()}
    for c in checks:
        if c.status not in {"pass", "fail"}:
            continue
        target = tied if c.status == "pass" else broken
        target[(c.scope, c.fiscal_year)] |= set(c.items)
        if c.code.startswith("FOOT_") and c.items:
            target[(c.scope, c.fiscal_year)].add("section:" + section_of[c.items[0]])
    used = {cid for (ids,) in s.query(LineItem.cell_ids).filter_by(document_id=did) for cid in ids}
    unit = UNITS[d.unit_override or d.unit or "one"]

    def cell(r: RawRow, c: RawCell) -> dict:
        key = (c.row.scope, c.fiscal_year)
        names = ({r.item_code} if r.item_code and c.id in used else set()) | ({f"section:{r.section}"} if r.section in FOOT and not r.is_total else set())
        names.add(f"row:{r.id}")  # lines that a sum down the column landed on
        ok, bad = bool(names & tied[key]), bool(names & broken[key])
        sure = c.confirmed or c.corrected_value is not None
        return {
            "id": c.id, "year": c.fiscal_year, "text": c.text, "value": c.effective,
            "shown": None if c.effective is None else c.effective / (unit if r.kind == "money" else 1),
            "bbox": c.bbox, "source_ref": c.source_ref, "corrected": c.corrected_value is not None, "confirmed": c.confirmed,
            "ties": ok, "second_text": c.second_text, "second_agrees": c.second_agrees,
            "disputed": bad and not ok,  # sits in a sum that does not add up, and nothing else vouches for it
            "review": not sure and (c.value is None or c.second_agrees is False or (bad and not ok)),
        }

    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r.scope, r.statement)].append({
            "id": r.id, "label": r.label, "page": r.page_no or None, "note": r.note_ref, "indent": r.indent, "is_total": r.is_total, "kind": r.kind,
            "section": r.section, "item_code": r.item_code, "item_name": BY_CODE[r.item_code].name if r.item_code else None,
            "map_method": r.map_method, "cells": [cell(r, c) for c in r.cells],
        })
    return {
        "document": _doc_out(d),
        "statements": [
            {"scope": sc, "statement": st, "pages": sorted({r["page"] for r in rs if r["page"]}),
             "years": sorted({c["year"] for r in rs for c in r["cells"]}, reverse=True), "rows": rs}
            for (sc, st), rs in groups.items()
        ],
        "checks": [_check_out(c) for c in checks],
    }


def _check_out(c: Check) -> dict:
    return {"id": c.id, "year": c.fiscal_year, "scope": c.scope, "code": c.code, "title": c.title, "status": c.status,
            "expected": c.expected, "actual": c.actual, "detail": c.detail, "items": c.items}


@router.get("/items")
def items():
    seen = {}
    for i in ITEMS:
        seen.setdefault(i.code, {"code": i.code, "name": i.name, "statement": i.statement})
    return list(seen.values())


@router.patch("/cells/{cid}")
def edit_cell(cid: int, body: CellPatch, s: Db):
    c = _get(s, RawCell, cid, "Figure")
    d = c.row.document
    if body.reset:
        c.corrected_value, c.confirmed = None, False
    elif body.value is not None:
        v = reparse_value(d, c.row, body.value)
        if v is None:
            raise HTTPException(422, "Type a number the way it is printed, for example 1,234.50 or (1,234.50).")
        c.corrected_value = None if c.value is not None and abs(v - c.value) < 1e-6 * max(abs(v), 1) else v
        c.confirmed = True
    elif body.confirm:
        c.confirmed = True
    s.flush()
    rebuild_company(s, d.company_id)
    return {"ok": True}


@router.patch("/rows/{rid}")
def map_row(rid: int, body: RowPatch, s: Db):
    r = _get(s, RawRow, rid, "Line")
    if body.item_code is not None and (body.item_code not in BY_CODE or BY_CODE[body.item_code].statement != r.statement):
        raise HTTPException(422, "That item does not belong to this statement.")
    key = {"label": clean_label(r.label), "statement": r.statement, "section": r.section or ""}
    m = s.query(LabelMap).filter_by(**key).first() or LabelMap(**key)
    m.item_code, m.method = body.item_code, "user"
    s.add(m)
    touched = {r.document.company_id}
    for other in s.query(RawRow).filter_by(statement=r.statement, section=r.section):  # same wording everywhere
        if clean_label(other.label) == key["label"]:
            other.item_code, other.map_method, other.map_rank = body.item_code, "user", -1
            touched.add(other.document.company_id)
    s.flush()
    for c in touched:
        rebuild_company(s, c)
    return {"ok": True}


# ---- Company figures across years ----------------------------------------------------------------


@router.get("/companies/{cid}/figures")
def figures(cid: int, s: Db, scope: str | None = None):
    c = _get(s, Company, cid, "Company")
    active = s.query(LineItem).filter_by(company_id=cid, is_active=True).all()
    scopes = sorted({i.scope for i in active})
    scope = scope if scope in scopes else (scopes[0] if scopes else None)
    by_year: dict[int, dict[str, LineItem]] = defaultdict(dict)
    for i in active:
        if i.scope == scope:
            by_year[i.fiscal_year][i.item_code] = i
    cells = {x.id: x for x in s.query(RawCell).options(selectinload(RawCell.row)).filter(
        RawCell.id.in_([cid_ for i in active if i.scope == scope for cid_ in i.cell_ids]))}

    def item_out(i: LineItem) -> dict:
        src = [{"cell_id": x, "document_id": i.document_id, "page": cells[x].row.page_no or None, "label": cells[x].row.label, "text": cells[x].text,
                "bbox": cells[x].bbox, "ref": cells[x].source_ref} for x in i.cell_ids if x in cells]
        return {"code": i.item_code, "name": BY_CODE[i.item_code].name, "kind": BY_CODE[i.item_code].kind, "value": i.value, "source_kind": i.kind,
                "confidence": i.confidence, "restates": i.restates, "sources": src}

    years = []
    for y in sorted(by_year, reverse=True):
        its = by_year[y]
        vals = {k: v.value for k, v in its.items()}
        years.append({
            "year": y, "period_end": next(iter(its.values())).period_end, "items": {k: item_out(v) for k, v in its.items()},
            "derived": [{"code": d.code, "name": d.name, "value": d.value, "formula": d.formula, "notes": d.notes, "na_reason": d.na_reason,
                         "parts": [{"code": p.code, "name": BY_CODE[p.code].name, "sign": p.sign, "value": p.value} for p in d.parts]}
                        for d in derive(vals)],
        })
    checks = s.query(Check).filter_by(company_id=cid, scope=scope).all() if scope else []
    return {"company": _company_out(s, c), "scope": scope, "scopes": scopes, "years": years, "checks": [_check_out(x) for x in checks]}


@router.get("/companies/{cid}/analysis")
def analysis(cid: int, s: Db, scope: str | None = None):
    """Ratios, trends, health, red flags and changes since last year. Worked out on request, so they always match the current figures."""
    c = _get(s, Company, cid, "Company")
    st = Study(s, c, scope)
    scope, scopes, data, ends, years, results, latest = st.scope, st.scopes, st.data, st.ends, st.years, st.results, st.latest
    health, flags, screens = st.health, st.flags, st.screens

    def name_of(code: str) -> str:
        return BY_CODE[code].name if code in BY_CODE else NAMES.get(code, code)

    def value_out(r) -> dict:
        return {"value": r.value, "label": r.label, "na_reason": r.na_reason, "basis": r.basis, "notes": r.notes,
                "inputs": [{"code": i.code, "name": i.name, "year": i.year, "value": i.value, "derived": i.derived} for i in r.inputs]}

    series = build_series(data, results)
    moved = changes(data[latest], data[latest - 1]) if latest and latest - 1 in data else []
    return {
        "company": _company_out(s, c), "scope": scope, "scopes": scopes, "years": years, "period_ends": ends,
        "groups": [{"key": g, "name": label, "ratios": [
            {"code": r.code, "name": r.name, "unit": r.unit, "formula": r.formula, "better": r.better, "meaning": r.meaning,
             "values": {y: value_out(results[r.code][y]) for y in years}} for r in RATIOS if r.group == g]} for g, label in GROUPS.items()],
        "series": [{"code": x.code, "name": x.name, "unit": x.unit, "points": [{"year": y, "value": v} for y, v in x.points],
                    "moves": [{"year": m.year, "pct": m.pct, "pp": m.pp, "words": m.words} for m in x.moves],
                    "cagr": x.cagr, "cagr_from": x.cagr_from, "cagr_to": x.cagr_to, "direction": x.direction, "change_pp": x.change_pp,
                    "up_years": x.up_years, "steps": len(x.moves)} for x in series],
        "insights": [{"tone": i.tone, "text": i.text, "codes": i.codes} for i in insights(series, c.is_financial)],
        "health": asdict(health) if health else None,
        "flags": [{**asdict(f), "can_investigate": f.status == "flagged" and f.code in PLAYBOOKS} for f in flags],
        "screens": [asdict(x) for x in screens],
        "changes": {"year": latest, "against": latest - 1 if moved else None,
                    "rows": [{"code": m.code, "name": name_of(m.code), "statement": m.statement, "before": m.before, "after": m.after, "change": m.change,
                              "pct": m.pct, "words": m.words, "material": m.material, "share": m.share}
                             for m in sorted(moved, key=lambda m: -m.share)]},
    }


@router.get("/companies/{cid}/flags/{code}/investigation")
def investigation(cid: int, code: str, s: Db, scope: str | None = None):
    """A raised flag followed to its likely causes: each possible explanation tested against the figures. Worked out on request, by rule."""
    c = _get(s, Company, cid, "Company")
    st = Study(s, c, scope)
    f = next((x for x in st.flags if x.code == code), None)
    if not f:
        raise HTTPException(404, "That check is not among the ones run for this company.")
    if f.status != "flagged":
        raise HTTPException(409, "This check did not raise a flag, so there is nothing to look into.")
    case = investigate(code, st.data, st.results, st.ends, c.currency, searcher(s, c.id, [d.id for d in st.docs]), st.screens)
    if not case:
        raise HTTPException(409, "This flag rests on the report's own words. The passage on the card is the evidence: read it.")
    return {"scope": st.scope, "flag": {"code": f.code, "title": f.title, "severity": f.severity, "summary": f.summary}, **case_out(case)}


@router.get("/companies/{cid}/claims")
def claims(cid: int, s: Db, scope: str | None = None):
    """Statements by management that carry a number about the year, each set against the figure from the statements. Found and checked by rule: no AI."""
    c = _get(s, Company, cid, "Company")
    st = Study(s, c, scope)
    found, read = management_claims(s, st)
    return {"scope": st.scope, "year": st.latest, "pages_read": read, "headline": headline(found), "counts": tally(found),
            "claims": [{k: v for k, v in asdict(x).items() if k != "key"} for x in found]}


def _summary(s: Session, c: Company, st: Study, told: dict | None = None) -> dict:
    """The plain-words summary. The rule-written part is always there; the AI part only if it was asked for before, or just now (`told`)."""
    pdfs = [d for d in st.docs if d.ext == ".pdf"]
    chosen = explainer.business_pages(st.pages)
    if told is None and chosen:
        told = explainer.business_saved(c.name, st.pages)
    if told:
        names = {d.id: d.filename for d in st.docs}
        for p in told["pages"]:
            p["filename"] = names.get(p["document_id"])
    why = (None if chosen else "The latest report is a spreadsheet, so there are no pages to read." if not pdfs
           else "No page in the latest report reads like a description of the business.")
    if why is None and not llm.available():
        why = llm.why_not()
    h = st.health
    return {
        "company": _company_out(s, c), "scope": st.scope, "year": st.latest,
        "verdict": {"rating": h.rating, "label": h.label, "headline": h.headline} if h else None,
        "sections": [asdict(x) for x in explainer.plain(st.data, st.results, h, st.flags, c.currency, c.is_financial)],
        "business": told,
        "ai": {"can_run": why is None, "reason": why,
               "sends": f"the text of page {', '.join(str(n) for _, n, _ in chosen)} of the FY{st.latest} report" if chosen else None},
    }


@router.get("/companies/{cid}/summary")
def summary(cid: int, s: Db, scope: str | None = None):
    c = _get(s, Company, cid, "Company")
    return _summary(s, c, Study(s, c, scope))


@router.post("/companies/{cid}/summary/business")
def summary_business(cid: int, s: Db, scope: str | None = None, fresh: bool = False):
    """Ask the AI what the company does, from a few pages of the latest report. This is the only part of the summary that leaves the laptop."""
    c = _get(s, Company, cid, "Company")
    st = Study(s, c, scope)
    try:
        told = explainer.business(c.name, st.pages, document_id=st.docs[0].id if st.docs else None, fresh=fresh)
    except llm.AiUnavailable as e:
        raise HTTPException(409, str(e)) from e
    return _summary(s, c, st, told)


# ---- The investor summary, to keep or send -------------------------------------------------------------

def _report(s: Session, cid: int, scope: str | None, cases: str | None, build, kind: str, ext: str) -> Response:
    c = _get(s, Company, cid, "Company")
    g = gather(s, c, scope, scenarios.decode(cases)[:4])
    if not g["ready"]:
        raise HTTPException(409, g["reason"])
    name = re.sub(r"[^A-Za-z0-9]+", "-", c.name).strip("-") or "company"
    return Response(build(g), media_type=kind, headers={"Content-Disposition": f'attachment; filename="{name}-FY{g["year"]}-investor-summary.{ext}"'})


@router.get("/companies/{cid}/report.pdf")
def report_as_pdf(cid: int, s: Db, scope: str | None = None, cases: Annotated[str | None, Query(alias="s", max_length=600)] = None):
    """The whole analysis as one PDF: health card, charts, ratios, red flags and where each leads, management's statements, what-if cases, sources.
    Rules and arithmetic only: no AI, and nothing leaves the laptop. `s` carries what-if cases the reader kept."""
    return _report(s, cid, scope, cases, report_pdf.build, "application/pdf", "pdf")


@router.get("/companies/{cid}/report.xlsx")
def report_as_workbook(cid: int, s: Db, scope: str | None = None, cases: Annotated[str | None, Query(alias="s", max_length=600)] = None):
    """The same figures as a workbook: key figures, every ratio, the checks, the claims, the what-if cases and the sources."""
    return _report(s, cid, scope, cases, report_excel.build, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx")


# ---- Ask anything ---------------------------------------------------------------------------------


@router.get("/compare")
def compare_two(a: int, b: int, s: Db, scope_a: str | None = None, scope_b: str | None = None,
                rate: float | None = Query(default=None, gt=0, le=1e6), rate_from: str | None = Query(default=None, max_length=8)):
    """Two companies side by side for the latest year both have. `rate` is how many units of the other currency one unit of `rate_from` buys."""
    if a == b:
        raise HTTPException(400, "Pick two different companies.")
    ca, cb = _get(s, Company, a, "Company"), _get(s, Company, b, "Company")
    sa, sb = Study(s, ca, scope_a), Study(s, cb, scope_b)
    if rate is not None and ca.currency != cb.currency and rate_from not in (ca.currency, cb.currency):
        raise HTTPException(400, f"The rate must be for {ca.currency} or {cb.currency}.")
    d = compare_studies(sa, sb, rate, rate_from)
    na, nb = short_names(ca.name, cb.name)

    def side(st: Study, year: int | None, short: str) -> dict:
        c, h = st.company, st.health
        return {"id": c.id, "name": c.name, "short": short, "country": c.country, "currency": c.currency, "is_financial": c.is_financial, "scope": st.scope, "scopes": st.scopes,
                "year": year, "period_end": st.ends.get(year) if year else None, "years": st.years,
                "health": {"rating": h.rating, "label": h.label, "headline": h.headline} if h else None,
                "flags": [{"code": f.code, "title": f.title, "severity": f.severity} for f in st.flags if f.status == "flagged"]}

    return {"a": side(sa, d["year_a"], na), "b": side(sb, d["year_b"], nb), "ready": d["verdict"] is not None, "same_year": d["same_year"], "currency": d.get("currency"),
            "areas": [asdict(x) for x in d["areas"]], "sizes": [asdict(x) for x in d["sizes"]], "charts": d["charts"], "health": d["health"],
            "verdict": d["verdict"], "caveats": d["caveats"]}


def _scenario_out(run: dict) -> dict:
    return {k: v for k, v in run.items() if k != "after"}


@router.get("/companies/{cid}/whatif")
def what_if(cid: int, s: Db, scope: str | None = None):
    """What a scenario starts from: the levers this company's statements allow, each row as it stands, and what the model assumes. Rules and arithmetic: no AI."""
    st = Study(s, _get(s, Company, cid, "Company"), scope)
    base = whatif.setup(st)
    if base is None:
        return {"scope": st.scope, "ready": False, "reason": whatif.why_not(st)}
    return {"scope": st.scope, "ready": True, "reason": None, **whatif.base_out(base)}


@router.post("/companies/{cid}/whatif")
def what_if_run(cid: int, body: WhatIfIn, s: Db):
    """Each scenario reworked from the latest year: the rows after it, the flags that switch on or off, and a sentence that says it."""
    st = Study(s, _get(s, Company, cid, "Company"), body.scope)
    base = whatif.setup(st)
    if base is None:
        raise HTTPException(409, whatif.why_not(st))
    return {"scope": st.scope, "year": base.year, "scenarios": [_scenario_out(whatif.run(base, x.changes, (x.name or "").strip() or None)) for x in body.scenarios]}


@router.post("/companies/{cid}/whatif/solve")
def what_if_solve(cid: int, body: SolveIn, s: Db):
    """The other way round: how far one lever can move before a measure crosses a line."""
    st = Study(s, _get(s, Company, cid, "Company"), body.scope)
    base = whatif.setup(st)
    if base is None:
        raise HTTPException(409, whatif.why_not(st))
    if body.lever not in whatif.BY_LEVER or body.row not in base.before or body.target != body.target or abs(body.target) == float("inf"):
        raise HTTPException(400, "That is not something this model can move or watch.")
    found = whatif.solve(base, body.lever, body.row, body.target, body.below, body.side)
    return {"scope": st.scope, "year": base.year, **{k: v for k, v in found.items() if k != "scenario"},
            "scenario": _scenario_out(found["scenario"]) if found.get("scenario") else None}


def _thread(s: Session, cid: int) -> ChatThread | None:
    return s.query(ChatThread).filter_by(company_id=cid).order_by(ChatThread.id.desc()).first()


def _message_out(m: ChatMessage) -> dict:
    return {"id": m.id, "role": m.role, "text": m.text, "at": m.created_at, **m.payload}


def _focus(kind: str | None, code: str | None, year: int | None = None) -> ask.Focus | None:
    """A focus is kept only if it points at something that exists."""
    if kind in ("health", "flags", "claims"):
        return ask.Focus(kind)
    if kind == "scenario":                             # its code is the changes of the last what-if, kept so that "and if costs also rise?" can build on it
        return ask.Focus(kind, code)
    if kind in ("flag", "topic") and code:
        return ask.Focus(kind, code) if kind == "flag" or code in ask.TOPICS else None
    known = code and (((kind, code) in ask.BY_KEY) or (kind == "ratio" and code in ask.BY_RATIO) or (kind == "figure" and (code in BY_CODE or code in NAMES)))
    return ask.Focus(kind, code, year) if known else None


def _ai_for_chat() -> dict:
    return {"can_run": llm.available(),
            "reason": None if llm.available() else "AI is switched off in .env (AI_ENABLED=false)." if not settings.ai_enabled else llm.refusal() or "No AI key is set. Add one in the .env file.",
            "sends": "your question, the figures behind the answer, and part of the text of up to three report pages"}


@router.get("/companies/{cid}/chat")
def chat(cid: int, s: Db, scope: str | None = None, kind: str | None = None, code: str | None = None, year: int | None = None):
    c = _get(s, Company, cid, "Company")
    st, t = Study(s, c, scope), _thread(s, cid)
    messages = s.query(ChatMessage).filter_by(thread_id=t.id).order_by(ChatMessage.id).all() if t else []
    given = _focus(kind, code, year)
    return {"messages": [_message_out(m) for m in messages], "starters": ask.starters(st, given) if st.data else ask.STARTERS[3:], "about": ask.about(st, given), "ai": _ai_for_chat()}


@router.post("/companies/{cid}/chat")
def chat_ask(cid: int, body: ChatIn, s: Db):
    c = _get(s, Company, cid, "Company")
    st, t = Study(s, c, body.scope), _thread(s, cid)
    past = s.query(ChatMessage).filter_by(thread_id=t.id).order_by(ChatMessage.id.desc()).limit(4).all()[::-1] if t else []
    last = next((m for m in reversed(past) if m.role == "assistant"), None)
    was = (last.payload.get("focus") or {}) if last else {}
    given = _focus(body.focus.kind, body.focus.code, body.focus.year) if body.focus else None
    reply = ask.answer(
        s, st, body.question, given=given,
        prior=_focus(was.get("kind"), was.get("code"), was.get("year")), prior_intent=last.payload.get("intent") if last else None,
        history="\n".join(f"{'Q' if m.role == 'user' else 'A'}: {m.text[:300]}" for m in past), use_ai=body.use_ai,
    )
    # Nothing is written before this point: an AI call logs itself on its own connection, and SQLite takes one writer at a time.
    if not t:
        t = ChatThread(company_id=cid, title=body.question.strip()[:80])
        s.add(t)
        s.flush()
    first = next((b["text"] for b in reply.blocks if b["type"] == "text"), "")
    # "Why did it change?" asked from a ratio's panel: keep what "it" was, so the conversation still reads right later.
    used = given is not None and reply.focus is not None and (reply.focus.kind, reply.focus.code) == (given.kind, given.code)
    asked = ChatMessage(thread_id=t.id, role="user", text=body.question.strip(), payload={"about": ask.about(st, given) if used else None})
    told = ChatMessage(thread_id=t.id, role="assistant", text=first, payload={
        "intent": reply.intent, "blocks": reply.blocks, "focus": asdict(reply.focus) if reply.focus else None,
        "suggestions": reply.suggestions, "source": reply.source, "sent": reply.sent, "scope": st.scope})
    s.add_all([asked, told])
    s.flush()
    return {"question": _message_out(asked), "answer": _message_out(told)}


@router.delete("/companies/{cid}/chat", status_code=204)
def chat_clear(cid: int, s: Db):
    _get(s, Company, cid, "Company")
    for t in s.query(ChatThread).filter_by(company_id=cid):
        s.delete(t)


@router.get("/companies/{cid}/search")
def search(cid: int, q: str, s: Db):
    words = re.findall(r"[\w₹$%.]+", q)[:12]
    if not words:
        return []
    found = s.execute(text(
        "SELECT f.document_id, f.page_no, snippet(pages_fts, 0, '[[', ']]', ' … ', 24), d.filename FROM pages_fts f "
        "JOIN documents d ON d.id = f.document_id WHERE pages_fts MATCH :q AND d.company_id = :c ORDER BY bm25(pages_fts) LIMIT 25"
    ), {"q": " ".join('"' + w.replace('"', "") + '"' for w in words), "c": cid})
    return [{"document_id": a, "page": b, "snippet": re.sub(r"\s+", " ", t), "filename": f} for a, b, t, f in found]
