"""What management says, held against the figures: which sentences are read, which are left alone, and how each number is judged."""
import pytest

from app.analysis.claims import Checker, Claim, find_claims, headline, mentions, narrative, read, sentences, tally, years_in
from app.analysis.ratios import compute_all
from tests import sample
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7
PAD = " The year saw steady work across our plants and offices, and our people kept their focus on quality, safety and service to every customer we have." * 3


def figures(now=NOW, before=BEFORE, scale=CR):
    data = {y: {k: v * scale for k, v in vals.items()} for y, vals in ((2024, now), (2023, before)) if vals}
    return data, compute_all(data, {})


def got(sentence, latest=2024):
    return [(x.kind, x.code, round(x.value, 4), x.year_back) for x in read(sentence, latest)]


# ---- Which pages and sentences are read -------------------------------------------------------------------------

def test_fiscal_years_are_read_by_the_year_they_end_in():
    assert years_in("In FY 2023-24 and FY24, against FY2023; fiscal 2022 and the year 2020-21.") == {2024, 2023, 2022, 2021}
    assert years_in("FY 1999-00") == {2000} and years_in("On 31 March, 2024 we met.") == set()


def test_only_prose_before_the_accounts_is_read():
    letter = "Dear shareholders, our revenue grew this year." + PAD
    table = "Revenue 1,000.00 900.00 Other income 20.00 20.00 Total income 1,020.00 920.00 Cost of materials 500.00 460.00 " * 8
    audit = "INDEPENDENT AUDITOR’S REPORT To the Members. Opinion: We have audited the accompanying financial statements." + PAD
    notes = "Note 31: revenue from one customer was Rs. 400 crore during the year." + PAD
    pages = [(1, 1, letter), (1, 2, table), (1, 3, "Contents: Independent Auditor's Report ... 3"), (1, 4, audit), (1, 5, notes), (2, 1, letter)]
    assert [(d, n) for d, n, _ in narrative(pages)] == [(1, 1), (2, 1)]                # the table is not prose; the contents page only names the report; nothing after it counts
    assert [(d, n) for d, n, _ in narrative(pages, {2: 1})] == [(1, 1)]               # document 2's accounts start on its first page
    assert sentences("Short one. " + "We achieved a revenue of Rs. 1,000 crore in the year. Our profit rose and the Board is pleased with it.") == [
        "We achieved a revenue of Rs. 1,000 crore in the year.", "Our profit rose and the Board is pleased with it."]


