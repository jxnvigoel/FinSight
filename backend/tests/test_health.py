"""Health card: every colour comes from a fixed rule. Each rule is tried on both sides of its line."""
import pytest

from app.analysis.health import scorecard
from app.analysis.ratios import compute_all
from tests.test_ratios import BEFORE, NOW


def card(now=NOW, before=BEFORE, currency="INR", **kw):
    data = {2024: now} | ({2023: before} if before else {})
    return scorecard(data, compute_all(data, {}), currency=currency, **kw)


def area(h, key):
    return next(a for a in h.areas if a.key == key)


def test_a_steady_growing_company_is_sound_and_each_line_gives_its_numbers():
    h = card()
    assert (h.rating, h.label, h.window) == ("green", "Sound", [2023, 2024])
    assert [a.rating for a in h.areas] == ["green"] * 5
    assert h.headline == "Revenue, profit, debt, cash and margins look fine."
    assert area(h, "revenue").headline == "Sales grew 11.1% from FY2023 to FY2024."                       # 1000 / 900
    assert area(h, "profit").headline == "Net profit grew 24.4% from FY2023 to FY2024 and the net margin rose from 10.0% to 11.2%."  # 112 / 90
    assert area(h, "debt").headline == "Net debt is 1.0 times a year's EBITDA and profit covers the interest bill 6.0 times (FY2024)."  # 200 / 210, 180 / 30
    assert area(h, "cash").headline == "Cash from operations was 1.6 times net profit over FY2023 to FY2024, and free cash flow stayed positive."  # (170/112 + 148/90) / 2
    assert area(h, "margins").headline == "The EBITDA margin widened from 19.8% to 21.0% from FY2023 to FY2024."  # (900 - 795 + 28 + 45) / 900, 210 / 1000
    facts = {f.label: f for f in area(h, "debt").facts}
    assert facts["Net debt to EBITDA"].value == pytest.approx(200 / 210) and facts["Net debt to EBITDA"].code == "net_debt_ebitda"
    assert all(a.rule.startswith("Green:") for a in h.areas)   # the rule behind each colour is always shown


def test_strong_growth_means_ten_percent_in_rupees_and_six_elsewhere():
    slower = {**NOW, "revenue": 972}   # 8% growth
    assert area(card(slower), "revenue").rating == "yellow"
    assert area(card(slower, currency="USD"), "revenue").rating == "green"
    assert "10%" in area(card(slower), "revenue").rule and "6%" in area(card(slower, currency="USD"), "revenue").rule
    assert area(card({**NOW, "revenue": 850}), "revenue").rating == "red"


def test_a_year_that_fell_keeps_revenue_from_green():
    data = {2024: {**NOW, "revenue": 1300}, 2023: {**BEFORE, "revenue": 900}, 2022: {**BEFORE, "revenue": 950}}
    a = area(scorecard(data, compute_all(data, {}), currency="INR"), "revenue")
    assert a.rating == "yellow" and a.headline == "Sales grew 17.0% a year from FY2022 to FY2024, but fell in 1 of the 2 years."


@pytest.mark.parametrize(("pat", "rating"), [(112, "green"), (95, "yellow"), (75, "yellow"), (71, "red"), (-5, "red")])
def test_profit_rules(pat, rating):
    # 95: margin 9.5% against 10.0%, growth only 5.6%. 75: margin 2.5 points lower. 71: profit down 21%, past the slump line. -5: a loss.
    assert area(card({**NOW, "pat": pat}), "profit").rating == rating


def test_profit_wording_for_a_loss_and_for_a_turnaround():
    assert area(card({**NOW, "pat": -5}), "profit").headline == "The company made a loss in FY2024."
    back = area(card(before={**BEFORE, "pat": -30}), "profit")
    assert back.rating == "green" and back.headline.startswith("The company moved from a loss to a profit from FY2023 to FY2024")


@pytest.mark.parametrize(("change", "rating", "words"), [
    ({"cash": 300}, "green", "The company holds more cash than debt and profit covers the interest bill 6.0 times (FY2024)."),
    ({"borrowings_nc": 420}, "yellow", "Net debt is 2.0 times a year's EBITDA"),          # (480 - 60) / 210
    ({"borrowings_nc": 800}, "red", "Net debt is 3.8 times a year's EBITDA"),             # (860 - 60) / 210
    ({"pbt": 60, "finance_cost": 20}, "yellow", "covers the interest bill 4.0 times"),    # (60 + 20) / 20
    ({"pbt": 20, "finance_cost": 100}, "red", "covers the interest bill 1.2 times"),      # low debt does not save a thin cover
    ({"pbt": -80, "finance_cost": 30}, "red", "there is no operating profit to pay the interest"),
])
def test_debt_rules(change, rating, words):
    a = area(card({**NOW, **change}), "debt")
    assert a.rating == rating and words in a.headline


