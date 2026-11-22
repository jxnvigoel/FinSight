"""Two real reports of the same company, merged into one five-year history.

Apple's FY2024 and FY2022 annual reports. Expected figures were read off the printed pages by eye
(FY2022 report: statements of operations p. 32, balance sheets p. 34, cash flows p. 36 of the PDF).
"""
from pathlib import Path

import pytest

GOLDEN = Path(__file__).resolve().parents[2] / "data" / "golden"
NEW, OLD = GOLDEN / "apple_fy2024.pdf", GOLDEN / "apple_fy2022.pdf"
pytestmark = pytest.mark.skipif(not (NEW.exists() and OLD.exists()), reason="real reports are not in data/golden")
M = 1e6

# year -> item -> value in $ million, as printed in the FY2022 report
PRINTED = {
    2022: {"total_assets": 352755, "total_c_assets": 135405, "total_c_liab": 153982, "total_liabilities": 302083, "total_equity": 50672,
           "cash": 23646, "receivables": 28184, "inventories": 4946, "ppe": 42117, "payables": 64115},
    2021: {"revenue": 365817, "cogs_reported": 212981, "gross_profit_reported": 152836, "rnd": 21914, "sga": 21973, "operating_income": 108949,
           "other_income_net": 258, "pbt": 109207, "tax": 14527, "pat": 94680, "eps_basic": 5.67, "eps_diluted": 5.61,
           "total_assets": 351002, "total_c_assets": 134836, "total_c_liab": 125481, "total_liabilities": 287912, "total_equity": 63090,
           "cash": 34940, "receivables": 26278, "inventories": 6580, "ppe": 39440, "payables": 54763,
           "cfo": 104038, "capex": -11085, "cfi": -14545, "cff": -93353, "dividends_paid": -14467, "cf_depreciation": 11284},
    2020: {"revenue": 274515, "cogs_reported": 169559, "gross_profit_reported": 104956, "rnd": 18752, "sga": 19916, "operating_income": 66288,
           "other_income_net": 803, "pbt": 67091, "tax": 9680, "pat": 57411, "eps_basic": 3.31, "eps_diluted": 3.28,
           "cfo": 80674, "capex": -7309, "cfi": -4289, "cff": -86820, "dividends_paid": -14081, "cf_depreciation": 11056},
}


@pytest.fixture(scope="module")
def apple(client):
    r = client.post("/api/documents", files={"file": (NEW.name, NEW.read_bytes())})
    if r.status_code == 201:
        cid = r.json()["company_id"]
    else:  # already uploaded by the other real-report tests in this run
        cid = next(c["id"] for c in client.get("/api/companies").json() if c["name"] == "Apple Inc")
    r = client.post("/api/documents", files={"file": (OLD.name, OLD.read_bytes())}, data={"company_id": str(cid)})
    assert r.status_code == 201, r.text
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert (doc["status"], doc["fiscal_year"], doc["company_id"]) == ("ready", 2022, cid), doc
    yield cid
    client.delete(f"/api/documents/{doc['id']}")


def test_two_reports_give_five_years(client, apple):
    fig = client.get(f"/api/companies/{apple}/figures").json()
    assert [y["year"] for y in fig["years"]] == [2024, 2023, 2022, 2021, 2020]
    assert not [c for c in fig["checks"] if c["status"] == "fail"]
    got = {y["year"]: y["items"] for y in fig["years"]}
    wrong = [(year, code, want, got[year].get(code, {}).get("value")) for year, items in PRINTED.items() for code, want in items.items()
             if code not in got[year] or abs(got[year][code]["value"] / (1 if code.startswith("eps") else M) - want) > 0.005]
    assert not wrong, wrong


def test_each_year_comes_from_the_right_report_and_nothing_is_restated(client, apple):
    fig = client.get(f"/api/companies/{apple}/figures").json()
    by_year = {y["year"]: y for y in fig["years"]}
    docs = {d["filename"]: d["id"] for d in client.get(f"/api/companies/{apple}").json()["document_list"]}

    def source(year, code):
        return {s["document_id"] for s in by_year[year]["items"][code]["sources"]}
    assert source(2024, "revenue") == {docs["apple_fy2024.pdf"]} and source(2021, "revenue") == {docs["apple_fy2022.pdf"]}
    assert source(2022, "revenue") == {docs["apple_fy2024.pdf"]}          # both print FY2022 revenue: the later report is used
    assert source(2022, "total_assets") == {docs["apple_fy2022.pdf"]}     # only the older report has the FY2022 balance sheet
    assert not [(y, k) for y, v in by_year.items() for k, i in v["items"].items() if i["restates"] is not None]


def test_each_year_keeps_its_own_closing_date(client, apple):
    """Apple's year is 52 or 53 weeks, so the closing day moves. FY2023 was a 53-week year."""
    a = client.get(f"/api/companies/{apple}/analysis").json()
    assert a["period_ends"] == {"2024": "2024-09-28", "2023": "2023-09-30", "2022": "2022-09-24", "2021": "2021-09-25", "2020": "2020-09-26"}


def test_trends_and_ratios_over_five_years(client, apple):
    a = client.get(f"/api/companies/{apple}/analysis").json()
    series = {s["code"]: s for s in a["series"]}
    rev = series["revenue"]
    assert rev["cagr"] == pytest.approx((391035 / 274515) ** 0.25 - 1) and (rev["cagr_from"], rev["cagr_to"]) == (2020, 2024)
    assert rev["direction"] == "mixed" and (rev["up_years"], rev["steps"]) == (3, 4)   # FY2023 was a down year
    assert series["gross_margin"]["direction"] == "rising"
    ratios = {r["code"]: r["values"] for g in a["groups"] for r in g["ratios"]}
    assert ratios["roe"]["2022"]["value"] == pytest.approx(99803 / ((50672 + 63090) / 2))
    assert ratios["fcf"]["2021"]["value"] == pytest.approx((104038 - 11085) * M)
    assert ratios["dso"]["2023"]["value"] == pytest.approx((29508 + 28184) / 2 / 383285 * 371)   # 24 Sep 2022 to 30 Sep 2023 is 371 days
    assert ratios["dso"]["2022"]["value"] == pytest.approx((28184 + 26278) / 2 / 394328 * 364)
    assert ratios["roe"]["2020"]["value"] is None and "no balance sheet for FY2020" in ratios["roe"]["2020"]["na_reason"]
    assert a["insights"][0]["text"] == "Revenue rose 42.4% from FY2020 to FY2024, 9.2% a year."
