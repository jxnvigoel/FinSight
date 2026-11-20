"""Builds one clean set of figures per company from everything extracted, then runs the checks."""
from collections import defaultdict

from sqlalchemy.orm import Session

from app.accounting.checks import Result, run_checks
from app.accounting.items import BY_CODE
from app.db.models import Check, Document, LineItem, RawCell, RawRow

FOOT = {"nc_assets": "total_nc_assets", "c_assets": "total_c_assets", "nc_liab": "total_nc_liab", "c_liab": "total_c_liab", "expenses": "total_expenses"}


def pick(rows: list[RawRow], fy: int) -> dict[str, list[RawCell]]:
    """Choose which printed lines supply each standard item for one year."""
    by_code: dict[str, list[tuple[int, int, RawCell]]] = defaultdict(list)
    for r in rows:
        if r.item_code:
            for c in r.cells:
                if c.fiscal_year == fy and c.effective is not None:
                    by_code[r.item_code].append((r.map_rank, r.order_no, c))
    out = {}
    for code, found in by_code.items():
        found.sort(key=lambda x: x[:2])
        out[code] = [c for *_, c in found] if BY_CODE[code].combine == "sum" else [found[0][2]]
    # "Total revenue" printed after other income is total income under another name.
    if "total_income" not in out and "other_income" in out and "revenue" in by_code:
        other_at = min(o for _, o, _ in by_code["other_income"])
        late = [c for _, o, c in by_code["revenue"] if o > other_at]
        early = [c for _, o, c in by_code["revenue"] if o < other_at]
        if late and early:
            out["total_income"], out["revenue"] = [late[0]], [early[0]]
    return out


def footings(rows: list[RawRow], fy: int) -> list[tuple[str, float, float, int]]:
    out = []
    for section, total_code in FOOT.items():
        printed = next((c.effective for r in rows if r.item_code == total_code for c in r.cells if c.fiscal_year == fy), None)
        total_at = next((r.order_no for r in rows if r.item_code == total_code), None)
        parts = [c.effective for r in rows if r.section == section and not r.is_total and r.order_no < (total_at or 0)
                 for c in r.cells if c.fiscal_year == fy and c.effective is not None]
        if printed is not None and len(parts) >= 2:
            out.append((total_code, sum(parts), printed, len(parts)))
    return out


# Check code -> (statement, part of it, the printed total it must land on, words for the title)
WALKS = {
    "SUM_CFO": ("CF", "operating", "cfo", "operating cash flow"),
    "SUM_CFI": ("CF", "investing", "cfi", "investing cash flow"),
    "SUM_CFF": ("CF", "financing", "cff", "financing cash flow"),
    "SUM_ASSETS": ("BS", "assets", "total_assets", "assets"),
    "SUM_EQUITY_LIAB": ("BS", "equity_liab", "total_equity_liab", "equity and liabilities"),
}


def walks(rows: list[RawRow], chosen: dict[str, list[RawCell]], fy: int) -> list[Result]:
    """Add every printed line down to a total and see whether it lands on the total.

    This is what vouches for lines no formula covers, such as capital expenditure or dividends paid.
    It only ever passes: statements with unusual subtotals simply go unvouched, they are not failed.
    """
    out = []
    assets_at = chosen["total_assets"][0].row.order_no if "total_assets" in chosen else None
    for code, (statement, part, total, words) in WALKS.items():
        if total not in chosen:
            continue
        target = chosen[total][0]
        end = target.row.order_no
        if statement == "CF":
            lines = [r for r in rows if r.statement == "CF" and r.section == part and r.order_no < end]
        elif part == "assets":
            lines = [r for r in rows if r.statement == "BS" and r.order_no < end]
        elif assets_at is not None:
            lines = [r for r in rows if r.statement == "BS" and assets_at < r.order_no < end]
        else:
            continue
        used = _walk(lines, fy, target.effective)
        if used:
            out.append(Result(code, f"All {len(used)} lines of {words} add up to the printed total", "pass", target.effective, target.effective,
                              "Agrees.", [total, *(f"row:{i}" for i in used)]))
    return out


