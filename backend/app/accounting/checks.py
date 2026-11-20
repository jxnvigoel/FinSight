"""Do the printed figures agree with each other? A wrong digit nearly always breaks one of these."""
from collections.abc import Mapping
from dataclasses import dataclass

from app.accounting.bridge import below_the_line


@dataclass
class Result:
    code: str
    title: str
    status: str  # pass / fail / warn / skip
    expected: float | None
    actual: float | None
    detail: str
    items: list[str]


def _compare(code, title, expected, actual, tol, items, scale=None, soft=False) -> Result:
    gap = abs(expected - actual)
    ok = gap <= tol * max(abs(scale if scale is not None else expected), 1e-9)
    detail = "Agrees." if ok else "Does not agree. One of these lines may be misread, or a line is missing."
    return Result(code, title, "pass" if ok else "warn" if soft else "fail", expected, actual, detail, items)


def run_checks(v: Mapping[str, float], footings: list[tuple[str, float, float, int]] = ()) -> list[Result]:
    """`footings` are (total code, sum of the printed lines above it, printed total, number of lines)."""
    out: list[Result] = []

    def need(code, title, *items) -> bool:
        missing = [i for i in items if i not in v]
        if missing:
            out.append(Result(code, title, "skip", None, None, "Not printed: " + ", ".join(missing), list(items)))
        return not missing

    t = "Total assets = total equity and liabilities"
    if need("BS_BALANCE", t, "total_assets", "total_equity_liab"):
        out.append(_compare("BS_BALANCE", t, v["total_assets"], v["total_equity_liab"], 0.0005, ["total_assets", "total_equity_liab"]))
    t = "Equity + liabilities = total assets"
    if "total_liabilities" in v and "total_equity" in v and "total_assets" in v:
        out.append(_compare("BS_PARTS", t, v["total_assets"], v["total_equity"] + v["total_liabilities"], 0.0005,
                            ["total_equity", "total_liabilities", "total_assets"]))
    elif need("BS_PARTS", t, "total_equity", "total_nc_liab", "total_c_liab", "total_assets"):
        out.append(_compare("BS_PARTS", t, v["total_assets"], v["total_equity"] + v["total_nc_liab"] + v["total_c_liab"], 0.0005,
                            ["total_equity", "total_nc_liab", "total_c_liab", "total_assets"]))
    t = "Current + non-current assets = total assets"
    if "total_nc_assets" in v and need("BS_ASSETS", t, "total_c_assets", "total_assets"):
        out.append(_compare("BS_ASSETS", t, v["total_assets"], v["total_c_assets"] + v["total_nc_assets"], 0.0005,
                            ["total_c_assets", "total_nc_assets", "total_assets"]))

    if all(k in v for k in ("share_capital", "other_equity", "total_equity")):
        base, minority = v["share_capital"] + v["other_equity"], v.get("minority", 0.0)
        got = min((base, base + minority), key=lambda x: abs(x - v["total_equity"]))
        items = ["share_capital", "other_equity", "total_equity"] + (["minority"] if minority and got != base else [])
        r = _compare("BS_EQUITY", "Share capital + other equity = total equity", v["total_equity"], got, 0.0005, items, soft="minority" not in v)
        if r.status == "warn":
            r.detail = "Differs. This is often legitimate: a minority interest or another equity line sits between them."
        out.append(r)

    names = {"total_c_assets": "current assets", "total_nc_assets": "non-current assets", "total_c_liab": "current liabilities",
             "total_nc_liab": "non-current liabilities", "total_expenses": "expenses"}
    for code, added, printed, n in footings:
        r = _compare(f"FOOT_{code.upper()}", f"The {n} lines of {names[code]} add up to the printed total", printed, added, 0.001, [code])
        out.append(r)

    if all(k in v for k in ("revenue", "other_income", "total_income")):
        r = _compare("PL_INCOME", "Revenue + other income = total income", v["total_income"], v["revenue"] + v["other_income"], 0.0005,
                     ["revenue", "other_income", "total_income"])
        if r.status == "fail":
            r.detail = "Does not agree. A figure is misread, or the report prints another income line that is not matched yet."
        out.append(r)
    if all(k in v for k in ("current_tax", "deferred_tax", "tax")):
        r = _compare("PL_TAX", "Current tax + deferred tax = tax expense", v["tax"], v["current_tax"] + v["deferred_tax"], 0.0005,
                     ["current_tax", "deferred_tax", "tax"], soft=True)
        if r.status == "warn":
            r.detail = "Differs. This is often legitimate: tax for earlier years is printed as a separate line."
        out.append(r)
    if "total_income" in v and "total_expenses" in v and need("PL_PBT", "Income − expenses = profit before tax", "pbt"):
        e, a, note = below_the_line(v)
        items = ["total_income", "total_expenses", "pbt"] + [c for c, x in (("exceptional_items", e), ("associates_share", a)) if x]
        r = _compare("PL_PBT", "Income − expenses = profit before tax", v["pbt"], v["total_income"] - v["total_expenses"] + e + a,
                     0.0005, items, scale=v["total_income"])
        if note and r.status == "fail":
            r.detail = note
        out.append(r)
    if "gross_profit_reported" in v and "cogs_reported" in v and "revenue" in v:
        out.append(_compare("PL_GROSS", "Revenue − cost of sales = gross profit", v["gross_profit_reported"], v["revenue"] - v["cogs_reported"],
                            0.0005, ["revenue", "cogs_reported", "gross_profit_reported"], scale=v["revenue"]))
    t = "Profit before tax − tax = net profit"
    if need("PL_PAT", t, "pbt", "tax", "pat"):
        want, got = v["pat"], v["pbt"] - v["tax"]
        items = ["pbt", "tax", "pat"]
        # Some companies print the share of associates after tax, below PBT.
        a = v.get("associates_share", 0.0)
        if a and abs(want - got) > 0.0005 * abs(v["pbt"]) and abs(want - got - a) <= 0.0005 * abs(v["pbt"]):
            got, items = got + a, [*items, "associates_share"]
        out.append(_compare("PL_PAT", t, want, got, 0.0005, items, scale=v["pbt"]))
    t = "Operating + investing + financing = change in cash"
    if need("CF_NET", t, "cfo", "cfi", "cff", "net_change_cash"):
        s, fx = v["cfo"] + v["cfi"] + v["cff"], v.get("fx_effect", 0.0)
        got = min((s, s + fx), key=lambda x: abs(x - v["net_change_cash"]))  # the FX line is printed above or below
        out.append(_compare("CF_NET", t, v["net_change_cash"], got, 0.0005, ["cfo", "cfi", "cff", "net_change_cash"], scale=v["cfo"]))
    t = "Opening cash + change = closing cash"
    if need("CF_CASH", t, "opening_cash", "net_change_cash", "closing_cash"):
        s, fx = v["opening_cash"] + v["net_change_cash"], v.get("fx_effect", 0.0)
        got = min((s, s + fx), key=lambda x: abs(x - v["closing_cash"]))
        out.append(_compare("CF_CASH", t, v["closing_cash"], got, 0.0005, ["opening_cash", "net_change_cash", "closing_cash"],
                            scale=max(abs(v["closing_cash"]), abs(v["opening_cash"]))))
    if "closing_cash" in v and "cash" in v:
        r = _compare("CROSS_CASH", "Cash flow closing cash = balance sheet cash", v["cash"], v["closing_cash"], 0.001, ["cash", "closing_cash"], soft=True)
        if r.status == "warn":
            r.detail = "Differs. This is often legitimate: overdrafts or restricted cash are included in one and not the other."
        out.append(r)
    if "pat" in v and "pat_owners" in v and "pat_nci" in v:
        got = min((v["pat_owners"] + s * v["pat_nci"] for s in (1, -1)), key=lambda x: abs(x - v["pat"]))
        out.append(_compare("PL_SPLIT", "Owners' + minority share = net profit", v["pat"], got, 0.0005, ["pat", "pat_owners", "pat_nci"]))
    return out
