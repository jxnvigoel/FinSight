"""Two companies side by side: who is ahead on each measure, how the areas are scored, and what is said about an unfair comparison."""
from types import SimpleNamespace

import pytest

from app.analysis.compare import compare, judge, names, pick_years, short
from app.analysis.health import scorecard
from app.analysis.ratios import compute_all
from app.analysis.red_flags import scan
from tests import sample
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7
# A rival twice the size: thinner margins and more debt, but better at turning profit into cash and quicker to collect.
RIVAL = {**NOW, "revenue": 2000, "total_income": 2020, "total_expenses": 1820, "materials": 1100, "pbt": 200, "tax": 50, "pat": 150, "finance_cost": 60, "depreciation": 100,
         "total_assets": 2400, "total_equity": 900, "borrowings_nc": 700, "borrowings_c": 200, "cash": 100, "payables": 300, "inventories": 260, "receivables": 250,
         "total_c_assets": 700, "total_c_liab": 650, "cfo": 330, "capex": -150}
RIVAL_BEFORE = {**RIVAL, "revenue": 1900, "total_income": 1920, "total_expenses": 1705, "materials": 1040, "pbt": 215, "pat": 160, "finance_cost": 55, "depreciation": 95,
                "total_assets": 2300, "total_equity": 850, "inventories": 250, "receivables": 240, "payables": 290, "cfo": 300, "capex": -140}


def study(now=NOW, before=BEFORE, older=None, name="Sample Widgets Limited", currency="INR", country="IN", scope="consolidated", scale=CR, financial=False, ends=None, last=2024):
    """A company's figures as the comparison sees them, without a database."""
    data = {y: {k: v * scale for k, v in vals.items()} for y, vals in ((last, now), (last - 1, before), (last - 2, older)) if vals}
    ends = ends or {}
    results = compute_all(data, ends)
    flags, screens = scan(data, results, ends)
    return SimpleNamespace(company=SimpleNamespace(id=0, name=name, currency=currency, country=country, is_financial=financial), data=data, ends=ends, years=sorted(data, reverse=True),
                           latest=max(data), results=results, scope=scope, scopes=[scope], health=scorecard(data, results, financial, currency), flags=flags, screens=screens)


def rival(**kw):
    return study(RIVAL, RIVAL_BEFORE, **{"name": "Rival Gears Limited", **kw})


def lines(d):
    return {x.code: x for area in d["areas"] for x in area.lines}


# ---- One measure --------------------------------------------------------------------------------------------------------

def test_who_is_ahead_on_one_measure():
    assert judge("higher", 0.20, 0.10) == "a" and judge("higher", 0.10, 0.20) == "b" and judge("lower", 0.4, 1.0) == "a" and judge("lower", 62, 45) == "b"
    assert judge("higher", 1.00, 0.96) == "tie" and judge("higher", 1.00, 0.94) == "a"                      # within 5% is even
    assert judge("higher", -0.05, 0.02) == "b" and judge("higher", 0.0, 0.0) == "tie"
    assert judge(None, 0.2, 0.1) is None and judge("higher", None, 0.1) is None and judge("higher", 0.2, None) is None
    assert judge("lower", None, 0.4, "Net cash") == "a" and judge("lower", 0.4, None, None, "Net cash") == "b"      # more cash than debt beats any ratio
    assert judge("lower", None, None, "Net cash", "Net cash") == "tie"
    assert judge("higher", None, 3.0, "Operating loss") == "b" and judge("higher", None, None, "Loss year", "Operating loss") is None     # both in trouble: nobody is ahead
    assert judge("higher", None, None, "No interest cost", "Operating loss") == "a"
    assert judge("higher", None, 3.0, "No interest line") is None                                           # not printed is not a result


def test_names_in_a_sentence_and_the_year_compared():
    assert [short(n) for n in ("Kaynes Technology India Limited", "Apple Inc", "Coca Cola Co", "SRF Limited", "Limited")] == ["Kaynes", "Apple", "Coca Cola", "SRF", "Limited"]
    assert names("Tata Steel Limited", "Tata Motors Limited") == ("Tata Steel", "Tata Motors")
    assert names("Sample Widgets Limited", "Sample Widgets India Limited") == ("Sample Widgets Limited", "Sample Widgets India Limited")     # shortening would make them one
    a, b = SimpleNamespace(years=[2024, 2023, 2022], latest=2024), SimpleNamespace(years=[2023, 2022], latest=2023)
    assert pick_years(a, b) == (2023, 2023) and pick_years(a, SimpleNamespace(years=[2021], latest=2021)) == (2024, 2021)


