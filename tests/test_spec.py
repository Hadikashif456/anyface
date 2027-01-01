import math
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal, Optional
from uuid import UUID

import pytest

from anyface.cli import describe
from anyface.convert import pick_choice, read_json, to_float
from anyface.limits import Limits
from anyface.params import Param
from anyface.spec import ConversionError, UnsupportedTypeError, build_spec, convert_value


class Color(Enum):
    red = 1
    blue = 2


def example(
    image: Path,
    width: Annotated[int, "Width in pixels."] = 800,
    scale: float = 1.0,
    loud: bool = False,
    mode: Literal["fast", "best"] = "fast",
    color: Color = Color.red,
    tags: list[str] | None = None,
    note: Optional[str] = None,  # noqa: UP045 - the old spelling must keep working
    title: Optional[Annotated[str, "Shown on top."]] = None,  # noqa: UP045
    untyped=3,
):
    return locals()


def test_every_supported_type_is_classified():
    params = {param.name: param for param in build_spec(example).params}

    assert {name: param.kind for name, param in params.items()} == {
        "image": "path",
        "width": "int",
        "scale": "float",
        "loud": "bool",
        "mode": "choice",
        "color": "choice",
        "tags": "list",
        "note": "str",
        "title": "str",
        "untyped": "int",
    }
    assert params["image"].required and not params["width"].required
    assert params["width"].help == "Width in pixels."
    assert params["title"].optional and params["title"].help == "Shown on top."
    assert params["tags"].optional and params["tags"].item_kind == "str"
    assert params["color"].choice_labels == ["red", "blue"]


def test_conversion_from_text_and_json_values():
    params = {param.name: param for param in build_spec(example).params}

    assert params["image"].convert("a/b.png") == Path("a/b.png")
    assert params["width"].convert("42") == 42
    assert params["loud"].convert("yes") is True
    assert params["mode"].convert("best") == "best"
    assert params["color"].convert("blue") is Color.blue
    assert params["tags"].convert(["a", "b"]) == ["a", "b"]

    with pytest.raises(ConversionError, match="width"):
        params["width"].convert("wide")
    with pytest.raises(ConversionError, match="not one of: fast, best"):
        params["mode"].convert("slow")


def test_temporal_parameters_parse_iso_values_and_reject_invalid_ones():
    def schedule(day=date(2026, 12, 8), starts_at: datetime | None = None):
        pass

    day, starts_at = build_spec(schedule).params
    assert (starts_at.kind, day.kind) == ("datetime", "date")
    assert day.convert("2024-02-29") == date(2024, 2, 29)
    assert starts_at.convert("2026-12-08T14:30") == datetime(2026, 12, 8, 14, 30)
    assert starts_at.convert("2026-12-08T14:30:00+05:30").utcoffset() == timedelta(hours=5, minutes=30)
    assert starts_at.convert("2026-12-08T14:30:00Z").tzinfo is timezone.utc
    with pytest.raises(ConversionError, match="day"):
        day.convert("2026-02-29")
    with pytest.raises(ConversionError, match="day"):
        day.convert(datetime(2026, 12, 8, 14, 30))
    with pytest.raises(ConversionError, match="starts_at"):
        starts_at.convert("2026-12-08T25:00")
    assert starts_at.convert("2026-12-08t14:30z").tzinfo is timezone.utc
    for date_with_only_an_offset in ("2026-12-08Z", "2026-12-08+05:30", "2026-12-08-05:30", "20261208+0000"):
        with pytest.raises(ConversionError, match="needs a time"):
            starts_at.convert(date_with_only_an_offset)
    with pytest.raises(ConversionError, match="ISO 8601"):
        starts_at.convert(1765200000)


@pytest.mark.parametrize(
    ("fraction", "suffix", "microsecond", "offset"),
    [
        ("1", "", 100000, None),
        ("123456", "Z", 123456, timedelta(0)),
        ("1234567", "+05:30", 123456, timedelta(hours=5, minutes=30)),
        ("12", "-04:00", 120000, timedelta(hours=-4)),
    ],
)
def test_datetime_fractional_seconds(fraction, suffix, microsecond, offset):
    value = convert_value(f"2026-12-08T14:30:15.{fraction}{suffix}", "datetime", "starts_at")
    assert value.replace(tzinfo=None) == datetime(2026, 12, 8, 14, 30, 15, microsecond)
    assert value.utcoffset() == offset


