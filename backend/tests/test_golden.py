"""Five real annual reports, compared with figures read off the printed pages by eye.

The PDFs are public filings kept in data/golden (not part of the code). Without them these tests are skipped.
Run just this file with:  uv run pytest tests/test_golden.py -s
"""
import json
from pathlib import Path

import pytest

GOLDEN = Path(__file__).resolve().parents[2] / "data" / "golden"
WANT = json.loads((Path(__file__).parent / "golden.json").read_text())
pytestmark = pytest.mark.skipif(not all((GOLDEN / f).exists() for f in WANT), reason="real reports are not in data/golden")


@pytest.fixture(scope="module")
def companies(client):
    out = {}
    for filename in WANT:
        r = client.post("/api/documents", files={"file": (filename, (GOLDEN / filename).read_bytes())})
        assert r.status_code == 201, r.text
        doc = client.get(f"/api/documents/{r.json()['id']}").json()
        assert doc["status"] == "ready", f"{filename}: {doc['error']}"
        out[filename] = doc
    return out


@pytest.mark.parametrize("filename", WANT)
def test_report_is_recognised(client, companies, filename):
    doc, want = companies[filename], WANT[filename]
    assert (doc["company_name"], doc["currency"], doc["unit"], doc["fiscal_year"]) == (want["name"], want["currency"], want["unit"], want["fiscal_year"])
    assert doc["warnings"] == []


@pytest.mark.parametrize("filename", WANT)
def test_figures_match_the_printed_pages(client, companies, filename):
    doc, want = companies[filename], WANT[filename]
    scale = {"crore": 1e7, "million": 1e6}[want["unit"]]
    wrong, total = [], 0
    for scope, years in want["figures"].items():
        fig = client.get(f"/api/companies/{doc['company_id']}/figures", params={"scope": scope}).json()
        assert fig["scope"] == scope
        got = {y["year"]: y["items"] for y in fig["years"]}
        for year, items in years.items():
            for code, value in items.items():
                total += 1
                have = got.get(int(year), {}).get(code, {}).get("value")
                money = got.get(int(year), {}).get(code, {}).get("kind", "money") == "money"
                if have is None or abs(have / (scale if money else 1) - value) > 0.005:
                    wrong.append((scope, year, code, value, None if have is None else have / (scale if money else 1)))
    print(f"\n{want['name']}: {total - len(wrong)} of {total} hand-checked figures match")
    assert not wrong, wrong


@pytest.mark.parametrize("filename", WANT)
def test_every_arithmetic_check_agrees(client, companies, filename):
    doc, want = companies[filename], WANT[filename]
    for scope in want["scopes"]:
        checks = client.get(f"/api/companies/{doc['company_id']}/figures", params={"scope": scope}).json()["checks"]
        failed = [(c["code"], c["year"]) for c in checks if c["status"] == "fail"]
        assert not failed, f"{scope}: {failed}"
        assert sum(c["status"] == "pass" for c in checks) >= want["min_passing_checks"]


@pytest.mark.parametrize("filename", WANT)
def test_calculated_figures(client, companies, filename):
    doc, want = companies[filename], WANT[filename]
    scale = {"crore": 1e7, "million": 1e6}[want["unit"]]
    fig = client.get(f"/api/companies/{doc['company_id']}/figures", params={"scope": "consolidated"}).json()
    derived = {d["code"]: d for d in fig["years"][0]["derived"]}
    for code, value in want["derived"].items():
        if value is None:
            assert derived[code]["value"] is None and derived[code]["na_reason"], code
        else:
            assert derived[code]["value"] / scale == pytest.approx(value, abs=0.005), code
    ebit, ebitda = derived["ebit"], derived["ebitda"]
    dep = fig["years"][0]["items"].get("depreciation") or fig["years"][0]["items"]["cf_depreciation"]
    assert ebitda["value"] - dep["value"] == pytest.approx(ebit["value"])  # the two always reconcile
