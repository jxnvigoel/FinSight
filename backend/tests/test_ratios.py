"""Ratios, trends and changes: hand-worked values, and every case where a number would mislead."""
import pytest

from app.analysis.ratios import BY_RATIO, RATIOS, compute, compute_all, period_days
from app.analysis.trends import build_series, cagr, changes, growth, insights

NOW = {"revenue": 1000, "other_income": 20, "total_income": 1020, "total_expenses": 870, "finance_cost": 30, "depreciation": 50,
       "materials": 500, "pbt": 150, "tax": 38, "pat": 112, "total_assets": 1050, "total_equity": 600, "borrowings_nc": 200, "borrowings_c": 60,
       "cash": 60, "payables": 140, "inventories": 150, "receivables": 180, "total_c_assets": 410, "total_c_liab": 230, "cfo": 170, "capex": -95}
BEFORE = {**NOW, "revenue": 900, "total_expenses": 795, "pbt": 120, "pat": 90, "materials": 460, "depreciation": 45, "finance_cost": 28,
          "total_assets": 960, "total_equity": 510, "inventories": 140, "receivables": 160, "payables": 130, "borrowings_nc": 220, "borrowings_c": 55,
          "cash": 45, "cfo": 148, "capex": -80}


def ratio(code, cur=NOW, prev=BEFORE, days=365):
    return compute(BY_RATIO[code], 2024, cur, prev, days)


@pytest.mark.parametrize(("code", "value"), [
    ("gross_margin", 0.5), ("ebitda_margin", 0.21), ("ebit_margin", 0.16), ("net_margin", 0.112),
    ("roe", 112 / 555), ("roa", 112 / 1005), ("roce", 180 / 822.5),
    ("current_ratio", 410 / 230), ("quick_ratio", 260 / 230), ("cash_ratio", 60 / 230), ("working_capital", 180),
    ("debt_equity", 260 / 600), ("net_debt_equity", 200 / 600), ("debt_assets", 260 / 1050), ("interest_cover", 6.0), ("net_debt_ebitda", 200 / 210),
    ("fcf", 75), ("cash_conversion", 170 / 112), ("cash_conversion_ebitda", 170 / 210), ("fcf_margin", 0.075), ("capex_intensity", 0.095),
    ("asset_turnover", 1000 / 1005), ("dso", 170 / 1000 * 365), ("dio", 145 / 500 * 365), ("dpo", 135 / 500 * 365),
    ("cash_cycle", (170 / 1000 + 145 / 500 - 135 / 500) * 365),
])
def test_hand_worked_values(code, value):
    assert ratio(code).value == pytest.approx(value)


def test_every_ratio_is_covered_by_the_hand_worked_list():
    assert len(RATIOS) == 26 and all(ratio(r.code).value is not None for r in RATIOS)


def test_each_result_lists_the_figures_behind_it():
    r = ratio("roe")
    assert {(i.code, i.year) for i in r.inputs} == {("pat", 2024), ("total_equity", 2024), ("total_equity", 2023)}
    assert {(i.code, i.derived) for i in ratio("ebitda_margin").inputs} == {("ebitda", True), ("revenue", False)}


def test_averages_fall_back_to_the_closing_balance_and_say_so():
    r = ratio("roe", prev=None)
    assert r.value == pytest.approx(112 / 600) and any("Closing balance used" in n for n in r.notes)
    assert not any("Closing balance" in n for n in ratio("roe").notes)


def test_inventory_days_never_uses_revenue_as_cost():
    assert ratio("dio").basis == "on material cost" and any("Not comparable" in n for n in ratio("dio").notes)
    us = {k: v for k, v in NOW.items() if k != "materials"} | {"cogs_reported": 600}
    r = ratio("dio", us, {**BEFORE, "cogs_reported": 560})
    assert r.basis is None and r.value == pytest.approx(145 / 600 * 365)
    none = ratio("dio", {k: v for k, v in NOW.items() if k != "materials"})
    assert none.value is None and "no cost of sales or material cost" in none.na_reason
    assert ratio("gross_margin", {k: v for k, v in NOW.items() if k != "materials"}).value is None


def test_services_company_has_no_inventory_days_and_a_two_part_cycle():
    def no_stock(v):
        return {k: x for k, x in v.items() if k != "inventories"}
    r = ratio("dio", no_stock(NOW), no_stock(BEFORE))
    assert r.value is None and r.label == "Not applicable"
    cycle = ratio("cash_cycle", no_stock(NOW), no_stock(BEFORE))
    assert cycle.basis == "no inventories, on material cost" and cycle.value == pytest.approx((170 / 1000 - 135 / 500) * 365)


