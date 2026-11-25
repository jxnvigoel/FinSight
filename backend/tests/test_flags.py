"""Red flags: each rule on both sides of its line, the two scores worked by hand, and the text rules with the phrases that must not trip them."""
import pytest

from app.analysis.ratios import compute_all
from app.analysis.red_flags import Book, altman, beneish, note_flags, scan, text_flags
from tests.test_ratios import BEFORE, NOW

FULL = {**NOW, "ppe": 520, "employee_cost": 120, "other_expenses": 200, "other_equity": 560}
FULL_BEFORE = {**BEFORE, "ppe": 480, "employee_cost": 110, "other_expenses": 180, "other_equity": 480}


def run(now=NOW, before=BEFORE, older=None, pages=None, **kw):
    data = {2024: now} | ({2023: before} if before else {}) | ({2022: older} if older else {})
    flags, screens = scan(data, compute_all(data, {}), {}, pages, **kw)
    return {f.code: f for f in flags}, {s.code: s for s in screens}


def flag(code, now=NOW, before=BEFORE, older=None):
    return run(now, before, older)[0][code]


def book(now, before):
    data = {2024: now} | ({2023: before} if before else {})
    return Book(data, compute_all(data, {}), {})


def test_a_steady_company_raises_nothing_and_every_rule_is_still_listed():
    flags, screens = run(FULL, FULL_BEFORE, pages=[(1, 1, "We have audited the accounts. In our opinion they give a true and fair view.")])
    assert [f.code for f in flags.values() if f.status == "flagged"] == []
    assert len(flags) == 19 and {c for c, f in flags.items() if f.status != "clear"} == {"CONTINGENT_LARGE", "RPT_LARGE"}   # two notes to read by hand, not found on this one page
    assert all(f.summary and f.why and f.check for f in flags.values())
    assert set(screens) == {"BENEISH", "ALTMAN"}


@pytest.mark.parametrize(("now", "before", "status", "severity", "words"), [
    ({"cfo": 170}, {"cfo": 148}, "clear", None, "at least 70% of net profit in 2 of the last 2 profitable years"),
    ({"cfo": 50}, {"cfo": 148}, "flagged", "medium", "only 45% of net profit in FY2024. One year so far."),        # 50 / 112
    ({"cfo": 30}, {"cfo": 148}, "flagged", "high", "only 27% of net profit in FY2024"),                             # under 30% alone
    ({"cfo": 50}, {"cfo": 40}, "flagged", "high", "only 45% of net profit in FY2024 and only 44% of net profit in FY2023"),
    ({"cfo": 50}, {"cfo": -40}, "flagged", "high", "was only 45% of net profit in FY2024 and negative in FY2023."),   # a minus percentage would read badly
    ({"cfo": 30}, {"cfo": 40}, "flagged", "critical", "27% of net profit in FY2024 and only 44%"),
    ({"cfo": 170}, {"cfo": 40}, "clear", None, "1 of the last 2 profitable years"),                                 # an old weak year alone is not raised
])
def test_profit_not_cash(now, before, status, severity, words):
    f = flag("PROFIT_NOT_CASH", {**NOW, **now}, {**BEFORE, **before})
    assert (f.status, f.severity) == (status, severity) and words in f.summary
    assert f.numbers[0].code == "cash_conversion" and f.numbers[0].year == 2024


def test_profit_not_cash_leaves_loss_years_out():
    f = flag("PROFIT_NOT_CASH", {**NOW, "pat": -10})
    assert f.status == "clear" and [n.year for n in f.numbers] == [2023]
    assert flag("PROFIT_NOT_CASH", {**NOW, "pat": -10}, {**BEFORE, "pat": -5}).status == "skipped"


@pytest.mark.parametrize(("receivables", "status", "severity"), [
    (180, "clear", None),        # 65.7 days against 64.9; grew 12.5% against sales 11.1%
    (215, "flagged", "medium"),  # grew 34.4%, 23 points ahead of sales, but only 13.6 days more
    (260, "flagged", "high"),    # 94.9 days against 64.9 and far ahead of sales
])
def test_receivables_surge(receivables, status, severity):
    f = flag("RECEIVABLES_SURGE", {**NOW, "receivables": receivables})
    assert (f.status, f.severity) == (status, severity)


