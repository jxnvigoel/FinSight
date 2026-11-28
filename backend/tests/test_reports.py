"""A report goes in through the upload endpoint and comes out as checked, traceable figures."""
import pytest

from tests import sample

CRORE = sample.CRORE


def upload(client, data: bytes, name: str, **form):
    return client.post("/api/documents", files={"file": (name, data)}, data=form)


def figures(client, company_id: int) -> dict:
    return client.get(f"/api/companies/{company_id}/figures").json()


def by_year(fig: dict) -> dict[int, dict]:
    return {y["year"]: y for y in fig["years"]}


def assert_matches_sample(fig: dict, scale: float = CRORE):
    years = by_year(fig)
    for year, want in sample.EXPECTED.items():
        got = {k: v["value"] for k, v in years[year]["items"].items()}
        for code, value in want.items():
            assert got.get(code) == pytest.approx(value * scale), f"FY{year} {code}"
    derived = {d["code"]: d for d in years[2024]["derived"]}
    for code, value in sample.DERIVED[2024].items():
        assert derived[code]["value"] == pytest.approx(value * scale), code
    statuses = [c["status"] for c in fig["checks"]]
    assert "fail" not in statuses and statuses.count("pass") >= 16


@pytest.fixture(scope="module")
def report(client):
    r = upload(client, sample.pdf(), "sample_widgets_fy2024.pdf")
    assert r.status_code == 201, r.text
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert doc["status"] == "ready", doc["error"]
    return doc


def test_pdf_is_read_checked_and_named(client, report):
    assert (report["company_name"], report["currency"], report["unit"], report["fiscal_year"]) == (sample.NAME, "INR", "crore", 2024)
    fig = figures(client, report["company_id"])
    assert fig["company"]["country"] == "IN"
    assert_matches_sample(fig)


def test_every_figure_points_at_its_place_on_the_page(client, report):
    y = by_year(figures(client, report["company_id"]))[2024]
    for code in ("revenue", "total_assets", "cfo"):
        (src,) = y["items"][code]["sources"]
        x0, y0, x1, y1 = src["bbox"]
        assert src["page"] in (2, 3, 4) and 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
    assert client.get(f"/api/documents/{report['id']}/pages/2.png").content[:4] == b"\x89PNG"
    assert client.get(f"/api/documents/{report['id']}/pages/99.png").status_code == 404


def test_working_paper_marks_proven_figures(client, report):
    paper = client.get(f"/api/documents/{report['id']}/statements").json()
    assert {s["statement"] for s in paper["statements"]} == {"BS", "PL", "CF"}
    cells = [c for s in paper["statements"] for r in s["rows"] for c in r["cells"]]
    assert len(cells) > 90 and not any(c["review"] for c in cells)
    unproven = {r["label"] for s in paper["statements"] for r in s["rows"] for c in r["cells"] if not c["ties"]}
    assert unproven == {"Basic earnings per equity share (in Rs.)"}  # nothing printed lets a sum reach earnings per share
    sums = {c["code"] for c in paper["checks"] if c["status"] == "pass" and c["code"].startswith("SUM_")}
    assert sums == {"SUM_CFO", "SUM_CFI", "SUM_CFF", "SUM_ASSETS", "SUM_EQUITY_LIAB"}


def test_a_misprinted_cash_flow_line_is_left_unvouched_not_passed(client):
    r = upload(client, sample.pdf({("Statement of Cash Flows", "Dividends paid"): "(25.00)"}, name="Loose Ledger Limited"), "loose.pdf")
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    paper = client.get(f"/api/documents/{doc['id']}/statements").json()
    passed = {c["code"] for c in paper["checks"] if c["status"] == "pass" and c["year"] == 2024}
    assert "SUM_CFF" not in passed and {"SUM_CFO", "SUM_CFI"} <= passed
    ties = {r["label"]: c["ties"] for s in paper["statements"] if s["statement"] == "CF" for r in s["rows"] for c in r["cells"] if c["year"] == 2024}
    assert not ties["Dividends paid"] and not ties["Repayment of borrowings"]  # that column no longer adds up, so nothing in it is vouched for
    assert ties["Purchase of property, plant and equipment"] and ties["Net cash used in financing activities"]
    client.delete(f"/api/companies/{doc['company_id']}")