def test_cash_conversion_is_not_shown_for_a_loss_year():
    r = ratio("cash_conversion", {**NOW, "pat": -40})
    assert r.value is None and r.label == "Loss year" and {i.code for i in r.inputs} == {"cfo", "pat"}  # both still shown side by side
    assert ratio("cash_conversion", {**NOW, "pat": 0}).label == "Loss year"


def test_states_that_are_not_numbers_get_a_label():
    assert ratio("net_debt_equity", {**NOW, "cash": 400}).label == "Net cash"
    assert ratio("net_debt_ebitda", {**NOW, "cash": 400}).label == "Net cash"
    assert ratio("interest_cover", {**NOW, "finance_cost": 0}).label == "No interest cost"
    assert ratio("interest_cover", {k: v for k, v in NOW.items() if k != "finance_cost"}).label == "No interest line"
    loss = {**NOW, "total_expenses": 1100, "pbt": -80}
    assert ratio("interest_cover", loss).label == "Operating loss"
    assert ratio("roe", {**NOW, "total_equity": -50}, {**BEFORE, "total_equity": -20}).label == "Negative net worth"
    assert ratio("debt_equity", {**NOW, "total_equity": -50}).label == "Negative net worth"


def test_missing_statement_is_named_as_the_reason():
    only_pl = {k: NOW[k] for k in ("revenue", "total_expenses", "finance_cost", "depreciation", "pbt", "tax", "pat", "materials")}
    assert "no balance sheet for FY2024" in ratio("current_ratio", only_pl, None).na_reason
    assert "no cash flow statement for FY2024" in ratio("cash_conversion", only_pl, None).na_reason
    assert ratio("ebitda_margin", only_pl, None).value == pytest.approx(0.21)
    assert "is not printed for FY2024" in ratio("dso", {k: v for k, v in NOW.items() if k != "receivables"}).na_reason


def test_us_report_without_an_interest_line_still_gets_roce_with_a_note():
    us = {"revenue": 391035, "cogs_reported": 210352, "operating_income": 123216, "other_income_net": 269, "pbt": 123485, "pat": 93736,
          "total_assets": 364980, "total_equity": 56950, "borrowings_nc": 85750, "borrowings_c": 20879}
    r = ratio("roce", us, None)
    assert r.value == pytest.approx(123216 / (56950 + 85750 + 20879)) and any("Operating EBIT used" in n for n in r.notes)


def test_days_follow_the_length_of_the_year():
    assert period_days("2024-03-31", "2023-03-31") == 366 and period_days("2023-12-31", "2022-12-31") == 365
    assert period_days("2024-03-31", "2022-12-31") == 456  # a fifteen-month year
    assert period_days("2024-03-31", None) == 365 and period_days("2024-03-31", "2019-03-31") == 365
    assert ratio("dso", days=456).value == pytest.approx(170 / 1000 * 456)


def test_unusual_days_are_flagged():
    r = ratio("dso", {**NOW, "receivables": 5000}, {**BEFORE, "receivables": 5000})
    assert r.value > 730 and any("Looks unusual" in n for n in r.notes)


def test_payables_with_accrued_expenses_are_labelled():
    def swap(v):
        return {k: x for k, x in v.items() if k != "payables"} | {"payables_accrued": v["payables"] + 60}
    r = ratio("dpo", swap(NOW), swap(BEFORE))
    assert r.value == pytest.approx(195 / 500 * 365) and any("include accrued expenses" in n for n in r.notes)


@pytest.mark.parametrize(("now", "before", "pct", "words"), [
    (110, 100, 0.10, None), (90, 100, -0.10, None), (50, 0, None, "from nil"), (0, 0, None, None),
    (20, -30, None, "turned positive"), (-20, 30, None, "turned negative"), (-10, -30, None, "less negative"), (-50, -30, None, "more negative"),
])
def test_growth_uses_words_when_a_percentage_would_mislead(now, before, pct, words):
    got = growth(now, before)
    assert got[1] == words and (got[0] == pytest.approx(pct) if pct is not None else got[0] is None)


def test_cagr():
    assert cagr(100, 121, 2) == pytest.approx(0.10)
    assert cagr(-5, 121, 2) is None and cagr(100, 0, 2) is None and cagr(100, 121, 0) is None


