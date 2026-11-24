"""Where a margin went: each cost line as a share of sales in two years."""
from app.accounting.bridge import Values

GOODS = ("materials", "purchases", "inventory_change")
COSTS = [("employee_cost", "Employee cost", 2), ("sga", "Selling and admin", 2), ("rnd", "Research and development", 2), ("other_expenses", "Other expenses", 2),
         ("depreciation", "Depreciation", 3), ("finance_cost", "Interest", 4), ("tax", "Tax", 5)]
# How far down the P&L each profit sits: only the costs above it can move it.
LEVEL = {"gross_margin": 1, "gross_profit": 1, "ebitda_margin": 2, "ebitda": 2, "ebit_margin": 3, "ebit": 3, "pbt": 4, "net_margin": 5, "pat": 5}


def cost_shares(now: Values, was: Values, level: int) -> list[dict]:
    """Each cost line down to `level` as a share of sales in both years, biggest move first. `effect` is in points of margin."""
    if not now.get("revenue") or not was.get("revenue"):
        return []
    pairs: list[tuple[str, str, float, float]] = []
    if "cogs_reported" in now and "cogs_reported" in was:
        pairs.append(("cogs_reported", "Cost of sales", was["cogs_reported"], now["cogs_reported"]))
    elif any(c in now for c in GOODS) and any(c in was for c in GOODS):
        # Materials bought, goods bought for resale and the change in stock only make sense together: what was used up.
        pairs.append(("materials", "Materials used", sum(was.get(c, 0) for c in GOODS), sum(now.get(c, 0) for c in GOODS)))
    pairs += [(code, label, was[code], now[code]) for code, label, lv in COSTS if lv <= level and code in now and code in was]
    rows = [{"code": code, "label": label, "before": a / was["revenue"], "after": b / now["revenue"], "effect": -(b / now["revenue"] - a / was["revenue"]) * 100} for code, label, a, b in pairs]
    if level >= 4 and "other_income" in now and "other_income" in was:
        a, b = was["other_income"] / was["revenue"], now["other_income"] / now["revenue"]
        rows.append({"code": "other_income", "label": "Other income (adds to profit)", "before": a, "after": b, "effect": (b - a) * 100})
    return sorted(rows, key=lambda x: -abs(x["effect"]))