def test_receivables_days_compare_closing_balances_for_both_years():
    f = flag("RECEIVABLES_SURGE", {**NOW, "receivables": 260})
    assert f.summary == "Receivables grew 62.5% while revenue grew 11.1%. At the year end customers owed 95 days of sales, against 65 a year earlier."
    assert f.numbers[0].value == pytest.approx(260 / 1000 * 365) and f.numbers[1].value == pytest.approx(160 / 900 * 365)
    assert flag("RECEIVABLES_SURGE", before=None).status == "skipped"


def test_inventory_buildup():
    assert flag("INVENTORY_BUILDUP").status == "clear"
    f = flag("INVENTORY_BUILDUP", {**NOW, "inventories": 230})
    assert (f.status, f.severity) == ("flagged", "medium")
    assert f.summary == ("Inventories grew 64.3% while revenue grew 11.1%. Year-end stock was 168 days of material cost, against 111 a year earlier.")  # 230/500, 140/460
    services = {k: v for k, v in NOW.items() if k != "inventories"}
    none = flag("INVENTORY_BUILDUP", services, {k: v for k, v in BEFORE.items() if k != "inventories"})
    assert none.status == "clear" and none.summary == "The balance sheet shows no inventories."
    # cost of sales this year, material cost last year: the days are not comparable, so only growth is used
    mixed = flag("INVENTORY_BUILDUP", {**{k: v for k, v in NOW.items() if k != "materials"}, "cogs_reported": 600, "inventories": 230})
    assert mixed.status == "flagged" and "days" not in mixed.summary


@pytest.mark.parametrize(("change", "status", "severity", "words"), [
    ({}, "clear", None, "Total debt fell 5.5% while revenue grew 11.1%."),                       # 260 against 275
    ({"borrowings_nc": 400}, "flagged", "medium", "Total debt grew 67.3% while revenue grew 11.1%."),
    ({"borrowings_nc": 400, "total_equity": 250}, "flagged", "high", "grew 67.3%"),             # debt is 1.84 times equity
    ({"borrowings_nc": 400, "cash": 500}, "clear", None, "covered by cash"),                    # more cash than debt
    ({"borrowings_nc": 0, "borrowings_c": 0}, "clear", None, "no borrowings"),
])
def test_debt_outpacing(change, status, severity, words):
    f = flag("DEBT_OUTPACING", {**NOW, **change})
    assert (f.status, f.severity) == (status, severity) and words in f.summary


def test_debt_taken_on_for_the_first_time_is_said_in_words():
    f = flag("DEBT_OUTPACING", before={**BEFORE, "borrowings_nc": 0, "borrowings_c": 0})
    assert f.status == "flagged" and "was taken on for the first time" in f.summary and f.numbers[0].text == "from nil" and f.numbers[0].value is None


@pytest.mark.parametrize(("change", "status", "severity", "words"), [
    ({}, "clear", None, "covered the interest bill 6.0 times"),
    ({"pbt": 50, "finance_cost": 60}, "flagged", "high", "only 1.8 times"),
    ({"pbt": -10, "finance_cost": 60}, "flagged", "critical", "only 0.8 times"),
    ({"pbt": -100}, "flagged", "critical", "no operating profit in FY2024 to pay the interest"),
    ({"finance_cost": 0}, "clear", None, "no interest cost"),
])
def test_low_coverage(change, status, severity, words):
    f = flag("LOW_COVERAGE", {**NOW, **change})
    assert (f.status, f.severity) == (status, severity) and words in f.summary


def test_low_coverage_is_skipped_when_the_report_has_no_interest_line():
    f = flag("LOW_COVERAGE", {k: v for k, v in NOW.items() if k != "finance_cost"})
    assert f.status == "skipped" and f.summary == "The report shows no separate interest or finance cost line."


