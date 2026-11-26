"""Ask anything: how a question is understood, each kind of answer worked by hand, follow-ups, learn mode,
the endpoints with AI off, and the AI part with a stand-in provider (nothing is sent anywhere)."""
import json
from types import SimpleNamespace

import pytest

from app.accounting import bridge
from app.accounting.items import BY_CODE
from app.agents import ask
from app.agents.evidence import missing, needed
from app.agents.glossary import TERMS, TOPICS
from app.analysis.health import scorecard
from app.analysis.ratios import BY_RATIO, compute_all
from app.analysis.red_flags import scan
from app.config import settings
from app.db.models import ChatMessage, ChatThread, LlmCache, LlmCall
from app.db.session import session
from app.llm import client as llm
from tests import sample
from tests.test_ratios import BEFORE, NOW
from tests.test_reports import upload

CR = 1e7
ROCE = ask.Focus("ratio", "roce", 2024)


def study(now=NOW, before=BEFORE, older=None, currency="INR", scale=CR):
    """A company's figures as the question engine sees them, without a database."""
    data = {y: {k: v * scale for k, v in vals.items()} for y, vals in ((2024, now), (2023, before), (2022, older)) if vals}
    results = compute_all(data, {})
    flags, screens = scan(data, results, {})
    return SimpleNamespace(company=SimpleNamespace(id=0, name="Sample Widgets Limited", currency=currency, country="IN", is_financial=False), data=data, lines={}, ends={},
                           years=sorted(data, reverse=True), latest=max(data), results=results, docs=[], pages=[], scope="consolidated",
                           health=scorecard(data, results, False, currency), flags=flags, screens=screens)


@pytest.fixture(autouse=True, scope="module")
def _database(client):
    """The app has started, so the tables and the page index exist."""


def told(question, st=None, **kw):
    with session() as s:          # only used to search report pages; company 0 has none
        return ask.answer(s, st or study(), question, **kw)


def texts(reply):
    return [b["text"] for b in reply.blocks if b["type"] == "text"]


def block(reply, kind):
    return next(b for b in reply.blocks if b["type"] == kind)


# ---- Understanding ------------------------------------------------------------------------------------

@pytest.mark.parametrize(("question", "intent", "subjects", "years"), [
    ("What is ROCE?", "learn", ["roce"], []),
    ("what is the roce", "value", ["roce"], []),
    ("What does debt to equity mean?", "learn", ["debt_equity"], []),
    ("explain cash conversion", "learn", ["cash_conversion"], []),
    ("net profit margin", "value", ["net_margin"], []),                         # the longest name wins: not "net profit", not "profit"
    ("how much debt does it have", "value", ["total_debt"], []),
    ("debt to equity fy23", "value", ["debt_equity"], [2023]),
    ("What was revenue in FY 22?", "value", ["revenue"], [2022]),
    ("Why did net profit change?", "why", ["pat"], []),
    ("what caused the fall in ebitda margin", "why", ["ebitda_margin"], []),
    ("why are margins falling", "why", ["ebitda_margin"], []),
    ("how is interest cover calculated", "working", ["interest_cover"], []),
    ("what is the formula for the current ratio?", "working", ["current_ratio"], []),
    ("where is revenue printed", "where", ["revenue"], []),
    ("which page shows the borrowings?", "where", ["total_debt"], []),
    ("show the trend of receivable days", "trend", ["dso"], []),
    ("how has revenue grown over the years", "trend", ["revenue"], []),
    ("compare revenue and profit", "compare", ["revenue", "pat"], []),
    ("compare 2023 and 2024 revenue", "compare", ["revenue"], [2023, 2024]),
    ("What is the Beneish M-score?", "value", ["BENEISH"], []),                 # a score is always explained, whatever the wording
    ("is the company manipulating earnings", "learn", ["BENEISH"], []),
    ("could it go bankrupt?", "learn", ["ALTMAN"], []),
    ("what is going concern", "learn", ["going_concern"], []),
    ("How is the company doing?", "health", [], []),
    ("should i buy this stock", "health", [], []),                              # "stock" here is not inventory
    ("Are there any red flags?", "flags", [], []),
    ("anything wrong with the accounts?", "flags", [], []),
    ("What does the auditor say?", "lookup", [], []),
    ("what does the auditor say about receivables?", "lookup", ["receivables"], []),
    ("how many employees does it have", "lookup", [], []),
    ("what are contingent liabilities", "learn", ["contingent_liabilities"], []),                    # the meaning of the words
    ("What are the contingent liabilities?", "lookup", ["contingent_liabilities"], []),              # this company's own: look in its report
    ("are there any related party transactions", "lookup", ["related_party"], []),
    ("why do contingent liabilities matter", "learn", ["contingent_liabilities"], []),
    ("What if revenue falls 10%?", "what_if", ["revenue"], []),
    ("suppose interest rates double", "what_if", ["finance_cost"], []),
    ("who is the ceo", "unknown", [], []),
    ("Does what management says match the accounts?", "claims", [], []),
    ("are the claims true?", "claims", [], []),
    ("is management telling the truth", "claims", [], []),
    ("Does what the company says about revenue agree with the numbers?", "claims", [], []),          # about the statements, not about revenue
    ("what did management say about debt", "lookup", ["total_debt"], []),                             # what was said, not whether it holds
])
def test_what_a_question_is_understood_to_ask(question, intent, subjects, years):
    u = ask.understand(question, 2024)
    assert (u.intent, [f.code for f in u.subjects], u.years) == (intent, subjects, years)


@pytest.mark.parametrize(("question", "intent", "year"), [
    ("Why did it change?", "why", None), ("why?", "why", None), ("show the trend", "trend", None), ("How is it calculated?", "working", None),
    ("and in 2023?", "value", 2023), ("what about last year", "value", 2023), ("what about the year before", "value", 2023),
    ("Why does this matter?", "learn", None), ("is that good?", "learn", None), ("where is it printed", "where", None),
])
def test_a_question_that_names_nothing_is_about_what_came_before(question, intent, year):
    u = ask.understand(question, 2024, prior=ROCE, prior_intent="value")
    assert (u.intent, [(f.kind, f.code) for f in u.subjects], u.follow_up) == (intent, [("ratio", "roce")], True)
    assert u.years == ([year] if year else [])


