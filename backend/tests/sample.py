"""A small, self-consistent annual report used by the tests, as a PDF, a workbook or a CSV."""
import io
import textwrap

import openpyxl
import pymupdf
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

NAME = "Sample Widgets Limited"
H = None  # a heading row

PL = [
    ("Revenue from operations", "1,000.00", "900.00"),
    ("Other income", "20.00", "15.00"),
    ("Total income", "1,020.00", "915.00"),
    ("Expenses", H, H),
    ("Cost of materials consumed", "500.00", "460.00"),
    ("Employee benefits expense", "120.00", "110.00"),
    ("Finance costs", "30.00", "28.00"),
    ("Depreciation and amortisation expense", "50.00", "45.00"),
    ("Other expenses", "170.00", "152.00"),
    ("Total expenses", "870.00", "795.00"),
    ("Profit before tax", "150.00", "120.00"),
    ("Tax expense", H, H),
    ("Current tax", "35.00", "28.00"),
    ("Deferred tax", "3.00", "2.00"),
    ("Total tax expense", "38.00", "30.00"),
    ("Profit for the year", "112.00", "90.00"),
    ("Basic earnings per equity share (in Rs.)", "11.20", "9.00"),
]
BS = [
    ("ASSETS", H, H),
    ("Non-current assets", H, H),
    ("Property, plant and equipment", "600.00", "560.00"),
    ("Other non-current assets", "40.00", "35.00"),
    ("Total non-current assets", "640.00", "595.00"),
    ("Current assets", H, H),
    ("Inventories", "150.00", "140.00"),
    ("Trade receivables", "180.00", "160.00"),
    ("Cash and cash equivalents", "60.00", "45.00"),
    ("Other current assets", "20.00", "20.00"),
    ("Total current assets", "410.00", "365.00"),
    ("Total assets", "1,050.00", "960.00"),
    ("EQUITY AND LIABILITIES", H, H),
    ("Equity", H, H),
    ("Equity share capital", "100.00", "100.00"),
    ("Other equity", "500.00", "410.00"),
    ("Total equity", "600.00", "510.00"),
    ("Liabilities", H, H),
    ("Non-current liabilities", H, H),
    ("Borrowings", "200.00", "220.00"),
    ("Provisions", "20.00", "18.00"),
    ("Total non-current liabilities", "220.00", "238.00"),
    ("Current liabilities", H, H),
    ("Borrowings", "60.00", "55.00"),
    ("Trade payables", "140.00", "130.00"),
    ("Other current liabilities", "30.00", "27.00"),
    ("Total current liabilities", "230.00", "212.00"),
    ("Total equity and liabilities", "1,050.00", "960.00"),
]
CF = [
    ("A. Cash flow from operating activities", H, H),
    ("Profit before tax", "150.00", "120.00"),
    ("Depreciation and amortisation expense", "50.00", "45.00"),
    ("Finance costs", "30.00", "28.00"),
    ("Changes in working capital", "(27.00)", "(18.00)"),
    ("Cash generated from operations", "203.00", "175.00"),
    ("Income taxes paid", "(33.00)", "(27.00)"),
    ("Net cash generated from operating activities", "170.00", "148.00"),
    ("B. Cash flow from investing activities", H, H),
    ("Purchase of property, plant and equipment", "(95.00)", "(80.00)"),
    ("Interest received", "5.00", "4.00"),
    ("Net cash used in investing activities", "(90.00)", "(76.00)"),
    ("C. Cash flow from financing activities", H, H),
    ("Repayment of borrowings", "(15.00)", "(10.00)"),
    ("Dividends paid", "(22.00)", "(20.00)"),
    ("Finance costs paid", "(28.00)", "(27.00)"),
    ("Net cash used in financing activities", "(65.00)", "(57.00)"),
    ("Net increase in cash and cash equivalents", "15.00", "15.00"),
    ("Cash and cash equivalents at the beginning of the year", "45.00", "30.00"),
    ("Cash and cash equivalents at the end of the year", "60.00", "45.00"),
]
STATEMENTS = [
    ("Balance Sheet", "as at March 31, 2024", ("As at", "As at"), BS),
    ("Statement of Profit and Loss", "for the year ended March 31, 2024", ("Year ended", "Year ended"), PL),
    ("Statement of Cash Flows", "for the year ended March 31, 2024", ("Year ended", "Year ended"), CF),
]
CRORE = 1e7
# What a correct reading gives, in rupees.
EXPECTED = {
    2024: {"revenue": 1000, "other_income": 20, "total_income": 1020, "total_expenses": 870, "finance_cost": 30, "depreciation": 50,
           "pbt": 150, "tax": 38, "pat": 112, "total_assets": 1050, "total_equity": 600, "borrowings_nc": 200, "borrowings_c": 60,
           "cash": 60, "payables": 140, "cfo": 170, "capex": -95, "dividends_paid": -22, "closing_cash": 60},
    2023: {"revenue": 900, "pbt": 120, "pat": 90, "total_assets": 960, "total_equity": 510, "cfo": 148, "capex": -80, "opening_cash": 30},
}
DERIVED = {2024: {"ebit": 160, "ebitda": 210, "ebit_total": 180, "gross_profit": 500, "total_debt": 260, "net_debt": 200,
                  "working_capital": 180, "capital_employed": 860, "fcf": 75}}


