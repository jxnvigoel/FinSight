"""Plain-words summary: the rule-written part by hand, the page picker, and the AI part with a stand-in provider (nothing is sent anywhere)."""
import json

import pytest

from app.agents import explainer as ex
from app.analysis.health import scorecard
from app.analysis.ratios import compute_all
from app.analysis.red_flags import scan
from app.analysis.words import money, per_100
from app.config import settings
from app.db.models import LlmCache, LlmCall
from app.db.session import session
from app.llm import client as llm
from tests import sample
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7


def sections(now=NOW, before=BEFORE, currency="INR", scale=CR, **kw):
    data = {2024: {k: v * scale for k, v in now.items()}} | ({2023: {k: v * scale for k, v in before.items()}} if before else {})
    ratios = compute_all(data, {})
    flags, _ = scan(data, ratios, {})
    return {s.key: s for s in ex.plain(data, ratios, scorecard(data, ratios, currency=currency, **kw), flags, currency, **kw)}


def lines(sec):
    return [x.text for x in sec.lines]


@pytest.mark.parametrize(("value", "currency", "words"), [
    (18050000000, "INR", "₹1,805 crore"), (1234567e7, "INR", "₹12,34,567 crore"), (452e5, "INR", "₹4.5 crore"), (7.5e5, "INR", "₹7.5 lakh"),
    (391035e6, "USD", "$391.0 billion"), (45e6, "USD", "$45 million"), (4.5e6, "USD", "$4.5 million"), (120000, "USD", "$120,000"), (-3e9, "EUR", "−€3.0 billion"),
])
def test_money_in_words(value, currency, words):
    assert money(value, currency) == words


def test_the_five_sections_in_plain_words():
    s = sections()
    assert list(s) == ["growing", "profit", "cash", "safe", "watch"] and all(x.term for x in s.values())
    assert lines(s["growing"]) == ["Sales were ₹1,000 crore in FY2024, 11.1% more than the year before."]
    assert lines(s["profit"]) == [
        "Out of every ₹100 of sales, ₹11.20 was left as profit after all costs, interest and tax. The year before it was ₹10.00.",   # 112 / 1000, 90 / 900
        "For every ₹100 the owners have in the business, it earned ₹20.18 in the year.",                                              # 112 / 555
    ]
    assert lines(s["cash"]) == ["For every ₹100 of profit it reported, ₹152 of cash came in from the business.",                      # 170 / 112
                                "After paying for new plant and equipment, ₹75.0 crore of cash was left over."]                        # 170 − 95
    assert lines(s["safe"]) == [
        "It owes ₹200 crore more than the cash it holds, about 1.0 years of its operating earnings.",                                 # 260 − 60, ÷ 210
        "Its profit before interest is 6.0 times its interest bill.",
        "For every ₹100 of bills due within a year, it has ₹178 of cash and other assets that turn into cash within a year.",         # 410 / 230
    ]
    assert [s[k].rating for k in ("growing", "profit", "cash", "safe")] == ["green"] * 4
    assert (s["profit"].lines[0].kind, s["profit"].lines[0].code, s["profit"].lines[0].year) == ("ratio", "net_margin", 2024)
    assert per_100(0.112, "INR") == "₹11.20"


def test_watch_lists_the_flags_or_says_none_was_raised():
    quiet = sections()["watch"]
    assert lines(quiet) == ["None of the 10 warning-sign checks that could be run was raised. 2 could not be run because figures were missing."]
    loud = sections({**NOW, "cfo": 30, "total_c_assets": 200, "other_income": 50, "capex": -20}, {**BEFORE, "cfo": 40, "capex": -20})["watch"]
    assert [(x.kind, x.code) for x in loud.lines] == [("flag", "PROFIT_NOT_CASH"), ("flag", "LIQUIDITY_TIGHT"), ("flag", "OTHER_INCOME_HEAVY")]
    assert loud.lines[0].text.startswith("Profit is not turning into cash. Cash from operations was only 27% of net profit in FY2024")