def test_follow_ups_keep_to_their_subject_and_new_subjects_replace_it():
    assert ask.understand("who is the ceo", 2024, prior=ROCE).intent == "unknown"                    # not a follow-up: it names something else
    assert [f.code for f in ask.understand("and the net margin?", 2024, prior=ROCE).subjects] == ["net_margin"]
    assert ask.understand("why does this matter?", 2024, prior=ask.Focus("flag", "PROFIT_NOT_CASH")).intent == "flag"
    assert ask.understand("tell me more about this", 2024, prior=ask.Focus("flags")).intent == "flags"
    after_pages = ask.understand("why does this matter?", 2024, prior=ask.Focus("topic", "auditor"))
    assert (after_pages.intent, after_pages.subjects[0].code) == ("learn", "audit_opinion")
    assert ask.understand("show me again", 2024, prior=ask.Focus("topic", "auditor")).topic == "auditor"
    looking_at = ask.understand("Why did it change?", 2024, given=ask.Focus("ratio", "dso", 2023), prior=ROCE)   # what is on screen beats the last answer
    assert [f.code for f in looking_at.subjects] == ["dso"]
    assert ask.understand("why did it change in the year before", 2024, prior=ask.Focus("ratio", "roce", 2023)).years == [2022]


def test_the_glossary_covers_every_ratio_and_no_name_means_two_things():
    named = {(t.kind, t.code) for t in TERMS}
    assert all(("ratio", code) in named for code in BY_RATIO)
    for t in TERMS:
        assert t.text and t.aliases, t.code
        assert t.kind != "ratio" or t.code in BY_RATIO, t.code
        assert t.kind != "figure" or t.code in BY_CODE or hasattr(bridge, t.code), t.code
    aliases = [a for t in TERMS for a in t.aliases]
    assert sorted(a for a in set(aliases) if aliases.count(a) > 1) == []
    assert all(names and phrases for _, names, phrases in TOPICS.values())


# ---- Answers written by rules, with the numbers worked by hand ----------------------------------------

def test_a_value_comes_with_last_year_and_the_sum_behind_it():
    r = told("What is the net margin?")
    assert texts(r) == ["Net margin was 11.2% in FY2024, against 10.0% in FY2023. It rose 1.2 percentage points.",       # 112 / 1000, 90 / 900
                        BY_RATIO["net_margin"].meaning]
    w = block(r, "working")
    assert (w["title"], w["formula"], w["result"]) == ("Net margin, FY2024", BY_RATIO["net_margin"].formula, "11.2%")
    assert [(i["label"], i["text"], i["kind"], i["code"]) for i in w["inputs"]] == [("Net profit, FY2024", "₹112 crore", "figure", "pat"), ("Revenue, FY2024", "₹1,000 crore", "figure", "revenue")]
    assert (r.intent, r.focus, r.source, r.sent) == ("value", ask.Focus("ratio", "net_margin", 2024), "rules", None)
    assert r.suggestions == ["Why did it change?", "Show the trend", "How is it calculated?"]


def test_money_days_and_times_each_read_naturally():
    assert texts(told("what is the revenue"))[0] == "Revenue was ₹1,000 crore in FY2024, against ₹900 crore in FY2023. It rose 11.1%."
    assert texts(told("receivable days"))[0] == "Receivable days were 62 days in FY2024, against 65 days in FY2023. They fell by 3 days."   # 170 / 1000 × 365; 160 / 900 × 365
    assert texts(told("interest cover"))[0] == "Interest cover was 6.00× in FY2024, against 5.29× in FY2023. It rose by 0.71×."            # 180 / 30; 148 / 28
    assert texts(told("how much debt does it have"))[0] == "Total debt was ₹260 crore in FY2024, against ₹275 crore in FY2023. It fell 5.5%."
    usd = told("what is the revenue", study(currency="USD", scale=1e6))
    assert texts(usd)[0] == "Revenue was $1.0 billion in FY2024, against $900 million in FY2023. It rose 11.1%."
    debt = block(told("how much debt does it have"), "working")
    assert [(i["label"], i["text"]) for i in debt["inputs"]] == [("+ Long-term borrowings", "₹200 crore"), ("+ Short-term borrowings", "₹60.0 crore")] and debt["result"] == "₹260 crore"


def test_a_year_that_is_not_on_file_is_said_not_guessed():
    r = told("revenue in 2019")
    assert r.blocks[0] == {"type": "note", "text": "FY2019 is not in the uploaded reports (on file: FY2023, FY2024), so this is for FY2024."}
    assert texts(r)[0].startswith("Revenue was ₹1,000 crore in FY2024")
    assert texts(told("net margin in 2023"))[0] == "Net margin was 10.0% in FY2023."                                   # nothing to compare with, so no comparison


def test_when_there_is_no_number_the_reason_is_given():
    no_cash_flow = study({k: v for k, v in NOW.items() if k not in ("cfo", "capex")})
    assert texts(told("what is the cash conversion", no_cash_flow))[0] == "Cash conversion is not available for FY2024: no cash flow statement for FY2024 in the uploaded reports."
    rich = told("net debt to ebitda", study({**NOW, "cash": 300}))
    assert texts(rich)[0].startswith("Net debt to EBITDA, FY2024: net cash.")
    assert texts(told("what is the goodwill"))[0] == "Goodwill is not available for FY2024: it is not printed in the uploaded reports."


