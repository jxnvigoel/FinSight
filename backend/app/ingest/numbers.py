"""Turning printed figures into numbers. Nothing here guesses: unreadable means None."""
import re

UNITS = {"one": 1, "thousand": 1e3, "lakh": 1e5, "million": 1e6, "crore": 1e7, "billion": 1e9}

_UNIT_WORDS = [
    (re.compile(r"\b(crores?|crs?)\b\.?", re.I), "crore"),
    (re.compile(r"\b(lakhs?|lacs?)\b", re.I), "lakh"),
    (re.compile(r"\b(millions?|mn|mln)\b", re.I), "million"),
    (re.compile(r"\b(thousands?|000s)\b|['’]000", re.I), "thousand"),
    (re.compile(r"\b(billions?|bn)\b", re.I), "billion"),
]

DASHES = {"-", "–", "—", "−", "--"}
# Comma groups may be 2 or 3 digits (Indian style) but the last is always 3: "17,41" is two note numbers, not 1,741.
_AMOUNT = re.compile(r"^[(\-–—−+]?\(?(\d{1,3}(?:,\d{2,3})*,\d{3}|\d+)(\.\d+)?\)?[*#†^]*$")


def is_amount(t: str) -> bool:
    return bool(_AMOUNT.match(t))


def is_year(t: str) -> bool:
    return bool(re.fullmatch(r"(19|20)\d{2}", t))


def parse_number(text: str) -> float | None:
    """'1,23,456.70' -> 123456.7, '(1,234)' -> -1234, '-' -> 0 (printed nil), anything else -> None."""
    t = re.sub(r"[₹$`]|Rs\.?", "", text or "").strip().rstrip("*#†^")
    t = re.sub(r"(?<=[(\-–—−+])\s+|\s+(?=\))", "", t)  # "( 1,234 )" is fine; a gap between digits is two numbers
    if t in DASHES or t.lower() == "nil":
        return 0.0
    if not _AMOUNT.match(t):
        return None
    negative = t[0] in "(-–—−"
    digits = re.sub(r"[^\d.]", "", t)
    return -float(digits) if negative else float(digits)


def find_unit(text: str) -> str | None:
    """The unit word that appears first wins: '(In millions, except shares in thousands)' is millions."""
    hits = [(m.start(), unit) for rx, unit in _UNIT_WORDS if (m := rx.search(text))]
    return min(hits)[1] if hits else None
