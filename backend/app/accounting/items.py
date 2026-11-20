"""The standard list of statement lines, and the rules that map printed labels onto it.

Rules cover Ind AS, IFRS and US GAAP wording. They are deliberately strict: a label that does not
match goes to the AI or to the user. It is never matched to "the closest thing", because
"total current assets" and "total non-current assets" are nearly the same string.
"""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Item:
    code: str
    name: str
    statement: str
    patterns: tuple[str, ...] = ()  # best first; must match the whole cleaned label
    sections: tuple[str, ...] = ()  # when set, the line must sit in one of these sections
    parent: str | None = None  # when set, the heading above must match this
    not_parent: str | None = None
    combine: str = "first"  # "sum" adds several printed lines together
    kind: str = "money"


def I(code, name, st, *patterns, **kw) -> Item:  # noqa: E743 - keeps the table below readable
    return Item(code, name, st, patterns, **kw)


NCA, CA, EQ, NCL, CL = "nc_assets", "c_assets", "equity", "nc_liab", "c_liab"
# NBFCs and other finance companies do not split the balance sheet into current and non-current. Theirs has four parts: financial and
# non-financial assets, financial and non-financial liabilities. Their lines are kept under the long-term items, as nothing says when they fall due.
FA, NFA, FL, NFL = "fin_assets", "nonfin_assets", "fin_liab", "nonfin_liab"
_ATTR = r"(net )?(profit|income|earnings)\b(?!.*comprehensive).*attributable.*"
_COUNTS = r".*(shares used|weighted|average shares).*"