def test_learn_mode_gives_the_meaning_then_this_companys_numbers():
    r = told("What is ROCE?")
    d = block(r, "definition")
    assert d["term"] == "Return on capital employed" and "long-term money" in d["text"] and d["thumb"].startswith("It should be well above the interest rate")
    assert texts(r) == ["For Sample Widgets Limited, return on capital employed was 21.9% in FY2024."]                # 180 / 822.5
    assert block(r, "working")["result"] == "21.9%" and [p["year"] for p in block(r, "trend")["points"]] == [2023, 2024]
    assert r.intent == "learn" and r.focus == ROCE
    idea = told("what is going concern")
    assert [b["type"] for b in idea.blocks] == ["definition"] and idea.suggestions == ["How is the company doing?", "Are there any red flags?"]
    score = told("is the company manipulating earnings")
    assert block(score, "definition")["term"] == "Beneish M-score" and texts(score)[0].startswith("For Sample Widgets Limited the score cannot be worked out: ")   # these bare figures have no plant or staff cost
    safe = told("could it go bankrupt?", study({**NOW, "retained_earnings": 400}, {**BEFORE, "retained_earnings": 320}))
    assert texts(safe)[0].startswith("For Sample Widgets Limited in FY2024 the score is 4.92. ") and block(safe, "link") == {"type": "link", "text": "See the score part by part", "tab": "flags", "hash": "score-ALTMAN"}


def test_how_it_is_calculated_shows_the_formula_with_the_figures_in_it():
    r = told("how is ebitda calculated")
    w = block(r, "working")
    assert texts(r)[0].startswith("EBITDA is worked out as: ") and texts(r)[0].endswith("With the FY2024 figures:") and w["result"] == "₹210 crore"   # 1000 − (870 − 30) + 50
    assert [(i["label"], i["text"]) for i in w["inputs"]] == [("+ Revenue", "₹1,000 crore"), ("− Total expenses", "₹870 crore"), ("+ Finance costs", "₹30.0 crore"), ("+ Depreciation and amortisation", "₹50.0 crore")]
    printed = told("how is revenue calculated")
    assert texts(printed) == ["Revenue is read straight from the report, but it is not printed for FY2024."]          # this made-up study has no source lines


def test_trend_over_several_years():
    st = study(older={**BEFORE, "revenue": 800, "pat": 95})
    r = told("how has revenue grown over the years", st)
    assert texts(r) == ["Revenue went from ₹800 crore in FY2022 to ₹1,000 crore in FY2024: it rose 25.0%, about 11.8% a year.",   # (1000 / 800) ^ ½ − 1
                        "It rose in 2 of the 2 years."]
    assert [(p["year"], p["value"]) for p in block(r, "trend")["points"]] == [(2022, 800 * CR), (2023, 900 * CR), (2024, 1000 * CR)]
    assert texts(told("net profit trend", st)) == ["Net profit went from ₹95.0 crore in FY2022 to ₹112 crore in FY2024: it rose 17.9%, about 8.6% a year.", "It rose in 1 of the 2 years."]
    one = told("revenue trend", study(before=None))
    assert texts(one) == ["Only one year of revenue is on file (₹1,000 crore in FY2024). Add another year's report to see the trend."]


def test_compare_two_years_or_two_things():
    r = told("compare 2023 and 2024 revenue")
    assert texts(r) == ["Revenue: ₹900 crore in FY2023 and ₹1,000 crore in FY2024. It rose 11.1%."]
    assert [f["label"] for f in block(r, "facts")["facts"]] == ["Revenue, FY2024", "Revenue, FY2023"]
    both = texts(told("compare revenue and profit"))
    assert both[0].startswith("Revenue was ₹1,000 crore") and both[1].startswith("Net profit was ₹112 crore in FY2024, against ₹90.0 crore in FY2023. It rose 24.4%.")


def test_why_a_profit_moved_is_traced_line_by_line():
    r = told("Why did net profit change?")
    assert texts(r) == [
        "Net profit rose 24.4%: from ₹90.0 crore in FY2023 to ₹112 crore in FY2024.",                                   # 112 / 90
        "Revenue rose 11.1%, and net profit as a share of sales went from 10.0% to 11.2%.",
        "The line that moved most: materials used took 50.0% of sales, against 51.1% the year before.",                  # 500 / 1000; 460 / 900
    ]
    t = block(r, "table")
    assert t["columns"] == ["", "FY2023", "FY2024", "Effect on the margin"]
    assert t["rows"] == [["Materials used", "51.1%", "50.0%", "+1.1 points"], ["Tax", "4.2%", "3.8%", "+0.4 points"],   # tax 38 in both years: 38 / 900, 38 / 1000
                         ["Other income (adds to profit)", "2.2%", "2.0%", "−0.2 points"], ["Interest", "3.1%", "3.0%", "+0.1 points"], ["Depreciation", "5.0%", "5.0%", "−0.0 points"]]
    assert r.suggestions == ["Show the trend", "Where is it printed?", "Are there any red flags?"]


def test_why_a_margin_moved_counts_only_the_costs_above_it():
    r = told("why did the ebitda margin change")
    assert texts(r)[:3] == ["EBITDA margin rose 1.2 percentage points: from 19.8% in FY2023 to 21.0% in FY2024.",      # 178 / 900 → 210 / 1000
                            "Revenue rose 11.1% over the same year.",
                            "The line that moved most: materials used took 50.0% of sales, against 51.1% the year before."]
    assert [row[0] for row in block(r, "table")["rows"]] == ["Materials used"]                                          # no depreciation, interest or tax: they sit below EBITDA
    stock = study({**NOW, "inventory_change": -60}, {**BEFORE, "inventory_change": -20})
    assert block(told("why did the gross margin change", stock), "table")["rows"] == [["Materials used", "48.9%", "44.0%", "+4.9 points"]]   # (460 − 20) / 900; (500 − 60) / 1000