def _walk(lines: list[RawRow], fy: int, total: float) -> list[int] | None:
    """Row ids that add up to `total`, or None. Subtotals are recognised by name, or by equalling the sum so far."""
    tol = 0.0005 * abs(total)
    acc = block = 0.0   # sum since the start, and since the last heading or subtotal
    leaves = in_block = 0
    used: list[int] = []
    for r in sorted(lines, key=lambda r: r.order_no):
        cell = next((c for c in r.cells if c.fiscal_year == fy), None)
        if not r.cells or r.is_total:
            block, in_block = 0.0, 0
            continue
        if cell is None or r.kind != "money":
            continue
        if cell.effective is None:
            return None  # an unreadable figure in the column: nothing can be vouched for
        x = cell.effective
        if (in_block >= 2 and abs(x - block) <= tol) or (leaves >= 2 and abs(x - acc) <= tol):
            block, in_block = 0.0, 0
        else:
            acc, block, leaves, in_block = acc + x, block + x, leaves + 1, in_block + 1
        used.append(r.id)
    return used if leaves >= 2 and abs(acc - total) <= tol else None


def _confidence(cells: list[RawCell], passed: bool, failed: bool) -> float:
    if all(c.confirmed or c.corrected_value is not None for c in cells):
        return 1.0
    score = 0.9
    score += 0.07 if passed else 0
    score -= 0.35 if failed else 0
    if any(c.second_agrees is False for c in cells):
        score -= 0.3
    elif all(c.second_agrees for c in cells):
        score += 0.03
    if any(c.row.map_method == "ai" for c in cells):
        score -= 0.1
    return round(max(0.05, min(score, 1.0)), 2)


def rebuild_company(s: Session, company_id: int) -> None:
    s.query(LineItem).filter_by(company_id=company_id).delete()
    s.query(Check).filter_by(company_id=company_id).delete()
    s.flush()
    docs = s.query(Document).filter_by(company_id=company_id, status="ready").all()
    # Newest report first: its figures win, and older reports only fill in what it does not cover.
    docs.sort(key=lambda d: (d.fiscal_year or 0, d.doc_type != "spreadsheet", d.id), reverse=True)
    active: dict[tuple[str, int, str], LineItem] = {}
    for d in docs:
        for scope in {r.scope for r in d.rows}:
            rows = [r for r in d.rows if r.scope == scope]
            for fy in sorted({c.fiscal_year for r in rows for c in r.cells}, reverse=True):
                chosen = pick(rows, fy)
                values = {code: sum(c.effective for c in cells) for code, cells in chosen.items()}
                results = run_checks(values, footings(rows, fy)) + walks(rows, chosen, fy)
                good = {i for r in results if r.status == "pass" for i in r.items}
                bad = {i for r in results if r.status == "fail" for i in r.items}
                for code, cells in chosen.items():
                    li = LineItem(
                        company_id=company_id, document_id=d.id, fiscal_year=fy, period_end=cells[0].period_end, scope=scope, item_code=code,
                        value=values[code], kind="corrected" if any(c.corrected_value is not None for c in cells) else "reported",
                        cell_ids=[c.id for c in cells], confidence=_confidence(cells, code in good, code in bad),
                    )
                    newer = active.get((scope, fy, code))
                    if newer:
                        li.is_active = False
                        if abs(newer.value - li.value) > 0.001 * max(abs(li.value), 1):
                            newer.restates = li.value
                            results.append(Result("CROSS_YEAR", f"{BY_CODE[code].name} matches the later report", "warn", newer.value, li.value,
                                                  "The later report shows a different figure for this year, so it was probably restated. The later one is used.", [code]))
                    else:
                        active[(scope, fy, code)] = li
                    s.add(li)
                for r in results:
                    s.add(Check(company_id=company_id, document_id=d.id, fiscal_year=fy, scope=scope, code=r.code, title=r.title, status=r.status,
                                expected=r.expected, actual=r.actual, detail=r.detail, items=r.items))