ITEMS: list[Item] = [
    # ---- Profit and loss
    I("revenue", "Revenue", "PL",
      r"total revenues? from operations( net)?", r"total net sales", r"total net revenues?", r"net operating revenues?",
      r"revenues? from operations.*", r"total revenues?", r"net sales", r"net revenues?", r"revenues?", r"sales",
      r"sales and other operating revenues?", r"total sales and revenues?"),
    I("other_income", "Other income", "PL", r"other income", r"other operating income"),
    I("other_income_net", "Other income / (expense), net", "PL",
      r"other income ?(expenses?)?,? net", r"other income expenses?", r"total other income ?(expenses?)?( net)?",
      r"interest and other income,? net"),
    I("interest_income", "Interest income", "PL", r"interest income", r"interest and dividend income"),
    I("total_income", "Total income", "PL", r"total income"),
    I("materials", "Cost of materials consumed", "PL", r"costs? of (raw )?materials?( and components?)? consumed.*",
      r"consumption of raw materials.*"),
    I("purchases", "Purchases of stock-in-trade", "PL", r"purchases? of (stock in trade|traded goods|stock in trade.*)"),
    I("inventory_change", "Changes in inventories", "PL", r"(changes?|increase decrease|decrease increase) in inventor(y|ies).*"),
    I("cogs_reported", "Cost of sales", "PL", r"total costs? of (sales|revenues?|goods sold|products sold)",
      r"costs? of (sales|revenues?|goods sold|products sold|products and services sold)"),
    I("gross_profit_reported", "Gross profit (as printed)", "PL", r"gross (profit|margin)"),
    I("employee_cost", "Employee costs", "PL", r"employees? benefits? expenses?.*", r"employee costs?"),
    I("sga", "Selling, general and administrative", "PL", r"selling,? general and administrative( expenses?)?",
      r"selling,? (marketing|distribution) and administrative( expenses?)?"),
    I("rnd", "Research and development", "PL", r"research and development( expenses?| costs?)?"),
    I("depreciation", "Depreciation and amortisation", "PL", r"depreciation,? (and )?amorti[sz]ation.*", r"depreciation( expenses?)?"),
    I("finance_cost", "Finance costs", "PL", r"finance (costs?|charges?|expenses?)( net)?", r"interest expenses?",
      r"interest and finance (charges|costs)", r"borrowing costs"),
    I("other_expenses", "Other expenses", "PL", r"other expenses?"),
    I("total_expenses", "Total expenses", "PL", r"total expenses?"),
    I("operating_income", "Operating income", "PL", r"(total )?operating (income|profit)( loss)?",
      r"(income|profit|earnings)( loss)? from operations"),
    I("associates_share", "Share of associates and joint ventures", "PL",
      r"(add |less )?share (of|in) (net )?(profits?|loss(es)?|results?|earnings)( or loss| loss)?( of| in| from)? .*(associates?|joint ventures?|equity method).*",
      r"equity income( net)?", r"equity in (net )?(earnings|income).*"),
    I("exceptional_items", "Exceptional items", "PL", r"(add |less )?exceptional (items?|income|loss(es)?|gains?)( net)?"),
    I("pbt_before_exceptional", "Profit before exceptional items and tax", "PL",
      r"(profit|loss)( loss)? before (exceptional|share of).*", r"(profit|loss)( loss)? from operations before exceptional.*"),
    I("pbt", "Profit before tax", "PL",
      r"(profit|loss|income|earnings)( loss| profit)? before (provision for |benefit from )?(income )?tax(es|ation)?( from continuing operations| expenses?)?",
      r"(income|earnings)( loss)? (from continuing operations )?before (provision for )?(income )?taxes"),
    I("current_tax", "Current tax", "PL", r"current( income)? tax.*", combine="first"),
    I("deferred_tax", "Deferred tax", "PL", r"deferred( income)? tax.*"),
    I("tax", "Tax expense", "PL", r"total (income )?tax expenses?.*", r"(income )?tax expenses?( benefit)?", r"income tax(es)?",
      r"provision( benefit)? for (income )?taxes( on income)?", r"(provision for )?taxes on income"),
    I("pat", "Net profit", "PL", r"(net )?(profit|loss)( loss| profit)? for the (year|period)( from continuing operations)?",
      r"consolidated net income( loss)?", r"net (income|earnings|profit)( loss)?( including noncontrolling interests)?",
      r"(net )?profit( loss)? after tax(es|ation)?( for the (year|period))?", r"net profit( loss)?( after tax)? for the (year|period)"),
    I("pat_owners", "Net profit to owners", "PL", r"net (income|earnings)( loss)? attributable to (?!non ?controlling|common).*"),
    I("pat_owners", "Net profit to owners", "PL", r"(owners|equity holders|shareholders|equity shareholders)\b.*", parent=_ATTR),
    I("pat_nci", "Net profit to minority", "PL", r"(less )?net (income|earnings)( loss)? attributable to non ?controlling interests?"),
    I("pat_nci", "Net profit to minority", "PL", r"non ?controlling interests?", parent=_ATTR),
    I("oci", "Other comprehensive income", "PL", r"total other comprehensive (income|loss).*", r"other comprehensive income( loss)? .*net of tax.*"),
    I("tci", "Total comprehensive income", "PL", r"total comprehensive (income|loss).*"),
    I("eps_basic", "Basic EPS", "PL", r"basic( and diluted)? (net )?(earnings?|income|eps).*", r"basic( in rs)?",
      not_parent=_COUNTS, kind="per_share"),
    I("eps_diluted", "Diluted EPS", "PL", r"diluted (net )?(earnings?|income|eps).*", r"diluted( in rs)?",
      not_parent=_COUNTS, kind="per_share"),
    # ---- Balance sheet
    I("ppe", "Property, plant and equipment", "BS", r"(total )?property,? plant and equipment( net)?.*", r"(net )?fixed assets( net)?",
      r"property and equipment( net)?"),
    I("cwip", "Capital work-in-progress", "BS", r"capital work in progress.*"),
    I("rou", "Right-of-use assets", "BS", r"rights? of use( lease)? assets?( net)?", r"operating lease (right of use )?assets?.*"),
    I("goodwill", "Goodwill", "BS", r"goodwill.*"),
    I("intangibles", "Other intangible assets", "BS", r"(other )?intangible assets?( net)?", r"(other )?acquired intangible.*", combine="sum"),
    I("intangibles_dev", "Intangibles under development", "BS", r"intangibles?( assets?)? under development.*"),
    I("investments_nc", "Investments (long term)", "BS", r"(total )?investments?.*", r"marketable securities", r"long term investments",
      r"equity method investments", r"other investments", sections=(NCA, FA), combine="sum"),
    I("investments_c", "Investments (current)", "BS", r"investments?", r"(current )?marketable securities", r"short term (investments|marketable securities)",
      sections=(CA,), combine="sum"),
    I("inventories", "Inventories", "BS", r"(total )?inventor(y|ies)( net)?", sections=(CA,)),
    I("receivables", "Trade receivables", "BS", r"trade receivables?.*", r"(trade )?accounts receivable.*", r"(billed|unbilled)",
      sections=(CA, FA), combine="sum"),
    I("receivables_nc", "Trade receivables (long term)", "BS", r"trade receivables?.*", sections=(NCA,)),
    I("cash", "Cash and cash equivalents", "BS", r"cash and (cash )?equivalents", r"cash and bank balances?", r"cash", sections=(CA, FA)),
    I("bank_other", "Other bank balances", "BS", r"(other )?bank balances?.*", r"other balances with banks", sections=(CA, FA)),
    I("loans_nc", "Loans given (long term)", "BS", r"loans?( and (deposits|advances))?", sections=(NCA, FA)),
    I("loans_c", "Loans given (current)", "BS", r"loans?( and (deposits|advances))?", sections=(CA,)),
    I("other_fin_assets_nc", "Other financial assets (long term)", "BS", r"other financial assets?", sections=(NCA, FA)),
    I("other_fin_assets_c", "Other financial assets (current)", "BS", r"other financial assets?", sections=(CA,)),
    I("tax_assets_nc", "Tax assets (long term)", "BS", r"(deferred|other|income|non current|current) ?(income )?tax assets?.*", sections=(NCA, NFA), combine="sum"),
    I("tax_assets_c", "Tax assets (current)", "BS", r"(current|income|other) ?(income )?tax assets?.*", sections=(CA,), combine="sum"),
    I("other_assets_nc", "Other non-current assets", "BS", r"(other )?non ?current assets", r"other assets", r"other non ?financial assets", sections=(NCA, NFA)),
    I("other_assets_c", "Other current assets", "BS", r"(prepaid expenses and )?other current assets", sections=(CA,)),
    I("total_nc_assets", "Total non-current assets", "BS", r"total non ?current assets"),
    I("total_c_assets", "Total current assets", "BS", r"total current assets"),
    I("total_assets", "Total assets", "BS", r"total assets"),
    I("share_capital", "Share capital", "BS", r"(equity )?share capital", r"common (stock|shares).*", sections=(EQ,)),
    I("other_equity", "Other equity", "BS", r"other equity", r"reserves and surplus", sections=(EQ,)),
    I("retained_earnings", "Retained earnings", "BS", r"retained earnings.*", r"reinvested earnings", r"accumulated deficit", sections=(EQ,)),
    I("equity_owners", "Equity of owners", "BS",
      r"(total )?equity attributable to (the )?(owners|equity holders|shareholders|equity shareholders|shareowners|stockholders).*"),
    I("minority", "Minority interest", "BS", r"(total )?(equity attributable to )?non ?controlling interests?", r"minority interests?"),
    I("total_equity", "Total equity", "BS", r"total equity", r"total (shareholders?|stockholders?|shareowners?) ?(equity|funds)( deficit)?"),
    I("borrowings_nc", "Long-term borrowings", "BS", r"(long term )?borrowings?", r"(long )?term (debt|loans?)( net.*)?", r"long term debt.*",
      r"notes payable", r"debt securities", r"subordinated (liabilities|debts?)", sections=(NCL, FL), combine="sum"),
    I("borrowings_c", "Short-term borrowings", "BS", r"(short term |current )?borrowings?", r"(short )?term debt", r"short term debt",
      r"commercial paper", r"(loans and )?notes payable", r"current (maturities|portion) of (long term )?(debt|borrowings?|term debt).*",
      sections=(CL,), combine="sum"),
    I("lease_nc", "Lease liabilities (long term)", "BS", r"((long term )?(operating|finance) )?lease (liabilit(y|ies)|obligations?).*", sections=(NCL, FL), combine="sum"),
    I("lease_c", "Lease liabilities (current)", "BS", r"(current )?((operating|finance) )?lease (liabilit(y|ies)|obligations?).*", sections=(CL,), combine="sum"),
    I("payables", "Trade payables", "BS", r"trade payables?.*", r"(trade )?accounts payable( trade)?",
      r"(total )?outstanding dues (of|to) .*", r"(dues (of|to) )?(micro enterprises|creditors other than).*", sections=(CL, FL), combine="sum"),
    I("payables_accrued", "Payables and accrued expenses", "BS", r"accounts payable and accrued .*", sections=(CL,)),
    I("other_fin_liab_nc", "Other financial liabilities (long term)", "BS", r"other financial liabilit(y|ies)", sections=(NCL, FL)),
    I("other_fin_liab_c", "Other financial liabilities (current)", "BS", r"other financial liabilit(y|ies)", sections=(CL,)),
    I("provisions_nc", "Provisions (long term)", "BS", r"(long term )?provisions?", sections=(NCL, NFL)),
    I("provisions_c", "Provisions (current)", "BS", r"(short term )?provisions?", sections=(CL,)),
    I("deferred_tax_liab", "Deferred tax liabilities", "BS", r"deferred (income )?tax(es)? ?(liabilit(y|ies))?.*", sections=(NCL, NFL)),
    I("tax_liab_c", "Current tax liabilities", "BS", r"(current|income) ?(income )?tax liabilit(y|ies).*", r"accrued income taxes", sections=(CL,)),
    I("deferred_revenue", "Contract liabilities / deferred revenue", "BS", r"contract liabilit(y|ies)", r"(deferred|unearned) revenues?", sections=(CL,)),
    I("other_liab_nc", "Other non-current liabilities", "BS", r"other (non ?current |long term )?liabilit(y|ies)", r"other non ?financial liabilit(y|ies)", sections=(NCL, NFL)),
    I("other_liab_c", "Other current liabilities", "BS", r"other (current )?liabilit(y|ies)", sections=(CL,)),
    I("total_nc_liab", "Total non-current liabilities", "BS", r"total non ?current liabilities"),
    I("total_c_liab", "Total current liabilities", "BS", r"total current liabilities"),
    I("total_liabilities", "Total liabilities", "BS", r"total liabilities"),
    I("total_equity_liab", "Total equity and liabilities", "BS", r"total equity and liabilities", r"total liabilities,?( redeemable.*)? and .*(equity|funds|deficit).*"),
    # ---- Cash flow
    I("cf_depreciation", "Depreciation and amortisation (cash flow)", "CF", r"(adjustment for )?depreciation.*amorti[sz]ation.*", r"depreciation( expenses?)?"),
    I("cfo", "Cash from operations", "CF", r"net cash.*operating activities.*", r"cash (generated|provided|used).* operating activities.*"),
    I("capex", "Capital expenditure", "CF",
      r"(payments? (for|towards)( the)?( purchase| acquisition)?( of)?|purchases? of|acquisitions? of|additions? to|investments? in|expenditures? (on|for)) ?(property|fixed assets|intangible|other intangible|capital work).*",
      r"capital expenditures?.*", combine="sum"),
    I("cfi", "Cash from investing", "CF", r"net cash.*invest(ing|ment) activities.*", r"cash (generated|provided|used).*investing activities.*"),
    I("dividends_paid", "Dividends paid", "CF", r"(payments? (for|of) )?dividends?(?!.*(received|income)).*(paid|shares|equivalents|shareholders|shareowners).*", r"dividends", combine="sum"),
    I("interest_paid", "Interest paid", "CF", r"(interest|finance costs?|finance charges?)( and .*)? paid.*", r"cash paid for interest.*"),
    I("interest_paid", "Interest paid", "CF", r"(interest|finance) (expenses?|costs?|charges?)", sections=("financing",)),
    I("tax_paid", "Income tax paid", "CF", r"(income|direct) tax(es)?.* paid.*", r"cash paid for income taxes.*", r"(net )?(income |direct )?tax(es)? paid.*",
      r"(income|direct) tax(es)?( net)? (received|refund(ed|s)?).*"),
    I("cff", "Cash from financing", "CF", r"net cash.*financing activities.*", r"cash (generated|provided|used).*financing activities.*"),
    I("fx_effect", "Exchange rate effect on cash", "CF", r"(net )?effects? of (exchange|foreign|changes in exchange).*", r"exchange (rate )?(difference|effect).*cash.*",
      sections=("financing",)),
    I("net_change_cash", "Net change in cash", "CF", r"net (increase|decrease|change)( decrease| increase)?( during the year)? in (cash|total cash).*",
      r"(increase|decrease)( decrease| increase)? in cash.*"),
    I("opening_cash", "Opening cash", "CF", r"(balance of )?cash.*(beginning|opening|start|1 april|01 april|april 0?1).*",
      r"opening balance.*cash.*"),
    I("closing_cash", "Closing cash", "CF", r"(balance of )?cash.*(\bend\b|ending|closing|31 march|march 31).*", r"closing balance.*cash.*"),
]

