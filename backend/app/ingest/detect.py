"""Works out the company, country, currency and type of a report from its text."""
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass

# A company name as Indian reports print it: capitalised words up to "Limited". "&" and "and" may join two of them (Larsen & Toubro,
# Oil and Natural Gas Corporation) and so may "of India" (Steel Authority of India). "Limited" itself never sits inside a name, so
# "X Limited and Y Limited" stays two names.
_WORD = r"(?!(?:Limited|LIMITED|Ltd|LTD)\b)\(?[A-Z][A-Za-z0-9&.'’()-]*"


def _name(gap: str) -> str:
    join = rf"(?:&|and|AND|of(?={gap}India\b)|OF(?={gap}INDIA\b))"
    return rf"({_WORD}(?:{gap}(?:{join}{gap})?{_WORD}){{0,6}}\s+(?:Limited|Ltd\.?|LIMITED|LTD\.?))(?![A-Za-z])"


# Inside running text a name stays on its line, and only "Limited" may fall onto the next one. Otherwise the line above sticks to it:
# a header "ANNUAL REPORT" over "SRF LIMITED" would read as a company called Annual Report SRF Limited.
_IN_NAME = re.compile(r"(?<![A-Za-z0-9(&])" + _name(r"[ \t]+"))
# Where a report says outright whose it is. The auditor's report and the secretarial audit report are addressed "To the Members of
# X Limited" (the words before it pin where the name starts, so it may run over lines), and the notes and the audit reports introduce it
# as "X Limited ('the Company')". Not "the Holding Company": in a subsidiary's own report that is its parent.
_ADDRESSED = re.compile(r"(?i:\bto,?\s+the\s+members,?(?:\s+of)?)\s+" + _name(r"\s+"))
_CALLED = re.compile(r"(?<![A-Za-z0-9(&])" + _name(r"[ \t]+") + r"""\s*,?\s*\(\s*(?i:hereinafter\s+)?(?i:(?:referred\s+to|called|known)\s+as\s+)?[‘’'"“”`]*\s*(?i:the)\s+[‘’'"“”`]*Company\b""")
_US_NAME = re.compile(r"\(Exact name of [Rr]egistrant", re.I)
# Others that every report names again and again: exchanges, depositories, registrars, trustees, rating agencies. Their mentions count for
# little, unless the report is addressed to their own members. Words like "bank", "services" or "insurance" are not on this list: a rule
# that dropped every "... Services Limited" once threw out Example Finance Services and named its promoter instead.
_OTHERS = re.compile(r"\b(stock exchange|bse|nse|depositor(?:y|ies)|registrars?|share transfer|intime|kfin|bigshare|computershare|trustee(?:ship)?|ratings?|crisil|icra)\b", re.I)
_LEAD = re.compile(r"^(For|Of|And|In|By|To|M/s\.?|Messrs\.?|Dear|At|With|From|Between|Sub|Re|Members|Shareholders)\s+(?=[A-Z(])", re.I)
_FINANCIAL = [r"net interest income", r"\bNPAs?\b", r"capital adequacy", r"\bCASA\b", r"loans and advances to customers", r"net interest margin"]
# A balance sheet split into "Financial assets" and "Non-financial assets" is the layout the law sets for NBFCs and other finance
# companies (Schedule III, Division III). Other companies never use that heading.
_FINANCE_LAYOUT = re.compile(r"non[- ]financial\s+(?:assets|liabilities)", re.I)


@dataclass
class Detected:
    name: str | None
    country: str | None
    currency: str | None
    doc_type: str
    is_financial: bool


def _tidy(name: str) -> str:
    name = re.sub(r"\s+", " ", name).strip(" .,-")
    while (cut := _LEAD.sub("", name)) != name:      # "For Example Finance Services Limited", "To The Members X Limited"
        name = cut
    if name.isupper():
        name = name.title()
    return re.sub(r"\bLtd\b\.?", "Ltd", name)


def _key(name: str) -> str:
    """One key for a name however it is printed: "ATUL LTD", "Atul Ltd." and "Atul Limited" are the same company."""
    return re.sub(r"\bltd\b\.?", "limited", name.lower())


def _names(text: str, pattern: re.Pattern[str] = _IN_NAME) -> Iterator[tuple[str, str | None]]:
    """Each company name in the text: its key, and the name as printed unless it is printed all in capitals."""
    for m in pattern.finditer(re.sub(r"[ \t\u00a0]+", " ", text)):
        name = _tidy(m[1])
        if len(name.split()) >= 2:
            yield _key(name), None if m[1].isupper() else re.sub(r"\bLtd\b\.?$", "Limited", name)