# ---- Two companies ------------------------------------------------------------------------------------------------------

def test_two_companies_are_scored_area_by_area():
    d = compare(study(), rival())
    assert (d["year_a"], d["year_b"], d["same_year"]) == (2024, 2024, True)
    assert [(x.key, x.a_points, x.b_points, x.ties, x.winner) for x in d["areas"]] == [
        ("growth", 3, 0, 0, "a"), ("profitability", 7, 0, 0, "a"), ("balance", 8, 0, 0, "a"), ("cash", 0, 3, 0, "b"), ("efficiency", 1, 3, 0, "b")]
    got = lines(d)
    assert (got["revenue_growth"].a, got["revenue_growth"].b) == (pytest.approx(100 / 900), pytest.approx(100 / 1900))
    assert (got["pat_growth"].a, got["pat_growth"].b, got["pat_growth"].winner) == (pytest.approx(22 / 90), pytest.approx(-10 / 160), "a")
    assert (got["ebitda_margin"].a, got["ebitda_margin"].b, got["ebitda_margin"].unit) == (pytest.approx(0.21), pytest.approx(0.17), "pct")
    assert (got["debt_equity"].a, got["debt_equity"].b, got["debt_equity"].winner) == (pytest.approx(260 / 600), pytest.approx(1.0), "a")       # less debt is better
    assert (got["cash_conversion"].a, got["cash_conversion"].b, got["cash_conversion"].winner) == (pytest.approx(170 / 112), pytest.approx(2.2), "b")
    assert got["capex_intensity"].winner is None and got["dpo"].winner is None                              # neither direction is simply better
    assert "working_capital" not in got and "fcf" not in got and "revenue_cagr" not in got                  # amounts sit with the sizes; one step is not a trend
    v = d["verdict"]
    assert v["headline"] == "On the figures of FY2024, Sample Widgets is ahead in 3 of the 5 areas and Rival Gears in 2."
    assert v["points"] == ["Sample Widgets is ahead on growth, profitability and balance sheet.", "Rival Gears is ahead on cash flow and efficiency."]
    assert [(x["code"], x["winner"]) for x in v["differences"]] == [("pat_growth", "a"), ("net_debt_equity", "a"), ("cash_cycle", "b")]     # the widest gap of each area, three at most
    assert v["differences"][0]["text"] == "24.4% for Sample Widgets against −6.2% for Rival Gears."
    assert d["caveats"] == ["A point is given for each measure where one is ahead by more than 5%. Every measure counts the same, which no investor would agree with: read the lines, not only the score."]
    assert [c["code"] for c in d["charts"]] == ["ebitda_margin", "net_margin", "roce", "debt_equity", "cash_conversion", "dso"] and d["charts"][0]["years"] == [2023, 2024]
    assert d["charts"][0]["a"] == [pytest.approx(178 / 900), pytest.approx(0.21)]
    assert d["health"][0] == {"key": "revenue", "name": "Revenue", "a": {"rating": "green", "headline": "Sales grew 11.1% from FY2023 to FY2024."},
                              "b": {"rating": "yellow", "headline": "Sales grew 5.3% from FY2023 to FY2024."}}
    mirror = compare(rival(), study())                                                                         # the other way round gives the same result, mirrored
    assert [(x.a_points, x.b_points) for x in mirror["areas"]] == [(x.b_points, x.a_points) for x in d["areas"]]
    assert mirror["verdict"]["headline"] == v["headline"]


