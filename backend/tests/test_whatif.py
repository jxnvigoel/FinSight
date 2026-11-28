"""What if: one year reworked after a change. Every lever worked by hand on the sample company, the balance sheet kept in balance,
what a company's figures cannot take, the flags that switch, the search for a tipping point, a question read from words, and the endpoints."""
from types import SimpleNamespace

import pytest

from app.agents import scenarios
from app.analysis import whatif
from tests import sample
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7


def study(now=NOW, before=BEFORE, currency="INR", country="IN", financial=False):
    data = {y: {k: v * CR for k, v in vals.items()} for y, vals in ((2024, now), (2023, before)) if vals}
    return SimpleNamespace(company=SimpleNamespace(id=0, name="Sample Widgets Limited", currency=currency, country=country, is_financial=financial),
                           data=data, ends={}, latest=max(data) if data else None)


def base(**kw):
    return whatif.setup(study(**kw))


def figures(changes, **kw):
    """The year's figures after a change, in crore, with the notes the model wrote."""
    b = base(**kw)
    ch, _ = whatif.check(changes, b.can)
    v, notes = whatif.apply(b.data[2024], b.data[2023], b.days, ch, b.interest_in_cfo, b.currency)
    return {k: x / CR for k, x in v.items()}, notes


def shown(run):
    return {r["code"]: r["shown"] for r in run["rows"] if r["moved"]}


def balanced(v):
    """Assets = equity + every liability. The sample has no other liabilities, so what is left over must not move."""
    rest = NOW["total_assets"] - NOW["total_equity"] - NOW["borrowings_nc"] - NOW["borrowings_c"] - NOW["payables"]
    return v["total_assets"] == pytest.approx(v["total_equity"] + v["borrowings_nc"] + v["borrowings_c"] + v["payables"] + rest)


# ---- Where the company stands -------------------------------------------------------------------------------------------

def test_the_levers_a_company_can_take_come_from_its_own_lines():
    b = base()
    now = {k: v["now"] for k, v in b.can.items()}
    assert set(now) == {"revenue_pct", "cost_pct", "cost_ratio_pp", "debt_pct", "debt_abs", "debt_rate", "interest_rate_pp", "tax_rate", "capex_pct", "dso_days", "dio_days", "dpo_days"}
    assert now["revenue_pct"] == 1000 * CR and now["cost_pct"] == 0.5 and now["debt_pct"] == 260 * CR and now["capex_pct"] == 95 * CR
    assert now["tax_rate"] == pytest.approx(38 / 150) and now["interest_rate_pp"] == pytest.approx(30 / ((260 + 275) / 2))      # interest over the average of opening and closing debt
    assert now["dso_days"] == pytest.approx(180 / 1000 * 365) and now["dio_days"] == pytest.approx(150 / 500 * 365) and now["dpo_days"] == pytest.approx(140 / 500 * 365)
    out = {x["key"]: x for x in whatif.levers_out(b)}
    assert out["revenue_pct"]["now_shown"] == "₹1,000 crore" and out["cost_pct"]["now_shown"] == "50.0% of sales" and out["dso_days"]["now_shown"] == "66 days"
    assert [x["key"] for x in whatif.levers_out(b) if not x["slider"]] == ["cost_ratio_pp", "debt_abs", "debt_rate"]            # these three are reached only from a question in words
    assert [p["key"] for p in whatif.presets_out(b)] == ["recession", "cost_spike", "rate_hike"]
    rows = {r["code"]: r["shown"] for r in whatif.rows_out(b)}
    assert rows == {"revenue": "₹1,000 crore", "ebitda": "₹210 crore", "ebitda_margin": "21.0%", "pat": "₹112 crore", "net_margin": "11.2%", "interest_cover": "6.00×",
                    "cfo": "₹170 crore", "fcf": "₹75.0 crore", "total_debt": "₹260 crore", "net_debt": "₹200 crore", "debt_equity": "0.43×", "net_debt_ebitda": "0.95×",
                    "roce": "21.9%", "current_ratio": "1.78×", "cash_conversion": "1.52×"}