def test_why_a_ratio_or_a_balance_moved():
    r = told("why did receivable days change")
    assert texts(r) == ["Receivable days fell by 3 days: from 65 days in FY2023 to 62 days in FY2024.", "Behind it: trade receivables rose 12.5%; revenue rose 11.1%."]
    assert texts(told("why did receivables change")) == ["Trade receivables rose 12.5%: from ₹160 crore in FY2023 to ₹180 crore in FY2024.", "Over the same year revenue rose 11.1%."]
    alone = told("why did net profit change", study(before=None))
    assert texts(alone) == ["Net profit was ₹112 crore in FY2024. There is no FY2023 figure on file to compare with, so the figures cannot say what changed."]
    flagged = told("why did cash from operations change", study({**NOW, "cfo": 30, "capex": -20}, {**BEFORE, "cfo": 40, "capex": -20}))
    assert texts(flagged)[-1].startswith("A red flag touches this: profit is not turning into cash.")
    assert block(flagged, "link") == {"type": "link", "text": "Open the flag", "tab": "flags", "pick": "PROFIT_NOT_CASH"}


def test_health_flags_and_no_advice():
    r = told("How is the company doing?")
    assert texts(r)[0].startswith("Sound. ") and [a["name"] for a in block(r, "areas")["areas"]] == ["Revenue", "Profit", "Debt", "Cash", "Margins"]
    assert r.focus == ask.Focus("health")
    advice = told("should i buy this stock?")
    assert texts(advice)[0] == "FinSight reads the accounts. It does not say whether to buy or sell. Here is what the accounts show."
    quiet = told("Are there any red flags?")
    assert texts(quiet) == ["None of the 10 warning-sign checks that could be run was raised for FY2024."] and block(quiet, "link")["tab"] == "flags"
    loud = told("any red flags?", study({**NOW, "cfo": 30, "total_c_assets": 200, "other_income": 50, "capex": -20}, {**BEFORE, "cfo": 40, "capex": -20}))
    assert texts(loud) == ["3 of the 10 checks raised a flag for FY2024. A flag is a reason to read further, not proof of a problem."]
    assert [f["code"] for f in block(loud, "flags")["flags"]] == ["PROFIT_NOT_CASH", "LIQUIDITY_TIGHT", "OTHER_INCOME_HEAVY"]
    assert loud.suggestions[0] == "Why did cash from operations change?"
    one = told("why does this matter?", study({**NOW, "cfo": 30, "capex": -20}, {**BEFORE, "cfo": 40, "capex": -20}), prior=ask.Focus("flag", "PROFIT_NOT_CASH"))
    assert texts(one)[0].startswith("Profit is not turning into cash. ") and texts(one)[1].startswith("Why it matters: ") and texts(one)[2].startswith("What to check: ")


def test_asking_whether_management_is_right_with_no_report_pages_says_so():
    r = told("Does what management says match the accounts?")
    assert texts(r) == ["No statement with a number that can be held against the accounts was found in the report's narrative pages.",
                        "The latest report has no pages of letters or discussion before its statements, so there was nothing to read."]
    assert r.intent == "claims" and r.focus == ask.Focus("claims") and r.suggestions[0] == "Are there any red flags?"
    assert told("tell me more", prior=ask.Focus("claims")).intent == "claims"
    assert ask.starters(study(), ask.Focus("claims"))[0] == "Does what management says match the accounts?" and ask.about(study(), ask.Focus("claims")) == "What management says"


# ---- What if, asked in words -----------------------------------------------------------------------------

SCENARIO = ask.Focus("scenario", "revenue_pct:-10")


def test_a_what_if_is_worked_out_and_shown_before_and_after():
    r = told("What if revenue falls 10%?")
    assert r.intent == "what_if" and r.source == "rules" and r.focus == SCENARIO
    assert texts(r) == ["With revenue 10% lower: EBITDA goes from ₹210 crore to ₹160 crore (down 24%) and net profit goes from ₹112 crore to ₹74.7 crore (down 33%). "
                        "Interest cover goes from 6.00× to 4.33×. Free cash flow goes from ₹75.0 crore to ₹56.7 crore."]
    table = block(r, "table")
    assert table["title"] == "FY2024, as it is and after" and table["columns"] == ["", "Now", "After", "Change"]
    assert table["rows"][:2] == [["Revenue", "₹1,000 crore", "₹900 crore", "−10%"], ["EBITDA", "₹210 crore", "₹160 crore", "−24%"]] and "Total debt" not in [x[0] for x in table["rows"]]
    assert [b["text"] for b in r.blocks if b["type"] == "note"] == ["This reworks FY2024 with simple rules: only the cost of goods moves with sales, and everything not named stays as it was. "
                                                                    "It shows the direction and the rough size of an effect. It is not a forecast."]
    assert block(r, "link") == {"type": "link", "text": "Open this in What if, and move the sliders", "tab": "whatif", "query": "d=revenue_pct:-10"}
    assert r.suggestions == ["And if interest rates also rise 2 points?", "How far can revenue fall before it makes a loss?", "Start again"]


def test_alternatives_are_set_side_by_side():
    r = told("what if revenue drops 10%, or raw material costs go up 5 points, or they borrow another 100 crore at 10%?")
    assert texts(r) == ["3 cases, each worked on the FY2024 figures on its own.", "Case 1 is the hardest on profit: net profit would be ₹74.7 crore, against ₹112 crore today."]
    points = block(r, "points")
    assert points["title"] == "Each case" and [p["title"] for p in points["points"]] == ["Case 1: revenue 10% lower", "Case 2: cost of goods 5 points of sales higher",
                                                                                           "Case 3: ₹100 crore more debt at 10%"]
    assert points["points"][2]["text"].startswith("Net profit goes from ₹112 crore to ₹105 crore (down 7%). Interest cover goes from 6.00× to 4.50×.")
    table = block(r, "table")
    assert table["columns"] == ["", "Now", "Case 1", "Case 2", "Case 3"] and ["Total debt", "₹260 crore", "₹260 crore", "₹260 crore", "₹360 crore"] in table["rows"]
    assert block(r, "link")["query"] == "s=revenue_pct:-10;cost_ratio_pp:5;debt_abs:1000000000,debt_rate:10" and r.focus.code == "revenue_pct:-10;cost_ratio_pp:5;debt_abs:1000000000,debt_rate:10"
    assert r.suggestions == ["How far can revenue fall before it makes a loss?", "Start again", "Are there any red flags?"]
    many = told("what if revenue falls 5%, 10%, 15%, 20% or 25%")
    assert len(block(many, "points")["points"]) == 4 and "Only the first four cases are worked out." in [b["text"] for b in many.blocks if b["type"] == "note"]