BY_CODE = {i.code: i for i in reversed(ITEMS)}
_RULES = {st: [(it, [re.compile(p) for p in it.patterns]) for it in ITEMS if it.statement == st] for st in ("BS", "PL", "CF")}


def clean_label(label: str) -> str:
    """'(ii) Trade payables (Refer Note 19)' -> 'trade payables'."""
    t = label.strip()
    t = re.sub(r"^(?:[IVX]{1,5}|[A-H])\.?\s+(?=[A-Z])", "", t)  # "VII Profit for the year", "A ASSETS"
    t = t.lower().replace("&", " and ").replace("’", "'")
    for _ in range(3):
        t = re.sub(r"^\s*(\((?:[ivx]+|[a-z]|\d{1,2})\)|(?:[ivx]{1,5}|[a-z]|\d{1,2})[).]|[-–—•])\s*", "", t)
    t = re.sub(r"\([^()]*\)", " ", t)
    t = re.sub(r"=\s*[a-z]\b", " ", t)
    t = re.sub(r"[‘'`]s?\b|s'", lambda m: "s " if m[0] == "s'" else "", t)
    t = re.sub(r"[-–—/|:;,.*^#+₹$]", " ", t)
    t = re.sub(r"(?<=[a-z])\d+\b", "", t)  # footnote marks: "per share1"
    return re.sub(r"\s+", " ", t).strip()