def test_decimal_and_uuid_parameters():
    def charge(amount: Decimal, order_id: UUID) -> str:
        return f"{amount} {order_id}"

    params = {param.name: param for param in build_spec(charge).params}

    assert params["amount"].kind == "decimal"
    assert params["order_id"].kind == "uuid"
    assert params["amount"].convert("19.99") == Decimal("19.99")
    assert params["amount"].convert(0.1) == Decimal("0.1")

    order_id = UUID("12345678-1234-5678-1234-567812345678")
    assert params["order_id"].convert(str(order_id)) == order_id

    with pytest.raises(ConversionError, match="amount"):
        params["amount"].convert("lots")
    with pytest.raises(ConversionError, match="amount"):
        params["amount"].convert("NaN")
    with pytest.raises(ConversionError, match="amount"):
        params["amount"].convert("Infinity")
    with pytest.raises(ConversionError, match="order_id"):
        params["order_id"].convert("not-a-uuid")
    with pytest.raises(ConversionError, match="order_id"):
        params["order_id"].convert(123)


def test_help_text_comes_from_google_and_numpy_docstrings():
    def google(width, height):
        pass

    google.__doc__ = (
        "Resize an image.\n\n"
        "Keeps the aspect ratio.\n\n"
        "Args:\n"
        "    width (int): Target width\n"
        "        in pixels.\n"
        "    height: Target height.\n\n"
        "Returns:\n"
        "    The new image path.\n"
    )

    def numpy(width):
        pass

    numpy.__doc__ = "Resize.\n\nParameters\n----------\nwidth : int\n    Target width.\n"

    spec = build_spec(google)
    assert spec.summary == "Resize an image."
    assert spec.description == "Resize an image.\n\nKeeps the aspect ratio."
    assert [param.help for param in spec.params] == ["Target width in pixels.", "Target height."]
    assert build_spec(numpy).params[0].help == "Target width."


def test_examples_are_preserved_from_google_and_numpy_docstrings():
    def google(value: str):
        """Process a value.

        Example:
            result = process("hello")
            print(result)
        """

    def numpy(value: str):
        """Process a value.

        Examples
        --------
            result = process("hello")
            print(result)
            ---
        """

    google_expected = 'result = process("hello")\nprint(result)'
    numpy_expected = f"{google_expected}\n---"
    assert build_spec(google).examples == google_expected
    assert build_spec(numpy).examples == numpy_expected


def test_functions_without_examples_keep_empty_examples_and_existing_help():
    def plain(value: str):
        """Process a value.

        Args:
            value: Input text.
        """

    spec = build_spec(plain)
    assert spec.examples == ""
    assert spec.params[0].help == "Input text."


def test_unsupported_signatures_fail_early_with_a_clear_message():
    def star_kwargs(**values: int):
        pass

    def unknown_type(value: slice):
        pass

    with pytest.raises(UnsupportedTypeError, match="named parameters"):
        build_spec(star_kwargs)
    with pytest.raises(UnsupportedTypeError, match="value"):
        build_spec(unknown_type)


def test_tuples_and_sets_work_like_lists_and_keep_their_type():
    def tag(names: set[str], sizes: tuple[int, ...] = (1,), codes: frozenset[float] | None = None):
        pass

    names, sizes, codes = build_spec(tag).params
    assert [param.kind for param in (names, sizes, codes)] == ["list", "list", "list"]
    assert names.convert(["a", "b", "a"]) == {"a", "b"}
    assert sizes.convert(["3", "4"]) == (3, 4)
    assert codes.convert([1.5]) == frozenset({1.5})

    def fixed(point: tuple[int, str]):
        pass

    (point,) = build_spec(fixed).params
    assert point.kind == "tuple" and [field.kind for field in point.fields] == ["int", "str"]
    assert point.convert(["3", "4"]) == (3, "4")
    with pytest.raises(ConversionError, match="expected 2 values, got 3"):
        point.convert(["1", "2", "3"])


def test_dataclass_parameters_become_one_input_per_field():
    from dataclasses import dataclass, field

    @dataclass
    class Size:
        width: Annotated[int, "Width in pixels."]
        height: int = 600
        tags: list[str] = field(default_factory=list)

    def resize(size: Size, margin: Size = Size(10, 20)):
        pass

    size, margin = build_spec(resize).params
    assert size.kind == "model" and [f.name for f in size.fields] == ["width", "height", "tags"]
    assert size.fields[0].help == "Width in pixels." and size.fields[0].required
    assert [f.default for f in margin.fields] == [10, 20, []]

    built = size.convert({"width": "800", "tags": ["a"]})
    assert built == Size(800, 600, ["a"])
    assert size.convert({"width": 1}).tags is not size.convert({"width": 1}).tags
    assert margin.convert({"height": 5}) == Size(10, 5)
    with pytest.raises(ConversionError, match=r"size\.width: this field is required"):
        size.convert({"height": 1})
    with pytest.raises(ConversionError, match=r"size\.width"):
        size.convert({"width": "wide"})

    @dataclass
    class Box:
        size: Size

    def nested(box: Box):
        pass

    def clash(size: Size, size_width: int):
        pass

    (box,) = build_spec(nested).params
    assert box.convert({"size": {"width": 1}}) == Box(Size(1))
    with pytest.raises(ConversionError, match=r"box\.size\.width: 'wide' is not a whole number"):
        box.convert({"size": {"width": "wide"}})
    with pytest.raises(UnsupportedTypeError, match="--size-width"):
        build_spec(clash)