def test_lines_the_report_does_not_print_cannot_be_moved():
    bare = {k: v for k, v in NOW.items() if k not in ("materials", "finance_cost", "capex", "tax")}
    b = base(now=bare, before={k: v for k, v in BEFORE.items() if k in bare})
    assert set(b.can) == {"revenue_pct", "debt_pct", "debt_abs", "debt_rate", "dso_days"}
    assert [p["key"] for p in whatif.presets_out(b)] == ["recession"]                                       # a preset needs its lever
    assert whatif.assumptions(b)[0].startswith("The report prints no cost of goods, so no cost moves with sales")
    run = whatif.run(b, {"interest_rate_pp": 2, "cost_pct": 10})
    assert run["changes"] == {} and run["summary"] == "Nothing is changed, so these are the year's own figures."
    assert run["notes"] == ["Interest rate cannot be moved here: it needs a finance cost line and some debt, which these figures do not show.",
                            "Cost of goods cannot be moved here: it needs a cost of goods line, which these figures do not show."]


@pytest.mark.parametrize(("st", "why"), [
    (study(now=None, before=None), "There are no figures for this company yet. Add a report first."),
    (study(financial=True), "What-if is not built for banks and lenders. Their sales are interest and their debt is their raw material, so these levers do not fit."),
    (study(now={k: v for k, v in NOW.items() if k != "revenue"}), "The figures for FY2024 have no revenue line, so there is nothing to move."),
])
def test_some_companies_cannot_be_modelled_and_the_reason_is_given(st, why):
    assert whatif.setup(st) is None and whatif.why_not(st) == why


def test_a_rate_that_is_not_a_rate_is_not_used():
    costly = {**NOW, "finance_cost": 80}                       # 80 on debt of about 268: 30%. Bank charges or a loan repaid in the year, not a rate to lend at
    b = base(now=costly)
    assert b.can["debt_rate"]["now"] is None and b.can["interest_rate_pp"]["now"] is None
    v, notes = figures({"debt_abs": 100 * CR}, now=costly)
    assert v["finance_cost"] == 80 and notes == ["The year's interest does not give a usable rate for new debt, so its interest is not counted. Give a rate, such as “at 9%”."]
    v, notes = figures({"debt_abs": 100 * CR, "debt_rate": 9}, now=costly)
    assert v["finance_cost"] == 89 and notes == []
    v, _ = figures({"interest_rate_pp": 1}, now=costly)        # a rise in rates still lands on the debt there is
    assert v["finance_cost"] == pytest.approx(82.6)


# ---- What is asked for, checked --------------------------------------------------------------------------------------------

def test_changes_are_checked_before_they_are_used():
    can = base().can
    assert whatif.check({"revenue_pct": -15, "cost_pct": 0}, can) == ({"revenue_pct": -15.0}, [])            # no change is no change
    assert whatif.check({"tax_rate": 0}, can) == ({"tax_rate": 0.0}, [])                                     # but a tax rate of zero is a rate
    assert whatif.check({"revenue_pct": -150}, can) == ({"revenue_pct": -90}, ["Revenue can go from -90 to 200; -150 was taken as -90."])
    assert whatif.check({"profit": 5, "sga_pct": 5}, can) == ({}, ["“profit” is not something that can be moved.",
                                                                  "Selling and admin costs cannot be moved here: it needs a selling and admin line, which these figures do not show."])
    assert whatif.check({"revenue_pct": float("nan")}, can) == ({}, ["Revenue was not given as a number."])
    assert whatif.check({"debt_rate": 9}, can) == ({}, [])                                                   # a rate for new debt means nothing without new debt
    assert whatif.check({"debt_abs": 5e9, "debt_rate": 9}, can) == ({"debt_abs": 5e9, "debt_rate": 9.0}, [])


# ---- The model, lever by lever --------------------------------------------------------------------------------------------

def test_no_change_gives_back_the_year_exactly():
    b = base()
    v, notes = figures({})
    assert v == NOW | {k: x for k, x in v.items() if k not in NOW} and all(v[k] == NOW[k] for k in NOW) and notes == []
    run = whatif.run(b, {})
    assert run["name"] == "No change" and shown(run) == {} and run["flags_on"] == run["flags_off"] == [] and all(r["change"] is None and r["good"] is None for r in run["rows"])


