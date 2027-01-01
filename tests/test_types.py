import collections.abc
import ipaddress
from dataclasses import dataclass
from datetime import date, time, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple, NewType, Optional, TypedDict

import pytest

from anyface import ConversionError, Input, Limits, UnsupportedTypeError, build_spec, register_type
from anyface.commands import cli_command, curl_command
from anyface.params import COMMAND_LINE, FORM, build_param
from anyface.registry import CUSTOM_TYPES
from anyface.schema import json_schema, property_schema, read_arguments


@dataclass
class Size:
    width: int
    height: int = 600


@dataclass
class Thumbnail:
    size: Size
    quality: int = 85


class Point(NamedTuple):
    x: int
    y: int = 0


class Options(TypedDict, total=False):
    level: int


UserId = NewType("UserId", int)


@pytest.mark.parametrize(
    ("annotation", "given", "expected"),
    [
        (int, 3.0, 3),
        (float, 2, 2.0),
        (bool, False, False),
        (time, "09:30", time(9, 30)),
        (timedelta, "PT1H30M", timedelta(minutes=90)),
        (timedelta, 90, timedelta(seconds=90)),
        (UserId, 7, 7),
        (Any, {"a": [1]}, {"a": [1]}),
        (int | str, 5, 5),
        (int | str, "5", "5"),
        (int | list[int], [1, 2], [1, 2]),
        (list[int | None], [1, None], [1, None]),
        (list[list[int]], [[1], [2, 3]], [[1], [2, 3]]),
        (dict[str, list[int]], {"a": [1]}, {"a": [1]}),
        (dict[int, str], {"1": "one"}, {1: "one"}),
        (tuple[int, str], [1, "a"], (1, "a")),
        (collections.abc.Sequence[int], [1], [1]),
        (collections.abc.Mapping[str, int], {"a": 1}, {"a": 1}),
        (Point, {"x": 1}, Point(1, 0)),
        (Options, {"level": 2}, {"level": 2}),
        (Options, {}, {}),
        (list[Size], [{"width": 1}], [Size(1)]),
        (Thumbnail, {"size": {"width": 1}}, Thumbnail(Size(1))),
        (Literal[1, "1"], "1", "1"),
        (Literal[1, "1"], 1, 1),
        (Optional[Literal["a"]], None, None),  # noqa: UP045
    ],
)
def test_json_values_are_read_into_the_hinted_type(annotation, given, expected):
    result = build_param("x", annotation).read(given)
    assert result == expected and type(result) is type(expected)


@pytest.mark.parametrize(
    ("annotation", "given", "message"),
    [
        (int, 1.9, "x: 1.9 is not a whole number"),
        (int, True, "expected a whole number"),
        (int, None, "a value is required, not null"),
        (str, 5, "x: "),
        (range, 5, "expected a range such as 1:10, got 5"),
        (range, "1:", "'1:' is not a range such as 1:10 or 1:10:2"),
        (range, "1:10:0", "the step of a range can't be 0"),
        (list[int], "1", "expected a list"),
        (list[int], [1, "b"], r"x\[1\]|x: "),
        (dict[str, int], [], "expected an object"),
        (Size, {"width": 1, "depth": 2}, r"x\.depth: there is no such field"),
        (Size, {}, r"x\.width: this field is required"),
        (int | list[int], {"a": 1}, "expected a whole number or a list"),
        (Annotated[int, Limits(ge=1)], 0, "x: must be at least 1"),
        (Annotated[str, Limits(max_length=2)], "abc", "x: must have at most 2 characters"),
        (Annotated[str, Limits(pattern="^a")], "b", "must match the pattern"),
        (Annotated[float, Limits(multiple_of=0.1)], 0.25, "multiple of 0.1"),
        (list[Annotated[int, Limits(gt=0)]], [1, 0], "must be more than 0"),
    ],
)
def test_wrong_json_values_name_the_place_and_the_problem(annotation, given, message):
    with pytest.raises(ConversionError, match=message):
        build_param("x", annotation).read(given)


@pytest.mark.parametrize(
    ("annotation", "text", "expected"),
    [
        (int | str, "5", 5),
        (int | str, "five", "five"),
        (float | None, "2.5", 2.5),
        (bool | None, "no", False),
        (list[list[int]], "[[1], [2]]", [[1], [2]]),
        (Any, "[1, 2]", [1, 2]),
        (Any, "plain", "plain"),
        (Size, '{"width": 3}', Size(3)),
    ],
)
def test_text_is_read_into_the_closest_type(annotation, text, expected):
    result = build_param("x", annotation).parse(text)
    assert result == expected and type(result) is type(expected)