# ---- Reading a sentence ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("sentence", "expected"), [
    # the Kaynes chairman's letter, as the PDF gives it (the rupee sign comes out as a backtick)
    ("We achieved a revenue of ` 18,046 Mn in FY 2023-24, reflecting a 60% year-on-year (Y-o-Y) growth.", [("amount", "revenue", 18046e6, 0), ("growth", "revenue", 0.60, 0)]),
    ("Our operational EBITDA margin stood at 14.1%, and our Profit after Tax (PAT) was ` 1,833 Mn, marking a 93% growth Y-o-Y.",
     [("margin", "ebitda_margin", 0.141, 0), ("amount", "pat", 1833e6, 0), ("growth", "pat", 0.93, 0)]),
    ("This impressive topline performance was complemented by a healthy operational EBITDA of `2,542 Mn, reflecting a margin of 14.1%.", [("amount", "ebitda", 2542e6, 0), ("margin", "ebitda_margin", 0.141, 0)]),
    ("Our PAT for the year stood at an impressive `1,833 Mn, exhibiting an extraordinary Y-o-Y growth of 93%, with a PAT margin of 10.2%.",
     [("amount", "pat", 1833e6, 0), ("growth", "pat", 0.93, 0), ("margin", "net_margin", 0.102, 0)]),
    ("Furthermore, our Return on Capital Employed (ROCE) stood at an impressive 22.0%, demonstrating our efficient capital allocation.", [("ratio", "roce", 0.22, 0)]),
    ("On the financial front, our Net Debt-to-Equity ratio stood at a healthy 0.1x, reflecting our strong financial position.", [("ratio", "net_debt_equity", 0.1, 0)]),
    ("Notably, our profitability witnessed a meteoric rise, with Profit after Tax (PAT) skyrocketing by a remarkable 93% compared to the previous fiscal, reaching ` 1,833 Mn.",
     [("growth", "pat", 0.93, 0), ("amount", "pat", 1833e6, 0)]),
    # SRF: a fall, last year's figure after "from", and the EBIDTA spelling
    ("The company’s Profit after Tax (PAT) decreased by 38% from ₹ 2,162 crore in FY23 to ₹ 1,336 crore in FY24.", [("growth", "pat", -0.38, 0), ("amount", "pat", 2162e7, 1), ("amount", "pat", 1336e7, 0)]),
    ("From a financial point of view, our operating revenue decreased by 12% to ₹ 13,139 crore, EBIDTA dropped by 26% to ₹ 2,744 crore, translating to an EBIDTA margin of 21%.",
     [("growth", "revenue", -0.12, 0), ("amount", "revenue", 13139e7, 0), ("growth", "ebitda", -0.26, 0), ("amount", "ebitda", 2744e7, 0), ("margin", "ebitda_margin", 0.21, 0)]),
    ("Profit before tax (PBT) from continuing operations on a consolidated basis decreased by 40.08 per cent from ` 2,823.99 Crores in 2022-23 to ` 1,692.22 Crores in 2023-24.",
     [("growth", "pbt", -0.4008, 0), ("amount", "pbt", 2823.99e7, 1), ("amount", "pbt", 1692.22e7, 0)]),
    # a US filing: this year, last year, the change, and the change in per cent
    ("Net operating revenues were $45,754 million in 2023, compared to $43,004 million in 2022, an increase of $2,750 million, or 6%.",
     [("amount", "revenue", 45754e6, 1), ("amount", "revenue", 43004e6, 2), ("change", "revenue", 2750e6, 0), ("growth", "revenue", 0.06, 0)]),
    ("We saw a 24% growth in net profit over the previous year.", [("growth", "pat", 0.24, 0)]),
    ("Your Company achieved a total revenue of ` 13,381.32 Mn during the year as against ` 10,982.55 Mn in the previous Financial Year.", [("amount", "revenue", 13381.32e6, 0), ("amount", "revenue", 10982.55e6, 1)]),
])
def test_statements_about_the_year_are_read(sentence, expected):
    latest = 2024
    if "2023, compared to" in sentence:        # the Coca-Cola sentence, read when 2024 is the latest year: both amounts are for earlier years
        assert got(sentence, 2023) == [("amount", "revenue", 45754e6, 0), ("amount", "revenue", 43004e6, 1), ("change", "revenue", 2750e6, 0), ("growth", "revenue", 0.06, 0)]
        assert [x[:2] for x in got(sentence, 2024)] == [("amount", "revenue"), ("change", "revenue"), ("growth", "revenue")]       # the 2022 amount is too old to check
        return
    assert got(sentence, latest) == [(k, c, pytest.approx(v), b) for k, c, v, b in expected]