def test_lower_sales_take_the_cost_of_goods_with_them_and_nothing_else():
    v, notes = figures({"revenue_pct": -10})
    assert (v["revenue"], v["materials"], v["total_expenses"], v["depreciation"], v["finance_cost"]) == (900, 450, 820, 50, 30)       # only the cost of goods moved with sales
    assert v["pbt"] == 100 and v["tax"] == pytest.approx(100 * 38 / 150) and v["pat"] == pytest.approx(100 - 100 * 38 / 150)           # taxed at the year's own rate
    assert (v["receivables"], v["inventories"], v["payables"]) == pytest.approx((162, 135, 126))                                       # working capital shrinks in step
    assert v["cfo"] == pytest.approx(170 - (112 - v["pat"]) + 18 + 15 - 14) and v["cash"] == pytest.approx(60 + v["cfo"] - 170)        # less profit, but ₹19 crore comes free
    assert balanced(v) and notes == []
    run = whatif.run(base(), {"revenue_pct": -10})
    assert shown(run) == {"revenue": "₹900 crore", "ebitda": "₹160 crore", "ebitda_margin": "17.8%", "pat": "₹74.7 crore", "net_margin": "8.3%", "interest_cover": "4.33×",
                          "cfo": "₹152 crore", "fcf": "₹56.7 crore", "net_debt": "₹218 crore", "debt_equity": "0.46×", "net_debt_ebitda": "1.36×", "roce": "16.2%",
                          "current_ratio": "1.66×", "cash_conversion": "2.03×"}
    by = {r["code"]: r for r in run["rows"]}
    assert (by["revenue"]["change"], by["ebitda_margin"]["change"], by["interest_cover"]["change"], by["total_debt"]["change"]) == ("−10%", "−3.2 points", "−1.67×", None)
    assert by["pat"]["good"] is False and by["net_debt"]["good"] is False and by["cash_conversion"]["good"] is True and by["total_debt"]["good"] is None
    assert run["name"] == "Revenue 10% lower" and run["summary"] == (
        "With revenue 10% lower: EBITDA goes from ₹210 crore to ₹160 crore (down 24%) and net profit goes from ₹112 crore to ₹74.7 crore (down 33%). "
        "Interest cover goes from 6.00× to 4.33×. Free cash flow goes from ₹75.0 crore to ₹56.7 crore.")
    assert run["effect"].startswith("EBITDA goes from ₹210 crore") and run["notes"] == []


def test_a_rise_in_sales_that_frees_cash_on_the_way_down_is_explained():
    weak = {**NOW, "inventories": 400, "receivables": 400, "total_c_assets": 880, "total_assets": 1520, "total_equity": 1070}       # a business with a lot tied up in stock and debtors
    run = whatif.run(base(now=weak), {"revenue_pct": -10})
    assert run["notes"] == ["Cash from operations rises although sales fall: a smaller business ties up less stock and less money owed by customers. "
                            "That cash comes free once, not every year."]


def test_dearer_goods_in_per_cent_or_in_points_of_sales():
    for change in ({"cost_pct": 10}, {"cost_ratio_pp": 5}):                # 50% of sales, 10% dearer, is 5 points of sales
        v, _ = figures(change)
        assert (v["revenue"], v["materials"], v["pbt"]) == pytest.approx((1000, 550, 100)) and (v["inventories"], v["payables"]) == pytest.approx((165, 154))
        assert v["cfo"] == pytest.approx(170 - (112 - v["pat"]) - 15 + 14) and balanced(v)
    run = whatif.run(base(), {"cost_pct": 10})
    assert [f["code"] for f in run["flags_on"]] == ["MARGIN_SQUEEZE"] and run["summary"].endswith("A flag would be raised: margins are being squeezed.")