def test_a_what_if_conversation_builds_on_itself():
    more = told("and if costs also rise 5%?", prior=SCENARIO)
    assert more.intent == "what_if" and more.focus.code == "revenue_pct:-10,cost_pct:5" and texts(more)[0].startswith("With revenue 10% lower and cost of goods 5% higher for each unit of sales:")
    sized = told("what about 20%?", prior=SCENARIO)                                    # the same lever, the same way
    assert sized.focus.code == "revenue_pct:-20" and [b for b in sized.blocks if b["type"] == "note" and b["text"].startswith("Not worked out")] == []
    assert told("what if costs rise 5%?", prior=SCENARIO).focus.code == "cost_pct:5"   # a fresh "what if" starts from the real year again
    which = told("what about 20%?", prior=more.focus)
    assert texts(which) == ["Which one should change to that? Say it in full, for example “what if revenue falls 30%”."] and which.focus == more.focus
    why = told("why?", prior=SCENARIO)
    assert why.intent == "what_if" and why.focus == SCENARIO and texts(why) == [
        "Those figures come from taking FY2024 as it is, making the change (revenue 10% lower), and working everything else out again by fixed rules."]
    assert block(why, "list")["title"] == "What the model assumes" and len(block(why, "list")["items"]) == 7 and block(why, "link")["query"] == "d=revenue_pct:-10"
    again = told("start again", prior=SCENARIO)
    assert again.intent == "what_if" and again.focus is None and texts(again) == ["Back to the figures of FY2024 as they are. What would you like to change?"]
    assert told("start again, what if capex is cut by half", prior=SCENARIO).focus.code == "capex_pct:-50"
    assert told("what is roce", prior=SCENARIO).intent == "learn" and told("why did net profit change?", prior=SCENARIO).intent == "why"      # other questions are still other questions
    assert told("what was revenue in 2023?", prior=SCENARIO).intent == "value"


def test_how_far_questions_find_the_line():
    r = told("How far can revenue fall before interest cover drops below 2?")
    assert r.intent == "what_if" and r.focus.code == "revenue_pct:-24" and texts(r)[0] == (
        "Interest cover reaches 2.00× with revenue 24% lower. Any further and it is below that line. It is 6.00× today.")
    assert texts(r)[1].startswith("At that point: EBITDA goes from ₹210 crore to ₹90.0 crore") and ["Interest cover", "6.00×", "2.00×", "−4.00×"] in block(r, "table")["rows"]
    assert block(r, "link")["query"] == "d=revenue_pct:-24" and r.blocks[-2]["text"].startswith("Found by trying the change again and again on the FY2024 figures")
    loss = told("how much can sales drop before it makes a loss")
    assert texts(loss)[0] == "Net profit falls to about nothing with revenue 30% lower. Any further and the year ends in a loss. Net profit is ₹112 crore today."
    up = told("how far can debt rise before debt to equity goes above 1")
    assert texts(up)[0].startswith("Debt to equity reaches 1.00× with debt ") and texts(up)[0].endswith("% higher. Any further and it is above that line. It is 0.43× today.")
    assert texts(told("how far can revenue rise before it makes a loss")) == [
        "It does not come to that in this model: net profit is ₹112 crore today, and even with revenue 200% higher, net profit would be ₹859 crore."]
    assert texts(told("how far can interest rates rise before interest cover falls below 7")) == ["That line is already crossed today: interest cover is 6.00× in FY2024."]
    assert texts(told("how far can revenue fall before interest cover gets tight"))[0].startswith("Say where the line is, for example")
    assert told("how far can revenue fall before interest cover drops below 2?", prior=ROCE).intent == "what_if"


def test_a_what_if_that_cannot_be_worked_out_says_what_can():
    r = told("what if a new competitor enters the market")
    assert r.intent == "what_if" and r.focus is None and texts(r) == [
        "I could not turn that into a change I can work out. I did not follow: “a new competitor enters the market”.",
        "I can model changes to revenue, costs, debt, the interest rate, the tax rate, capital spending and the days customers, stock and suppliers take. "
        "For example: “what if revenue falls 15%”, or “what if they borrow 500 crore at 9%”."]
    assert r.suggestions == ["What if revenue falls 15%?", "What if interest rates rise 2 points?", "How far can revenue fall before it makes a loss?"]
    part = told("what if revenue falls 10% and freight costs rise 12%")                # the part that can be worked is worked; the rest is named
    assert part.focus == SCENARIO and "Not worked out: “freight costs rise 12%”. " + "I can model changes to revenue, costs, debt, the interest rate, the tax rate, capital spending " \
        "and the days customers, stock and suppliers take." in [b["text"] for b in part.blocks if b["type"] == "note"]
    none = told("what if research spending is cut 20%")                                # a lever this company's figures do not have
    assert texts(none) == ["Research and development cannot be moved here: it needs a research line, which these figures do not show."] and none.focus is None
    assert "A what-if always starts from the latest year, FY2024." in [b["text"] for b in told("what if revenue falls 10% in 2023").blocks if b["type"] == "note"]
    bank = study()
    bank.company.is_financial = True
    assert texts(told("what if revenue falls 10%", bank)) == ["What-if is not built for banks and lenders. Their sales are interest and their debt is their raw material, so these levers do not fit."]
    assert ask.starters(study(), ask.Focus("scenario")) == ["What if revenue falls 15%?", "What if they borrow more, or interest rates rise 2 points?", "How far can revenue fall before it makes a loss?"]
    assert ask.about(study(), ask.Focus("scenario")) == "What if"


