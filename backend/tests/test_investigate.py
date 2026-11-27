"""Following a flag to its causes: every playbook worked by hand on small figures, the wording of the verdict, and the endpoint."""
import pytest

from app.analysis.investigate import PLAYBOOKS, conclude, investigate, on_pages
from app.analysis.ratios import compute_all
from app.analysis.red_flags import RULES, scan
from tests import sample
from tests.test_flags import FULL, FULL_BEFORE
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7


def case(code, now=NOW, before=BEFORE, older=None, search=None, currency="INR"):
    data = {y: {k: v * CR for k, v in vals.items()} for y, vals in ((2024, now), (2023, before), (2022, older)) if vals}
    results = compute_all(data, {})
    _, screens = scan(data, results, {})
    return investigate(code, data, results, {}, currency, search, screens)


def by_key(c):
    return {f.key: f for f in c.findings}


def test_every_rule_on_the_figures_has_a_playbook_and_wording_flags_have_none():
    assert {r.__name__.upper() for r in RULES} | {"BENEISH", "ALTMAN"} == set(PLAYBOOKS)
    assert case("AUDITOR_QUAL") is None and case("NO_SUCH_FLAG") is None
    assert investigate("PROFIT_NOT_CASH", {}, {}, {}, "INR") is None


# ---- Profit that did not arrive as cash ----------------------------------------------------------------

WEAK = {**NOW, "cfo": 30}     # profit 112 + depreciation 50 = 162 expected; 30 arrived; the gap is 132


def test_profit_to_cash_bridge_adds_up_and_names_what_is_not_explained():
    c = case("PROFIT_NOT_CASH", WEAK)
    assert c.question == "Why did FY2024's profit not arrive as cash?" and c.bridge_title == "From profit to cash, FY2024"
    rows = [(r.label, r.value / CR, r.kind) for r in c.bridge]
    assert rows == [("Net profit", 112, "step"), ("Depreciation added back (no cash leaves)", 50, "step"), ("Cash you would expect", 162, "total"),
                    ("More owed by customers", -20, "step"), ("More held in stock", -10, "step"), ("More owed to suppliers", 10, "step"),   # 180 − 160, 150 − 140, 140 − 130
                    ("Everything else (tax and interest timing, items with no cash)", -112, "step"), ("Cash from operations, as reported", 30, "total")]
    assert 162 - 20 - 10 + 10 - 112 == 30                                         # the steps between the two totals close the gap
    assert c.bridge_note == "The gap is ₹132 crore. The lines that took cash add up to ₹142 crore; a share is a share of that."   # 20 + 10 + 112
    f = by_key(c)
    rec = f["receivables"]
    assert rec.status == "supported" and rec.share == pytest.approx(20 / 142) and rec.amount == 20 * CR
    assert rec.summary == ("Trade receivables rose by ₹20.0 crore over the year, which takes cash: 14% of the cash absorbed. At the year end customers owed 66 days of sales, "
                           "against 65 a year earlier. In days that is no worse than last year: it grew because the business grew.")   # 180 / 1000 × 365 and 160 / 900 × 365
    assert f["inventories"].status == "ruled_out" and "a small part of the whole" in f["inventories"].summary                 # 10 of 142 is 7%
    assert f["payables"].status == "ruled_out" and "which added cash: suppliers funded part of the year" in f["payables"].summary
    rest = f["rest"]
    assert rest.status == "open" and rest.share == pytest.approx(112 / 142)
    assert rest.summary == "₹112 crore of the gap (79% of the cash absorbed) is not explained by the balance sheet lines above."
    assert f["other_income"].status == "ruled_out" and f["other_income"].summary == "Other income was only 13% of profit before tax."        # 20 / 150
    assert "tax" not in f                                                                                                                  # no tax paid figure on file
    assert [x.status for x in c.findings] == sorted((x.status for x in c.findings), key=["supported", "open", "ruled_out"].index)
    assert c.verdict == ("The figures point to: more cash is tied up in what customers owe (14% of the cash absorbed). "
                         "But 79% of the cash absorbed is not explained by them, so the notes matter more than usual here. "
                         "3 possible explanations are ruled out by the figures. 3 cannot be settled from the figures and need the notes to be read.")
    assert len(c.trail) == len(c.findings) and all(c.trail)