def test_only_the_command_line_opens_a_file_named_for_a_bytes_parameter(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_bytes(b"secret")
    param = build_param("data", bytes)
    assert param.parse(str(secret), COMMAND_LINE) == b"secret"
    assert param.parse(str(secret), FORM) == str(secret).encode()


def test_limits_from_annotated_types_and_pydantic_become_json_schema():
    annotated_types = pytest.importorskip("annotated_types")
    pydantic = pytest.importorskip("pydantic")

    def resize(
        width: Annotated[int, annotated_types.Ge(1), annotated_types.Le(10_000)],
        name: Annotated[str, annotated_types.MaxLen(5)],
        ratio: Annotated[float, pydantic.Field(gt=0, lt=1)],
    ):
        pass

    spec = build_spec(resize)
    schemas = [json_schema(param) for param in spec.params]
    assert schemas == [
        {"type": "integer", "minimum": 1, "maximum": 10_000},
        {"type": "string", "maxLength": 5},
        {"type": "number", "exclusiveMinimum": 0, "exclusiveMaximum": 1},
    ]
    _, errors = read_arguments(spec, {"width": 0, "name": "too long", "ratio": 2})
    assert [str(error).partition(":")[0] for error in errors] == ["width", "name", "ratio"]


def test_registered_types_parse_format_and_describe_themselves():
    def parse(text: str) -> ipaddress.IPv4Address:
        return ipaddress.IPv4Address(text)

    register_type(ipaddress.IPv4Address, parse=parse, schema={"type": "string", "format": "ipv4"})
    try:

        def ping(address: ipaddress.IPv4Address, others: list[ipaddress.IPv4Address] = ()):
            pass

        address, others = build_spec(ping).params
        assert address.convert("10.0.0.1") == ipaddress.IPv4Address("10.0.0.1")
        assert others.convert(["10.0.0.2"]) == [ipaddress.IPv4Address("10.0.0.2")]
        assert json_schema(address) == {"type": "string", "format": "ipv4"}
        with pytest.raises(ConversionError, match="address: "):
            address.convert("10.0.0.999")
    finally:
        CUSTOM_TYPES.pop(ipaddress.IPv4Address)


def test_a_model_that_contains_itself_is_refused():
    def walk(node: "Node"):
        pass

    walk.__annotations__ = {"node": Node}
    with pytest.raises(UnsupportedTypeError, match="contains itself"):
        build_spec(walk)


@dataclass
class Node:
    children: "list[Node]"


def test_unknown_arguments_are_refused():
    def add(first: int, second: int = 0):
        pass

    values, errors = read_arguments(build_spec(add), {"first": 1, "secnd": 2})
    assert values == {"first": 1}
    assert [str(error) for error in errors] == ["secnd: add() has no parameter with this name; did you mean 'second'?"]


def test_an_unresolvable_return_hint_does_not_stop_a_function():
    def tool(day: date) -> "Missing":  # noqa: F821
        pass

    spec = build_spec(tool)
    assert spec.params[0].kind == "date" and spec.returns is None


@pytest.mark.parametrize(
    ("annotation", "given", "names_one"),
    [
        (Path, "a.txt", True),
        (Path | None, None, False),
        (str, "/etc/passwd", False),
        (list[Path], ["a.txt"], True),
        (dict[str, Path], {"a": "b"}, True),
        (dict[str, Path], "a=/etc/passwd", True),
        (dict[str, list[Path]], '{"a": ["b"]}', True),
        (Annotated[int, Input(secret=True)], 3, False),
    ],
)
def test_parameters_know_when_a_value_names_a_file(annotation, given, names_one):
    assert build_param("x", annotation).names_a_path(given) is names_one


def test_a_range_default_is_shown_as_it_is_typed_and_says_the_end_is_left_out():
    def read_rows(rows: Annotated[range, "Rows to read."] = range(1, 10, 2)) -> range:
        return rows

    spec = build_spec(read_rows)
    schema = property_schema(spec.params[0])
    assert schema["default"] == "1:10:2"
    assert schema["description"].startswith("Rows to read.") and "END is not included" in schema["description"]
    assert json_schema(spec.returns, output=True) == {"type": "array", "items": {"type": "integer"}}
    assert cli_command(["tool"], spec, {"rows": range(-5, 5)}, subcommand=False) == "tool --rows=-5:5"


def test_a_very_long_range_is_written_as_text_in_commands_and_defaults():
    def read_rows(rows: range, parts: list[range] = [range(1, 4)], by_name: dict[str, range] | None = None) -> int:  # noqa: B006
        return rows.stop

    spec = build_spec(read_rows)
    long = range(0, 10**15)
    values = {"rows": long, "parts": [long], "by_name": {"all": long}}
    command = curl_command("http://localhost:8000", spec, values)
    assert (
        '{"rows": "0:1000000000000000", "parts": ["0:1000000000000000"], "by_name": {"all": "0:1000000000000000"}}'
        in command
    )
    assert "0:1000000000000000" in str(cli_command(["tool"], spec, {"rows": long}, subcommand=False))
    assert property_schema(spec.params[1])["default"] == ["1:4"]