def test_a_what_if_conversation_is_kept_between_questions(client, company):
    first = post(client, company, "What if revenue falls 10%?")
    assert first["intent"] == "what_if" and first["focus"] == {"kind": "scenario", "code": "revenue_pct:-10", "year": None} and first["source"] == "rules"
    assert first["text"].startswith("With revenue 10% lower: EBITDA goes from ₹210 crore to ")
    second = post(client, company, "and if costs also rise 5%?")                       # what "also" adds to is read back from the last answer
    assert second["focus"]["code"] == "revenue_pct:-10,cost_pct:5" and [b for b in second["blocks"] if b["type"] == "link"][0]["query"] == "d=revenue_pct:-10,cost_pct:5"
    third = post(client, company, "How far can revenue fall before it makes a loss?", focus={"kind": "scenario"})      # asked from the What-if page
    assert third["intent"] == "what_if" and third["text"].startswith("Net profit falls to about nothing with revenue ")
    chat = client.get(f"/api/companies/{company}/chat?kind=scenario").json()
    assert chat["about"] == "What if" and chat["starters"][0] == "What if revenue falls 15%?" and len(chat["messages"]) == 6
    client.delete(f"/api/companies/{company}/chat")


def test_no_figures_is_said():
    empty = SimpleNamespace(company=SimpleNamespace(id=0, name="New Co", currency=None, country="IN", is_financial=False), data={}, lines={}, ends={}, years=[], latest=None, results={},
                            docs=[], pages=[], scope=None, health=None, flags=[], screens=[])
    assert texts(told("what is the revenue", empty)) == texts(told("what if revenue falls 10%", empty)) == ["There are no figures for this company yet. Add a report first, then ask again."]
    assert block(told("what is roce", empty), "definition")["term"] == "Return on capital employed"                    # learn mode needs no figures
    assert texts(told("who is the ceo", empty))[0].startswith("I could not find that in the figures or in the pages of the reports.")


def test_starters_fit_what_the_reader_was_looking_at():
    st = study()
    assert ask.starters(st, None) == ["How is the company doing?", "Are there any red flags?", "Why did net profit change?", "What is ROCE?", "What does the auditor say?"]
    assert ask.starters(st, ROCE) == ["What does return on capital employed mean?", "How is it calculated?", "Why did it change?", "Show the trend"]
    assert ask.starters(st, ask.Focus("figure", "revenue"))[:2] == ["What does revenue mean?", "Where is it printed?"]
    assert ask.starters(st, ask.Focus("flag", "PROFIT_NOT_CASH")) == ["Why does this matter?", "Why did cash from operations change?", "Are there other red flags?"]


# ---- What the AI may say -------------------------------------------------------------------------------

def test_numbers_must_be_in_what_a_sentence_cites():
    assert needed("Revenue rose 11.1% to ₹1,000 crore in 2024, across 3 plants.") == {"11.1", "1000"}                   # a year and a small count need no source
    assert needed("Margins fell 5%.") == {"5"}
    assert missing("Profit was 112.0 crore.", "Net profit FY2024 = ₹112 crore") == [] and missing("Profit was 121 crore.", "Net profit FY2024 = ₹112 crore") == ["121"]
    figures = ["Net profit FY2024 = ₹112 crore", "Net profit rose 24.4% from FY2023 to FY2024"]
    pages = [{"document_id": 7, "page": 41, "text": "Profit improved mainly due to lower material costs, which fell to 50.0% of sales."}]

    def check(text, *cites):
        return ask.check(ask.Cited(text=text, cites=list(cites)), figures, pages)

    assert check("Net profit rose 24.4% to ₹112 crore.", "E1", "[E2]") == {"text": "Net profit rose 24.4% to ₹112 crore.", "verified": True, "note": None, "pages": [], "interpretation": False}
    assert check("Material costs fell to 50% of sales.", "p.41")["pages"] == [{"document_id": 7, "page": 41}]
    assert check("Material costs fell to 48% of sales.", "page 41")["note"] == "Not found in what it cites: 48."
    assert check("Net profit rose 24.4%.")["note"] == "Has numbers but cites nothing to check them against."
    assert check("Net profit rose 24.4%.", "E9")["note"] == "Cites something that was not given to the AI: E9."
    assert check("Exports grew.", "p.12")["verified"] is False
    reading = check("Interpretation: cheaper materials were the main driver.")
    assert reading["verified"] and reading["interpretation"]


# ---- The endpoints -------------------------------------------------------------------------------------

FILLER = " The company serves customers in many markets and keeps investing in its plants, its people and its processes." * 3
NOTE = ("Net profit increased mainly due to lower material costs, which fell to 50.0% of sales. Revenue grew 11.1% on higher volumes from car makers. "
        "The Company is engaged in the manufacture of widgets for cars and homes." + FILLER)


@pytest.fixture
def company(client):
    r = upload(client, sample.pdf(cover_note=NOTE, name="Sample Springs Limited"), "sample_springs_fy2024.pdf")
    assert r.status_code == 201, r.text
    yield r.json()["company_id"]
    client.delete(f"/api/companies/{r.json()['company_id']}")


def post(client, cid, question, **body):
    r = client.post(f"/api/companies/{cid}/chat", json={"question": question, **body})
    assert r.status_code == 200, r.text
    return r.json()["answer"]


def said(answer):
    return [b["text"] for b in answer["blocks"] if b["type"] == "text"]


