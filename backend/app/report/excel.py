"""The figures behind the investor summary as a workbook, for a reader who wants to work on them. Values only: the sums are the app's, shown on its screens."""
import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.report.gather import scale

ADVICE = "Analysis, not investment advice. Worked out by fixed rules from the uploaded reports."
HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="0B5D45")
FORMAT = {"pct": "0.0%", "x": '0.00"×"', "days": '0" days"', "money": "#,##0", "number": "0.00"}
STATUS = {"flagged": "Raised", "clear": "Clear", "skipped": "Not run"}


def _sheet(wb: Workbook, name: str, head: list[str], widths: list[float], first: bool = False):
    ws = wb.active if first else wb.create_sheet()
    ws.title = name
    ws.append(head)
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for cell in ws[1]:
        cell.font, cell.fill, cell.alignment = HEAD, FILL, Alignment(vertical="center", wrap_text=True)
    ws.freeze_panes = "B2"
    return ws


def _wrap(ws, columns: str) -> None:
    for col in columns:
        for cell in ws[col][1:]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


def build(g: dict) -> bytes:
    if not g.get("ready"):
        raise ValueError(g.get("reason") or "There are no figures for this company yet.")
    cur, years = g["currency"], g["years"]
    per = scale(cur)[0]
    wb = Workbook()

    ws = _sheet(wb, "Summary", ["", ""], [26, 100], first=True)
    ws["A1"], ws["B1"] = "Investor summary", g["company"]
    h = g["health"]
    for label, value in [("Year", f"FY{g['year']}"), ("Accounts", (g["scope"] or "").capitalize()), ("Currency", cur), ("Year ended", g["period_end"]), ("Made on", g["made"]),
                         ("Overall", f"{h['word']} ({h['label']}): {h['headline']}" if h else "Not rated"), ("", ""), *[(a["name"], f"{a['word']}. {a['headline']}") for a in (h["areas"] if h else [])],
                         ("", ""), *[("Takeaway", t["text"]) for t in g["takeaways"]], ("", ""), ("Note", ADVICE)]:
        ws.append([label, value])
    for cell in ws["A"][1:]:
        cell.font = Font(bold=True)
    _wrap(ws, "B")

    ws = _sheet(wb, "Key figures", [f"Amounts in {g['unit']}", *[f"FY{y}" for y in years]], [34, *[14] * len(years)])
    for r in g["table"] + g["margins"]:
        ws.append([r["name"], *[None if v is None else (v / per if r["unit"] == "money" else v) for v in r["values"]]])
        for cell in ws[ws.max_row][1:]:
            cell.number_format = FORMAT[r["unit"]] if r["unit"] in FORMAT else "0.00"

    ws = _sheet(wb, "Ratios", ["Group", "Ratio", "How it is worked out", *[f"FY{y}" for y in years]], [20, 30, 58, *[16] * len(years)])
    ws.freeze_panes = "D2"
    for grp in g["groups"]:
        for r in grp["ratios"]:
            ws.append([grp["name"], r["name"], r["formula"], *[(v / per if r["unit"] == "money" else v) if v is not None else text for v, text in zip(r["values"], r["cells"], strict=True)]])
            for cell, v in zip(ws[ws.max_row][3:], r["values"], strict=True):
                if v is not None:
                    cell.number_format = FORMAT.get(r["unit"], "0.00")
                else:
                    cell.alignment = Alignment(horizontal="right")
    ws.append([])
    ws.append([f"Amounts are in {g['unit']}. Words in place of a figure say why there is none."])

    ws = _sheet(wb, "Red flags", ["Check", "Result", "Severity", "What was found", "Why it matters", "What to check next"], [44, 10, 10, 70, 60, 60])
    for f in g["flags"]["all"]:
        ws.append([f["title"], STATUS[f["status"]], (f["severity"] or "").capitalize(), f["summary"], f["why"], f["check"]])
    _wrap(ws, "ADEF")

    ws = _sheet(wb, "Claims", ["Check", "What was said", "Stated", "In the accounts", "Note", "File", "Page"], [16, 90, 18, 18, 60, 26, 8])
    for r in g["claims"]["rows"]:
        ws.append([r["word"], r["quote"].replace("[[", "").replace("]]", ""), r["said"], r["found"], r["note"], r["file"], r["page"]])
    if not g["claims"]["rows"]:
        ws.append([g["claims"]["headline"]])
    _wrap(ws, "BE")

    cases = g["whatif"]["cases"]
    ws = _sheet(wb, "What if", ["Measure", "Now", *[f"{c['name']}: {c['says']}" for c in cases]], [30, 18, *[30] * len(cases)])
    if cases:
        for i, first in enumerate(cases[0]["rows"]):
            ws.append([first["name"], first["now"], *[c["rows"][i]["after"] + (f" ({c['rows'][i]['change']})" if c["rows"][i]["moved"] and c["rows"][i]["change"] else "") for c in cases]])
        ws.append(["Flags it would raise", "", *["; ".join(c["flags_on"]) or "None" for c in cases]])
        ws.append(["Flags it would clear", "", *["; ".join(c["flags_off"]) or "None" for c in cases]])
        ws.append([])
        ws.append([f"FY{g['whatif']['year']} worked out again after one change, by fixed rules. It shows a direction and a rough size, not a forecast."])
    else:
        ws.append([g["whatif"]["reason"] or "No standard case fits the lines these accounts show."])
    for row in ws.iter_rows(min_row=2, min_col=2):
        for cell in row:
            cell.alignment = Alignment(horizontal="right", wrap_text=True, vertical="top")

    ws = _sheet(wb, "Sources", ["File", "Year", "Pages", "Statements read from pages", "Pages cited"], [36, 10, 8, 40, 50])
    for d in g["sources"]:
        ws.append([d["file"], f"FY{d['year']}" if d["year"] else "", d["pages"] or "", ", ".join(map(str, d["statements"])) if d["kind"] == "report" else "Its sheets", ", ".join(map(str, d["cited"]))])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