def test_a_progress_parameter_is_filled_in_and_never_an_input():
    from anyface import Progress

    seen = []

    def crunch(count: int, progress: Progress) -> int:
        for done in range(1, count + 1):
            progress(done, count, f"step {done}")
        return count

    spec = build_spec(crunch)
    assert [param.name for param in spec.params] == ["count"] and spec.progress_param == "progress"
    assert spec.call({"count": 2}, Progress(lambda *update: seen.append(update))) == 2
    assert seen == [(1, 2, "step 1"), (2, 2, "step 2")]
    assert spec.call({"count": 1}) == 1

    def positional(value: int, factor: int = 2, /, *more: int, offset: int = 0):
        return value * factor + sum(more) + offset

    spec = build_spec(positional)
    assert spec.call({"value": 3}) == 6
    assert spec.call({"value": 3, "more": (1, 2), "offset": 10}) == 19


def test_async_functions_are_awaited():
    async def double(number: int) -> int:
        return number * 2

    assert build_spec(double).call({"number": 21}) == 42


def test_help_text_comes_from_field_description_and_doc():
    pydantic = pytest.importorskip("pydantic")
    typing_extensions = pytest.importorskip("typing_extensions")

    def resize(
        width: Annotated[int, pydantic.Field(description="Width in pixels.")],
        quality: Annotated[int, typing_extensions.Doc("JPEG quality from 1 to 100.")] = 85,
    ):
        pass

    assert [param.help for param in build_spec(resize).params] == [
        "Width in pixels.",
        "JPEG quality from 1 to 100.",
    ]


def test_a_plain_string_wins_over_other_help_text():
    class Described:
        description = "From the object."

    class Documented:
        documentation = "From the documentation."

    def resize(
        width: Annotated[int, Described(), "From the string."],
        height: Annotated[int, Documented(), "Also the string."],
        depth: Annotated[int, Described()],
        colors: Annotated[int, Documented()],
    ):
        pass

    assert [param.help for param in build_spec(resize).params] == [
        "From the string.",
        "Also the string.",
        "From the object.",
        "From the documentation.",
    ]


def test_lists_of_choices_and_dates():
    def tag(
        labels: list[Literal["bug", "docs", "feature"]],
        colors: list[Color] = (Color.red,),
        days: list[date] = (),
        stamps: list[datetime] = (),
    ):
        pass

    params = {param.name: param for param in build_spec(tag).params}
    assert (params["labels"].item_kind, params["labels"].choice_labels) == ("choice", ["bug", "docs", "feature"])
    assert (params["colors"].item_kind, params["colors"].choice_labels) == ("choice", ["red", "blue"])
    assert (params["days"].item_kind, params["stamps"].item_kind) == ("date", "datetime")
    assert params["labels"].convert(["bug", "docs"]) == ["bug", "docs"]
    assert params["colors"].convert(["blue", Color.red]) == [Color.blue, Color.red]
    assert params["days"].convert(["2026-12-08"]) == [date(2026, 12, 8)]
    assert params["stamps"].convert(["2026-12-08T14:30Z"]) == [datetime(2026, 12, 8, 14, 30, tzinfo=timezone.utc)]
    with pytest.raises(ConversionError, match="labels: 'nope' is not one of: bug, docs, feature"):
        params["labels"].convert(["nope"])
    with pytest.raises(ConversionError, match="days"):
        params["days"].convert(["2026-12-08T14:30"])


def test_a_default_outside_its_limits_warns_once_and_still_registers():
    from anyface import Limits

    def resize(quality: Annotated[int, Limits(ge=5)] = 1) -> int:
        return quality

    def shout(word: Annotated[str, Limits(min_length=3)] = "no") -> str:
        return word

    with pytest.warns(UserWarning, match=r"resize\(\): the default of 'quality' \(1\) must be at least 5") as seen:
        assert build_spec(resize).params[0].default == 1
    assert len(seen) == 1
    with pytest.warns(UserWarning, match=r"'word' \('no'\) must have at least 3 characters"):
        build_spec(shout)


def test_defaults_inside_limits_or_none_do_not_warn(recwarn):
    from anyface import Limits

    def fine(
        a: Annotated[int, Limits(ge=5)] = 5,
        b: Annotated[int, Limits(ge=5)] | None = None,
        c: Annotated[int, Limits(ge=5)] = 9,
    ):
        pass

    build_spec(fine)
    assert not recwarn.list