def test_sizes_are_set_side_by_side_only_in_one_currency():
    same = {x.code: x for x in compare(study(), rival())["sizes"]}
    assert list(same) == ["revenue", "ebitda", "pat", "cfo", "fcf", "total_assets", "total_equity", "total_debt", "net_debt"]
    assert (same["revenue"].a, same["revenue"].b, same["revenue"].b_in_a, same["revenue"].times) == (1000 * CR, 2000 * CR, 2000 * CR, 0.5)
    abroad = rival(name="Rival Gears Inc", currency="USD", country="US", scale=1e6)
    apart = compare(study(), abroad)
    assert apart["currency"] == {"same": False, "a": "INR", "b": "USD", "rate": None, "rate_from": None}
    assert all(x.b_in_a is None and x.times is None for x in apart["sizes"])                                # no rate is assumed
    assert "Amounts are in INR and USD. They are set side by side only once an exchange rate is entered: none is assumed. Ratios and growth need no rate." in apart["caveats"]
    assert "The accounts follow different rules (Ind AS and US GAAP), which treat leases, other income and some costs differently." in apart["caveats"]
    assert [x.winner for x in apart["areas"]] == ["a", "a", "a", "b", "b"]                                 # ratios and growth need no rate
    rated = compare(study(), abroad, rate=80, rate_from="USD")                                               # 1 USD = 80 INR
    rev = next(x for x in rated["sizes"] if x.code == "revenue")
    assert (rev.b_in_a, rev.times) == (2000e6 * 80, pytest.approx(1000 * CR / (2000e6 * 80))) and rated["currency"]["rate"] == 80
    assert not any("exchange rate" in c for c in rated["caveats"])
    assert "Rival Gears is about 16 times the size of Sample Widgets by revenue. Ratios still compare, but size brings its own advantages and limits." in rated["caveats"]
    other_way = compare(abroad, study(), rate=80, rate_from="USD")                                           # B's rupees into A's dollars
    assert next(x for x in other_way["sizes"] if x.code == "revenue").b_in_a == pytest.approx(1000 * CR / 80)
    assert compare(study(), abroad, rate=80, rate_from="EUR")["currency"]["rate"] is None                    # a rate for neither currency is not used


def test_what_makes_a_comparison_unfair_is_said():
    ends = compare(study(ends={2024: "2024-03-31", 2023: "2023-03-31"}), rival(ends={2024: "2024-09-28", 2023: "2023-09-30"}))["caveats"]
    assert ends[0] == "The years do not cover the same months: FY2024 ends in Mar 2024 for Sample Widgets and in Sep 2024 for Rival Gears."
    scopes = compare(study(), rival(scope="standalone"))["caveats"]
    assert scopes[0] == "The figures of Sample Widgets are consolidated and those of Rival Gears are standalone: one set includes subsidiaries and the other does not."
    bank = compare(study(), rival(financial=True))["caveats"]
    assert bank[0] == "Rival Gears is a bank or finance company: these ratios do not fit its statements, so the score means little."
    older = compare(study(), rival(last=2023))                                                               # B has FY2023 and FY2022 only
    assert (older["year_a"], older["year_b"]) == (2023, 2023) and older["caveats"][0] == "FY2023 is the latest year both have. Sample Widgets also has FY2024 on file, which is not used here."
    assert lines(older)["revenue_growth"].a_text == "no FY2022 figure to measure from" and lines(older)["revenue_growth"].winner is None
    apart = compare(study(), rival(last=2021))
    assert (apart["year_a"], apart["year_b"], apart["same_year"]) == (2024, 2021, False)
    assert apart["caveats"][0] == "The two have no year in common on file, so FY2024 of Sample Widgets is set against FY2021 of Rival Gears."
    assert apart["verdict"]["headline"].startswith("On the figures of FY2024 for Sample Widgets and FY2021 for Rival Gears, ")


def test_a_run_of_years_gives_growth_a_year_and_words_beat_or_lose_to_numbers():
    oldest = {**BEFORE, "revenue": 810, "pat": 70}
    d = compare(study(older=oldest), rival(older={**RIVAL_BEFORE, "revenue": 1500, "pat": 150}))
    run = lines(d)["revenue_cagr"]
    assert run.name == "Revenue growth a year, FY2022 to FY2024" and (run.a, run.b, run.winner) == (pytest.approx((1000 / 810) ** 0.5 - 1), pytest.approx((2000 / 1500) ** 0.5 - 1), "b")
    assert [(x.a_points, x.b_points) for x in d["areas"]][0] == (3, 1)
    rich = compare(study({**NOW, "cash": 400}), rival())                                                     # more cash than debt
    assert (lines(rich)["net_debt_equity"].a, lines(rich)["net_debt_equity"].a_text, lines(rich)["net_debt_equity"].winner) == (None, "Net cash", "a")
    loss = compare(study({**NOW, "pat": -20, "pbt": -30, "tax": -10}), rival())
    assert (lines(loss)["cash_conversion"].a_text, lines(loss)["cash_conversion"].winner) == ("Loss year", "b")
    assert (lines(loss)["pat_growth"].a, lines(loss)["pat_growth"].a_text, lines(loss)["pat_growth"].winner) == (None, "turned negative", None)
    level = compare(study(), study(name="Sample Twin Limited"))                                              # the same figures under another name
    assert all(x.winner == "tie" for x in level["areas"]) and level["verdict"]["differences"] == []
    assert level["verdict"]["headline"] == "On the figures of FY2024 the two are level: no area goes clearly to either." and level["verdict"]["points"] == [
        "Growth, profitability, balance sheet, cash flow and efficiency are even."]
    empty = SimpleNamespace(company=SimpleNamespace(id=0, name="New Co", currency=None, country=None, is_financial=False), data={}, ends={}, years=[], latest=None, results={},
                            scope=None, scopes=[], health=None, flags=[], screens=[])
    nothing = compare(study(), empty)
    assert nothing["verdict"] is None and nothing["areas"] == [] and nothing["year_b"] is None