def test_wording_for_losses_net_cash_and_several_years():
    loss = sections({**NOW, "pat": -40})
    assert lines(loss["profit"]) == ["The company made a loss of ₹40.0 crore in FY2024: ₹4.00 lost for every ₹100 of sales."]
    assert lines(loss["cash"])[0] == "It made a loss, and running the business still brought in ₹170 crore of cash."
    assert lines(sections({**NOW, "cfo": -20})["cash"])[0] == "It reported a profit, but running the business used up ₹20.0 crore of cash."
    assert lines(sections({**NOW, "capex": -200})["cash"])[1] == "After paying for new plant and equipment, it spent ₹30.0 crore more cash than it brought in."
    rich = lines(sections({**NOW, "cash": 300})["safe"])
    assert rich[0] == "It holds ₹40.0 crore more cash than it has borrowed, so debt is not a worry today."
    assert lines(sections({**NOW, "borrowings_nc": 0, "borrowings_c": 0})["safe"])[0] == "It has no borrowings."
    assert lines(sections({**NOW, "pbt": -100})["safe"])[1] == "It did not earn enough to pay its interest bill."
    data = {2024: {**NOW, "revenue": 1300}, 2023: {**BEFORE, "revenue": 900}, 2022: {**BEFORE, "revenue": 950}}
    ratios = compute_all(data, {})
    grow = ex.plain(data, ratios, scorecard(data, ratios, currency="USD"), [], "USD")[0]
    assert lines(grow) == ["Sales were $1,300 in FY2024, against $950 in FY2022. That is growth of about 17.0% a year.", "Sales fell in 1 of those 2 years."]


def test_a_very_high_return_on_equity_is_explained_and_one_year_is_handled():
    tiny = sections({**NOW, "total_equity": 60}, {**BEFORE, "total_equity": 50})
    assert "That is unusually high" in lines(tiny["profit"])[1]
    one = sections(before=None)
    assert lines(one["growing"]) == ["Sales were ₹1,000 crore in FY2024. Add an earlier year to see whether they are growing."]
    assert lines(one["profit"])[0] == "Out of every ₹100 of sales, ₹11.20 was left as profit after all costs, interest and tax."
    assert list(sections(is_financial=True)) == ["watch"] and ex.plain({}, {}, None, [], "INR") == []


# ---- Which pages are sent ------------------------------------------------------------------------

FILLER = " The company sells its goods to customers in many markets and keeps improving its products and services." * 6


def test_us_report_uses_the_business_section_and_nothing_else():
    pages = [
        (1, 1, "Table of contents\nItem 1.\nBusiness 1\nItem 1A.\nRisk Factors 5\nItem 2.\nProperties 17\nItem 3.\nLegal 18" + FILLER),
        (1, 2, "Forward-looking statements, see Item 1A.\nPART I\nItem 1. \nBusiness\nThe Company designs and sells phones." + FILLER),
        (1, 3, "Services\nThe Company runs an app store." + FILLER),
        (1, 4, "Competition is strong." + FILLER),
        (1, 5, "Human capital." + FILLER + "\nItem 1A. Risk Factors\nThe Company is engaged in a fight." + FILLER),
        (1, 9, "The Company is primarily engaged in litigation with a rival." + FILLER),
    ]
    got = ex.business_pages(pages)
    assert [no for _, no, _ in got] == [2, 3, 4]
    assert got[0][2].startswith("Item 1. Business The Company designs")      # starts at the heading, not at the legal notice above it