@pytest.mark.parametrize(("now", "before", "status", "severity", "words"), [
    (410, 410, "clear", None, "1.78 times"),
    (200, 410, "flagged", "medium", "0.87 times current liabilities at the end of FY2024, down from 1.78."),
    (170, 410, "flagged", "high", "0.74 times"),      # under 0.8 and falling
    (170, 150, "flagged", "medium", "0.74 times current liabilities at the end of FY2024."),   # under 0.8 but better than last year
])
def test_liquidity_tight(now, before, status, severity, words):
    f = flag("LIQUIDITY_TIGHT", {**NOW, "total_c_assets": now}, {**BEFORE, "total_c_assets": before})
    assert (f.status, f.severity) == (status, severity) and words in f.summary


def test_negative_free_cash_flow_while_profitable():
    assert flag("NEG_FCF_PROFITABLE").status == "clear"
    both = flag("NEG_FCF_PROFITABLE", {**NOW, "capex": -200}, {**BEFORE, "capex": -200})
    assert (both.status, both.severity) == ("flagged", "medium") and "both years on file" in both.summary
    assert [n.value for n in both.numbers] == [-30, -52]
    assert flag("NEG_FCF_PROFITABLE", {**NOW, "capex": -200}).status == "clear"                    # one year of heavy spending is normal
    assert flag("NEG_FCF_PROFITABLE", {**NOW, "capex": -200, "pat": -5}, {**BEFORE, "capex": -200}).status == "clear"  # a loss year is a different story
    assert flag("NEG_FCF_PROFITABLE", before=None).status == "skipped"


def test_margin_squeeze_looks_two_years_back_when_it_can():
    assert flag("MARGIN_SQUEEZE").status == "clear"
    f = flag("MARGIN_SQUEEZE", {**NOW, "total_expenses": 920})
    assert f.status == "flagged" and f.summary == "The EBITDA margin went from 19.8% in FY2023 to 16.0% in FY2024."
    slow = flag("MARGIN_SQUEEZE", {**NOW, "total_expenses": 890}, {**BEFORE, "total_expenses": 785}, older={**BEFORE, "total_expenses": 760})
    # 19.0% now, 20.9% last year (not 3 points), 23.7% two years ago (4.7 points): the slow slide is caught
    assert slow.status == "flagged" and slow.summary == "The EBITDA margin went from 23.7% in FY2022 to 19.0% in FY2024."


@pytest.mark.parametrize(("other", "status", "severity"), [(20, "clear", None), (50, "flagged", "low"), (70, "flagged", "medium")])
def test_other_income_heavy(other, status, severity):
    f = flag("OTHER_INCOME_HEAVY", {**NOW, "other_income": other})   # against profit before tax of 150: 13%, 33%, 47%
    assert (f.status, f.severity) == (status, severity)


def test_other_income_share_means_nothing_in_a_loss_year():
    f = flag("OTHER_INCOME_HEAVY", {**NOW, "other_income": 70, "pbt": -20})
    assert f.status == "clear" and "loss before tax" in f.summary


def test_exceptional_items_that_repeat():
    assert flag("EXCEPTIONAL_REPEAT").summary == "No exceptional items."
    once = flag("EXCEPTIONAL_REPEAT", {**NOW, "exceptional_items": -12})
    assert once.status == "clear" and once.summary == "Exceptional items appear only in FY2024."
    twice = flag("EXCEPTIONAL_REPEAT", {**NOW, "exceptional_items": -12}, {**BEFORE, "exceptional_items": 8})
    assert (twice.status, twice.severity) == ("flagged", "low") and "2 of the last 2 years" in twice.summary


# ---- Beneish M-score -----------------------------------------------------------------------------