@pytest.mark.parametrize("sentence", [
    "Chemicals Business During FY24, the Chemicals Business registered revenue of ₹ 6,297 crore, declining 15%.",                       # a business, not the company
    "Latin America reported operating income of $3,432 million and $2,870 million for the years ended December 31, 2023 and 2022, respectively.",
    "Services net sales increased 13% during the year on higher advertising.",                                                             # a product line
    "Total net sales include $7.7 billion of revenue recognized in 2024 that was included in deferred revenue a year earlier.",           # a part of the total
    "During 2024, the Company’s net sales through its direct and indirect distribution channels accounted for 38% and 62%, respectively, of total net sales.",
    "These manufacturing facilities, combined, represent approximately 80% of the revenue generated by the Company.",                     # a share
    "The increase in operating income was primarily driven by concentrate sales volume growth of 2% and favorable pricing initiatives.",  # the cause's number, not the metric's
    "The total impact of foreign currency exchange rate fluctuations on net operating revenues was a decrease of 4% and 7% in 2023 and 2022, respectively.",
    "Operating income (loss) and income (loss) before income taxes were reduced by $165 million for Corporate due to the productivity program.",
    "SRF continues to invest in R&D and Revenue expenditures of ` 146.41 crore was spent during FY24.",                                   # revenue expenditure is a cost
    "Our pat on the back came when revenue teams in 38% of regions hit plan.",
    "The EBITDA margin improved by 2% as costs came down.",                                                                              # a change in the margin, not its level
])
def test_sentences_about_a_part_a_share_or_a_cause_give_nothing(sentence):
    assert read(sentence, 2024) == []


def test_a_metric_named_about_a_part_of_the_company_is_not_a_mention():
    assert [m.code for m in mentions("Our revenue and EBITDA margin both improved.")] == ["revenue", "ebitda_margin"]
    assert mentions("iPhone net sales were flat.") == [] and mentions("Revenue from Chemicals Business grew.") == [] and mentions("Sales volumes rose.") == []
    assert [m.code for m in mentions("Total revenue from operations of the Company fell.")] == ["revenue"]
    assert [m.code for m in mentions("After tax of Rs. 30 crore, profit after tax (PAT) rose.")] == ["pat"]       # a new clause after the comma


# ---- Judging a number against the accounts ------------------------------------------------------------------------------

def judged(sentence, now=NOW, before=BEFORE, other=None, scale=CR, currency="INR"):
    data, ratios = figures(now, before, scale)
    ch = Checker(data, ratios, currency, other, "standalone" if other else None, compute_all(other, {}) if other else None)
    return [ch.check(Claim(1, 1, sentence, st.kind, "", st.said), st) for st in read(sentence, 2024)]


def test_a_change_a_growth_rate_and_a_margin_are_tried_against_the_other_accounts_too():
    """The report that showed this: "Profit Before Tax (PBT) increased by ₹132.39 crore, reflecting (25% YoY increase)" in a board's report
    that speaks of the standalone accounts. The consolidated ones were on screen, where profit before tax fell ₹8.98 crore, and the
    sentence was called a mismatch. Only plain amounts used to be tried against the other set of accounts."""
    now, before = {**NOW, "pbt": 1946.91}, {**BEFORE, "pbt": 1955.89}
    alone = {2024: {"pbt": 653.39 * CR, "revenue": 805.56 * CR, "pat": 548.91 * CR}, 2023: {"pbt": 521.00 * CR, "revenue": 638.06 * CR, "pat": 382.47 * CR}}
    aside = " The standalone accounts are not the ones on screen."
    change, growth = judged("Profit Before Tax (PBT) increased by Rs. 132.39 crore, reflecting (25% YoY increase).", now, before, other=alone)
    assert (change.kind, change.status, change.found, change.note) == ("change", "supported", "₹132.39 crore", "This is the standalone change for FY2024." + aside)
    assert (growth.kind, growth.status, growth.found, growth.note) == ("growth", "supported", "25.4%", "This is the growth in the standalone accounts." + aside)
    for c in (change, growth):                         # the working is the other set's, named as such, and opens nothing on this screen
        assert [(n.label, n.code) for n in c.numbers] == [("Profit before tax, FY2024 (standalone accounts)", None), ("Profit before tax, FY2023 (standalone accounts)", None)]
    margin, = judged("Our net profit margin stood at 68.1% for the year.", now, before, other=alone)             # 548.91 / 805.56; on screen it is 11.2%
    assert (margin.status, margin.found, margin.note) == ("supported", "68.1%", "This is the standalone figure for FY2024." + aside)
    assert [n.label for n in margin.numbers] == ["Net margin, FY2024 (standalone accounts)"]
    near, = judged("Our revenue grew 27% over the previous year.", now, before, other=alone)                     # 11.1% on screen, 26.3% standalone
    assert near.status == "close" and near.note == "This looks like the growth in the standalone accounts, which is 26.3%: near, but not the figure stated." + aside

    here, = judged("Our revenue grew 11% over the previous year.", now, before, other=alone)                     # the accounts on screen come first
    assert (here.status, here.note) == ("supported", "The accounts give 11.1%.")
    neither, = judged("Profit before tax increased by Rs. 40 crore during the year.", now, before, other=alone)   # fits neither set: the fall on screen is said as a fall
    assert (neither.status, neither.found, neither.note) == ("differs", "a fall of ₹9 crore", "The accounts give a fall of ₹9 crore for FY2024.")
    fell, = judged("Profit before tax decreased by Rs. 8.98 crore during the year.", now, before, other=alone)
    assert (fell.status, fell.note) == ("supported", "The accounts give a fall of ₹8.98 crore for FY2024.")
    alone_only, = judged("Our revenue grew 26.3% over the previous year.", now, before)                          # with no other set on file it stays a mismatch
    assert alone_only.status == "differs"