def pdf(changes: dict[tuple[str, str], str] | None = None, name: str = NAME, cover_note: str = "") -> bytes:
    """`changes` replaces a printed figure: {("Balance Sheet", "Total assets"): "1,060.00"} plants a mistake in FY2024.

    The same arguments always give the same bytes, so an identical upload can be told from a different one.
    """
    changes = changes or {}
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    w, h = A4
    c.setFont("Helvetica-Bold", 26)
    c.drawString(60, h - 200, name)
    c.setFont("Helvetica", 14)
    c.drawString(60, h - 230, "Annual Report 2023-24")
    c.drawString(60, h - 260, "CIN: L00000MH1990PLC000000. Prepared under the Companies Act, 2013 and Ind AS.")
    if len(cover_note) <= 90:
        c.drawString(60, h - 290, cover_note)
    else:   # a paragraph about the business, wrapped so that every word stays on the page
        c.setFont("Helvetica", 10)
        for i, line in enumerate(textwrap.wrap(cover_note, 95)):
            c.drawString(60, h - 290 - 14 * i, line)
    c.showPage()
    for title, sub, heads, rows in STATEMENTS:
        y = h - 70
        c.setFont("Helvetica-Bold", 15)
        c.drawString(50, y, title)
        c.setFont("Helvetica", 9)
        c.drawString(50, y - 15, sub)
        c.drawString(50, y - 28, "(All amounts in Rs. Crores, unless otherwise stated)")
        y -= 55
        c.setFont("Helvetica-Bold", 9)
        c.drawString(50, y, "Particulars")
        for x, head, year in ((430, heads[0], "March 31, 2024"), (530, heads[1], "March 31, 2023")):
            c.drawRightString(x, y + 11, head)
            c.drawRightString(x, y, year)
        y -= 18
        for label, a, b in rows:
            total = label.lower().startswith(("total", "profit", "net ")) or a is None
            c.setFont("Helvetica-Bold" if total else "Helvetica", 9)
            c.drawString(50 if a is None or total else 62, y, label)
            if a is not None:
                c.drawRightString(430, y, changes.get((title, label), a))
                c.drawRightString(530, y, b)
            y -= 15
        c.setFont("Helvetica", 8)
        c.drawString(50, y - 20, f"For and on behalf of the Board of Directors of {name}")
        c.showPage()
    c.setFont("Helvetica", 10)
    c.drawString(50, h - 80, "Notes to the financial statements")
    c.drawString(50, h - 100, "Contingent liabilities: claims against the company not acknowledged as debts Rs. 4.20 Crores.")
    c.showPage()
    c.save()
    return buf.getvalue()


def locked_pdf() -> bytes:
    with pymupdf.open(stream=pdf(), filetype="pdf") as doc:
        return doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")


def scanned_pdf() -> bytes:
    """Pages that are pictures only, as a scanner produces."""
    out = pymupdf.open()
    with pymupdf.open(stream=pdf(), filetype="pdf") as doc:
        for page in doc:
            new = out.new_page(width=page.rect.width, height=page.rect.height)
            new.insert_image(new.rect, pixmap=page.get_pixmap(dpi=50))
    return out.tobytes()


def _num(t: str) -> float:
    return float(t.strip("()").replace(",", "")) * (-1 if t.startswith("(") else 1)


def xlsx() -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for (title, _, _, rows), sheet in zip(STATEMENTS, ("Balance Sheet", "P&L", "Cash Flow"), strict=True):
        ws = wb.create_sheet(sheet)
        ws.append([f"{NAME}: {title}"])
        ws.append(["Rs. in Crores"])
        ws.append(["Particulars", "FY2024", "FY2023"])
        for label, a, b in rows:
            ws.append([label] if a is None else [label, _num(a), _num(b)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv() -> bytes:
    lines = [f"{NAME},,", "Rs. in Crores,,"]
    for title, _, _, rows in STATEMENTS:
        lines += [f"{title},,", "Particulars,Mar-24,Mar-23"]
        lines += [f'"{label}",,' if a is None else f'"{label}","{a}","{b}"' for label, a, b in rows]
        lines.append(",,")
    return "\n".join(lines).encode()
