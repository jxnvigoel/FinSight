"""Amounts written the way a person would say them: ₹1,805 crore, $391.0 billion."""
SIGN = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£"}


def sign(currency: str | None) -> str:
    return SIGN.get(currency or "USD", f"{currency} ")


def _indian(n: int) -> str:
    """Indian grouping: the last three digits, then pairs. 12,34,567."""
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    pairs = []
    while len(head) > 2:
        pairs.insert(0, head[-2:])
        head = head[:-2]
    return ",".join([*([head] if head else []), *pairs, tail])


def money(value: float, currency: str | None) -> str:
    """Stored values are in single rupees or dollars. A negative amount keeps a minus sign; callers usually word a loss instead."""
    neg, v, s = "−" if value < 0 else "", abs(value), sign(currency)
    if currency == "INR":
        crore = v / 1e7
        if crore >= 100:
            return f"{neg}{s}{_indian(round(crore))} crore"
        if crore >= 1:
            return f"{neg}{s}{crore:.1f} crore"
        return f"{neg}{s}{v / 1e5:.1f} lakh" if v >= 1e5 else f"{neg}{s}{_indian(round(v))}"
    if v >= 1e12:
        return f"{neg}{s}{v / 1e12:.2f} trillion"
    if v >= 1e9:
        return f"{neg}{s}{v / 1e9:.1f} billion"
    if v >= 1e6:
        return f"{neg}{s}{v / 1e6:,.0f} million" if v >= 1e7 else f"{neg}{s}{v / 1e6:.1f} million"
    return f"{neg}{s}{v:,.0f}"


def per_100(share: float, currency: str | None, digits: int = 2) -> str:
    """A share of something, as an amount out of 100: 0.112 is ₹11.20."""
    return f"{sign(currency)}{abs(share) * 100:,.{digits}f}"


def show(v: float, unit: str, cur: str | None) -> str:
    """A value in its own unit: 14.1%, 0.43×, 62 days, ₹1,805 crore."""
    neg = "−" if v < 0 else ""
    if unit == "pct":
        return f"{neg}{abs(v) * 100:.1f}%"
    if unit == "x":
        return f"{neg}{abs(v):.2f}×"
    if unit == "days":
        return f"{neg}{abs(v):.0f} days"
    return money(v, cur) if unit == "money" else f"{neg}{abs(v):,.2f}"
