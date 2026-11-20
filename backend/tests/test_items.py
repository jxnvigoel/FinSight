import pytest

from app.accounting.items import clean_label, is_total, match


@pytest.mark.parametrize(("label", "clean"), [
    ("(ii) Trade payables (Refer Note 19)", "trade payables"), ("VII Profit for the year (V - VI)", "profit for the year"),
    ("a) Total outstanding dues of micro enterprises", "total outstanding dues of micro enterprises"),
    ("Property, plant & equipment", "property plant and equipment"), ("Basic Net Income Per Share1", "basic net income per share"),
])
def test_clean_label(label, clean):
    assert clean_label(label) == clean


@pytest.mark.parametrize(("label", "statement", "section", "code"), [
    ("Revenue from operations", "PL", None, "revenue"), ("Total net sales", "PL", None, "revenue"), ("Net Operating Revenues", "PL", None, "revenue"),
    ("Finance costs", "PL", "expenses", "finance_cost"), ("Depreciation and amortisation expense", "PL", "expenses", "depreciation"),
    ("Profit before tax (III - IV)", "PL", None, "pbt"), ("Income before provision for income taxes", "PL", None, "pbt"),
    ("Profit for the year", "PL", None, "pat"), ("Other income/(expense), net", "PL", None, "other_income_net"),
    ("Borrowings", "BS", "nc_liab", "borrowings_nc"), ("Borrowings", "BS", "c_liab", "borrowings_c"),
    ("Cash and cash equivalents", "BS", "c_assets", "cash"), ("Inventories", "BS", "c_assets", "inventories"),
    ("Net cash generated from operating activities", "CF", "operating", "cfo"),
    ("Payments for acquisition of property, plant and equipment", "CF", "investing", "capex"),
    ("Purchase of fixed assets", "CF", "investing", "capex"), ("Dividends", "CF", "financing", "dividends_paid"),
    ("Income tax received / (paid)", "CF", "operating", "tax_paid"), ("Income taxes paid (net of refunds)", "CF", "operating", "tax_paid"),
    ("Interest expense", "CF", "financing", "interest_paid"), ("Finance costs paid", "CF", "financing", "interest_paid"),
])
def test_known_lines_are_matched(label, statement, section, code):
    found = match(label, statement, section, None)
    assert found and found[0] == code


@pytest.mark.parametrize(("label", "statement", "section"), [
    ("Interest expense", "CF", "operating"),  # an add-back, not cash paid
    ("Income tax expense", "CF", "operating"), ("Interest received", "CF", "investing"),
    ("Effect of exchange rates on translation of operating cash-flows", "CF", "operating"),  # not the FX effect on cash
    ("Products", "PL", None), ("Some line nobody has seen before", "BS", "c_assets"),
])
def test_lookalikes_are_left_alone(label, statement, section):
    assert match(label, statement, section, None) is None


def test_total_outstanding_dues_is_a_line_not_a_total():
    assert is_total("Total current liabilities") and not is_total("Total outstanding dues of micro enterprises and small enterprises")