_SECTIONS = {
    "BS": [
        ("nc_assets", r"non ?current assets"), ("c_assets", r"current assets"), ("assets", r"assets"),
        ("nc_liab", r"(non ?current|long term) liabilities"), ("c_liab", r"current liabilities"),
        ("equity", r"(.*\b)?(equity|shareholders funds)"), ("liabilities", r"liabilities"),
    ],
    # The four parts of a finance company's balance sheet. They count only when the sheet has no current / non-current parts: every
    # ordinary Ind AS sheet has a sub-heading "Financial assets" inside "Non-current assets", and that one must not start a new part.
    "BS finance": [("nonfin_assets", r"non ?financial assets"), ("fin_assets", r"financial assets"),
                   ("nonfin_liab", r"non ?financial liabilities"), ("fin_liab", r"financial liabilities")],
    "PL": [("income", r"(income|revenues?)"), ("expenses", r"expenses?"), ("tax", r"(income )?tax(es| expenses?)?")],
    "CF": [
        # Headings vary: "Cash flow from…", "Net cash from/(used) in…", "Operating activities:". Any heading naming the activity counts.
        ("operating", r"(.*\b)?operating activities"), ("investing", r"(.*\b)?investing activities"), ("financing", r"(.*\b)?financing activities"),
    ],
}