def test_growth_is_judged_with_room_for_rounding_only():
    ok, = judged("Our revenue grew 11% over the previous year.")                               # 1000 against 900 is 11.1%
    assert (ok.status, ok.found, ok.note) == ("supported", "11.1%", "The accounts give 11.1%.")
    assert [n.label for n in ok.numbers] == ["Revenue, FY2024", "Revenue, FY2023"] and ok.numbers[0].code == "revenue"
    near, = judged("Our revenue grew 13% over the previous year.")
    assert (near.status, near.note) == ("close", "The accounts give 11.1%: near, but not the figure stated.")
    far, = judged("Our revenue grew 25% over the previous year.")
    assert (far.status, far.note) == ("differs", "The accounts give 11.1%, not 25%.")
    wrong_way, = judged("Our revenue declined 11% over the previous year.")
    assert (wrong_way.status, wrong_way.note) == ("differs", "The accounts give 11.1%, not −11%.")
    exact, = judged("Our net profit grew 24.4% over the previous year.")                       # 112 against 90
    assert exact.status == "supported" and judged("Our net profit grew 24.9% over the previous year.")[0].status == "close"
    alone, = judged("Our revenue grew 11% over the previous year.", before=None)
    assert (alone.status, alone.note) == ("unchecked", "There is no FY2023 figure on file to measure growth from.")


def test_an_amount_is_as_exact_as_it_is_stated_and_is_shown_in_the_units_used():
    exact, = judged("We achieved a revenue of Rs. 1,000 crore in the year.")
    assert (exact.status, exact.said, exact.found, exact.note) == ("supported", "Rs. 1,000 crore", "₹1,000 crore", "The accounts give ₹1,000 crore for FY2024.")
    assert judged("Our revenue was Rs. 10,000 Mn in the year.")[0].status == "supported"        # the same amount in millions
    total, = judged("Our revenue stood at Rs. 1,020 crore for the year.")                      # 1,020 is total income
    assert (total.status, total.note) == ("supported", "The accounts give ₹1,020 crore for FY2024 (taking total income, which includes other income).")
    assert [n.label for n in total.numbers] == ["Revenue, FY2024", "Other income, FY2024"]
    near, = judged("Our net profit was Rs. 115.40 crore in the year.")                         # 112 on file: within 5%
    assert (near.status, near.found, near.note) == ("close", "₹112.00 crore", "The accounts give ₹112.00 crore for FY2024: near, but not the figure stated.")
    far, = judged("Our net profit was Rs. 140 crore in the year.")
    assert (far.status, far.note) == ("differs", "The accounts give ₹112 crore for FY2024.")
    rounded, = judged("Our revenue was about Rs. 900 crore in FY23.")                          # "900" is good to the hundred; the year named is last year
    assert rounded.status == "supported" and rounded.note == "The accounts give ₹900 crore for FY2023."
    last, change = judged("Our net profit rose from Rs. 90 crore to a higher level, an increase of Rs. 22 crore.")
    assert (last.status, last.note) == ("supported", "The accounts give ₹90 crore for FY2023.")
    assert (change.kind, change.status, change.note) == ("change", "supported", "The accounts give a rise of ₹22 crore for FY2024.")       # 112 − 90
    dollars, = judged("Total net sales were $391,035 million in the year.", {**NOW, "revenue": 391035}, {**BEFORE, "revenue": 383285}, scale=1e6, currency="USD")
    assert (dollars.status, dollars.found) == ("supported", "$391,035 million")