def test_interest_and_debt():
    v, _ = figures({"interest_rate_pp": 2})
    assert v["finance_cost"] == pytest.approx(30 + 260 * 0.02) and v["pbt"] == pytest.approx(144.8) and v["cfo"] == pytest.approx(170 + (v["pat"] - 112) + 5.2)   # in India interest paid is not in cash from operations
    assert v["cash"] == pytest.approx(60 + (v["pat"] - 112)) and balanced(v)
    us, _ = figures({"interest_rate_pp": 2}, country="US", currency="USD")
    assert us["cfo"] == pytest.approx(170 + (us["pat"] - 112)) and us["cash"] == pytest.approx(v["cash"])                                                           # in the US it is

    v, notes = figures({"debt_abs": 100 * CR, "debt_rate": 10})
    assert (v["finance_cost"], v["borrowings_nc"], v["borrowings_c"]) == (40, 300, 60) and v["cash"] == pytest.approx(60 + 100 + (v["pat"] - 112)) and balanced(v) and notes == []
    v, _ = figures({"debt_abs": 100 * CR})                                 # no rate given: today's 11.2%
    assert v["finance_cost"] == pytest.approx(30 + 100 * 30 / 267.5)

    v, notes = figures({"debt_pct": -50})                                  # ₹130 crore repaid takes half the interest bill with it
    assert v["finance_cost"] == 15 and v["pbt"] == 165 and v["borrowings_nc"] + v["borrowings_c"] == pytest.approx(130 + 58.8) and v["cash"] == 0 and balanced(v)
    assert notes == ["Cash and liquid investments would run out: ₹58.8 crore more would have to be borrowed. It is added to short-term debt, and the interest on it is not counted."]
    run = whatif.run(base(), {"debt_pct": -100})
    assert run["name"] == "All debt repaid" and shown(run)["interest_cover"] == "No interest cost" and "Interest cover goes from 6.00× to no interest left to cover." in run["summary"]
    assert next(r for r in run["rows"] if r["code"] == "interest_cover")["good"] is True


def test_money_going_out_is_taken_from_cash_then_bank_balances_then_liquid_investments():
    rich = {**NOW, "bank_other": 40, "investments_c": 100, "total_c_assets": 550, "total_assets": 1190, "total_equity": 740}
    v, notes = figures({"debt_pct": -50}, now=rich)
    assert (v["cash"], v["bank_other"]) == (0, 0) and v["investments_c"] == pytest.approx(100 - (130 - 60 - 40 - (v["pat"] - 112) - 0)) and notes == []       # no borrowing: there was money to hand
    assert v["borrowings_nc"] + v["borrowings_c"] == 130


def test_tax_capital_spending_and_the_days():
    v, _ = figures({"tax_rate": 30})
    assert (v["tax"], v["pat"], v["cfo"]) == (45, 105, 163) and balanced(v)
    v, _ = figures({"capex_pct": -20})
    assert (v["capex"], v["cash"], v["pat"]) == (-76, 79, 112) and v["total_assets"] == 1050 and balanced(v)                          # money not spent on plant stays in cash
    run = whatif.run(base(), {"capex_pct": -20})
    assert shown(run) == {"fcf": "₹94.0 crore", "net_debt": "₹181 crore", "net_debt_ebitda": "0.86×", "current_ratio": "1.87×"} and run["summary"].startswith("With capital spending 20% lower: profit does not move.")

    v, notes = figures({"dso_days": 30})                                   # 30 more days of sales unpaid: ₹82.2 crore
    owed = 1000 * 30 / 365
    assert v["receivables"] == pytest.approx(180 + owed) and v["cfo"] == pytest.approx(170 - owed) and v["cash"] == 0 and v["borrowings_c"] == pytest.approx(60 + owed - 60) and balanced(v)
    assert notes[0].startswith("Cash and liquid investments would run out: ₹22.2 crore more would have to be borrowed.")
    assert [f["code"] for f in whatif.run(base(), {"dso_days": 30})["flags_on"]] == ["RECEIVABLES_SURGE"]
    v, _ = figures({"dpo_days": 10})
    assert v["payables"] == pytest.approx(140 + 500 * 10 / 365) and v["cfo"] == pytest.approx(170 + 500 * 10 / 365) and balanced(v)
    v, _ = figures({"dio_days": -20})
    assert v["inventories"] == pytest.approx(150 - 500 * 20 / 365) and v["cfo"] == pytest.approx(170 + 500 * 20 / 365) and v["total_assets"] == pytest.approx(1050) and balanced(v)