# ---- The endpoint -----------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def pair(client):
    cf = "Statement of Cash Flows"
    weak = {(cf, "Changes in working capital"): "(167.00)", (cf, "Cash generated from operations"): "63.00", (cf, "Net cash generated from operating activities"): "30.00",
            (cf, "Net increase in cash and cash equivalents"): "(125.00)", (cf, "Cash and cash equivalents at the beginning of the year"): "185.00"}
    a = upload(client, sample.pdf(name="Sample Pumps Limited"), "sample_pumps_fy2024.pdf")
    b = upload(client, sample.pdf(weak, name="Sample Valves Limited"), "sample_valves_fy2024.pdf")
    assert a.status_code == 201 and b.status_code == 201, (a.text, b.text)
    yield a.json()["company_id"], b.json()["company_id"]
    for r in (a, b):
        client.delete(f"/api/companies/{r.json()['company_id']}")


def test_compare_endpoint(client, pair):
    a, b = pair
    r = client.get(f"/api/compare?a={a}&b={b}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ready"] is True and (d["a"]["name"], d["a"]["short"], d["b"]["short"], d["a"]["year"], d["b"]["year"]) == ("Sample Pumps Limited", "Sample Pumps", "Sample Valves", 2024, 2024)
    assert d["a"]["health"]["label"] == "Sound" and d["a"]["flags"] == [] and [f["code"] for f in d["b"]["flags"]] == ["PROFIT_NOT_CASH", "BENEISH"]
    cash = next(x for x in d["areas"] if x["key"] == "cash")
    assert (cash["a_points"], cash["b_points"], cash["winner"]) == (3, 0, "a")                               # the same company, but B's cash from operations is 30, not 170
    conv = next(x for x in cash["lines"] if x["code"] == "cash_conversion")
    assert (round(conv["a"], 2), round(conv["b"], 2), conv["winner"], conv["unit"], conv["better"]) == (1.52, 0.27, "a", "x", "higher")
    assert [x["winner"] for x in d["areas"]] == ["tie", "tie", "tie", "a", "tie"]
    assert d["verdict"]["headline"] == "On the figures of FY2024, Sample Pumps is ahead in 1 of the 5 areas; Sample Valves is ahead in none."
    assert d["currency"]["same"] is True and d["sizes"][0]["code"] == "revenue" and d["sizes"][0]["times"] == 1
    assert d["caveats"][0].startswith("The figures of") is False and len(d["charts"]) == 6 and len(d["health"]) == 5
    assert client.get(f"/api/compare?a={a}&b={a}").status_code == 400 and client.get(f"/api/compare?a={a}&b={a}").json()["detail"] == "Pick two different companies."
    assert client.get(f"/api/compare?a={a}&b=99999").status_code == 404 and client.get(f"/api/compare?a={a}").status_code == 422
    assert client.get(f"/api/compare?a={a}&b={b}&rate=0").status_code == 422
    new = client.post("/api/companies", json={"name": "Empty Shell Limited"}).json()["id"]                  # a company with no report yet
    blank = client.get(f"/api/compare?a={a}&b={new}").json()
    assert blank["ready"] is False and blank["areas"] == [] and blank["b"]["year"] is None and blank["verdict"] is None
    client.delete(f"/api/companies/{new}")