def test_a_figure_from_the_other_set_of_accounts_is_recognised():
    standalone = {2024: {"revenue": 700 * CR, "pat": 80 * CR}, 2023: {"revenue": 650 * CR}}
    there, = judged("Your Company achieved a revenue of Rs. 700 crore in the year.", other=standalone)
    assert (there.status, there.found, there.note) == ("supported", "₹700 crore", "This is the standalone figure for FY2024. The standalone accounts are not the ones on screen.")
    almost, = judged("Your Company earned a net profit of Rs. 80.60 crore in the year.", other=standalone)
    assert almost.status == "close" and almost.note.startswith("This looks like the standalone figure for FY2024, which is ₹80.00 crore: near, but not the figure stated.")
    neither, = judged("Your Company earned a net profit of Rs. 300 crore in the year.", other=standalone)
    assert (neither.status, neither.note) == ("differs", "The accounts give ₹112 crore for FY2024.")


def test_margins_try_both_readings_of_ebitda_and_ratios_say_when_methods_differ():
    plain, = judged("Our EBITDA margin stood at 21.0% for the year.")                          # 210 / 1000
    assert (plain.status, plain.found, plain.note) == ("supported", "21.0%", "The accounts give 21.0%.")
    with_other, = judged("Our EBITDA margin stood at 23% for the year.")                       # (180 + 50) / 1000 with other income
    assert (with_other.status, with_other.note) == ("supported", "The accounts give 23.0% (taking EBITDA including other income).")
    assert [n.label for n in with_other.numbers] == ["EBITDA margin, FY2024", "Other income, FY2024", "Revenue, FY2024"]      # what the reader needs to do the sum
    off, = judged("Our EBITDA margin stood at 27.5% for the year.")
    assert (off.status, off.found, off.note) == ("differs", "21.0%", "The accounts give 21.0%.")              # no reading fits, so the plain one is shown
    net, = judged("We delivered a PAT margin of 11.2% this year.")
    assert net.status == "supported" and net.numbers[0].code == "net_margin"
    roce, = judged("Our ROCE stood at 30.0% for the year.")                                    # the app's own ROCE is 21.9%
    assert roce.status == "differs" and roce.note == "The accounts give 21.9%. Companies work this ratio out in different ways, so a gap can be a difference of method."
    de, = judged("Our debt-equity ratio stood at 0.43x at the year end.")                      # 260 / 600
    assert (de.status, de.found) == ("supported", "0.43×")
    none, = judged("Our gross margin stood at 50.0% for the year.", {k: v for k, v in NOW.items() if k != "materials"})
    assert none.status == "unchecked" and none.note.startswith("Gross margin cannot be worked out")


# ---- Statements without a number ---------------------------------------------------------------------------------------------

def found(text, now=NOW, before=BEFORE, **kw):
    data, ratios = figures(now, before)
    return find_claims([(7, 3, text + PAD)], data, ratios, "INR", "consolidated", **kw)