def test_a_wrong_correction_is_caught_and_undo_restores(client, report):
    paper = client.get(f"/api/documents/{report['id']}/statements").json()
    bs = next(s for s in paper["statements"] if s["statement"] == "BS")
    cell = next(c for r in bs["rows"] if r["label"] == "Inventories" for c in r["cells"] if c["year"] == 2024)
    assert client.patch(f"/api/cells/{cell['id']}", json={"value": "not a number"}).status_code == 422

    assert client.patch(f"/api/cells/{cell['id']}", json={"value": "250.00"}).status_code == 200
    fig = figures(client, report["company_id"])
    assert by_year(fig)[2024]["items"]["inventories"]["value"] == pytest.approx(250 * CRORE)
    assert any(c["status"] == "fail" and c["code"] == "FOOT_TOTAL_C_ASSETS" for c in fig["checks"])
    after = client.get(f"/api/documents/{report['id']}/statements").json()
    mine = next(c for s in after["statements"] for r in s["rows"] for c in r["cells"] if c["id"] == cell["id"])
    assert mine["corrected"] and mine["disputed"] and not mine["review"]

    client.patch(f"/api/cells/{cell['id']}", json={"reset": True})
    assert_matches_sample(figures(client, report["company_id"]))


def test_typing_the_printed_figure_back_is_a_confirmation_not_a_correction(client, report):
    paper = client.get(f"/api/documents/{report['id']}/statements").json()
    cell = next(c for s in paper["statements"] for r in s["rows"] if r["label"] == "Trade receivables" for c in r["cells"] if c["year"] == 2024)
    client.patch(f"/api/cells/{cell['id']}", json={"value": "180.00"})
    after = client.get(f"/api/documents/{report['id']}/statements").json()
    mine = next(c for s in after["statements"] for r in s["rows"] for c in r["cells"] if c["id"] == cell["id"])
    assert mine["confirmed"] and not mine["corrected"]
    client.patch(f"/api/cells/{cell['id']}", json={"reset": True})


def test_remapping_a_line_changes_the_figures_and_is_remembered(client, report):
    paper = client.get(f"/api/documents/{report['id']}/statements").json()
    pl = next(s for s in paper["statements"] if s["statement"] == "PL")
    row = next(r for r in pl["rows"] if r["label"] == "Other expenses")
    assert row["item_code"] == "other_expenses"
    assert client.patch(f"/api/rows/{row['id']}", json={"item_code": "cash"}).status_code == 422  # a balance sheet item
    assert client.patch(f"/api/rows/{row['id']}", json={"item_code": None}).status_code == 200
    assert "other_expenses" not in by_year(figures(client, report["company_id"]))[2024]["items"]
    client.post(f"/api/documents/{report['id']}/retry")  # reading the file again keeps the user's choice
    again = client.get(f"/api/documents/{report['id']}/statements").json()
    same = next(r for s in again["statements"] if s["statement"] == "PL" for r in s["rows"] if r["label"] == "Other expenses")
    assert same["item_code"] is None and same["map_method"] == "user"
    client.patch(f"/api/rows/{same['id']}", json={"item_code": "other_expenses"})
    assert_matches_sample(figures(client, report["company_id"]))


def test_changing_the_unit_rescales_everything(client, report):
    assert client.patch(f"/api/documents/{report['id']}", json={"unit": "lakh"}).status_code == 200
    assert by_year(figures(client, report["company_id"]))[2024]["items"]["revenue"]["value"] == pytest.approx(1000 * 1e5)
    client.patch(f"/api/documents/{report['id']}", json={"unit": "crore"})
    assert_matches_sample(figures(client, report["company_id"]))


def test_search_finds_text_in_the_notes(client, report):
    hits = client.get(f"/api/companies/{report['company_id']}/search", params={"q": "contingent liabilities"}).json()
    assert hits and hits[0]["page"] == 5 and "[[Contingent]]" in hits[0]["snippet"]
    assert client.get(f"/api/companies/{report['company_id']}/search", params={"q": '"unbalanced ( AND OR'}).status_code == 200


def test_the_same_file_twice_is_refused(client, report):
    r = upload(client, sample.pdf(), "copy.pdf")
    assert r.status_code == 409 and sample.NAME in r.json()["detail"]


def test_a_planted_mistake_fails_the_checks_and_flags_the_lines(client):
    r = upload(client, sample.pdf({("Balance Sheet", "Trade receivables"): "108.00"}, name="Misprint Metals Limited"), "misprint.pdf")
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert doc["status"] == "ready"
    fig = figures(client, doc["company_id"])
    failed = {c["code"] for c in fig["checks"] if c["status"] == "fail" and c["year"] == 2024}
    assert failed == {"FOOT_TOTAL_C_ASSETS"}
    paper = client.get(f"/api/documents/{doc['id']}/statements").json()
    flagged = {r["label"] for s in paper["statements"] for r in s["rows"] for c in r["cells"] if c["review"]}
    assert "Trade receivables" in flagged and "Total assets" not in flagged and "Borrowings" not in flagged
    assert client.get("/api/companies").json() and any(c["failed_checks"] == 1 for c in client.get("/api/companies").json())