def test_a_loss_pays_no_tax_gets_none_back_and_raises_the_flags():
    v, notes = figures({"revenue_pct": -60})
    assert (v["revenue"], v["materials"], v["pbt"], v["tax"], v["pat"]) == (400, 200, -150, 0, -150) and balanced(v)
    run = whatif.run(base(), {"revenue_pct": -60})
    assert shown(run)["interest_cover"] == "Operating loss" and shown(run)["cash_conversion"] == "Loss year" and "The year would end in a loss." in run["summary"]
    assert [f["code"] for f in run["flags_on"]] == ["DEBT_OUTPACING", "LOW_COVERAGE", "LIQUIDITY_TIGHT", "MARGIN_SQUEEZE"] and run["flags_off"] == []
    assert next(r for r in run["rows"] if r["code"] == "interest_cover")["good"] is False


def test_a_flag_can_clear():
    slow = {**NOW, "receivables": 300, "total_c_assets": 530, "total_assets": 1170, "total_equity": 720}       # customers already slow to pay: the flag is up today
    b = base(now=slow)
    assert "RECEIVABLES_SURGE" in b.flags
    run = whatif.run(b, {"dso_days": -45})
    assert [f["code"] for f in run["flags_off"]] == ["RECEIVABLES_SURGE"] and run["summary"].endswith("A flag would clear: customers are taking longer to pay.")


def test_several_changes_in_one_scenario_and_its_name():
    b = base()
    run = whatif.run(b, {"capex_pct": -50, "revenue_pct": -40, "debt_abs": 50 * CR, "debt_rate": 9})
    assert run["name"] == "Revenue 40% lower, ₹50.0 crore more debt at 9% and capital spending 50% lower"            # in the order of the levers, not as asked
    assert whatif.run(b, {"revenue_pct": 5}, "Good year")["name"] == "Good year"
    assert whatif.describe({"dso_days": 1, "dio_days": -1, "dpo_days": -3, "interest_rate_pp": -1, "debt_abs": -2e9, "tax_rate": 30, "cost_ratio_pp": 1}, "INR") == [
        "cost of goods 1 point of sales higher", "₹200 crore of debt repaid", "interest rates 1 point lower", "a tax rate of 30%", "customers paying 1 day later", "stock held 1 day less",
        "suppliers paid 3 days sooner"]


# ---- The other way round ----------------------------------------------------------------------------------------------------

def test_how_far_a_lever_can_go_before_a_line_is_crossed():
    b = base()
    found = whatif.solve(b, "revenue_pct", "interest_cover", 2.0)          # cover is (180 − 5 per point of sales lost) / 30: it reaches 2 at 24%
    assert found["found"] and found["value"] == pytest.approx(-24.0, abs=1e-6) and found["told"] == -24.0 and found["scenario"]["changes"] == {"revenue_pct": -24.0}
    assert shown(found["scenario"])["interest_cover"] == "2.00×"            # told to one decimal, the measure stands at the line
    assert whatif.solve(b, "revenue_pct", "pat", 0.0)["told"] == -30.0      # profit before tax of 150 is gone when sales lose 30%
    more = whatif.solve(b, "debt_pct", "debt_equity", 1.0, below=False)
    assert more["found"] and more["told"] > 0 and shown(more["scenario"])["debt_equity"] == "1.00×"
    assert whatif.solve(b, "revenue_pct", "interest_cover", 2.0, side=-1)["told"] == -24.0
    assert whatif.solve(b, "revenue_pct", "interest_cover", 2.0, side=1) == {"found": False, "why": "It does not cross that line anywhere between 0 and 200."}
    assert whatif.solve(b, "revenue_pct", "interest_cover", 7.0) == {"found": False, "already": True, "why": "It is already past that line today."}
    assert whatif.solve(b, "sga_pct", "pat", 0.0) == {"found": False, "why": "Selling and admin costs cannot be moved for this company: the report does not print the line it needs."}
    assert whatif.solve(b, "revenue_pct", "nothing", 0.0) == {"found": False, "why": "That is not something this model can move or watch."}
    cashed = base(now={**NOW, "borrowings_nc": 0, "borrowings_c": 0, "finance_cost": 0, "total_equity": 860})
    assert whatif.solve(cashed, "revenue_pct", "net_debt_ebitda", 3.0, below=False)["why"] == "The measure has no number today, so there is no line to cross."