def test_series_moves_direction_and_insights():
    old = {**BEFORE, "revenue": 800, "total_expenses": 720, "pbt": 95, "pat": 70, "cfo": 60}
    data = {2024: NOW, 2023: BEFORE, 2022: old}
    series = {s.code: s for s in build_series(data, compute_all(data, {}))}
    rev = series["revenue"]
    assert [p[0] for p in rev.points] == [2022, 2023, 2024] and rev.direction == "rising"
    assert rev.cagr == pytest.approx((1000 / 800) ** 0.5 - 1) and (rev.cagr_from, rev.cagr_to) == (2022, 2024)
    assert [round(m.pct, 4) for m in rev.moves] == [0.125, 0.1111] and rev.up_years == 2
    margin = series["ebitda_margin"]
    assert margin.change_pp == pytest.approx((0.21 - 153 / 800) * 100) and margin.moves[0].pp == pytest.approx((178 / 900 - 153 / 800) * 100)
    assert series["total_debt"].direction == "falling"   # flat, then down 5.5%: not "mixed"
    texts = [i.text for i in insights(list(series.values()))]
    assert "Revenue rose 25.0% from FY2022 to FY2024, 11.8% a year." in texts
    assert any(t.startswith("In FY2024 cash from operations was 1.5 times net profit") for t in texts)


def test_insights_report_bad_news_plainly():
    worse = {**NOW, "revenue": 1100, "total_expenses": 1010, "pbt": 110, "pat": 80, "cfo": 30, "capex": -95, "borrowings_nc": 520, "cash": 20}
    data = {2024: worse, 2023: BEFORE}
    found = insights(build_series(data, compute_all(data, {})))
    texts = " ".join(i.text for i in found)
    assert "costs grew faster than revenue" in texts and "only 38% of net profit arrived as cash" in texts
    assert "Free cash flow was negative" in texts and "Net debt grew" in texts
    assert all(i.tone in {"good", "bad", "neutral"} for i in found)


def test_a_finance_company_gets_only_the_lines_that_fit_it():
    """A lender that lends more shows cash going out of operations. Read the usual way that says "profit is not turning into cash"."""
    worse = {**NOW, "revenue": 1100, "total_expenses": 1010, "pbt": 110, "pat": 80, "cfo": 30, "capex": -95, "borrowings_nc": 520, "cash": 20}
    data = {2024: worse, 2023: BEFORE}
    found = insights(build_series(data, compute_all(data, {})), is_financial=True)
    texts = [i.text for i in found]
    assert texts[0].startswith("Revenue rose") and any(t.startswith("Net profit fell") for t in texts)
    assert not any(w in " ".join(texts[:-1]) for w in ("margin", "cash", "debt", "Free cash flow"))
    assert texts[-1].startswith("Margins, cash from operations and debt are left out here.") and found[-1].tone == "neutral"


def test_changes_mark_what_is_material():
    rows = {c.code: c for c in changes(NOW, BEFORE)}
    assert rows["revenue"].material and rows["revenue"].pct == pytest.approx(1 / 9)
    assert not rows["total_assets"].material            # +9.4%: under the 10% bar
    assert not rows["finance_cost"].material            # +7% and tiny against revenue
    assert rows["ebitda"].statement == "calc" and rows["ebitda"].after == 210 and rows["ebitda"].material
    assert "tax" not in rows or rows["tax"].change == 0


def test_a_loss_is_described_in_words_not_as_a_percentage():
    loss = {**NOW, "total_expenses": 1100, "pbt": -80, "tax": 0, "pat": -80}
    data = {2024: loss, 2023: BEFORE}
    texts = [i.text for i in insights(build_series(data, compute_all(data, {})))]
    assert "The company moved from a profit to a loss between FY2023 and FY2024." in texts
    deeper = {2024: {**loss, "pat": -120}, 2023: loss}
    assert "The net loss widened between FY2023 and FY2024." in [i.text for i in insights(build_series(deeper, compute_all(deeper, {})))]


def test_a_label_lists_only_figures_that_were_really_used():
    assert ratio("interest_cover", {k: v for k, v in NOW.items() if k != "finance_cost"}).inputs == []
    only_bs = {"total_assets": 1050, "total_equity": 600}
    assert "no profit and loss statement" in ratio("interest_cover", only_bs, None).na_reason


def test_one_down_year_is_not_called_rising():
    def year(rev):
        return {**NOW, "revenue": rev}
    data = {2021: year(800), 2022: year(1000), 2023: year(975), 2024: year(1100)}
    rev = {s.code: s for s in build_series(data, compute_all(data, {}))}["revenue"]
    assert rev.direction == "mixed" and (rev.up_years, len(rev.moves)) == (2, 3)   # -2.5% is a down year, even if a small one
    flat = {2022: year(1000), 2023: year(1010), 2024: year(1000)}
    assert {s.code: s for s in build_series(flat, compute_all(flat, {}))}["revenue"].direction == "stable"