@pytest.mark.parametrize(("build", "name"), [(sample.xlsx, "widgets.xlsx"), (sample.csv, "widgets.csv")])
def test_spreadsheets_give_the_same_figures(client, build, name):
    r = upload(client, build(), name)
    assert r.status_code == 201, r.text
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert doc["status"] == "ready", doc["error"]
    assert (doc["company_name"], doc["unit"], doc["currency"]) == (sample.NAME, "crore", "INR")
    fig = figures(client, doc["company_id"])
    assert_matches_sample(fig)
    src = by_year(fig)[2024]["items"]["revenue"]["sources"][0]
    assert src["page"] is None and src["ref"] in ("P&L!B4", "CSV!B36")  # the sheet and cell the figure sits in
    assert client.get(f"/api/documents/{doc['id']}/pages/1.png").status_code == 404
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204  # it joined the PDF's company, so remove only this file


@pytest.mark.parametrize(("data", "name", "status", "message"), [
    (b"hello", "notes.txt", 415, "PDF, Excel"), (b"hello", "old.xls", 415, "Save old .xls"), (b"not really", "fake.pdf", 415, "not a PDF"),
])
def test_wrong_files_are_refused_at_the_door(client, data, name, status, message):
    r = upload(client, data, name)
    assert r.status_code == status and message in r.json()["detail"]


@pytest.mark.parametrize(("build", "message"), [
    (sample.locked_pdf, "password protected"), (sample.scanned_pdf, "scan"),
    (lambda: b"%PDF-1.7\n" + b"garbage" * 200, "damaged"),
    (lambda: _letter(), "No balance sheet"),
])
def test_unreadable_reports_fail_with_a_plain_reason(client, build, message):
    r = upload(client, build(), f"{message[:6].strip()}.pdf")
    assert r.status_code == 201
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert doc["status"] == "failed" and message in doc["error"]
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204


def _letter() -> bytes:
    import io

    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i in range(3):
        c.drawString(72, 720, f"Dear shareholders, this is page {i + 1} of a letter with plenty of words but no financial statements at all.")
        c.showPage()
    c.save()
    return buf.getvalue()


def test_a_second_year_joins_the_same_company_and_newer_figures_win(client, report):
    older = sample.pdf(cover_note="Second printing")  # different bytes, same report
    r = upload(client, older, "second.pdf")
    assert r.status_code == 201
    doc = client.get(f"/api/documents/{r.json()['id']}").json()
    assert doc["company_id"] == report["company_id"], "same company name, so it should not make a second company"
    assert_matches_sample(figures(client, report["company_id"]))
    assert client.delete(f"/api/documents/{doc['id']}").status_code == 204
    assert_matches_sample(figures(client, report["company_id"]))