# ---- A question in words -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("question", "want"), [
    ("What if revenue falls 10%?", [{"revenue_pct": -10}]),
    ("what if revenue -15%", [{"revenue_pct": -15}]),
    ("suppose sales drop by 20 percent and costs rise 5%", [{"revenue_pct": -20, "cost_pct": 5}]),
    ("what if revenue and employee costs both rise 10%", [{"revenue_pct": 10, "employee_pct": 10}]),
    ("what if demand halves", [{"revenue_pct": -50}]),
    ("what if revenue grows by a third", [{"revenue_pct": pytest.approx(100 / 3)}]),
    ("what if raw material costs go up 5 points", [{"cost_ratio_pp": 5}]),
    ("what if raw material prices rise 10%", [{"cost_pct": 10}]),
    ("what if wages go up 8%", [{"employee_pct": 8}]),
    ("what if R&D is cut 20% and SG&A rises 5%", [{"rnd_pct": -20, "sga_pct": 5}]),
    ("what if they borrow another 500 crore at 9%", [{"debt_abs": 5e9, "debt_rate": 9}]),
    ("what if they borrow $2 billion at 6.5%", [{"debt_abs": 2e9, "debt_rate": 6.5}]),
    ("what if they repay 200 crore of debt", [{"debt_abs": -2e9}]),
    ("what if the company becomes debt free", [{"debt_pct": -100}]),
    ("what if they double their debt", [{"debt_pct": 100}]),
    ("what if interest rates go up by 200 bps", [{"interest_rate_pp": 2}]),
    ("suppose interest rates double", [{"interest_rate_pp": 9}]),                    # as many points again as today's 9%
    ("what if borrowing costs rise 1.5%", [{"interest_rate_pp": 1.5}]),
    ("what if the tax rate goes to 30%", [{"tax_rate": 30}]),
    ("what if tax rises by 5 points", [{"tax_rate": 30}]),                           # on today's 25%
    ("what if capex is cut by half", [{"capex_pct": -50}]),
    ("what if customers pay 30 days later", [{"dso_days": 30}]),
    ("what if suppliers are paid 15 days sooner", [{"dpo_days": -15}]),
    ("what if stock is held 20 days longer", [{"dio_days": 20}]),
    ("what if revenue drops 15%, or raw material costs go up 5 points, or they borrow another 500 crore at 9%?", [{"revenue_pct": -15}, {"cost_ratio_pp": 5}, {"debt_abs": 5e9, "debt_rate": 9}]),
    ("what if revenue falls 10%, 20% or 30%", [{"revenue_pct": -10}, {"revenue_pct": -20}, {"revenue_pct": -30}]),
    ("what if they borrow 500 crore at 9% or at 12%", [{"debt_abs": 5e9, "debt_rate": 9}, {"debt_abs": 5e9, "debt_rate": 12}]),
    ("what if revenue falls 10% in 2023", [{"revenue_pct": -10}]),                   # a year is not an amount
])
def test_a_question_is_read_into_changes(question, want):
    p = scenarios.read(question, base_rate=0.09, base_tax=0.25)
    assert [s.changes for s in p.scenarios] == want and p.unknown == [] and p.solve is None


def test_what_cannot_be_read_is_handed_back_as_it_was_said():
    read = lambda q: scenarios.read(q, 0.09, 0.25)                                    # noqa: E731
    assert read("what if a new competitor enters the market").unknown == ["a new competitor enters the market"] and read("what if a new competitor enters").scenarios == []
    p = read("what if revenue falls 10% and freight costs rise 12%")                  # freight is part of a line, not a line: moving all other expenses would overstate it
    assert [s.changes for s in p.scenarios] == [{"revenue_pct": -10}] and p.unknown == ["freight costs rise 12%"]
    assert read("what if marketing spend doubles").scenarios == [] and read("what if the rupee falls 10%").scenarios == []
    assert read("what if revenue changes").scenarios == [] and read("what if interest rates double").scenarios[0].changes == {"interest_rate_pp": 9.0}
    assert scenarios.read("suppose interest rates double").scenarios == []            # with no rate known for today, "double" has no size
    assert read("start again").reset and read("start again, what if revenue rises 25%").scenarios[0].changes == {"revenue_pct": 25}