def test_slower_collection_is_told_apart_from_growth():
    slow = by_key(case("PROFIT_NOT_CASH", {**WEAK, "receivables": 260}))["receivables"]        # 260 / 1000 × 365 = 95 days, against 65
    assert slow.status == "supported" and slow.summary.endswith("At the year end customers owed 95 days of sales, against 65 a year earlier. Customers are also taking longer to pay.")
    paid_down = by_key(case("PROFIT_NOT_CASH", {**WEAK, "payables": 70}))["payables"]          # 70 − 130: suppliers were paid 60
    assert paid_down.status == "supported" and paid_down.amount == 60 * CR and "Suppliers are also being paid sooner." in paid_down.summary


def test_other_assets_tax_and_other_income_are_tested_when_the_figures_are_there():
    now = {**WEAK, "other_assets_c": 90, "loans_c": 10, "tax_paid": -60, "other_income": 45}
    c = case("PROFIT_NOT_CASH", now, {**BEFORE, "other_assets_c": 30, "loans_c": 10}, search=lambda phrases, near=(): [{"document_id": 1, "page": 12, "snippet": "[[Contract assets]] 60.00"}])
    f = by_key(c)
    assert f["other_assets"].status == "supported" and f["other_assets"].amount == 60 * CR and f["other_assets"].pages[0]["page"] == 12     # 100 − 40
    assert [(r.label, r.value / CR) for r in c.bridge][6] == ("More in advances and other current assets", -60)
    assert f["tax"].status == "supported" and f["tax"].summary == "Tax paid was ₹60.0 crore, ₹22.0 crore more than the charge for the year."     # 60 − 38
    assert f["other_income"].status == "supported" and "30% of profit before tax" in f["other_income"].summary                                 # 45 / 150
    assert "rest" not in f or f["rest"].share < 0.5


# ---- The other playbooks -------------------------------------------------------------------------------

def test_receivables_and_inventory_use_the_same_year_end_days_as_the_flags():
    c = case("RECEIVABLES_SURGE", {**NOW, "receivables": 260})
    credit = by_key(c)["credit"]
    assert credit.status == "supported" and credit.summary == "Receivables grew 62% while revenue grew 11%. At the year end customers owed 95 days of sales, against 65 a year earlier."
    assert by_key(case("RECEIVABLES_SURGE"))["credit"].status == "ruled_out"
    assert {f.key: f.status for f in c.findings if f.key != "credit"} == {"year_end": "open", "doubtful": "open", "related": "open", "acquisition": "open"}
    stock = by_key(case("INVENTORY_BUILDUP", {**NOW, "inventories": 240}))                     # 240 / 500 × 365 = 175 days of material cost, against 140 / 460 × 365 = 111
    assert stock["slow"].status == "supported" and "Year-end stock was 175 days of cost, against 111 a year earlier." in stock["slow"].summary
    assert stock["growth"].status == "ruled_out" and stock["growth"].summary == "Revenue grew only 11%, which does not call for this much more stock."
    assert by_key(case("INVENTORY_BUILDUP", {**NOW, "inventories": 240, "revenue": 1300}))["growth"].status == "supported"      # sales up 44%


def test_new_debt_is_set_against_what_the_year_needed():
    now = {**NOW, "borrowings_nc": 285, "cfo": 60, "dividends_paid": -20}                      # debt 345 against 275: up 70
    c = case("DEBT_OUTPACING", now)
    assert [(r.label, r.value / CR, r.kind) for r in c.bridge] == [("Cash from operations", 60, "step"), ("Spent on plant and equipment", -95, "step"), ("Dividends paid", -20, "step"),
                                                                   ("Short by", -55, "total")]
    assert c.bridge_note.startswith("Debt rose by ₹70.0 crore over the year. Debt also pays for things not shown here")
    f = by_key(c)
    assert f["capex"].status == "supported" and f["capex"].amount == 35 * CR and "₹35.0 crore more than operations brought in (₹60.0 crore)" in f["capex"].summary
    assert f["payout"].status == "supported" and f["payout"].summary == "Dividends of ₹20.0 crore were paid although the cash left after plant spending was negative."
    assert f["working_capital"].status == "supported" and "took ₹20.0 crore more than a year ago" in f["working_capital"].summary       # 20 + 10 − 10, which is 29% of 70
    assert f["unspent"].status == "ruled_out" and f["unspent"].summary == "Cash and current investments rose by only ₹15.0 crore."      # 15 of 70 is under a quarter
    assert f["acquisition"].status == "open" and all(x.share is None for x in c.findings)                                             # uses overlap, so no shares are given
    enough = by_key(case("DEBT_OUTPACING", {**NOW, "borrowings_nc": 285, "goodwill": 40}, {**BEFORE, "goodwill": 0.0001}))
    assert enough["capex"].status == "ruled_out" and enough["capex"].summary == "Operations brought in ₹170 crore, enough to cover the ₹95.0 crore spent on plant and equipment."
    assert enough["acquisition"].status == "supported" and "Goodwill and intangible assets rose by ₹40.0 crore" in enough["acquisition"].summary
    assert by_key(case("DEBT_OUTPACING", {k: v for k, v in NOW.items() if k not in ("cfo", "capex")}))["capex"].status == "open"