def test_statements_without_a_number_are_held_to_a_rule():
    debt, = found("We are proud to say that the Company is debt-free today.")
    assert (debt.kind, debt.status, debt.found) == ("state", "differs", "debt of ₹260 crore") and "₹200 crore of it is left after taking away cash and investments" in debt.note
    rich, = found("We are proud to say that the Company is debt-free today.", {**NOW, "cash": 400})
    assert rich.status == "close" and "cash and investments are larger" in rich.note
    clean, = found("We are proud to say that the Company is debt-free today.", {k: v for k, v in NOW.items() if not k.startswith("borrowings")})
    assert (clean.status, clean.note) == ("supported", "The balance sheet shows no borrowings or lease liabilities.")
    record, = found("The Company delivered record revenue in the year under review.")
    assert (record.status, record.found) == ("supported", "highest of the 2 years on file") and "“ever” cannot be checked" in record.note
    beaten, = found("The Company delivered its highest-ever revenue in the year under review.", {**NOW, "revenue": 850})
    assert (beaten.status, beaten.note) == ("differs", "FY2023 was higher: ₹900 crore against ₹850 crore in FY2024.")
    cash, = found("The Company generated strong cash flows through the year.")
    assert (cash.status, cash.note) == ("supported", "Cash from operations was ₹170 crore, 152% of net profit.")
    weak, = found("The Company generated strong cash flows through the year.", {**NOW, "cfo": 30})
    assert (weak.status, weak.note) == ("differs", "Cash from operations was ₹30.0 crore, only 27% of net profit.")
    assert found("We aim to become debt-free in two years from now.") == [] and found("When we record our share of net income, equity income rises.") == []
    assert found("Our robust cash flow monitoring system finds savings.") == [] and found("The Laminated Fabrics Business achieved its highest-ever sales.") == []


# ---- The whole check ---------------------------------------------------------------------------------------------------------

def test_claims_are_listed_once_with_the_mismatches_first():
    letter = ("We achieved a revenue of Rs. 1,000 crore in FY 2023-24, a growth of 11% over the previous year. Our EBITDA margin stood at 27.5% for the year. "
              "Our net profit was Rs. 112 crore in the year." + PAD)
    again = "As stated, we achieved a revenue of Rs. 1,000 crore in FY 2023-24 and remain confident." + PAD
    old = "In FY 2021-22 our revenue was Rs. 700 crore, a growth of 30% over the previous year." + PAD                  # another year: left alone
    future = "We expect revenue to grow 25% and our EBITDA margin to reach 30% next year." + PAD                       # a forecast: left alone
    other = "On a standalone basis our revenue was Rs. 640 crore in the year." + PAD                                    # the other accounts: left alone
    data, ratios = figures()
    claims = find_claims([(7, 3, letter), (7, 9, again), (7, 10, old), (7, 11, future), (7, 12, other)], data, ratios, "INR", "consolidated")
    assert [(c.status, c.kind, c.metric, c.said, c.page, c.also_on) for c in claims] == [
        ("differs", "margin", "EBITDA margin", "27.5%", 3, []), ("supported", "amount", "Revenue", "Rs. 1,000 crore", 3, [9]),
        ("supported", "growth", "Revenue", "11%", 3, []), ("supported", "amount", "Net profit", "Rs. 112 crore", 3, [])]
    assert claims[0].quote == "Our EBITDA margin stood at [[27.5%]] for the year." and claims[0].document_id == 7
    assert tally(claims) == {"supported": 3, "close": 0, "differs": 1, "unchecked": 0}
    assert headline(claims) == "4 statements by management were held against the accounts: 3 match the accounts, 1 does not match."
    assert headline(claims[1:2]) == "1 statement by management was held against the accounts: 1 matches the accounts."
    assert headline([]).startswith("No statement with a number") and find_claims([], data, ratios, "INR") == [] and find_claims([(1, 1, letter)], {}, {}, "INR") == []
    assert [c.said for c in find_claims([(7, 12, other)], data, ratios, "INR", "standalone")] == ["Rs. 640 crore"]      # read when the standalone accounts are on screen
    printed = "We achieved a revenue of ` 1,000 crore in the year under review." + PAD                               # the rupee sign of many Indian PDFs comes out as a backtick
    tick, = find_claims([(7, 3, printed)], data, ratios, "INR")
    assert (tick.said, tick.quote, tick.status) == ("₹1,000 crore", "We achieved a revenue of [[₹ 1,000 crore]] in the year under review.", "supported")
    assert find_claims([(7, 3, printed)], data, ratios, "USD")[0].quote == "We achieved a revenue of [[` 1,000 crore]] in the year under review."