def test_other_websites_cannot_call_the_api(client):
    assert client.get("/api/companies", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/companies", headers={"Sec-Fetch-Site": "cross-site", "Referer": "https://evil.example/"}).status_code == 403
    assert client.get("/api/companies", headers={"Sec-Fetch-Site": "cross-site", "Referer": "http://localhost:3000.evil.example/"}).status_code == 403
    assert client.get("/api/companies", headers={"Origin": "http://localhost:3000", "Sec-Fetch-Site": "cross-site"}).status_code == 200
    assert client.get("/api/companies", headers={"Sec-Fetch-Site": "cross-site", "Referer": "http://localhost:3000/c/1"}).status_code == 200
    assert client.get("/api/companies", headers={"Host": "evil.example"}).status_code == 400


def test_ai_is_off_and_nothing_was_sent(client):
    status = client.get("/api/ai/status").json()
    assert status["enabled"] is False and status["ready"] is False
    assert client.get("/api/ai/log").json() == []
    assert client.post("/api/ai/test/gemini").status_code in (400, 409, 503)


def test_rename_and_delete_company(client):
    r = upload(client, sample.pdf(name="Throwaway Traders Limited"), "throwaway.pdf")
    cid = r.json()["company_id"]
    assert client.patch(f"/api/companies/{cid}", json={"name": "  Kept Name Ltd "}).json()["name"] == "Kept Name Ltd"
    assert client.patch(f"/api/companies/{cid}", json={"name": ""}).status_code == 422
    assert client.delete(f"/api/companies/{cid}").status_code == 204
    assert client.get(f"/api/companies/{cid}").status_code == 404
    again = upload(client, sample.pdf(name="Throwaway Traders Limited"), "throwaway.pdf")
    assert again.status_code == 201  # the stored file went with the company, so it is not a duplicate
    client.delete(f"/api/companies/{again.json()['company_id']}")


def test_analysis_endpoint_gives_ratios_trends_and_changes(client, report):
    a = client.get(f"/api/companies/{report['company_id']}/analysis").json()
    assert a["years"] == [2024, 2023] and [g["key"] for g in a["groups"]] == ["profitability", "liquidity", "debt", "cash", "efficiency"]
    ratios = {r["code"]: r for g in a["groups"] for r in g["ratios"]}
    assert len(ratios) == 26
    assert ratios["ebitda_margin"]["values"]["2024"]["value"] == pytest.approx(0.21)
    assert ratios["interest_cover"]["values"]["2024"]["value"] == pytest.approx(6.0)
    roe = ratios["roe"]["values"]["2024"]
    assert roe["value"] == pytest.approx(112 / 555) and {(i["code"], i["year"]) for i in roe["inputs"]} == {("pat", 2024), ("total_equity", 2024), ("total_equity", 2023)}
    assert roe["inputs"][0]["value"] == pytest.approx(112 * CRORE)
    assert any("Closing balance used" in n for n in ratios["roe"]["values"]["2023"]["notes"])
    assert ratios["dso"]["values"]["2024"]["value"] == pytest.approx(170 / 1000 * 366)  # March 2023 to March 2024 is 366 days
    series = {s["code"]: s for s in a["series"]}
    assert series["revenue"]["moves"] == [{"year": 2024, "pct": pytest.approx(1 / 9), "pp": None, "words": None}]
    assert series["revenue"]["cagr"] is None  # two years are a single step, not a compound rate
    assert a["changes"]["year"] == 2024 and a["changes"]["against"] == 2023
    moved = {r["code"]: r for r in a["changes"]["rows"]}
    assert moved["revenue"]["material"] and moved["ebitda"]["name"] == "EBITDA (operating)"
    assert a["insights"] and a["insights"][0]["text"].startswith("Revenue rose 11.1% from FY2023 to FY2024")
    assert client.get("/api/companies/99999/analysis").status_code == 404


def test_analysis_endpoint_gives_the_health_card_flags_and_both_scores(client, report):
    a = client.get(f"/api/companies/{report['company_id']}/analysis").json()
    h = a["health"]
    assert (h["rating"], h["label"], h["window"]) == ("green", "Sound", [2023, 2024]) and [x["key"] for x in h["areas"]] == ["revenue", "profit", "debt", "cash", "margins"]
    assert h["areas"][2]["headline"] == "Net debt is 1.0 times a year's EBITDA and profit covers the interest bill 6.0 times (FY2024)."
    flags = {f["code"]: f for f in a["flags"]}
    assert len(flags) == 19 and {c for c, f in flags.items() if f["status"] != "clear"} == {"CONTINGENT_LARGE", "RPT_LARGE"}   # twelve rules on the figures, five on the wording, two notes to read
    assert flags["CONTINGENT_LARGE"]["summary"] == "No such note was found in the latest report." and not any(f["can_investigate"] for f in flags.values())
    assert flags["AUDITOR_QUAL"]["summary"] == "These words do not appear in the latest report."
    m, z = a["screens"]
    parts = {p["code"]: p["value"] for p in m["parts"]}
    assert parts["DSRI"] == pytest.approx((180 / 1000) / (160 / 900)) and parts["AQI"] == pytest.approx((1 - 1010 / 1050) / (1 - 925 / 960))
    assert parts["DEPI"] == pytest.approx((45 / 605) / (50 / 650)) and parts["SGAI"] == pytest.approx((290 / 1000) / (262 / 900))
    assert parts["LVGI"] == pytest.approx((430 / 1050) / (432 / 960)) and parts["TATA"] == pytest.approx(-58 / 1050)
    assert m["value"] == pytest.approx(-2.5952, abs=1e-3) and m["zone"] == "clear"
    assert z["value"] == pytest.approx(6.56 * 180 / 1050 + 3.26 * 500 / 1050 + 6.72 * 180 / 1050 + 1.05 * 600 / 450) and z["zone"] == "clear"
    assert next(p for p in z["parts"] if p["code"] == "X4")["note"] is None      # the two liability totals are printed, so nothing is stood in