def test_beneish_all_eight_parts_by_hand():
    s = beneish(book(FULL, FULL_BEFORE))
    want = {
        "DSRI": (180 / 1000) / (160 / 900),
        "GMI": ((900 - 460) / 900) / ((1000 - 500) / 1000),
        "AQI": (1 - (410 + 520) / 1050) / (1 - (410 + 480) / 960),
        "SGI": 1000 / 900,
        "DEPI": (45 / (45 + 480)) / (50 / (50 + 520)),
        "SGAI": ((120 + 200) / 1000) / ((110 + 180) / 900),
        "TATA": (112 - 170) / 1050,
        "LVGI": ((230 + 200) / 1050) / ((230 + 220) / 960),
    }
    assert [p.code for p in s.parts] == list(want)
    for p in s.parts:
        assert p.value == pytest.approx(want[p.code]), p.code
    m = (-4.84 + 0.920 * want["DSRI"] + 0.528 * want["GMI"] + 0.404 * want["AQI"] + 0.892 * want["SGI"] + 0.115 * want["DEPI"]
         - 0.172 * want["SGAI"] + 4.679 * want["TATA"] - 0.327 * want["LVGI"])
    assert s.value == pytest.approx(m) and s.value == pytest.approx(-2.3705, abs=1e-3)
    assert s.zone == "clear" and s.driver == "AQI"     # 0.404 × (1.567 − 1) is the largest push upward
    notes = {p.code: p.note for p in s.parts}
    assert "material cost" in notes["GMI"] and "employee cost plus other expenses" in notes["SGAI"] and notes["DSRI"] is None


@pytest.mark.parametrize(("change", "zone", "status", "severity"), [
    ({}, "clear", "clear", None),
    ({"receivables": 220}, "grey", "flagged", "low"),                     # DSRI 1.2375 lifts the score to about −2.16
    ({"receivables": 400, "cfo": 20}, "flag", "flagged", "high"),         # DSRI 2.25 and profit far ahead of cash
])
def test_beneish_zones_become_flags(change, zone, status, severity):
    flags, screens = run({**FULL, **change}, FULL_BEFORE)
    assert screens["BENEISH"].zone == zone and (flags["BENEISH"].status, flags["BENEISH"].severity) == (status, severity)
    if zone == "flag":
        assert screens["BENEISH"].driver == "DSRI" and screens["BENEISH"].value == pytest.approx(-0.5638, abs=1e-3)
    if zone == "grey":
        assert flags["BENEISH"].title == "The Beneish M-score is in its grey zone"


def test_beneish_is_never_filled_in_with_a_neutral_one():
    s = beneish(book(NOW, BEFORE))    # no plant, no employee cost, no other expenses
    assert s.value is None and s.zone is None
    missing = {p.code: p.missing for p in s.parts if p.value is None}
    assert set(missing) == {"AQI", "DEPI", "SGAI"} and missing["AQI"] == "property, plant and equipment is not in the reports"
    assert "AQI (property, plant and equipment is not in the reports)" in s.na_reason
    assert {p.code for p in s.parts if p.value is not None} == {"DSRI", "GMI", "SGI", "TATA", "LVGI"}   # the parts that can be worked out are still shown
    f = flag("BENEISH")
    assert f.status == "skipped" and f.summary.startswith("The Beneish M-score cannot be worked out: AQI")


def test_beneish_gross_margin_needs_the_same_cost_basis_in_both_years():
    us_now = {**{k: v for k, v in FULL.items() if k != "materials"}, "cogs_reported": 600}
    gmi = next(p for p in beneish(book(us_now, FULL_BEFORE)).parts if p.code == "GMI")
    assert gmi.value is None and "same basis" in gmi.missing
    both = next(p for p in beneish(book(us_now, {**{k: v for k, v in FULL_BEFORE.items() if k != "materials"}, "cogs_reported": 560})).parts if p.code == "GMI")
    assert both.value == pytest.approx(((900 - 560) / 900) / ((1000 - 600) / 1000)) and both.note is None
    loss = next(p for p in beneish(book({**FULL, "materials": 1100}, FULL_BEFORE)).parts if p.code == "GMI")
    assert loss.value is None and "zero or negative" in loss.missing


def test_beneish_uses_a_printed_selling_and_admin_line_and_needs_two_years():
    s = beneish(book({**FULL, "sga": 90}, {**FULL_BEFORE, "sga": 72}))
    sgai = next(p for p in s.parts if p.code == "SGAI")
    assert sgai.value == pytest.approx((90 / 1000) / (72 / 900)) and sgai.note is None
    alone = beneish(book(FULL, None))
    assert alone.value is None and alone.na_reason == "needs two years in a row" and alone.parts == []