def test_thin_interest_cover_is_split_into_profit_interest_debt_and_rate():
    f = by_key(case("LOW_COVERAGE", {**NOW, "total_expenses": 980, "pbt": 40, "finance_cost": 60, "borrowings_nc": 400}))
    assert f["profit"].status == "supported" and f["profit"].summary == "Profit before interest and tax fell from ₹148 crore to ₹100 crore."     # 40 + 60 against 120 + 28
    assert f["interest"].status == "supported" and f["interest"].summary == "Finance costs rose from ₹28.0 crore to ₹60.0 crore."
    assert f["more_debt"].status == "supported" and "from ₹275 crore to ₹460 crore" in f["more_debt"].summary
    assert f["rate"].status == "supported" and "13.0% of year-end debt, against 10.2% a year earlier" in f["rate"].summary                   # 60 / 460 and 28 / 275
    steady = by_key(case("LOW_COVERAGE"))
    assert {k: v.status for k, v in steady.items()} == {"profit": "ruled_out", "interest": "supported", "more_debt": "ruled_out", "rate": "supported"}   # 30 against 28 is up 7%; 30 / 260 = 11.5% against 10.2%


def test_tight_liquidity_can_be_by_design():
    lean = {**NOW, "receivables": 30, "inventories": 20, "payables": 300, "total_c_assets": 200}
    f = by_key(case("LIQUIDITY_TIGHT", lean, {**BEFORE, "receivables": 30, "inventories": 20, "payables": 290}))
    assert f["by_design"].status == "supported" and "before it pays its suppliers" in f["by_design"].summary and "1.5 times its profit in cash" in f["by_design"].summary   # 170 / 112
    plain = by_key(case("LIQUIDITY_TIGHT", {**NOW, "borrowings_c": 120, "cash": 20}))
    assert plain["by_design"].status == "ruled_out"
    assert plain["short_debt"].status == "supported" and plain["short_debt"].summary == "Short-term borrowings rose by ₹65.0 crore, from ₹55.0 crore to ₹120 crore."
    assert plain["cash"].status == "supported" and plain["cash"].summary == "Cash fell by ₹25.0 crore, from ₹45.0 crore to ₹20.0 crore."
    assert plain["payables"].status == "ruled_out" and plain["mismatch"].status == "ruled_out"                                              # 140 against 130 is under 10%


def test_negative_free_cash_flow_is_split_into_expansion_and_weak_operations():
    c = case("NEG_FCF_PROFITABLE", {**NOW, "capex": -260, "cwip": 90}, {**BEFORE, "cwip": 20})
    assert [(r.label, r.value / CR) for r in c.bridge] == [("Cash from operations", 170), ("Spent on plant and equipment", -260), ("Free cash flow", -90)]
    f = by_key(c)
    assert f["expansion"].status == "supported" and "5.2 times the year's depreciation and 26% of sales" in f["expansion"].summary           # 260 / 50
    assert f["weak_cfo"].status == "ruled_out" and f["in_progress"].status == "supported"
    assert by_key(case("NEG_FCF_PROFITABLE", {**NOW, "cfo": 40, "capex": -60}))["weak_cfo"].status == "supported"                           # 40 / 112 = 36%


def test_margin_squeeze_names_the_cost_lines_and_uses_the_flags_base_year():
    now = {**NOW, "materials": 560, "employee_cost": 150, "other_expenses": 150, "total_expenses": 940, "pbt": 80, "pat": 60}
    before = {**BEFORE, "employee_cost": 110, "other_expenses": 130}
    c = case("MARGIN_SQUEEZE", now, before)
    assert c.question == "Which costs squeezed the margin between FY2023 and FY2024?"
    f = by_key(c)
    assert f["materials"].title == "Materials used took a bigger share of sales" and f["materials"].status == "supported"
    assert f["materials"].summary == "Materials used took 56.0% of sales in FY2024, against 51.1% in FY2023: 4.9 points off the margin."     # 460 / 900
    assert f["employee_cost"].summary.endswith("2.8 points off the margin.") and f["other_expenses"].status == "supported"                   # 15.0% against 12.2%; 15.0% against 14.4%
    assert f["volume"].status == "ruled_out" and f["volume"].summary == "Revenue grew 11.1% from FY2023 to FY2024."
    assert [x.key for x in c.findings[:3]] == ["materials", "employee_cost", "other_expenses"]                                              # the biggest squeeze first
    older = {**before, "revenue": 800, "materials": 380, "employee_cost": 90, "other_expenses": 110}
    assert case("MARGIN_SQUEEZE", now, before, older).question == "Which costs squeezed the margin between FY2022 and FY2024?"
    fell = by_key(case("MARGIN_SQUEEZE", {**now, "revenue": 850}, before))["volume"]
    assert fell.status == "supported" and "Revenue fell 5.6% from FY2023 to FY2024." in fell.summary