def company_name(pages: list[str], statement_texts: list[str], filename: str) -> str | None:
    """Whose report this is, for an Indian report. A report that says outright whose it is (see _ADDRESSED and _CALLED) is believed
    over any count of mentions: a promoter or a big customer can be named more often than the company itself. Without such a line,
    the name on the statement pages and the one printed most often, which is the one in the running header or footer, decide."""
    votes: Counter[str] = Counter()
    printed: defaultdict[str, Counter[str]] = defaultdict(Counter)
    everything = "\n".join(pages)
    # One vote for each page a name is on, not for each mention: the company is in the header or footer of most pages, while a promoter
    # can be named thirty times on the one page about related parties. The first pages and the statement pages count for more.
    for weight, texts in ((1, pages), (1, pages[:12]), (4, statement_texts)):
        for text in texts:
            on_page = set()
            for key, shown in _names(text):
                on_page.add(key)
                if shown and weight == 1 and texts is pages:
                    printed[key][shown] += 1
            for key in on_page:
                votes[key] += weight
    said = Counter(key for pattern in (_ADDRESSED, _CALLED) for key, _ in _names(everything, pattern))
    # A heading or a title printed just before a name sticks to it once the lines are joined ("Background Atul Ltd", "Promoter Acme
    # Industries Limited"). Such a name ends in one that is printed more often on its own: that one is the company.
    for long in sorted(set(votes) | set(said), key=len, reverse=True):
        words = long.split()
        short = next((k for i in range(1, len(words) - 1) if (k := " ".join(words[i:])) in votes and votes[k] >= votes[long]), None)
        if short:
            votes[short] += votes.pop(long, 0)
            said[short] += said.pop(long, 0)
            printed.pop(long, None)
    for key in votes:
        if _OTHERS.search(key) and not said[key]:
            votes[key] *= 0.05
    stem = re.sub(r"[^a-z]+", " ", filename.lower()).split()
    for key in votes:  # a file called srf_fy2024.pdf is a good hint
        if any(len(s) >= 3 and s not in {"annual", "report", "pdf"} and key.startswith(s) for s in stem):
            votes[key] *= 3
    if said:   # those the report names outright; one named half as often as the first (a subsidiary whose own report is bound in) stays in only to be outvoted
        most = max(said.values())
        best = max((k for k, n in said.items() if 2 * n >= most), key=lambda k: votes[k] + 25 * min(said[k], 6))
    elif votes:
        best = votes.most_common(1)[0][0]
    else:
        return None
    if printed[best]:
        return printed[best].most_common(1)[0][0]
    return _in_ordinary_letters(best, everything)


def _in_ordinary_letters(key: str, everything: str) -> str:
    """A name the report prints only in capitals (a header, a cover). Each word is written the way the report's ordinary lines write it,
    so SRF stays SRF and ZEN becomes Zen. A word found nowhere else is a guess: letters that cannot be said as a word are initials
    (ITC, SRF, NTPC), the rest is a word (Zen, Gas, Sun)."""
    wanted, cases = set(key.split()), defaultdict(Counter)
    for line in everything.split("\n"):
        if not line.isupper():
            for w in re.findall(r"[A-Z][A-Za-z0-9&.'’()-]*", line):
                if w.lower() in wanted:
                    cases[w.lower()][w] += 1

    def guess(w: str) -> str:
        initials = len(w) <= 2 or (w[1] not in "aeiou" if len(w) == 3 else not set(w) & set("aeiou"))
        return w.upper() if initials else w.capitalize()
    return " ".join(w if w in {"and", "of", "&"} else cases[w].most_common(1)[0][0] if cases[w] else guess(w) for w in key.split())


def detect(pages: list[str], statement_texts: list[str], filename: str) -> Detected:
    front = "\n".join(pages[:12])
    everything = "\n".join(pages)
    us = bool(re.search(r"SECURITIES AND EXCHANGE COMMISSION|Form 10-[KQ]", front, re.I))
    india = bool(re.search(r"Companies Act,? ?(2013|1956)|\bCIN\b|Ind AS|Companies \(Accounts\) Rules", everything))
    country = "US" if us else "IN" if india else None

    inr = len(re.findall(r"₹|\bRs\.?\s?\d|\bcrores?\b|\blakhs?\b|\bINR\b", everything, re.I))
    usd = len(re.findall(r"\$", everything))
    currency = "INR" if country == "IN" or inr > usd else "USD" if country == "US" or usd else None

    quarterly = bool(re.search(r"Form 10-Q|quarter(ly)? (ended|results|report)", "\n".join(pages[:3]), re.I)) and not re.search(
        r"annual report|10-K", "\n".join(pages[:5]), re.I
    )

    name = None
    if us and (m := _US_NAME.search(front)):
        before = [ln.strip() for ln in front[: m.start()].split("\n") if re.search(r"[A-Za-z]{3}", ln)]
        name = before[-1] if before else None
    if name:
        name = _tidy(name)
    else:
        name = company_name(pages, statement_texts, filename)
    hits = sum(len(re.findall(p, everything, re.I)) >= 5 for p in _FINANCIAL)
    financial = hits >= 3 or any(_FINANCE_LAYOUT.search(t) for t in statement_texts)
    return Detected(name or None, country, currency, "quarterly" if quarterly else "annual", financial)