@pytest.mark.parametrize(("question", "want"), [
    ("How far can revenue fall before interest cover drops below 2?", {"lever": "revenue_pct", "row": "interest_cover", "target": 2.0, "below": True, "unit": "x", "side": -1}),
    ("how much can sales drop before it makes a loss", {"lever": "revenue_pct", "row": "pat", "target": 0.0, "below": True, "unit": "money", "side": -1}),
    ("how far can interest rates rise before interest cover falls under 1.5", {"lever": "interest_rate_pp", "row": "interest_cover", "target": 1.5, "below": True, "unit": "x", "side": 1}),
    ("how much can costs rise before the ebitda margin goes below 10%", {"lever": "cost_pct", "row": "ebitda_margin", "target": 0.1, "below": True, "unit": "pct", "side": 1}),
    ("how far can debt rise before debt to equity goes above 1", {"lever": "debt_pct", "row": "debt_equity", "target": 1.0, "below": False, "unit": "x", "side": 1}),
    ("how far can revenue fall before free cash flow turns negative", {"lever": "revenue_pct", "row": "fcf", "target": 0.0, "below": True, "unit": "money", "side": -1}),
])
def test_a_how_far_question_names_a_lever_a_measure_and_a_line(question, want):
    assert scenarios.read(question).solve == want and scenarios.asks_how_far(question)


def test_how_far_questions_that_are_not_complete_and_ordinary_questions():
    assert scenarios.read("how far can revenue fall before interest cover gets tight").hint.startswith("Say where the line is")
    assert scenarios.read("how far can the rupee fall before a loss").hint.startswith("Ask it as: how far can one thing move")
    assert not scenarios.asks_how_far("how much is the revenue for 2024") and not scenarios.asks_how_far("how much did revenue grow before 2020")


def test_a_conversation_goes_on_with_a_scenario():
    assert scenarios.continues("what about 20%?") and scenarios.continues("start again") and scenarios.continues("now make revenue fall 25%")
    assert not scenarios.continues("why did net profit change") and not scenarios.continues("what was revenue in 2023")
    assert scenarios.carried("what about 20%?", [{"revenue_pct": -10}]) == [{"revenue_pct": -20}]                # the same lever, the same way, the new size
    assert scenarios.carried("and at 30%", [{"tax_rate": 25}]) == [{"tax_rate": 30}] and scenarios.carried("try 250 bps", [{"interest_rate_pp": 1}]) == [{"interest_rate_pp": 2.5}]
    assert scenarios.carried("20%", [{"revenue_pct": -10, "cost_pct": 5}]) is None and scenarios.carried("20%", [{"revenue_pct": -10}, {"cost_pct": 5}]) is None
    text = scenarios.encode([{"revenue_pct": -15, "cost_pct": 2.5}, {"debt_abs": 5e9, "debt_rate": 9}])
    assert text == "revenue_pct:-15,cost_pct:2.5;debt_abs:5000000000,debt_rate:9" and scenarios.decode(text) == [{"revenue_pct": -15, "cost_pct": 2.5}, {"debt_abs": 5e9, "debt_rate": 9}]
    assert scenarios.decode("x:1e999;;a,b:2;c:nan") == [{"b": 2.0}] and scenarios.decode(None) == []             # nothing that is not a plain number gets through


