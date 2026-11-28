"""Everything worked out from one company's figures in one scope. Built on request, never stored."""
from collections import Counter, defaultdict

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.analysis.claims import Claim, find_claims, narrative
from app.analysis.health import scorecard
from app.analysis.ratios import compute_all
from app.analysis.red_flags import scan
from app.db.models import Company, LineItem, Page, RawRow


class Study:
    def __init__(self, s: Session, c: Company, scope: str | None):
        self.company = c
        active = s.query(LineItem).filter_by(company_id=c.id, is_active=True).all()
        self.scopes = sorted({i.scope for i in active})
        self.scope = scope if scope in self.scopes else (self.scopes[0] if self.scopes else None)
        self.data: dict[int, dict[str, float]] = defaultdict(dict)
        self.lines: dict[tuple[int, str], LineItem] = {}     # (year, item code) -> where the figure came from
        dates: dict[int, Counter] = defaultdict(Counter)
        for i in active:
            if i.scope == self.scope:
                self.data[i.fiscal_year][i.item_code] = i.value
                self.lines[(i.fiscal_year, i.item_code)] = i
                dates[i.fiscal_year][i.period_end] += 1
        self.ends = {y: n.most_common(1)[0][0] for y, n in dates.items()}
        self.years = sorted(self.data, reverse=True)
        self.latest = self.years[0] if self.years else None
        self.results = compute_all(self.data, self.ends)
        # Text rules and the plain-words summary read the latest year's reports. Spreadsheets have no pages.
        self.docs = [d for d in c.documents if d.fiscal_year == self.latest and d.status == "ready"] if self.latest else []
        ids = [d.id for d in self.docs]
        self.pages = [(p.document_id, p.page_no, p.text) for p in s.query(Page).filter(Page.document_id.in_(ids)).order_by(Page.document_id, Page.page_no)] if ids else []
        self.health = scorecard(self.data, self.results, c.is_financial, c.currency)
        self.flags, self.screens = scan(self.data, self.results, self.ends, self.pages, c.is_financial)


def management_claims(s: Session, st: Study) -> tuple[list[Claim], int]:
    """What management says in the latest report, held against the figures of the chosen accounts. Also: how many pages were read for it."""
    if not st.docs or st.latest is None:
        return [], 0
    other_scope = next((x for x in st.scopes if x != st.scope), None)
    other = Study(s, st.company, other_scope) if other_scope else None
    # The accounts start where the first statement was read from: the pages before that are management speaking.
    starts = dict(s.query(RawRow.document_id, func.min(RawRow.page_no)).filter(RawRow.document_id.in_([d.id for d in st.docs])).group_by(RawRow.document_id).all())
    found = find_claims(st.pages, st.data, st.results, st.company.currency, st.scope, other.data if other else None, other_scope, starts,
                        other.results if other else None)
    return found, len(narrative(st.pages, starts))