def test_a_default_that_is_not_a_choice_warns_and_still_registers():
    class Color(Enum):
        red = 1
        blue = 2

    def paint(color: Literal["red", "blue"] = "green", shade: Color = Color.red, other: Color = "blue"):
        pass

    with pytest.warns(UserWarning, match=r"paint\(\): the default of 'color' \('green'\) is not one of red, blue"):
        build_spec(paint)

    def bad_enum(color: Color = "green"):
        pass

    with pytest.warns(UserWarning, match="'color'"):
        build_spec(bad_enum)


def test_wrong_default_type_emits_warning():
    def repeat(times: int = "three") -> int:  # type: ignore[assignment]
        return times  # type: ignore[return-value]

    with pytest.warns(UserWarning, match="times.*'three'"):
        build_spec(repeat)

    def ok_none(times: int | None = None) -> int | None:
        return times

    build_spec(ok_none)


def test_help_combines_limit_and_default_in_one_brackets():
    both = Param("n", "float", float, default=0.2, limits=Limits(ge=0.1, le=0.5))
    assert describe(both) == "(0.1 to 0.5, default: 0.2)"

    only_limit = Param("n", "float", float, limits=Limits(ge=0.1, le=0.5))
    assert describe(only_limit) == "(0.1 to 0.5)"

    only_default = Param("n", "float", float, default=0.2)
    assert describe(only_default) == "(default: 0.2)"

    neither = Param("n", "float", float)
    assert describe(neither) is None


def test_float_overflow_raises_too_large():
    assert to_float("3.14") == 3.14
    assert math.isinf(to_float("inf"))
    assert math.isinf(to_float("-inf"))
    with pytest.raises(ValueError, match="is too large"):
        to_float("1e400")
    with pytest.raises(ValueError, match="is too large"):
        to_float("-1e400")
    with pytest.raises(ValueError, match="is too large"):
        read_json('{"x": 1e999}')


def test_choice_case_insensitive_enum_literal_and_ambiguous():
    class Mood(Enum):
        HAPPY_DAY = "happy"
        SAD = "sad"

    assert pick_choice("Sad", list(Mood)) is Mood.SAD
    assert pick_choice("happy_day", list(Mood)) is Mood.HAPPY_DAY
    assert pick_choice("Fast", ("fast", "slow")) == "fast"
    assert pick_choice("a", ("a", "A")) == "a"
    assert pick_choice("A", ("a", "A")) == "A"
    with pytest.raises(ValueError, match="is not one of"):
        pick_choice("Ab", ("ab", "AB"))


def test_union_choice_or_str_preserves_user_text_case():
    def fn(mode: Literal["auto"] | str = "auto") -> str:
        return mode

    param = build_spec(fn).params[0]
    assert param.convert("auto") == "auto"
    assert param.convert("Auto") == "Auto"


def test_duplicate_dict_key_raises_error():
    def fn(prices: dict[str, int], counts: dict[int, str]):
        return prices, counts

    params = {p.name: p for p in build_spec(fn).params}
    with pytest.raises(ConversionError, match="apple"):
        params["prices"].convert(["apple=1", "apple=2"])
    with pytest.raises(ConversionError, match="apple"):
        params["prices"].convert("apple=1\napple=2")
    with pytest.raises(ConversionError, match="1"):
        params["counts"].convert(["1=a", "1=b"])


def test_trailing_underscore_option_drops_dash_and_keeps_legacy_alias():
    from anyface.cli import build_parser
    from anyface.spec import legacy_option_name, option_name

    def book(seat: int, class_: str = "economy"):
        return seat, class_

    spec = build_spec(book)
    param = spec.params[1]
    assert option_name(param) == "--class"
    assert legacy_option_name(param) == "--class-"

    parser = build_parser([spec], "book")
    help_text = parser.format_help()
    assert "--class CLASS" in help_text
    assert "--class-" not in help_text

    assert parser.parse_args(["1", "--class", "business"]).class_ == "business"
    assert parser.parse_args(["1", "--class-", "first"]).class_ == "first"

    def must(from_: str = "", async_: bool = False, id: int = 0, id_: int = 0):
        return from_

    strict = build_parser([build_spec(must)], "must")
    for words in (["--from", "a", "--async"], ["--from-", "a", "--async-"]):
        given = strict.parse_args(words)
        assert (given.from_, given.async_) == ("a", True)
    for words in (["--no-async"], ["--no-async-"]):
        assert strict.parse_args(["--from", "a", *words]).async_ is False
    assert strict.parse_args(["--from", "a", "--id", "1", "--id-", "2"]).id_ == "2"

    def conflict(from_: str, from__: str):
        return from_, from__

    assert [option_name(p) for p in build_spec(conflict).params] == ["--from", "--from--"]

    def distinct(class_: str, klass: str):
        return class_, klass

    assert [option_name(p) for p in build_spec(distinct).params] == ["--class", "--klass"]