# ---- The endpoints ----------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def company(client):
    r = upload(client, sample.pdf(name="Sample Levers Limited"), "sample_levers_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


def test_what_if_endpoints(client, company):
    start = client.get(f"/api/companies/{company}/whatif").json()
    assert start["ready"] and start["reason"] is None and start["year"] == 2024 and start["currency"] == "INR" and start["flags"] == []
    levers = {x["key"]: x for x in start["levers"]}
    assert levers["revenue_pct"] | {"help": ""} == {"key": "revenue_pct", "name": "Revenue", "unit": "pct", "low": -90, "high": 200, "step": 1, "group": "Sales and costs", "help": "",
                                                    "slider": True, "now": 1000 * CR, "now_unit": "money", "now_shown": "₹1,000 crore"}
    assert {"employee_pct", "other_expenses_pct", "interest_rate_pp", "tax_rate", "capex_pct", "dso_days"} <= set(levers) and "rnd_pct" not in levers      # the sample prints staff costs but no research line
    assert [r["code"] for r in start["rows"]][:4] == ["revenue", "ebitda", "ebitda_margin", "pat"] and start["rows"][0] | {"before": 0} == {
        "code": "revenue", "kind": "figure", "name": "Revenue", "unit": "money", "better": "higher", "before": 0, "shown": "₹1,000 crore"}
    assert len(start["presets"]) == 3 and len(start["assumptions"]) == 7 and start["assumptions"][-1].endswith("It is not a forecast.")

    r = client.post(f"/api/companies/{company}/whatif", json={"scenarios": [{"changes": {"revenue_pct": -10}}, {"name": " Borrow ", "changes": {"debt_abs": 100 * CR, "debt_rate": 10}},
                                                                             {"changes": {}}, {"changes": {"revenue_pct": -500, "bogus": 1}}]})
    assert r.status_code == 200 and r.json()["year"] == 2024
    one, two, none, odd = r.json()["scenarios"]
    assert one["name"] == "Revenue 10% lower" and one["changes"] == {"revenue_pct": -10} and "after" not in one
    assert {x["code"]: x["shown"] for x in one["rows"]}["revenue"] == "₹900 crore" and one["rows"][0] == {
        "code": "revenue", "value": 900 * CR, "text": None, "shown": "₹900 crore", "change": "−10%", "good": False, "moved": True}
    assert one["summary"].startswith("With revenue 10% lower: EBITDA goes from ₹210 crore to ")
    assert two["name"] == "Borrow" and {x["code"]: x["shown"] for x in two["rows"]}["total_debt"] == "₹360 crore"
    assert none["name"] == "No change" and not any(x["moved"] for x in none["rows"])
    assert odd["changes"] == {"revenue_pct": -90} and odd["notes"][:2] == ["Revenue can go from -90 to 200; -500 was taken as -90.", "“bogus” is not something that can be moved."]

    found = client.post(f"/api/companies/{company}/whatif/solve", json={"lever": "revenue_pct", "row": "pat", "target": 0, "side": -1}).json()
    assert found["found"] and found["told"] < 0 and found["scenario"]["changes"] == {"revenue_pct": found["told"]} and abs(found["scenario"]["rows"][3]["value"]) < 1 * CR      # net profit: next to nothing
    assert client.post(f"/api/companies/{company}/whatif/solve", json={"lever": "revenue_pct", "row": "interest_cover", "target": 2, "side": 1}).json() == {
        "scope": "standalone", "year": 2024, "found": False, "why": "It does not cross that line anywhere between 0 and 200.", "scenario": None}


def test_what_if_endpoints_say_no_plainly(client, company):
    assert client.get("/api/companies/999999/whatif").status_code == 404 and client.post("/api/companies/999999/whatif", json={"scenarios": []}).status_code == 404
    assert client.post(f"/api/companies/{company}/whatif/solve", json={"lever": "nope", "row": "pat", "target": 0}).status_code == 400
    assert client.post(f"/api/companies/{company}/whatif", json={"scenarios": [{"changes": {"revenue_pct": "ten"}}]}).status_code == 422
    assert client.post(f"/api/companies/{company}/whatif", json={"scenarios": [{"changes": {}}] * 6}).status_code == 422          # five at most
    empty = client.post("/api/companies", json={"name": "Nothing Yet Limited"}).json()["id"]
    assert client.get(f"/api/companies/{empty}/whatif").json() == {"scope": None, "ready": False, "reason": "There are no figures for this company yet. Add a report first."}
    r = client.post(f"/api/companies/{empty}/whatif", json={"scenarios": [{"changes": {"revenue_pct": -10}}]})
    assert r.status_code == 409 and r.json()["detail"] == "There are no figures for this company yet. Add a report first."
    assert client.post(f"/api/companies/{empty}/whatif/solve", json={"lever": "revenue_pct", "row": "pat", "target": 0}).status_code == 409
    client.delete(f"/api/companies/{empty}")