class SectionTracker:
    """Remembers which part of the statement we are in, since 'Borrowings' alone is ambiguous."""

    def __init__(self, statement: str):
        self.statement = statement
        self.section: str | None = None
        self.parent: str | None = None

    def heading(self, label: str) -> None:
        c = clean_label(label)
        self.parent = label
        if self.statement == "BS" and self.section not in {NCA, CA, NCL, CL}:
            for name, rx in _SECTIONS["BS finance"]:
                if re.fullmatch(rx, c):
                    self.section = name
                    return
        for name, rx in _SECTIONS[self.statement]:
            if re.fullmatch(rx, c):
                self.section = name
                return

    def after(self, code: str | None) -> None:
        """US statements often list long-term lines straight after a current total, with no heading."""
        if code in {"tax", "pat"}:
            self.section = None
        nxt = {"total_c_assets": NCA, "total_nc_assets": CA, "total_c_liab": NCL, "total_nc_liab": CL, "total_assets": "equity",
               "cfo": "investing", "cfi": "financing"}  # the usual order, for statements with no section headings
        if code in nxt:
            self.section, self.parent = nxt[code], None


def match(label: str, statement: str, section: str | None, parent: str | None) -> tuple[str, int] | None:
    """Return (item code, rank); lower ranks are better matches for the same item."""
    c = clean_label(label)
    if not c:
        return None
    if statement == "BS" and c == "total":
        return ("total_assets", 0) if section in {NCA, CA, FA, NFA, "assets"} else ("total_equity_liab", 0)
    pc = clean_label(parent) if parent else ""
    for it, rules in _RULES[statement]:
        if it.sections and section not in it.sections:
            continue
        if it.parent and not re.fullmatch(it.parent, pc):
            continue
        if it.not_parent and re.fullmatch(it.not_parent, pc):
            continue
        for rank, rx in enumerate(rules):
            if rx.fullmatch(c):
                return it.code, rank
    return None


def is_total(label: str) -> bool:
    return bool(re.match(r"(total(?! outstanding dues)|net cash|cash (generated|used) (by|in)|gross (profit|margin))\b", clean_label(label)))


def row_kind(label: str, parent: str | None, code: str | None) -> str:
    if code and BY_CODE[code].kind != "money":
        return BY_CODE[code].kind
    both = clean_label(f"{parent or ''} {label}")
    if re.search(r"shares used|average shares|number of shares|dilutive securities", both):
        return "count"
    return "per_share" if re.search(r"per (equity |common )?share", clean_label(label)) else "money"