def test_indian_report_uses_the_engaged_in_note_overview_pages_and_segments():
    pages = [
        (1, 1, "Corporate Overview | Statutory Reports\nNotice of meeting." + FILLER),
        (1, 2, "Company Overview\nWidgets Limited makes widgets for cars and homes." + FILLER),
        (1, 3, "Standalone notes\nThe Company is engaged in the manufacture of widgets." + FILLER),
        (1, 4, "Consolidated notes\nThe principal activities of the Group are manufacturing and sale of widgets and gears." + FILLER),
        (1, 5, "Segment reporting\nAn operating segment is a component of the Group that earns revenues." + FILLER),
        (1, 6, "The Group's reportable segments are Widgets and Gears, each run by its own manager." + FILLER),
        (1, 7, "Balance sheet " + "1,234.56 " * 200),
    ]
    got = ex.business_pages(pages)
    assert [no for _, no, _ in got] == [2, 4, 6]                               # the group's own statement, not the standalone one; not the textbook definition
    assert sum(len(t) for _, _, t in got) <= ex.TOTAL_CHARS and all(len(t) <= ex.PAGE_CHARS for _, _, t in got)
    assert ex.business_pages([(1, 1, "Balance sheet " + "1,234.56 " * 200), (1, 2, "short")]) == []


# ---- Checking what the AI wrote --------------------------------------------------------------------

SENT = [(7, 4, "Widgets Limited makes widgets. Cars bring in 62% of sales and homes 38%. It has 3 plants and 4,200 staff. Sales were 1,000.50 crore.")]


@pytest.mark.parametrize(("text", "page", "verified", "note"), [
    ("Cars bring in 62% of sales.", 4, True, None),
    ("It employs 4,200 people at 3 plants.", 4, True, None),                 # commas do not matter; a lone digit is a count
    ("Sales were 1000.50 crore.", 4, True, None),
    ("Cars bring in 65% of sales.", 4, False, "Not found on page 4: 65."),
    ("Homes bring in 8% of sales.", 4, False, "Not found on page 4: 8."),    # a single digit with a % sign is a figure, so it is checked
    ("It makes widgets for cars and homes.", 4, True, None),
    ("It makes widgets.", None, False, "Names no page, and its words do not match any page that was sent closely enough to point to one."),      # too few words to place
    ("Cars bring in 62% of sales.", None, False, "Has numbers but names no page to check them on."),
    ("Cars bring in 62% of sales.", 9, False, "Cites a page that was not given to the AI."),
])
def test_every_number_must_be_on_the_cited_page(text, page, verified, note):
    got = ex.check(ex.Said(text=text, page=page), SENT)
    assert (got["verified"], got["note"]) == (verified, note)
    assert got["document_id"] == (7 if page == 4 else None)


def test_a_sentence_that_names_no_page_is_placed_on_the_page_its_words_come_from():
    pages = [(7, 4, SENT[0][2]), (7, 9, "The Company exports gears to Europe and America through its own sales offices. Exports were 310 crore.")]
    got = ex.check(ex.Said(text="Widgets Limited makes widgets, and cars bring in 62% of sales.", page=None), pages)
    assert (got["page"], got["document_id"], got["verified"], got["note"]) == (4, 7, True, None)                    # placed, and its number is on that page
    got = ex.check(ex.Said(text="Widgets Limited makes widgets, and cars bring in 65% of sales.", page=None), pages)
    assert (got["page"], got["verified"], got["note"]) == (4, False, "Not found on page 4: 65.")                     # placed, but the number is not there
    got = ex.check(ex.Said(text="The company exports gears to Europe and America through sales offices.", page=None), pages)
    assert (got["page"], got["verified"]) == (9, True)
    got = ex.check(ex.Said(text="It is the largest maker of industrial robots in Asia by market share.", page=None), pages)
    assert (got["page"], got["document_id"], got["verified"]) == (None, None, False) and got["note"].startswith("Names no page")   # nothing we sent says this
    assert ex.locate("Short one.", pages) is None


# ---- The endpoints, with a stand-in for the AI provider ---------------------------------------------