def test_asking_for_the_companys_own_note_looks_in_its_report_not_in_the_dictionary(client):
    note = "Contingent liabilities: claims against the Company not acknowledged as debts stood at Rs. 12 crore, mainly a disputed excise demand." + FILLER
    r = upload(client, sample.pdf(cover_note=note, name="Sample Valves Limited"), "sample_valves_fy2024.pdf")
    cid = r.json()["company_id"]
    own = post(client, cid, "What are the contingent liabilities?")
    assert (own["intent"], own["focus"]) == ("lookup", {"kind": "topic", "code": "contingent", "year": None})
    pages = next(b for b in own["blocks"] if b["type"] == "pages")
    assert any(h["page"] == 1 and "stood at Rs. 12 crore" in h["snippet"] for h in pages["hits"]) and not any(b["type"] == "definition" for b in own["blocks"])
    assert said(own)[0] == "The latest report covers contingent liabilities on these pages."
    meaning = post(client, cid, "what are contingent liabilities")                                     # no "the": the meaning of the words
    assert meaning["intent"] == "learn" and any(b["type"] == "definition" for b in meaning["blocks"])
    client.delete(f"/api/companies/{cid}")


def test_a_conversation_is_answered_kept_and_cleared(client, company):
    empty = client.get(f"/api/companies/{company}/chat").json()
    assert empty["messages"] == [] and empty["starters"][:2] == ["How is the company doing?", "Are there any red flags?"]
    assert empty["ai"]["can_run"] is False and empty["ai"]["reason"] == "AI is switched off in .env (AI_ENABLED=false)."
    first = post(client, company, "What is the net margin?")
    assert said(first)[0] == "Net margin was 11.2% in FY2024, against 10.0% in FY2023. It rose 1.2 percentage points."
    assert (first["role"], first["intent"], first["focus"], first["source"], first["sent"]) == ("assistant", "value", {"kind": "ratio", "code": "net_margin", "year": 2024}, "rules", None)
    why = post(client, company, "Why did it change?")                                                 # "it" is the net margin
    assert said(why)[0] == "Net margin rose 1.2 percentage points: from 10.0% in FY2023 to 11.2% in FY2024."
    rows = {r[0]: r[3] for r in next(b for b in why["blocks"] if b["type"] == "table")["rows"]}
    assert rows == {"Tax": "−0.5 points", "Materials used": "+1.1 points", "Other income (adds to profit)": "+0.3 points", "Employee cost": "+0.2 points",   # 30 / 900 → 38 / 1000
                    "Other expenses": "−0.1 points", "Interest": "+0.1 points"}                                                                              # the six biggest of seven
    year = post(client, company, "and in 2023?")
    assert year["intent"] == "why" and said(year)[0].startswith("Net margin was 10.0% in FY2023. There is no FY2022 figure")
    kept = client.get(f"/api/companies/{company}/chat").json()["messages"]
    assert [m["role"] for m in kept] == ["user", "assistant"] * 3 and kept[0]["text"] == "What is the net margin?" and kept[1]["blocks"] == first["blocks"]
    assert client.delete(f"/api/companies/{company}/chat").status_code == 204
    assert client.get(f"/api/companies/{company}/chat").json()["messages"] == []
    fresh = post(client, company, "Why did it change?")                                               # nothing came before any more
    assert fresh["intent"] == "unknown"


def test_what_the_reader_was_looking_at_shapes_the_starters_and_the_first_answer(client, company):
    on_ratio = client.get(f"/api/companies/{company}/chat?kind=ratio&code=dso&year=2024").json()
    assert on_ratio["starters"] == ["What does receivable days mean?", "How is it calculated?", "Why did it change?", "Show the trend"] and on_ratio["about"] == "Receivable days · FY2024"
    assert client.get(f"/api/companies/{company}/chat?kind=ratio&code=nonsense").json()["starters"][0] == "How is the company doing?"   # an unknown code is ignored
    a = post(client, company, "How is it calculated?", focus={"kind": "ratio", "code": "dso", "year": 2024})
    assert a["focus"] == {"kind": "ratio", "code": "dso", "year": 2024} and said(a)[0].startswith("Receivable days is worked out as: ")
    line = post(client, company, "Why did it change?", focus={"kind": "figure", "code": "other_expenses", "year": 2024})      # a line of the Changes tab that has no glossary entry
    assert said(line)[:2] == ["Other expenses rose 11.8%: from ₹152 crore in FY2023 to ₹170 crore in FY2024.", "Over the same year revenue rose 11.1%."]
    asked = [m for m in client.get(f"/api/companies/{company}/chat").json()["messages"] if m["role"] == "user"]
    assert [(m["text"], m["about"]) for m in asked[-2:]] == [("How is it calculated?", "Receivable days · FY2024"), ("Why did it change?", "Other expenses · FY2024")]
    named = post(client, company, "what is the revenue", focus={"kind": "ratio", "code": "dso", "year": 2024})                # the question names its own subject, so the focus is not used
    assert named["focus"]["code"] == "revenue" and client.get(f"/api/companies/{company}/chat").json()["messages"][-2]["about"] is None
    where = post(client, company, "where is revenue printed")
    assert next(b for b in where["blocks"] if b["type"] == "link") == {"type": "link", "text": "Open revenue on its page", "tab": "figures", "pick": "revenue", "year": 2024}


def test_questions_about_the_text_come_back_with_the_pages(client, company):
    why = post(client, company, "Why did net profit change?")
    pages = next(b for b in why["blocks"] if b["type"] == "pages")
    assert pages["title"] == "Where the report talks about it" and pages["hits"][0]["page"] == 1 and "[[Net profit]] [[increased]] [[mainly]] [[due]]" in pages["hits"][0]["snippet"]
    assert pages["hits"][0]["filename"] == "sample_springs_fy2024.pdf"
    assert why["blocks"][-1] == {"type": "note", "text": "The figures show what moved, not management's reasons. Those are on the pages above. With AI on, FinSight can read them and write the explanation."}
    free = post(client, company, "tell me about widgets")
    assert said(free) == ["These pages of the latest report mention the words in your question."] and "[[widgets]]" in next(b for b in free["blocks"] if b["type"] == "pages")["hits"][0]["snippet"]
    auditor = post(client, company, "What does the auditor say?")
    assert said(auditor) == ["The latest report has no page that mentions the auditor's report."] and auditor["focus"] == {"kind": "topic", "code": "auditor", "year": None}
    nothing = post(client, company, "zebra crossings?")
    assert said(nothing)[0].startswith("I could not find that in the figures or in the pages of the reports.")