def test_debt_falls_back_to_debt_to_equity_when_ebitda_is_missing():
    bare = {k: v for k, v in NOW.items() if k not in {"depreciation", "finance_cost"}}
    a = area(card({**bare, "borrowings_nc": 600}, before=None), "debt")
    assert a.rating == "yellow" and a.headline == "Debt is 1.10 times equity (FY2024)."   # 660 / 600


@pytest.mark.parametrize(("now", "before", "rating", "words"), [
    ({"cfo": 170}, {"cfo": 148}, "green", "1.6 times net profit"),
    ({"cfo": 90, "capex": -50}, {"cfo": 70, "capex": -50}, "yellow", "79% of net profit"),   # (90/112 + 70/90) / 2, and capex is still covered
    ({"cfo": 60}, {"cfo": 50}, "red", "55% of net profit"),                    # (60/112 + 50/90) / 2
    ({"cfo": -20}, {"cfo": 148}, "yellow", "Operations used up cash in 1 of the 2 years although the company reported a profit"),
    ({"capex": -300}, {"capex": -300}, "red", "free cash flow was negative in both years"),
])
def test_cash_rules(now, before, rating, words):
    a = area(card({**NOW, **now}, {**BEFORE, **before}), "cash")
    assert a.rating == rating and words in a.headline


def test_cash_in_a_loss_year_is_not_given_a_conversion_figure():
    a = area(card({**NOW, "pat": -40}), "cash")
    assert a.rating == "yellow" and a.headline.startswith("A loss-making year: operations still brought in cash")
    assert not any(f.label.startswith("Cash from operations ÷") for f in a.facts)
    assert area(card({**NOW, "pat": -40, "cfo": -10}), "cash").rating == "red"


@pytest.mark.parametrize(("expenses", "rating"), [(870, "green"), (896, "yellow"), (920, "red"), (1100, "red")])
def test_margin_rules(expenses, rating):
    # The margin was 19.8%. 870 gives 21.0%; 896 gives 18.4% (1.4 points lower); 920 gives 16.0% (3.8 lower); 1100 gives a negative EBITDA.
    a = area(card({**NOW, "total_expenses": expenses}), "margins")
    assert a.rating == rating


def test_margin_wording():
    assert area(card({**NOW, "total_expenses": 920}), "margins").headline == "The EBITDA margin narrowed from 19.8% to 16.0% from FY2023 to FY2024."
    assert area(card({**NOW, "total_expenses": 1100}), "margins").headline == "The business lost money before interest, tax and depreciation in FY2024."


def test_overall_rating():
    assert card({**NOW, "revenue": 850, "total_expenses": 720}).rating == "yellow"         # one red (sales fell) and nothing else: Mixed
    weak_cash = card({**NOW, "cfo": 60, "revenue": 972, "total_expenses": 842}, {**BEFORE, "cfo": 50})
    assert [a.rating for a in weak_cash.areas].count("red") == 1 and weak_cash.rating == "red" and weak_cash.label == "Under pressure"  # red in cash plus an amber
    two = card({**NOW, "revenue": 850, "total_expenses": 800})
    assert two.rating == "red" and two.headline.startswith("Revenue and margins are weak")


def test_headline_grammar_for_a_single_plural_area():
    h = card({**NOW, "total_expenses": 920})
    assert h.headline.startswith("Margins are weak;")


def test_one_year_or_a_bank_is_not_rated():
    one = card(before=None)
    assert one.rating is None and one.label == "Not rated" and "Add another year" in one.headline
    assert area(one, "revenue").rating is None and area(one, "debt").rating == "green"
    bank = card(is_financial=True)
    assert bank.rating is None and bank.areas == [] and "Banks and finance companies" in bank.headline
    assert scorecard({}, {}) is None


def test_the_window_stops_at_a_missing_year():
    data = {2024: NOW, 2023: BEFORE, 2021: BEFORE}
    assert scorecard(data, compute_all(data, {})).window == [2023, 2024]