# ---- Altman Z″ -----------------------------------------------------------------------------------

def test_altman_by_hand():
    s = altman(book(FULL, FULL_BEFORE))
    x = {p.code: p for p in s.parts}
    assert x["X1"].value == pytest.approx(180 / 1050) and x["X2"].value == pytest.approx(560 / 1050)
    assert x["X3"].value == pytest.approx(180 / 1050) and x["X4"].value == pytest.approx(600 / 450)
    assert s.value == pytest.approx(6.56 * 180 / 1050 + 3.26 * 560 / 1050 + 6.72 * 180 / 1050 + 1.05 * 600 / 450) and s.value == pytest.approx(5.4152, abs=1e-3)
    assert s.zone == "clear"
    assert "Other equity is used" in x["X2"].note and "total assets less total equity" in x["X4"].note   # stand-ins are always named


def test_altman_prefers_the_printed_figures():
    s = altman(book({**FULL, "retained_earnings": 300, "total_liabilities": 450}, FULL_BEFORE))
    x = {p.code: p for p in s.parts}
    assert x["X2"].value == pytest.approx(300 / 1050) and x["X2"].note is None and x["X4"].note is None


def test_altman_zones_become_flags():
    weak = {**FULL, "total_equity": 50, "other_equity": -100, "total_c_liab": 600}
    flags, screens = run(weak, FULL_BEFORE)
    z = screens["ALTMAN"]
    assert z.value == pytest.approx(6.56 * (410 - 600) / 1050 + 3.26 * -100 / 1050 + 6.72 * 180 / 1050 + 1.05 * 50 / 1000) and z.zone == "flag" and z.driver == "X1"
    assert (flags["ALTMAN"].status, flags["ALTMAN"].severity) == ("flagged", "high") and "below 1.1" in flags["ALTMAN"].summary
    grey = run({**FULL, "total_equity": 150, "other_equity": 60, "total_c_liab": 380}, FULL_BEFORE)
    assert grey[1]["ALTMAN"].zone == "grey" and grey[0]["ALTMAN"].severity == "low"


def test_altman_says_what_is_missing():
    s = altman(book(NOW, BEFORE))
    assert s.value is None and s.na_reason == "cannot be worked out: X2 (retained earnings are not printed)"
    assert flag("ALTMAN").status == "skipped"


# ---- Text rules ----------------------------------------------------------------------------------

def text(code, *pages):
    return next(f for f in text_flags([(7, i + 1, p) for i, p in enumerate(pages)]) if f.code == code)


@pytest.mark.parametrize(("code", "severity", "page"), [
    ("AUDITOR_QUAL", "critical", "Basis for Qualified Opinion\nThe Company has not provided for doubtful receivables of Rs. 40 crore."),
    ("AUDITOR_QUAL", "critical", "In our opinion, except for the effects of the matter above, we express a qualified opinion on the statements."),
    ("AUDITOR_QUAL", "critical", "Disclaimer of Opinion. We were engaged to audit the financial statements."),
    ("GOING_CONCERN", "critical", "Material Uncertainty Related to Going Concern\nWe draw attention to Note 2."),
    ("GOING_CONCERN", "critical", "These conditions raise substantial doubt about the Company’s ability to continue as a going concern."),
    ("AUDITOR_EOM", "high", "Emphasis of Matter\nWe draw attention to Note 41 regarding the pending litigation."),
    ("POLICY_CHANGE", "low", "During the year the Group changed its accounting policy for inventory valuation from FIFO to weighted average."),
    ("AUDITOR_CHANGE", "high", "M/s ABC & Co. tendered their resignation. The resignation of the statutory auditors was noted by the Board on 12 August 2023."),
    ("AUDITOR_CHANGE", "high", "M/s XYZ LLP were appointed to fill the casual vacancy caused by the resignation of the earlier auditor."),
    ("AUDITOR_CHANGE", "high", "During the year the statutory auditors have resigned citing their inability to obtain sufficient audit evidence."),
    ("AUDITOR_CHANGE", "high", "On March 3, 2024, the Audit Committee dismissed Smith LLP as the Company's independent registered public accounting firm."),
])
def test_text_rules_catch_the_real_wording(code, severity, page):
    f = text(code, "Notice of the annual general meeting.", page)
    assert (f.status, f.severity) == ("flagged", severity)
    assert f.pages[0]["document_id"] == 7 and f.pages[0]["page"] == 2 and "[[" in f.pages[0]["snippet"]
    assert "on page 2" in f.summary and "wording alone does not prove a problem" in f.summary


