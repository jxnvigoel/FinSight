"""Whose report is it, and is it a finance company. Written examples only, shaped like the real reports that went wrong or could.

The case that started this file: an annual report of Example Finance Services Limited was named "Big Promoter Industries Limited". A rule meant
to skip registrars threw out every name ending in "Services Limited", so the company's own name never got a vote and its promoter won."""
import pytest

from app.ingest.detect import company_name, detect

BLIND = "9729ee6d-93d4-4f64-b5d9-f7294df8a8e9.pdf"      # an uploaded file often has a name that says nothing

LETTER = """August 5, 2025
BSE Limited
Phiroze Jeejeebhoy Towers, Dalal Street, Mumbai 400 001
National Stock Exchange of India Limited
Exchange Plaza, Bandra-Kurla Complex, Mumbai 400 051
Dear Sirs,
Sub: Notice of the Annual General Meeting and the Annual Report for the financial year 2024-25
Copy to: KFin Technologies Limited
National Securities Depository Limited
Central Depository Services (India) Limited
"""


def report(company: str, *, others: dict[str, int], addressed: int = 2, called: int = 1, footer: bool = True, pages: int = 30) -> tuple[list[str], list[str]]:
    """Pages of a made-up Indian annual report: a covering letter, related-party talk naming other companies, audit reports, statements."""
    foot = f"\n{company.upper()} ANNUAL REPORT 2024-25" if footer else ""
    out = [LETTER + foot]
    talk = " ".join(f"The transactions with {name} were at arm's length. {name} is a related party." for name, n in others.items() for _ in range(n // 2 or 1))
    out.append("Related party transactions\n" + talk + foot)
    for _ in range(addressed):
        out.append(f"Independent Auditor's Report\nTo the Members of {company}\nReport on the Audit of the Financial Statements" + foot)
    for _ in range(called):
        out.append(f"Corporate information\n{company} ('the Company') is a public limited company incorporated under the Companies Act, 2013." + foot)
    statement = "Balance Sheet as at 31st March, 2025\nParticulars\nTotal Assets 1,000.00 900.00\nFor and on behalf of the Board" + foot
    out.append(statement)
    out += ["Notes to the financial statements" + foot] * (pages - len(out))
    return out, [statement]


def test_the_report_that_was_named_after_its_promoter():
    pages, statements = report("Example Finance Services Limited", others={"Big Promoter Industries Limited": 60, "Example Platforms Limited": 12, "Big Promoter Retail Limited": 12})
    assert company_name(pages, statements, BLIND) == "Example Finance Services Limited"
    assert detect(pages, statements, BLIND).name == "Example Finance Services Limited"


@pytest.mark.parametrize("company, shown", [
    ("Tata Consultancy Services Limited", None),                       # "... Services Limited" is a company, not a registrar
    ("HDFC Bank Limited", None),                                       # so is a bank
    ("ICICI Lombard General Insurance Company Limited", None),         # and an insurer
    ("Larsen & Toubro Limited", None),                                 # "&" between two words
    ("Mahindra & Mahindra Limited", None),
    ("Oil and Natural Gas Corporation Limited", None),                 # "and" inside a name
    ("Steel Authority of India Limited", None),                        # "of India" inside a name
    ("Dr. Reddy's Laboratories Limited", None),
    ("Kaynes Technology India Limited", None),
    ("The Indian Hotels Company Limited", None),                       # "The" belongs to the name
    ("Bajaj Finserv Ltd.", "Bajaj Finserv Limited"),                   # Ltd is written out
    ("Atul Ltd", "Atul Limited"),
    ("SRF Limited", None),
    ("Central Depository Services (India) Limited", None),             # a depository's own report is still its own
    ("BSE Limited", None),                                             # and an exchange's
    ("CARE Ratings Limited", None),                                    # and a rating agency's
])
def test_names_as_they_are_printed(company, shown):
    """Each with a promoter that is named far more often than the company itself, and a file name that says nothing."""
    pages, statements = report(company, others={"Promoter Holdings Limited": 80, "Big Promoter Industries Limited": 40}, footer=False)
    assert company_name(pages, statements, BLIND) == (shown or company)


def test_exchanges_registrars_and_depositories_never_win_by_being_named_a_lot():
    pages, statements = report("Kaynes Technology India Limited", addressed=0, called=0, others={
        "BSE Limited": 90, "National Stock Exchange of India Limited": 90, "KFin Technologies Limited": 90, "Link Intime India Private Limited": 90,
        "National Securities Depository Limited": 90, "Axis Trustee Services Limited": 90, "CRISIL Ratings Limited": 90})
    assert company_name(pages, statements, BLIND) == "Kaynes Technology India Limited"


def test_without_an_audit_report_the_name_on_the_statement_pages_and_in_the_footer_wins():
    """The promoter is named thirty times on one page; the company is in the footer of every page, in capitals only."""
    pages, statements = report("Example Finance Services Limited", addressed=0, called=0, others={"Big Promoter Industries Limited": 30})
    assert company_name(pages, statements, BLIND) == "Example Finance Services Limited"


def test_a_subsidiary_whose_secretarial_report_is_bound_in_does_not_take_over():
    pages, statements = report("Example Finance Services Limited", addressed=3, others={"Big Promoter Industries Limited": 40}, footer=False)
    pages.append("Secretarial Audit Report\nTo,\nThe Members,\nExample Finance Limited\nWe have conducted the secretarial audit of Example Finance Limited (hereinafter called 'the Company').")
    assert company_name(pages, statements, BLIND) == "Example Finance Services Limited"


def test_a_name_printed_only_in_capitals_is_put_in_ordinary_letters():
    pages = ["SRF LIMITED\nANNUAL REPORT 2023-24"] * 5 + ["INDEPENDENT AUDITOR'S REPORT\nTO THE MEMBERS OF SRF LIMITED"]
    assert company_name(pages, [], BLIND) == "SRF Limited"
    pages = ["KAYNES TECHNOLOGY INDIA LIMITED\nANNUAL REPORT"] * 5                         # the header of the page before does not stick to it
    assert company_name(pages, [], BLIND) == "Kaynes Technology India Limited"
    pages = ["OIL AND NATURAL GAS CORPORATION LIMITED"] * 3
    assert company_name(pages, [], BLIND) == "Oil and Natural Gas Corporation Limited"
    for capitals, ordinary in (("ITC LIMITED", "ITC Limited"), ("NTPC GREEN ENERGY LIMITED", "NTPC Green Energy Limited"), ("SUN PHARMA LIMITED", "Sun Pharma Limited")):
        assert company_name([capitals] * 3, [], BLIND) == ordinary              # a guess: letters that cannot be said are initials
    pages = ["KEI INDUSTRIES LIMITED"] * 3
    assert company_name(pages, [], BLIND) == "Kei Industries Limited"           # the guess is wrong here...
    assert company_name(pages + ["KEI makes cables and wires."], [], BLIND) == "KEI Industries Limited"      # ...until the report's own lines show how it is written


def test_a_heading_stuck_to_the_name_is_not_part_of_it():
    """An extract with the statements and notes only: no audit report, the company named a dozen times, a joint venture named more."""
    pages = ["Notes to the financial statements\nBackground\nAtul Ltd (the Company) is a public company limited by shares."]
    pages += ["Profit attributable to the owners of Atul Ltd for the year."] * 10
    pages += ["Sales to Rudolf Atul Chemicals Limited. Purchases from Rudolf Atul Chemicals Limited."] * 9
    assert company_name(pages, [], BLIND) == "Atul Limited"


def test_two_companies_named_side_by_side_stay_two():
    pages = ["Agreement between Big Promoter Industries Limited and Example Platforms Limited."] * 3 + ["To the Members of Example Platforms Limited"] * 2
    assert company_name(pages, [], BLIND) == "Example Platforms Limited"


def test_a_telling_file_name_still_helps_and_no_name_is_no_name():
    pages = ["Sales to Rudolf Atul Chemicals Limited."] * 6 + ["Owners of Atul Ltd."] * 4
    assert company_name(pages, [], "atul_fy2024.pdf") == "Atul Limited"
    assert company_name(["Balance Sheet\nTotal assets 100 90"], [], BLIND) is None


NBFC = """Balance Sheet as at 31st March, 2025
ASSETS
Financial Assets
Cash and Cash equivalents 352.32 67.18
Loans 10,053.12 173.31
Investments 1,18,910.32 1,33,292.17
Total Financial assets 1,33,137.53 1,44,557.01
Non-Financial Assets
Property, Plant and Equipment 32.63 31.27
Total Non-Financial assets 372.41 305.98
Total Assets 1,33,509.94 1,44,862.99
Financial Liabilities
Debt Securities 983.23 -
Non-Financial Liabilities
Provisions 36.13 29.63"""

ORDINARY = """Balance Sheet as at 31st March, 2025
ASSETS
Non-current assets
Property, plant and equipment 600.00 560.00
Financial assets
Investments 20.00 20.00
Other financial assets 5.00 4.00
Current assets
Inventories 150.00 130.00
Financial assets
Trade receivables 180.00 150.00
Total assets 1,050.00 960.00"""


def test_a_balance_sheet_in_the_finance_company_layout_marks_a_finance_company():
    """Example Finance Services was shown as an ordinary company: only bank words (NPA, CASA, net interest margin) were looked for."""
    words = ["Notes. Companies Act, 2013. Ind AS."]
    assert detect(words + [NBFC], [NBFC], BLIND).is_financial is True
    assert detect(words + [ORDINARY], [ORDINARY], BLIND).is_financial is False        # "Financial assets" as a sub-heading is in every Ind AS balance sheet
    assert detect(words + [NBFC], [], BLIND).is_financial is False                      # the heading has to be on a statement page, not in passing text