def test_other_income_and_exceptional_items():
    rich = by_key(case("OTHER_INCOME_HEAVY", {**NOW, "other_income": 60, "cash": 400, "investments_c": 600}))
    assert rich["treasury"].status == "supported" and "holds ₹1,000 crore of cash and investments; other income is 6.0% of that" in rich["treasury"].summary
    assert by_key(case("OTHER_INCOME_HEAVY", {**NOW, "other_income": 60}))["treasury"].status == "ruled_out"                                # 60 / 60: far more than interest gives
    assert rich["one_off"].status == "open"
    c = case("EXCEPTIONAL_REPEAT", {**NOW, "exceptional_items": -12}, {**BEFORE, "exceptional_items": -9})
    assert by_key(c)["pattern"].summary.startswith("Exceptional items were reported in 2 of the years on file: FY2024, FY2023.")


def test_the_two_scores_are_explained_part_by_part():
    c = case("BENEISH", FULL, FULL_BEFORE)
    data = {2024: {k: v * CR for k, v in FULL.items()}, 2023: {k: v * CR for k, v in FULL_BEFORE.items()}}
    m, z = scan(data, compute_all(data, {}), {})[1]
    f = by_key(c)
    assert set(f) == {p.code for p in m.parts} and len(f) == 8
    for p in m.parts:
        push = p.weight * (p.value - p.neutral)
        assert f[p.code].status == ("supported" if push > 0.05 else "ruled_out") and f[p.code].amount == pytest.approx(push)
    assert f["SGI"].title == "Sales grew" and f["SGI"].summary == "Sales growth is 1.11 (1 means no change), which moves the score by +0.10."     # 0.892 × (1000 / 900 − 1)
    assert f["TATA"].title == "Cash ran ahead of profit" and "(0 means profit and cash match)" in f["TATA"].summary and "−0.06" in f["TATA"].summary   # (112 − 170) / 1050
    assert f["LVGI"].title == "Debt fell against assets"                                                                                     # 430 / 1050 against 432 / 960
    assert f["AQI"].status == "supported" and f["AQI"].amount == pytest.approx(0.404 * ((1 - 930 / 1050) / (1 - 890 / 960) - 1))                 # current assets 410 and plant 520, against 410 and 480
    assert c.verdict == "The score is pushed up mostly by: assets other than plant and current assets swelled; sales grew. The remaining 6 do not push it up."
    assert f["SGI"].numbers[0].unit == "number" and (f["SGI"].numbers[0].kind, f["SGI"].numbers[0].code) == ("screen", "BENEISH")
    a = case("ALTMAN", FULL, FULL_BEFORE)
    assert {x.status for x in a.findings} == {"ruled_out"} and a.verdict == "No single part pulls the score down."
    weak = case("ALTMAN", {**FULL, "total_c_assets": 150, "other_equity": -80}, FULL_BEFORE)
    assert [x.title for x in weak.findings if x.status == "supported"] == ["Working capital against assets is negative", "Retained earnings against assets is negative"]
    assert weak.verdict.startswith("The score is pulled down mostly by: working capital against assets is negative; retained earnings against assets is negative.")


# ---- Reading the report, and the wording -----------------------------------------------------------------