@pytest.mark.parametrize(("code", "page"), [
    ("AUDITOR_QUAL", "our report dated November 1, 2024 expressed an unqualified opinion thereon."),
    ("AUDITOR_QUAL", "The Auditors' Report does not contain any qualification, reservation, adverse remark or disclaimer."),
    ("AUDITOR_QUAL", "The report of the statutory auditor does not contain any qualified opinion or adverse opinion."),
    ("GOING_CONCERN", "The directors had prepared the annual accounts on a going concern basis."),
    ("GOING_CONCERN", "conclude whether a material uncertainty exists that may cast significant doubt on the Company’s ability to continue as a going concern."),
    ("GOING_CONCERN", "We evaluate whether there is substantial doubt about the Company’s ability to continue as a going concern."),
    ("GOING_CONCERN", "There is no material uncertainty related to going concern."),
    ("AUDITOR_EOM", "The auditor has not included any emphasis of matter paragraph in the report."),
    ("POLICY_CHANGE", "Although the amendments did not result in any changes in the accounting policies themselves, they impacted the disclosures."),
    ("POLICY_CHANGE", "significant changes, if any, in accounting policies during the year and that the same have been disclosed"),
    ("AUDITOR_CHANGE", "M/s ABC & Co. were appointed as statutory auditors for a term of five years at the 30th Annual General Meeting."),      # a planned rotation
    ("AUDITOR_CHANGE", "There was no resignation of the statutory auditors during the year."),
    ("AUDITOR_CHANGE", "Details of resignation of auditors: Not applicable"),
    ("AUDITOR_CHANGE", "In case of resignation of the auditor, the detailed reasons shall be disclosed to the stock exchanges."),
    ("AUDITOR_CHANGE", "Item 9. Changes in and Disagreements with Accountants on Accounting and Financial Disclosure. None."),
    ("AUDITOR_CHANGE", "Mr. Rao resigned as a director with effect from 1 June 2023. The auditors were present at the meeting."),
])
def test_text_rules_ignore_boilerplate_and_denials(code, page):
    assert text(code, page).status == "clear"


def test_text_rules_report_one_hit_a_page_and_say_when_there_is_no_text():
    f = text("AUDITOR_EOM", "Emphasis of Matter. Emphasis of matter again.", "nothing here", "Emphasis of Matter")
    assert [h["page"] for h in f.pages] == [1, 3]
    assert {x.status for x in text_flags([])} == {"skipped"}
    assert "pages" not in {k for k, v in vars(run()[0]["PROFIT_NOT_CASH"]).items() if v} and "AUDITOR_QUAL" not in run()[0]   # no page list given: text rules are left out


# ---- Notes to read by hand -----------------------------------------------------------------------

CONTINGENT = ("32 CONTINGENT LIABILITIES As at March 31, 2024 As at March 31, 2023 a) Claims against the Company not acknowledged as debts: "
              "Excise duty 12.40 11.10 Income tax 38.25 31.00 Sales tax under appeal 4.75 4.75 b) Guarantees given to banks 120.00 95.00 Total 175.40 141.85")
RELATED = ("34 RELATED PARTY TRANSACTIONS Key management personnel: Mr. A. Shah. Transactions with related parties: Sale of goods 82.34 107.41 "
           "Purchase of goods 12.10 9.80 Remuneration 6.20 5.90 Rent paid 1.20 1.20 Outstanding balances 14.00 11.00")
