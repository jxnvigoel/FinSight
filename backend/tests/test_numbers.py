import pytest

from app.ingest.numbers import find_unit, is_amount, parse_number


@pytest.mark.parametrize(("text", "value"), [
    ("1,234.50", 1234.5), ("1,23,456.70", 123456.7), ("(1,234)", -1234), ("-1,234", -1234), ("−12.5", -12.5),
    ("-", 0), ("—", 0), ("Nil", 0), ("₹ 2,500", 2500), ("$ 391,035", 391035), ("45.06*", 45.06), ("0.80", 0.8),
])
def test_reads_printed_figures(text, value):
    assert parse_number(text) == pytest.approx(value)


@pytest.mark.parametrize("text", ["", "abc", "12.3.4", "1,2,3", "2023-24", "Note 5", "17, 41", "12%"])
def test_never_guesses(text):
    assert parse_number(text) is None


def test_note_references_are_amounts_only_when_they_look_like_one():
    assert is_amount("2,326.47") and is_amount("(105.38)") and not is_amount("16.2,") and not is_amount("4.1a")


@pytest.mark.parametrize(("text", "unit"), [
    ("(All amounts in ₹ Crores, unless otherwise stated)", "crore"), ("(₹ cr)", "crore"), ("All amounts are in ₹ Mn", "million"),
    ("(In millions, except number of shares, which are reflected in thousands)", "million"), ("Rs. in Lakhs", "lakh"),
    ("(₹ in '000)", "thousand"), ("Statement of Profit and Loss", None),
])
def test_unit_words(text, unit):
    assert find_unit(text) == unit