# ---- The endpoint ----------------------------------------------------------------------------------------------------------------

LETTER = ("We achieved a revenue of Rs. 1,000 crore in FY 2023-24, a growth of 11% over the previous year. Our EBITDA margin stood at 27.5% for the year. "
          "Our net profit was Rs. 112 crore in the year. The Company is debt-free today." + PAD)


@pytest.fixture(scope="module")
def company(client):
    r = upload(client, sample.pdf(cover_note=LETTER, name="Sample Gaskets Limited"), "sample_gaskets_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


def test_claims_endpoint(client, company):
    r = client.get(f"/api/companies/{company}/claims")
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["scope"], d["year"], d["pages_read"]) == ("standalone", 2024, 1)                                     # the cover page; the statements start on page 2
    assert d["counts"] == {"supported": 3, "close": 0, "differs": 2, "unchecked": 0}
    assert d["headline"] == "5 statements by management were held against the accounts: 3 match the accounts, 2 do not match."
    first = d["claims"][0]
    assert (first["status"], first["metric"], first["said"], first["found"], first["page"]) == ("differs", "EBITDA margin", "27.5%", "21.0%", 1)
    assert "[[27.5%]]" in first["quote"] and "key" not in first and first["numbers"][0]["code"] == "ebitda_margin"
    assert [c["metric"] for c in d["claims"] if c["status"] == "differs"] == ["EBITDA margin", "Debt"]
    assert client.get("/api/companies/99999/claims").status_code == 404


def test_ask_answers_whether_what_management_says_holds(client, company):
    r = client.post(f"/api/companies/{company}/chat", json={"question": "Does what management says match the accounts?"})
    assert r.status_code == 200, r.text
    a = r.json()["answer"]
    assert (a["intent"], a["focus"], a["source"], a["sent"]) == ("claims", {"kind": "claims", "code": None, "year": None}, "rules", None)
    said = [b["text"] for b in a["blocks"] if b["type"] == "text"]
    assert said[0] == "5 statements by management were held against the accounts: 3 match the accounts, 2 do not match." and said[1].startswith("These are checked by fixed rules, with no AI.")
    points = next(b for b in a["blocks"] if b["type"] == "points")
    assert points["title"] == "The ones to look at" and [p["title"] for p in points["points"]] == [
        "EBITDA margin, page 1: the report says 27.5%, the accounts give 21.0%", "Debt, page 1: the report says debt-free, the accounts give debt of ₹260 crore"]
    assert next(b for b in a["blocks"] if b["type"] == "link") == {"type": "link", "text": "See every statement that was checked", "tab": "claims"}
    opened = client.get(f"/api/companies/{company}/chat?kind=claims").json()                       # the panel opened from the Claims page
    more = client.post(f"/api/companies/{company}/chat", json={"question": "tell me more", "focus": {"kind": "claims"}})      # asked from the Claims page itself
    assert more.status_code == 200, more.text
    assert more.json()["answer"]["intent"] == "claims" and more.json()["question"]["about"] == "What management says"
    assert opened["about"] == "What management says" and opened["starters"][0] == "Does what management says match the accounts?"