POLICY = "Provisions and contingent liabilities are recognised when the Company has a present obligation. Contingent liabilities are disclosed in the notes."


def test_notes_to_read_are_found_and_given_a_yardstick():
    pages = [(7, 1, "Directors' report. All related party transactions were at arm's length."), (7, 2, POLICY), (7, 3, CONTINGENT), (7, 4, RELATED)]
    c, r = note_flags(pages, {"total_equity": 600e7, "revenue": 1000e7}, 2024)
    assert (c.code, c.status, [p["page"] for p in c.pages]) == ("CONTINGENT_LARGE", "skipped", [3])             # the note with its table, and not the policy that only names it
    assert c.summary == "This is a note to read: its amounts are not picked up as figures. It looks to be on page 3. Compare its total with 20% of net worth (below)."
    assert [(n.label, n.value) for n in c.numbers] == [("Total equity, FY2024", 600e7), ("20% of net worth", 120e7)]
    assert "[[CONTINGENT LIABILITIES]]" in c.pages[0]["snippet"]
    assert (r.code, [p["page"] for p in r.pages]) == ("RPT_LARGE", [4]) and [(n.label, n.value) for n in r.numbers] == [("Revenue, FY2024", 1000e7), ("10% of revenue", 100e7)]
    none = note_flags([(7, 1, POLICY)], {"total_equity": 600e7}, 2024)
    assert [(f.status, f.summary, f.pages, f.numbers) for f in none] == [("skipped", "No such note was found in the latest report.", [], [])] * 2
    assert note_flags([], None, None)[0].summary == "The latest report has no readable text (a spreadsheet, perhaps)."
    us = note_flags([(1, 91, "NOTE 12: COMMITMENTS AND CONTINGENCIES Guarantees As of December 31, 2023, we were contingently liable for guarantees of indebtedness of $633 million, "
                             "of which $87 million related to VIEs. Legal proceedings: 1,070 1,810 4,616 2,770 1,234 5,678")], {"total_equity": 27480e6}, 2023)
    assert [p["page"] for p in us[0].pages] == [91] and us[1].pages == []


# ---- The whole scan ------------------------------------------------------------------------------

def test_flags_are_ordered_most_serious_first_then_clear_then_not_run():
    weak = {**NOW, "cfo": 30, "total_c_assets": 200, "other_income": 50}
    flags, _ = scan({2024: weak, 2023: {**BEFORE, "cfo": 40}}, compute_all({2024: weak, 2023: {**BEFORE, "cfo": 40}}, {}), {},
                    [(1, 5, "Emphasis of Matter")])
    raised = [(f.code, f.severity) for f in flags if f.status == "flagged"]
    assert raised == [("PROFIT_NOT_CASH", "critical"), ("AUDITOR_EOM", "high"), ("LIQUIDITY_TIGHT", "medium"),
                      ("NEG_FCF_PROFITABLE", "medium"), ("OTHER_INCOME_HEAVY", "low")]   # 30 − 95 and 40 − 80: free cash flow was negative too
    statuses = [f.status for f in flags]
    assert statuses == sorted(statuses, key=["flagged", "clear", "skipped"].index)


def test_a_bank_gets_only_the_text_rules():
    flags, screens = run(pages=[(1, 1, "Emphasis of Matter")], is_financial=True)
    assert set(flags) == {"AUDITOR_QUAL", "GOING_CONCERN", "AUDITOR_EOM", "AUDITOR_CHANGE", "POLICY_CHANGE", "CONTINGENT_LARGE", "RPT_LARGE"} and screens == {}
    assert scan({}, {}, {}) == ([], [])


def test_score_sentences_use_a_real_minus_sign():
    flags, _ = run({**FULL, "receivables": 400, "cfo": 20}, FULL_BEFORE)
    assert flags["BENEISH"].summary == "The Beneish M-score is −0.56, above the −1.78 line. This is a prompt to look closer, not proof of anything."
    assert run(FULL, FULL_BEFORE)[0]["BENEISH"].summary == "Beneish M-score is −2.37. Below −2.22: no sign of manipulation by this model."
