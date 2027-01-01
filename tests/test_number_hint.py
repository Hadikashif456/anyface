import pytest

from anyface.convert import to_float, to_int

HINT = "Write it with digits only, for example 1000 or 1_000"


@pytest.mark.parametrize("text", ["1,000", "5.0", "1e3", "2.5", "1,5"])
def test_int_hint_for_numbers_written_another_way(text):
    with pytest.raises(ValueError, match=HINT):
        to_int(text)


@pytest.mark.parametrize("text", ["1,000", "1,5"])
def test_float_hint_for_comma(text):
    with pytest.raises(ValueError, match=HINT):
        to_float(text)


@pytest.mark.parametrize("text", ["many", "", "1-2", "abc1,000"])
def test_other_texts_keep_the_plain_message(text):
    with pytest.raises(ValueError) as error:
        to_int(text)
    assert str(error.value).endswith("is not a whole number")
    with pytest.raises(ValueError) as error:
        to_float(text)
    assert str(error.value).endswith("is not a number")


def test_accepted_spellings_still_work():
    assert to_int("1_000") == 1000
    assert to_float("1e3") == 1000.0
