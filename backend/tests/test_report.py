"""The investor summary: what is gathered for it, the PDF and the workbook made from it, and the two download links.
Rules and arithmetic only: nothing here asks the AI."""
import copy
import io

import openpyxl
import pymupdf
import pytest

from app.db.models import Company
from app.db.session import session
from app.report import pdf
from app.report.gather import fact_text, gather, on_paper, spans, table_money
from tests import sample
from tests.test_claims import LETTER
from tests.test_reports import upload

NAME = "Sample Bearings Limited"
SECTIONS = ["Summary", "Financial performance", "Balance sheet and cash", "Ratios", "Red flags", "What management says", "What if", "Sources"]


@pytest.fixture(scope="module")
def company(client):
    # The letter makes five statements with a number; "basis for qualified opinion" on the cover raises a wording flag with a passage to quote.
    r = upload(client, sample.pdf(cover_note=LETTER + " Basis for Qualified Opinion: a receivable of Rs. 40 crore is in dispute.", name=NAME), "sample_bearings_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


def gathered(company: int, cases=None) -> dict:
    with session() as s:
        return gather(s, s.get(Company, company), None, cases)


def text_of(data: bytes) -> list[str]:
    return [page.get_text() for page in pymupdf.open(stream=data, filetype="pdf")]


def money(text: str) -> str:
    """The rupee sign as this machine's font prints it: the sign itself, or "Rs " where no installed font has one."""
    return text if pdf.fonts().glyphs is not None else text.replace("₹", "Rs ").replace("−", "-")


def test_everything_is_gathered_already_in_words(company):
    g = gathered(company)
    assert (g["company"], g["year"], g["years"], g["scope"], g["unit"], g["ready"]) == (NAME, 2024, [2023, 2024], "standalone", "₹ crore", True)
    assert g["health"]["word"] in ("Fine", "Watch", "Weak") and [a["name"] for a in g["health"]["areas"]] == ["Revenue", "Profit", "Debt", "Cash", "Margins"]
    assert g["health"]["areas"][0]["facts"][0] == ("Growth", "+11.1%")                                       # a change keeps its sign
    table = {r["name"]: r["cells"] for r in g["table"] + g["margins"]}
    assert table["Revenue"] == ["900", "1,000"] and table["Net profit"] == ["90", "112"] and table["EBITDA margin"] == ["19.8%", "21.0%"]
    assert [grp["name"] for grp in g["groups"]] == ["Profitability", "Liquidity", "Debt and solvency", "Cash flow", "Efficiency"]
    ratio = next(r for grp in g["groups"] for r in grp["ratios"] if r["code"] == "current_ratio")
    assert ratio["formula"] == "Current assets ÷ Current liabilities" and ratio["cells"][-1].endswith("×") and ratio["values"][-1] > 1

    flag = next(f for f in g["flags"]["raised"] if f["code"] == "AUDITOR_QUAL")
    assert g["flags"]["raised"][0] is flag and flag["severity"] == "critical" and flag["case"] is None        # the most serious first; a wording flag has no playbook
    assert flag["pages"][0]["file"] == "sample_bearings_fy2024.pdf" and flag["pages"][0]["page"] == 1 and "[[Basis for Qualified Opinion]]" in flag["pages"][0]["snippet"]
    assert g["flags"]["checked"] == len(g["flags"]["all"]) == len(g["flags"]["raised"]) + len(g["flags"]["clear"]) + len(g["flags"]["skipped"])
    assert [x["name"] for x in g["screens"]] == ["Beneish M-score", "Altman Z″-score"]

    c = g["claims"]
    assert c["total"] == 5 and c["counts"]["differs"] == 2 and [r["word"] for r in c["rows"]][:2] == ["Does not match", "Does not match"]      # what does not match comes first
    assert (c["rows"][0]["metric"], c["rows"][0]["said"], c["rows"][0]["found"], c["rows"][0]["page"]) == ("EBITDA margin", "27.5%", "21.0%", 1)

    w = g["whatif"]
    assert w["ready"] and [x["name"] for x in w["cases"]] == ["Recession", "Cost spike", "Rate hike"] and len(w["assumptions"]) == 7
    rows = {r["name"]: r for r in w["cases"][0]["rows"]}
    assert (rows["Revenue"]["now"], rows["Revenue"]["after"], rows["Revenue"]["change"], rows["Revenue"]["good"]) == ("₹1,000 crore", "₹850 crore", "−15%", False)
    assert g["sources"] == [{"file": "sample_bearings_fy2024.pdf", "year": 2024, "pages": 5, "kind": "report", "statements": [2, 3, 4], "cited": [1]}]


def test_the_readers_own_cases_stand_ahead_of_the_standard_ones(company):
    g = gathered(company, [{"revenue_pct": -20.0, "cost_pct": 5.0}, {"bogus": 3.0}, {"interest_rate_pp": 1.0}])
    cases = g["whatif"]["cases"]
    assert [c["name"] for c in cases] == ["Your case 1", "Your case 3", "Recession", "Cost spike", "Rate hike"]       # the one that changes nothing is left out
    assert cases[0]["says"] == "revenue 20% lower, cost of goods 5% higher for each unit of sales"
    many = gathered(company, [{"revenue_pct": float(-n)} for n in range(5, 45, 5)])["whatif"]["cases"]
    assert [c["name"] for c in many] == ["Your case 1", "Your case 2", "Your case 3", "Your case 4", "Recession"]    # four of the reader's own, five in all: what the page is wide enough for


def test_the_pdf_has_every_section_and_the_same_figures(client, company):
    r = client.get(f"/api/companies/{company}/report.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="Sample-Bearings-Limited-FY2024-investor-summary.pdf"'
    pages = text_of(r.content)
    whole = " ".join("\n".join(pages).split())                                                             # a line break inside a sentence is only where the page was narrow
    assert 7 <= len(pages) <= 14 and all("Analysis, not investment advice" in p for p in pages)              # on the cover, and at the foot of every page after it
    cover = pages[0]
    assert "INVESTOR SUMMARY" in cover and NAME in cover and "FY2024 · Standalone accounts · India · INR" in cover and "Year ended 31 March 2024" in cover
    assert money("₹1,000 crore") in cover and "+11.1% on FY2023" in cover and "no AI wrote any figure or sentence" in " ".join(cover.split())
    starts = [next(i for i, p in enumerate(pages) if p.lstrip().startswith(title)) for title in SECTIONS[:4]]
    assert starts == [1, 2, 3, 4]                                                                           # the first four sections open a page each, in order
    assert all(title in whole for title in SECTIONS) and "Page 2" in pages[1]
    assert "Current assets ÷ Current liabilities" in pages[4] and "1,000" in pages[2] and "21.0%" in pages[2]
    assert "The auditor did not give a clean opinion" in whole and "Critical" in whole and "sample_bearings_fy2024.pdf, page 1" in whole
    assert "Basis for Qualified Opinion" in whole and "[[" not in whole                                     # the matched words are set in bold, not left in brackets
    assert "Does not match" in whole and "27.5%" in whole and "Recession" in whole and money("₹850 crore") in whole
    assert "How this report was made" in pages[-1] and "Pages 2–4" in pages[-1]


def test_the_pdf_takes_the_readers_cases_and_the_other_accounts(client, company):
    r = client.get(f"/api/companies/{company}/report.pdf", params={"s": "revenue_pct:-20;x:1e999", "scope": "standalone"})
    whole = "\n".join(text_of(r.content))
    assert r.status_code == 200 and "Your case" in whole and "revenue 20% lower" in whole and money("₹800 crore") in whole
    assert client.get(f"/api/companies/{company}/report.pdf", params={"s": "a" * 601}).status_code == 422    # an address that long is not a set of cases


def test_the_workbook_carries_the_figures_as_numbers(client, company):
    r = client.get(f"/api/companies/{company}/report.xlsx")
    assert r.status_code == 200 and r.headers["content-disposition"].endswith('investor-summary.xlsx"')
    wb = openpyxl.load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Summary", "Key figures", "Ratios", "Red flags", "Claims", "What if", "Sources"]
    key = {row[0]: row[1:] for row in wb["Key figures"].iter_rows(values_only=True)}
    assert key["Amounts in ₹ crore"] == ("FY2023", "FY2024") and key["Revenue"] == (900, 1000) and key["EBITDA margin"] == pytest.approx((0.1978, 0.21), abs=1e-3)
    assert wb["Key figures"]["C2"].number_format == "#,##0" and wb["Summary"]["B1"].value == NAME
    ratios = {row[1]: row for row in wb["Ratios"].iter_rows(values_only=True) if row[1]}
    assert ratios["Current ratio"][2] == "Current assets ÷ Current liabilities" and isinstance(ratios["Current ratio"][4], float)
    flags = {row[0]: row[1:3] for row in wb["Red flags"].iter_rows(min_row=2, values_only=True)}
    assert flags["The auditor did not give a clean opinion"] == ("Raised", "Critical") and "Clear" in {v[0] for v in flags.values()}
    assert wb["Claims"]["A2"].value == "Does not match" and "[[" not in wb["Claims"]["B2"].value
    assert [c.value for c in wb["What if"][1]][:3] == ["Measure", "Now", "Recession: Sales fall 15%"] and wb["What if"]["C2"].value == "₹850 crore (−15%)"
    assert wb["Sources"]["A2"].value == "sample_bearings_fy2024.pdf" and wb["Sources"]["D2"].value == "2, 3, 4"


def test_a_company_without_figures_is_refused_plainly(client):
    assert client.get("/api/companies/999999/report.pdf").status_code == 404
    empty = client.post("/api/companies", json={"name": "Nothing Yet Limited"}).json()["id"]
    for kind in ("pdf", "xlsx"):
        r = client.get(f"/api/companies/{empty}/report.{kind}")
        assert r.status_code == 409 and r.json()["detail"] == "There are no figures for this company yet. Add a report first."
    with pytest.raises(ValueError, match="no figures"):
        pdf.build({"ready": False, "reason": "There are no figures for this company yet."})
    client.delete(f"/api/companies/{empty}")


def test_five_years_with_gaps_and_losses_still_make_a_report(company):
    """The widest the pages get: five years, some of them missing, a loss, net cash, and a name too long for the foot of the page."""
    g = copy.deepcopy(gathered(company))
    g["company"] = "The Very Long Named Sample Bearings and Allied Engineering Products Manufacturing Company of India Limited"
    g["years"] = years = [2020, 2021, 2022, 2023, 2024]
    for code, x in g["series"].items():
        now = dict(x["points"])[2024]
        x["points"] = [(2020, None), (2021, now and -now * 0.4), (2022, None), (2023, dict(x["points"])[2023]), (2024, now)]
    for r in g["table"] + g["margins"] + [r for grp in g["groups"] for r in grp["ratios"]]:
        r["values"], r["cells"] = [None, None, None, *r["values"]], ["—", "No interest line", "—", *r["cells"]]
    g["series"]["net_debt"]["points"][-1] = (2024, -5e9)
    g["series"]["pat"]["points"][-1] = (2024, -2e9)
    pages = text_of(pdf.build(g))
    assert len(pages) >= 7 and "NET CASH" in pages[0] and "NET LOSS" in pages[0] and "IN THIS REPORT" in pages[0] and "FY20" in pages[2] and len(years) == 5
    foot = next(line for line in pages[1].splitlines() if line.startswith("The Very Long"))
    assert foot.endswith("…") and pages[1].rstrip().endswith("Page 2") and pages[1].lstrip().startswith("Summary")                                                      # the name gives way; the page number is never run over


def test_no_figures_for_a_chart_is_said_on_the_chart():
    f = pdf.fonts()
    d = pdf.bar_chart(f, "Free cash flow", [(2023, None), (2024, None)], "INR", 120, 120)
    assert "Not in the uploaded reports" in [getattr(x, "text", None) for x in d.contents]
    d = pdf.line_chart(f, "Margins", None, [("Gross margin", [(2023, None), (2024, None)], pdf.S1)], 240, 150)
    assert "Not in the uploaded reports" in [getattr(x, "text", None) for x in d.contents]


@pytest.mark.parametrize(("values", "currency", "unit", "shown"), [
    ([1.126e10, 1.8046e10], "INR", "₹ crore", ["1,126", "1,805"]),
    ([-4.2e8, 7.01e8], "INR", "₹ crore", ["(42.0)", "70.1"]),                # small amounts keep a decimal; a negative goes in brackets
    ([9.0e12, None], "INR", "₹ lakh crore", ["9.00"]),
    ([3.91035e11, -1.2e10], "USD", "$ billion", ["391.0", "(12.0)"]),        # short enough to stand on a narrow bar
    ([4.5e8, 9.9e7], "USD", "$ million", ["450", "99"]),
    ([2.5e6, None], "GBP", "£ million", ["2.5"]),
])
def test_a_chart_counts_money_in_the_unit_that_keeps_its_labels_short(values, currency, unit, shown):
    name, write = pdf.compact(values, currency)
    assert name == unit and [write(v) for v in values if v is not None] == shown


def test_small_pieces():
    assert pdf.ticks(0, 0.46) == [0, 0.2, 0.4, 0.6] and pdf.ticks(0.08, 0.157) == [0.08, 0.1, 0.12, 0.14, 0.16] and pdf.ticks(5, 5)[0] <= 5 <= pdf.ticks(5, 5)[-1]
    assert pdf.year_label(2024, 40) == "FY2024" and pdf.year_label(2024, 22) == "FY24" and pdf.year_label(2005, 22) == "FY05"
    assert spans([129, 130, 131, 196, 198]) == "129–131, 196, 198" and spans([]) == "" and spans([7]) == "7"
    assert table_money(-4.2e8, "INR") == "(42)" and table_money(1.8046e10, "INR") == "1,805" and table_money(None, "INR") == "—" and table_money(3.91035e11, "USD") == "391,035"
    assert table_money(-1e3, "INR") == "0"                                   # next to nothing is not shown as a negative nothing
    assert on_paper("The standalone accounts are not the ones on screen.") == "The standalone accounts are not the ones this report is built on."
    assert on_paper("Compare its total with 20% of net worth (below).") == "Compare its total with 20% of net worth." and on_paper(None) is None
    assert pdf.delta(0.141, 0.149, "pct", 2023) == "−0.8 points on FY2023" and pdf.delta(1805.0, 1126.0, "money", 2023) == "+60.3% on FY2023"
    assert pdf.delta(-5.0, 10.0, "money", 2023) == "" and pdf.delta(None, 10.0, "money", 2023) == ""        # a swing through zero has no honest percentage
    assert pdf.long_date("2024-03-31") == "31 March 2024" and pdf.long_date(None) is None and pdf.long_date("soon") is None

    class F:
        def __init__(self, label, value, unit, text=None):
            self.label, self.value, self.unit, self.text = label, value, unit, text
    assert [fact_text(F(*a), "INR") for a in [("Growth", 0.603, "pct"), ("Net margin", 0.102, "pct"), ("Margin change", -0.9, "pp"), ("Interest cover", 5.34, "x"),
                                              ("Net debt", None, "text", "Net cash"), ("Years that fell", 0, "count", "0 of 1"), ("Free cash flow", -3.12e9, "money")]] == [
        "+60.3%", "10.2%", "−0.9 points", "5.34×", "Net cash", "0 of 1", "−₹312 crore"]


def test_what_a_font_cannot_print_is_put_in_words_not_boxes():
    builtin = pdf.Fonts("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", None)
    assert builtin.tidy("₹1,805 crore, −5 × 2 ≥ 3 Z″ “quoted” – done") == "Rs 1,805 crore, -5 × 2 >= 3 Z\" “quoted” – done"
    assert builtin.tidy("inventory\u2011destocking\u00a0cycle 数字") == "inventory-destocking cycle "
    some = pdf.Fonts("X", "X", "X", frozenset(map(ord, "abc₹ 1")))
    assert some.tidy("a₹1 b\u2011c ✓") == "a₹1 bc "                         # a character the font lacks is left out, never drawn as an empty box
    pen = pdf.Pen(pdf.fonts())
    assert pen.t("Tom & <Co>") == "Tom &amp; &lt;Co&gt;"                     # the report's own words can never be read as markup