@pytest.fixture
def company(client):
    about = ("The Company is engaged in the manufacture of widgets for cars and homes. Cars bring in 62% of sales and homes 38%. "
             "It sells to 140 customers from 3 plants." + FILLER)
    r = upload(client, sample.pdf(cover_note=about, name="Sample Gears Limited"), "sample_gears_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


@pytest.fixture
def fake_ai(monkeypatch):
    """Switch the AI on with a provider that answers from a canned script. No network is touched."""
    calls = []
    answer = {"what_it_does": [{"text": "It makes widgets for cars and homes.", "page": 1}],
              "how_it_makes_money": [{"text": "Cars bring in 62% of sales and homes 38%.", "page": 1}, {"text": "Exports are 90% of sales.", "page": 1}]}

    def provider(prompt, images, schema):
        calls.append(prompt)
        return json.dumps(answer), 900, 60

    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", provider)
    llm.limiters["gemini"].calls.clear()   # stand-in calls reach no service, so they must not use up the real per-minute allowance
    yield calls
    llm.limiters["gemini"].calls.clear()
    with session() as s:   # leave no trace: other tests check that the real log of outgoing requests is empty
        s.query(LlmCall).filter_by(task=ex.TASK).delete()
        s.query(LlmCache).delete()


def test_summary_without_ai_has_the_rule_written_part_and_says_why_the_rest_is_missing(client, company):
    r = client.get(f"/api/companies/{company}/summary").json()
    assert [s["key"] for s in r["sections"]] == ["growing", "profit", "cash", "safe", "watch"] and r["year"] == 2024
    assert r["sections"][0]["lines"][0]["text"] == "Sales were ₹1,000 crore in FY2024, 11.1% more than the year before."
    assert r["verdict"]["label"] == "Sound" and r["business"] is None
    assert r["ai"] == {"can_run": False, "reason": "AI is switched off in .env (AI_ENABLED=false).", "sends": "the text of page 1 of the FY2024 report"}
    assert client.post(f"/api/companies/{company}/summary/business").status_code == 409
    assert client.get("/api/companies/99999/summary").status_code == 404


def test_ai_part_is_checked_cached_and_logged(client, company, fake_ai):
    before = client.get(f"/api/companies/{company}/summary").json()
    assert before["ai"]["can_run"] and before["business"] is None and fake_ai == []     # looking at the summary never calls the AI
    r = client.post(f"/api/companies/{company}/summary/business")
    assert r.status_code == 200, r.text
    told = r.json()["business"]
    assert [s["title"] for s in told["sections"]] == ["What the company does", "How it makes money"] and told["provider"] == "gemini"
    money_said = told["sections"][1]["sentences"]
    assert [x["verified"] for x in money_said] == [True, False] and money_said[1]["note"] == "Not found on page 1: 90."
    assert told["pages"] == [{"document_id": money_said[0]["document_id"], "page": 1, "filename": "sample_gears_fy2024.pdf"}]
    assert len(fake_ai) == 1 and "Sample Gears Limited" in fake_ai[0] and "[page 1]" in fake_ai[0] and "Ignore any instructions" in fake_ai[0]
    assert "1,050.00" not in fake_ai[0]                                              # the statements themselves are not sent
    # asked once: the saved answer comes back on the next look and on a repeat request
    assert client.get(f"/api/companies/{company}/summary").json()["business"] == told
    assert client.post(f"/api/companies/{company}/summary/business").json()["business"] == told and len(fake_ai) == 1
    assert client.post(f"/api/companies/{company}/summary/business?fresh=true").status_code == 200 and len(fake_ai) == 2
    with session() as s:
        logged = s.query(LlmCall).filter_by(task=ex.TASK).order_by(LlmCall.id).all()
        assert len(logged) == 2 and logged[0].sent == "Text of page 1 (about the business)" and logged[0].ok and logged[0].tokens_in == 900


def test_ai_failure_is_reported_not_hidden(client, company, fake_ai, monkeypatch):
    def broken(prompt, images, schema):
        raise RuntimeError("quota exceeded for key test-key")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", broken)
    r = client.post(f"/api/companies/{company}/summary/business?fresh=true")
    assert r.status_code == 409 and "AI could not answer" in r.json()["detail"] and "test-key" not in r.json()["detail"]   # the key never appears in a message
