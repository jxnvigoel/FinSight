"""The accounting definitions, including the cases where a quick formula gives the wrong answer."""
import pytest

from app.accounting import bridge
from app.accounting.checks import run_checks

INDIAN = {"revenue": 1000, "other_income": 20, "total_income": 1020, "total_expenses": 870, "finance_cost": 30, "depreciation": 50,
          "materials": 500, "pbt": 150, "tax": 38, "pat": 112}


def value(f, v):
    return f(v).value


def test_ebit_excludes_other_income_and_ebitda_reconciles():
    assert value(bridge.ebit, INDIAN) == 160            # not PBT + finance cost = 180
    assert value(bridge.ebitda, INDIAN) == 210          # EBITDA - D&A is exactly EBIT
    assert value(bridge.ebit_total, INDIAN) == 180      # the one used for interest cover keeps other income
    assert value(bridge.ebitda, INDIAN) - INDIAN["depreciation"] == value(bridge.ebit, INDIAN)


@pytest.mark.parametrize("printed", [-40, 40])
def test_exceptional_loss_is_removed_whichever_sign_it_is_printed_with(printed):
    v = {**INDIAN, "exceptional_items": printed, "pbt": 110}  # a one-off loss of 40
    assert bridge.below_the_line(v)[0] == -40
    assert value(bridge.ebit, v) == 160 and value(bridge.ebit_total, v) == 180
    assert not bridge.ebit(v).notes


def test_exceptional_gain():
    v = {**INDIAN, "exceptional_items": 25, "pbt": 175}
    assert bridge.below_the_line(v)[0] == 25 and value(bridge.ebit_total, v) == 180


def test_share_of_associates_inside_pbt_is_taken_out():
    v = {**INDIAN, "associates_share": 9.7, "pbt": 159.7}  # Atul prints it above PBT
    assert bridge.below_the_line(v) == (0.0, 9.7, None)
    assert value(bridge.ebit, v) == 160 and value(bridge.ebit_total, v) == pytest.approx(180)


def test_share_of_associates_after_pbt_is_not_taken_out_twice():
    v = {**INDIAN, "associates_share": 9.7}  # printed below PBT, so PBT is still 150
    assert bridge.below_the_line(v)[1] == 0.0 and value(bridge.ebit_total, v) == 180
    checks = {c.code: c.status for c in run_checks({**v, "pat": 121.7})}
    assert checks["PL_PBT"] == "pass" and checks["PL_PAT"] == "pass"


def test_lines_that_do_not_reconcile_are_flagged_not_hidden():
    v = {**INDIAN, "exceptional_items": 40, "pbt": 133}
    assert "do not reconcile" in bridge.below_the_line(v)[2]
    assert {c.code: c.status for c in run_checks(v)}["PL_PBT"] == "fail"


def test_us_style_uses_printed_operating_income():
    v = {"revenue": 391035, "cogs_reported": 210352, "operating_income": 123216, "other_income_net": 269, "pbt": 123485, "cf_depreciation": 11445}
    assert value(bridge.ebit, v) == 123216 and value(bridge.gross_profit, v) == 180683
    d = bridge.ebitda(v)
    assert d.value == 134661 and any("cash flow statement" in n for n in d.notes)
    assert bridge.ebit_total(v).value is None and "finance costs" in bridge.ebit_total(v).na_reason


def test_gross_profit_is_not_guessed_without_a_cost_line():
    d = bridge.gross_profit({"revenue": 1000, "employee_cost": 120})
    assert d.value is None and "no cost of goods sold" in d.na_reason
    assert any("not comparable" in n for n in bridge.gross_profit(INDIAN).notes)


@pytest.mark.parametrize("capex", [-95, 95])
def test_free_cash_flow_ignores_the_sign_capex_is_printed_with(capex):
    assert value(bridge.fcf, {"cfo": 170, "capex": capex}) == 75


def test_missing_inputs_give_a_reason_not_a_number():
    for f in bridge.ALL:
        d = f({})
        assert d.value is None and d.na_reason


def test_debt_includes_leases_and_net_debt_takes_off_liquid_investments():
    v = {"total_assets": 1, "borrowings_nc": 200, "borrowings_c": 60, "lease_nc": 8, "lease_c": 2, "cash": 60, "bank_other": 5, "investments_c": 15,
         "total_equity": 600}
    assert value(bridge.total_debt, v) == 270 and value(bridge.net_debt, v) == 190 and value(bridge.capital_employed, v) == 870
    assert any("Lease liabilities are not shown" in n for n in bridge.total_debt({"total_assets": 1, "borrowings_nc": 200}).notes)


def test_checks_pass_on_consistent_figures_and_catch_one_wrong_digit():
    bs = {"total_assets": 1050, "total_equity_liab": 1050, "total_equity": 600, "total_nc_liab": 220, "total_c_liab": 230,
          "total_c_assets": 410, "total_nc_assets": 640}
    cf = {"cfo": 170, "cfi": -90, "cff": -65, "net_change_cash": 15, "opening_cash": 45, "closing_cash": 60, "cash": 60}
    good = run_checks({**INDIAN, **bs, **cf}, [("total_c_assets", 410, 410, 4)])
    assert {c.status for c in good} == {"pass"} and len(good) >= 9
    bad = {c.code: c.status for c in run_checks({**INDIAN, **bs, **cf, "total_c_assets": 401}, [("total_c_assets", 410, 401, 4)])}
    assert bad["BS_ASSETS"] == "fail" and bad["FOOT_TOTAL_C_ASSETS"] == "fail" and bad["BS_BALANCE"] == "pass"


def test_restricted_cash_difference_is_a_note_not_a_failure():
    r = {c.code: c for c in run_checks({"cash": 9366, "closing_cash": 9692})}["CROSS_CASH"]
    assert r.status == "warn" and "restricted cash" in r.detail


def test_fx_line_above_or_below_net_change():
    base = {"cfo": 100, "cfi": -40, "cff": -30, "fx_effect": -3, "opening_cash": 50}
    for net, closing in ((27, 77), (30, 77)):  # FX inside the net change, or printed after it
        st = {c.code: c.status for c in run_checks({**base, "net_change_cash": net, "closing_cash": closing})}
        assert st["CF_NET"] == "pass" and st["CF_CASH"] == "pass"


def test_new_checks_income_equity_tax():
    v = {**INDIAN, "current_tax": 35, "deferred_tax": 3, "share_capital": 100, "other_equity": 500, "total_equity": 600}
    st = {c.code: c.status for c in run_checks(v)}
    assert st["PL_INCOME"] == st["PL_TAX"] == st["BS_EQUITY"] == "pass"
    st = {c.code: c.status for c in run_checks({**v, "revenue": 990, "deferred_tax": 1, "total_equity": 640})}
    assert st["PL_INCOME"] == "fail"       # revenue is too important to wave through
    assert st["PL_TAX"] == "warn"          # earlier-year tax is often a separate line
    assert st["BS_EQUITY"] == "warn"       # so is a minority interest the report did not label clearly
    assert {c.code: c.status for c in run_checks({**v, "minority": 40, "total_equity": 640})}["BS_EQUITY"] == "pass"