def test_what_only_the_notes_can_settle_points_at_their_pages():
    asked = []

    def search(phrases, near=()):
        asked.append((phrases, near))
        return [{"document_id": 3, "page": p, "snippet": "…"} for p in (12, 40, 41, 77)] if "expected credit loss" in phrases else []

    f = by_key(case("RECEIVABLES_SURGE", search=search))
    assert f["doubtful"].summary == "The figures cannot say. The report mentions doubtful debts and expected credit loss on pages 12, 40 and 41."    # three pages at most
    assert [p["page"] for p in f["doubtful"].pages] == [12, 40, 41] and f["doubtful"].read.startswith("Read the ageing table")
    assert f["related"].summary == "The figures cannot say, and a word search of the latest report found nothing on receivables from related parties."
    assert by_key(case("RECEIVABLES_SURGE"))["related"].summary == "The figures cannot say."                                                # no report text to search
    assert any("business combination" in p for p, _ in asked)
    assert on_pages([{"page": 7}]) == "page 7" and on_pages([{"page": 7}, {"page": 9}]) == "pages 7 and 9"


def test_verdict_wording():
    c = case("NEG_FCF_PROFITABLE", {**NOW, "capex": -60, "cfo": 100})
    assert conclude([x for x in c.findings if x.status != "supported"]).startswith("The figures do not point to a single cause.")
    one = [x for x in case("RECEIVABLES_SURGE").findings if x.key in ("credit", "year_end")]
    assert conclude(one) == "The figures do not point to a single cause. 1 possible explanation is ruled out by the figures. 1 cannot be settled from the figures and needs the notes to be read."


# ---- The endpoint --------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def weak_company(client):
    """The sample report with cash from operations of 30 against a profit of 112."""
    cf = "Statement of Cash Flows"
    changes = {(cf, "Changes in working capital"): "(167.00)", (cf, "Cash generated from operations"): "63.00", (cf, "Net cash generated from operating activities"): "30.00",
               (cf, "Net increase in cash and cash equivalents"): "(125.00)", (cf, "Cash and cash equivalents at the beginning of the year"): "185.00"}
    r = upload(client, sample.pdf(changes, name="Sample Levers Limited"), "sample_levers_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


def test_investigation_endpoint(client, weak_company):
    flags = {f["code"]: f for f in client.get(f"/api/companies/{weak_company}/analysis").json()["flags"]}
    assert flags["PROFIT_NOT_CASH"]["status"] == "flagged" and flags["PROFIT_NOT_CASH"]["can_investigate"] is True
    assert flags["RECEIVABLES_SURGE"]["can_investigate"] is False and flags["AUDITOR_QUAL"]["can_investigate"] is False      # clear, and a wording rule
    r = client.get(f"/api/companies/{weak_company}/flags/PROFIT_NOT_CASH/investigation")
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["flag"]["title"] == "Profit is not turning into cash" and c["question"] == "Why did FY2024's profit not arrive as cash?" and c["year"] == 2024
    assert [round(x["value"] / CR) for x in c["bridge"]][:3] == [112, 50, 162] and c["bridge"][-1] == {"label": "Cash from operations, as reported", "value": 30 * CR, "kind": "total"}
    keys = {f["key"]: f for f in c["findings"]}
    assert keys["receivables"]["status"] == "supported" and keys["receivables"]["numbers"][0] == {
        "label": "Trade receivables, FY2024", "value": 180 * CR, "unit": "money", "text": None, "code": "receivables", "kind": "figure", "year": 2024}
    assert keys["acquisition"]["summary"] == "The figures cannot say, and a word search of the latest report found nothing on a business combination."
    assert c["verdict"].startswith("The figures point to: more cash is tied up in what customers owe") and len(c["trail"]) == len(c["findings"])
    assert client.get(f"/api/companies/{weak_company}/flags/RECEIVABLES_SURGE/investigation").status_code == 409             # not raised
    assert client.get(f"/api/companies/{weak_company}/flags/NOPE/investigation").status_code == 404
    assert client.get("/api/companies/99999/flags/PROFIT_NOT_CASH/investigation").status_code == 404


def test_asking_about_a_raised_flag_gives_what_the_investigation_found(client, weak_company):
    r = client.post(f"/api/companies/{weak_company}/chat", json={"question": "Tell me about this", "focus": {"kind": "flag", "code": "PROFIT_NOT_CASH"}})
    assert r.status_code == 200, r.text
    blocks = r.json()["answer"]["blocks"]
    texts = [b["text"] for b in blocks if b["type"] == "text"]
    assert any(t.startswith("Looking into it: The figures point to: more cash is tied up in what customers owe") for t in texts)
    points = next(b for b in blocks if b["type"] == "points")
    assert points["title"] == "Why did FY2024's profit not arrive as cash?" and points["points"][0]["title"] == "More cash is tied up in what customers owe"
    assert {"type": "link", "text": "See every explanation that was tested", "tab": "flags", "pick": "PROFIT_NOT_CASH", "case": True} in blocks
    client.delete(f"/api/companies/{weak_company}/chat")