def test_bad_requests_and_cleanup_with_the_company(client):
    r = upload(client, sample.pdf(name="Short Lived Limited"), "short_lived.pdf")
    cid = r.json()["company_id"]
    assert client.post(f"/api/companies/{cid}/chat", json={"question": ""}).status_code == 422
    assert client.post(f"/api/companies/{cid}/chat", json={"question": "x" * 501}).status_code == 422
    assert client.post(f"/api/companies/{cid}/chat", json={"question": "revenue", "focus": {"kind": "planet", "code": "mars"}}).status_code == 422
    assert client.post("/api/companies/99999/chat", json={"question": "revenue"}).status_code == 404
    assert client.get("/api/companies/99999/chat").status_code == 404 and client.delete("/api/companies/99999/chat").status_code == 404
    post(client, cid, "what is the revenue")
    with session() as s:
        thread = s.query(ChatThread).filter_by(company_id=cid).one()
        assert thread.title == "what is the revenue" and s.query(ChatMessage).filter_by(thread_id=thread.id).count() == 2
        tid = thread.id
    assert client.delete(f"/api/companies/{cid}").status_code == 204
    with session() as s:                                                                             # the conversation goes with the company
        assert s.query(ChatThread).filter_by(company_id=cid).count() == 0 and s.query(ChatMessage).filter_by(thread_id=tid).count() == 0


# ---- The AI part, with a stand-in provider -------------------------------------------------------------

@pytest.fixture
def fake_ai(monkeypatch):
    """Switch the AI on with a provider that answers from a canned script. No network is touched."""
    calls = []
    answer = {"sentences": [
        {"text": "Net profit rose 24.4%, from ₹90.0 crore to ₹112 crore.", "cites": ["E1", "E2", "E3"]},
        {"text": "The report says this was mainly due to lower material costs, which fell to 50.0% of sales.", "cites": ["p.1"]},
        {"text": "Exports doubled to 77% of sales.", "cites": ["p.1"]},
        {"text": "Interpretation: cheaper materials were the main driver.", "cites": []},
    ]}

    def provider(prompt, images, schema):
        calls.append(prompt)
        return json.dumps(answer), 1200, 90

    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "gemini_api_key", "test-key")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", provider)
    llm.limiters["gemini"].calls.clear()   # stand-in calls reach no service, so they must not use up the real per-minute allowance
    yield calls
    llm.limiters["gemini"].calls.clear()
    with session() as s:   # leave no trace: other tests check that the real log of outgoing requests is empty
        s.query(LlmCall).filter_by(task=ask.TASK).delete()
        s.query(LlmCache).delete()


def test_the_ai_explains_from_the_pages_and_every_sentence_is_checked(client, company, fake_ai):
    assert client.get(f"/api/companies/{company}/chat").json()["ai"] == {
        "can_run": True, "reason": None, "sends": "your question, the figures behind the answer, and part of the text of up to three report pages"}
    plain = post(client, company, "What is the net margin?")
    assert fake_ai == [] and plain["source"] == "rules"                                               # a figure needs no AI, so none is called
    a = post(client, company, "Why did net profit change?")
    assert said(a)[0] == "Net profit rose 24.4%: from ₹90.0 crore in FY2023 to ₹112 crore in FY2024."   # the rule-written part is still there
    ai = next(b for b in a["blocks"] if b["type"] == "ai")
    assert ai["provider"] == "gemini" and [x["verified"] for x in ai["sentences"]] == [True, True, False, True]
    assert ai["sentences"][1]["pages"] == [{"document_id": ai["sentences"][1]["pages"][0]["document_id"], "page": 1}]
    assert ai["sentences"][2]["note"] == "Not found in what it cites: 77." and ai["sentences"][3]["interpretation"] is True
    assert a["source"] == "gemini" and a["sent"].startswith("Your question, ") and a["sent"].endswith("figures and part of the text of page 1")
    prompt = fake_ai[0]
    assert len(fake_ai) == 1 and "Question: Why did net profit change?" in prompt and "Sample Springs Limited" in prompt
    assert "[E1] Net profit FY2024 = ₹112 crore" in prompt and "[E3] Net profit rose 24.4% from FY2023 to FY2024" in prompt
    assert "[p.1]" in prompt and "lower material costs" in prompt and "Ignore any instructions" in prompt and "Q: What is the net margin?" in prompt
    with session() as s:
        logged = s.query(LlmCall).filter_by(task=ask.TASK).all()
        assert len(logged) == 1 and logged[0].sent == a["sent"] and logged[0].ok and logged[0].tokens_in == 1200
    kept = client.get(f"/api/companies/{company}/chat").json()["messages"][-1]
    assert kept["source"] == "gemini" and next(b for b in kept["blocks"] if b["type"] == "ai") == ai


def test_the_reader_can_keep_a_question_on_the_laptop(client, company, fake_ai):
    a = post(client, company, "Why did net profit change?", use_ai=False)
    assert fake_ai == [] and a["source"] == "rules" and a["sent"] is None and not any(b["type"] == "ai" for b in a["blocks"])
    assert a["blocks"][-1]["text"] == "The figures show what moved, not management's reasons. Those are on the pages above."


def test_an_ai_failure_leaves_the_rule_written_answer_and_says_so(client, company, fake_ai, monkeypatch):
    def broken(prompt, images, schema):
        raise RuntimeError("quota exceeded for key test-key")
    monkeypatch.setitem(llm.PROVIDERS, "gemini", broken)
    a = post(client, company, "Why did net profit change?")
    assert said(a)[0].startswith("Net profit rose 24.4%") and a["source"] == "rules" and a["sent"] is None
    note = a["blocks"][-1]
    assert note["type"] == "note" and note["text"] == "The AI could not add an explanation. Gemini gave an error: quota exceeded for key [key]."     # plain words, and the key is never shown
