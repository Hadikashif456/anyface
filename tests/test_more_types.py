import collections
import json
import sys
import zoneinfo
from collections import Counter, OrderedDict, defaultdict, deque
from datetime import timedelta, timezone
from fractions import Fraction
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import pytest
from web_helpers import post_form

from anyface import App, UnsupportedTypeError, register_type
from anyface.output import to_jsonable
from anyface.registry import CUSTOM_TYPES
from anyface.schema import input_schema
from anyface.spec import build_spec
from anyface.web import WebApp

INDIA = timezone(timedelta(hours=5, minutes=30))
GOOD = [
    (Fraction, "3/4", Fraction(3, 4), "3/4"),
    (Fraction, "-0.75", Fraction(-3, 4), "-3/4"),
    (complex, "3+4j", 3 + 4j, "(3+4j)"),
    (complex, "-1+2j", -1 + 2j, "(-1+2j)"),
    (timezone, "+05:30", INDIA, "UTC+05:30"),
    (timezone, "UTC+05:30", INDIA, "UTC+05:30"),
    (timezone, "-0330", timezone(-timedelta(hours=3, minutes=30)), "UTC-03:30"),
    (timezone, "Z", timezone.utc, "UTC"),
    (IPv4Address, "192.0.2.1", IPv4Address("192.0.2.1"), "192.0.2.1"),
    (IPv6Address, "2001:db8::1", IPv6Address("2001:db8::1"), "2001:db8::1"),
    (IPv4Network, "192.0.2.0/24", IPv4Network("192.0.2.0/24"), "192.0.2.0/24"),
    (IPv6Network, "2001:db8::/32", IPv6Network("2001:db8::/32"), "2001:db8::/32"),
]
BAD = [
    (Fraction, "three", "not a fraction such as 3/4"),
    (Fraction, "1/0", "a zero below the line"),
    (Fraction, "1e999999999", "too large or too small"),
    (Fraction, "1e-999999999999999999999", "too large or too small"),
    (Fraction, "1e9_9_9_9_9_9_9_9_9", "too large or too small"),
    (Fraction, "1e٩٩٩٩٩٩٩٩٩", "too large or too small"),
    (complex, "3+j4x", "not a complex number such as 3+4j"),
    (timezone, "India", "not a timezone offset such as +05:30"),
    (timezone, "+24:00", "not a timezone offset such as +05:30"),
    (IPv4Address, "192.0.2.256", "not an IPv4 address such as 192.0.2.1"),
    (IPv6Address, "192.0.2.1", "not an IPv6 address such as 2001:db8::1"),
    (IPv4Network, "192.0.2.1/24", "has host bits set"),
    (IPv6Network, "2001:db8::/129", "not an IPv6 network such as 2001:db8::/32"),
]


class Tool:
    def __init__(self, annotation, **defaults) -> None:
        self.seen = seen = []

        def echo(value):
            seen.append(value)
            return value

        echo.__annotations__ = {"value": annotation}
        echo.__defaults__ = tuple(defaults.values()) or None
        self.app = App()
        self.app(echo)
        self.spec = self.app.specs["echo"]

    def cli(self, *words):
        self.app.run(list(words), prog="tool")
        return self.seen.pop()

    def web(self, text):
        web = WebApp([self.spec], "Tool")
        try:
            page = post_form(web, "/run/echo", "application/x-www-form-urlencoded", urlencode({"value": text}).encode())
            return self.seen.pop() if self.seen else page.body.decode()
        finally:
            web.close()

    def api(self, value):
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient

        from anyface.rest import create_api

        client = TestClient(create_api([self.spec], "Tool"), base_url="http://localhost")
        response = client.post("/echo", json={"value": value})
        return self.seen.pop() if self.seen else response.text

    def mcp(self, value):
        pytest.importorskip("mcp")
        import asyncio

        from anyface.mcp_server import create_mcp

        try:
            asyncio.run(create_mcp([self.spec], "Tool").call_tool("echo", {"value": value}))
        except Exception as error:
            return str(error)
        return self.seen.pop()


@pytest.mark.parametrize(("annotation", "text", "expected", "written"), GOOD)
@pytest.mark.parametrize("interface", ["cli", "web", "api", "mcp"])
def test_every_interface_reads_the_type_from_text(interface, annotation, text, expected, written):
    got = getattr(Tool(annotation), interface)(text)
    assert type(got) is annotation and got == expected
    assert to_jsonable(got) == written
    assert Tool(annotation).web(written) == expected


@pytest.mark.parametrize(("annotation", "text", "problem"), BAD)
@pytest.mark.parametrize("interface", ["cli", "web", "api", "mcp"])
def test_every_interface_explains_wrong_text(interface, annotation, text, problem, capsys):
    if interface == "cli":
        with pytest.raises(SystemExit) as stopped:
            Tool(annotation).cli(text)
        assert stopped.value.code == 2
        assert problem in capsys.readouterr().err
    else:
        assert problem in getattr(Tool(annotation), interface)(text)


@pytest.mark.skipif(not zoneinfo.available_timezones(), reason="no time zone data")
@pytest.mark.parametrize("interface", ["cli", "web", "api", "mcp"])
def test_every_interface_reads_a_time_zone_by_name(interface):
    got = getattr(Tool(ZoneInfo), interface)("Asia/Kolkata")
    assert got is ZoneInfo("Asia/Kolkata") and to_jsonable(got) == "Asia/Kolkata"


@pytest.mark.parametrize("name", ["Asia/Nowhere", "../etc/passwd", "/etc/passwd", "Asia", "a\0b"])
def test_a_wrong_time_zone_is_refused(name, monkeypatch):
    monkeypatch.setattr(zoneinfo, "available_timezones", lambda: {"Asia/Kolkata"})
    assert "is not a time zone such as Asia/Kolkata" in Tool(ZoneInfo).web(name)


def test_missing_time_zone_data_is_named_as_the_reason(monkeypatch):
    monkeypatch.setattr(zoneinfo, "available_timezones", set)
    assert "pip install tzdata" in Tool(ZoneInfo).web("Asia/Nowhere")


@pytest.mark.parametrize(
    ("annotation", "words", "text", "value", "expected"),
    [
        (deque[int], ["1", "2"], "1\n2", [1, 2], deque([1, 2])),
        (OrderedDict[str, int], ["--value", "a=1", "b=2"], "a=1\nb=2", {"a": 1, "b": 2}, OrderedDict(a=1, b=2)),
        (defaultdict[str, int], ["--value", "a=1"], "a=1", {"a": 1}, defaultdict(int, a=1)),
        (Counter[str], ["--value", "a=1", "b=2"], "a=1\nb=2", {"a": 1, "b": 2}, Counter(a=1, b=2)),
        (Counter, ["--value", "a=1"], "a=1", {"a": 1}, Counter(a=1)),
    ],
)
def test_collections_arrive_as_the_type_that_was_asked_for(annotation, words, text, value, expected):
    for got in (
        Tool(annotation).cli(*words),
        Tool(annotation).web(text),
        Tool(annotation).api(value),
        Tool(annotation).mcp(value),
    ):
        assert type(got) is type(expected) and got == expected


def test_items_of_the_collections_are_checked():
    assert "is not a whole number" in Tool(deque[int]).web("1\ntwo")
    assert "is not a whole number" in Tool(Counter[str]).web("a=many")


def test_a_defaultdict_starts_missing_keys_from_its_value_type():
    assert Tool(defaultdict[str, int]).web("a=1")["b"] == 0
    assert Tool(defaultdict[str, list[int]]).web('{"a": [1]}')["b"] == []


@pytest.mark.parametrize("annotation", [defaultdict, defaultdict[str, timezone], defaultdict[str, int | None]])
def test_a_defaultdict_without_a_usable_default_names_the_parameter(annotation):
    with pytest.raises(UnsupportedTypeError, match="Parameter 'value': a defaultdict"):
        Tool(annotation)


def test_a_bytearray_takes_what_bytes_takes(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"abc")
    body = b'--x\r\nContent-Disposition: form-data; name="value"; filename="a.bin"\r\n\r\nabc\r\n--x--\r\n'
    tool = Tool(bytearray)
    web = WebApp([tool.spec], "Tool")
    try:
        post_form(web, "/run/echo", "multipart/form-data; boundary=x", body)
    finally:
        web.close()
    for got in (
        tool.seen.pop(),
        Tool(bytearray).cli(str(path)),
        Tool(bytearray).api("YWJj"),
        Tool(bytearray).mcp("YWJj"),
    ):
        assert type(got) is bytearray and got == b"abc"
    assert Tool(list[bytearray]).api(["YWJj"]) == [bytearray(b"abc")]


def test_defaults_are_shown_and_can_be_sent_back(capsys):
    def tool(
        share: Fraction = Fraction(3, 4),
        offset: timezone = INDIA,
        host: IPv4Address = IPv4Address("192.0.2.1"),
        last: deque[int] = deque([1, 2]),  # noqa: B006
        counts: Counter[str] = Counter(a=1),  # noqa: B006
    ):
        return [share, offset, host, last, counts]

    app = App()
    app(tool)
    with pytest.raises(SystemExit):
        app.run(["--help"], prog="tool")
    text = " ".join(capsys.readouterr().out.split())
    for shown in (
        "(default: 3/4)",
        "(default: UTC+05:30)",
        "(default: 192.0.2.1)",
        "(default: 1, 2)",
        "(default: a=1)",
    ):
        assert shown in text

    web = WebApp([app.specs["tool"]], "Tool")
    try:
        page = web.handle_get("/run/tool").body.decode()
        assert 'value="3/4"' in page and 'value="UTC+05:30"' in page and ">1\n2</textarea>" in page
        fields = {"share": "3/4", "offset": "UTC+05:30", "host": "192.0.2.1", "last": "1\n2", "counts": "a=1"}
        post_form(web, "/run/tool", "application/x-www-form-urlencoded", urlencode(fields).encode())
        (job,) = web.jobs.values()
        assert job.run.result == tool()
    finally:
        web.close()

    schema = input_schema(app.specs["tool"])["properties"]
    assert schema["share"]["default"] == "3/4" and schema["host"]["format"] == "ipv4"
    json.dumps(schema)


def test_a_type_somebody_registered_wins(monkeypatch):
    monkeypatch.setattr("anyface.registry.CUSTOM_TYPES", CUSTOM_TYPES)
    try:
        register_type(IPv4Address, parse=lambda text: IPv4Address(f"192.0.2.{text}"), format=lambda ip: f"<{ip}>")
        got = Tool(IPv4Address).web("7")
        assert got == IPv4Address("192.0.2.7") and to_jsonable(got) == "<192.0.2.7>"
    finally:
        CUSTOM_TYPES.pop(IPv4Address, None)


def test_a_negative_value_is_not_read_as_an_option():
    app = App()

    @app
    def move(by: str, twice: bool = False):
        return by, twice

    assert app.run(["-3/4", "--twice"], prog="tool") == ("-3/4", True)
    with pytest.raises(SystemExit):
        app.run(["-x"], prog="tool")


def test_anyface_does_not_import_what_only_these_types_need():
    import subprocess

    code = (
        "import sys, pathlib, typing, uuid; before = set(sys.modules); import anyface; "
        "print(sorted({'ipaddress', 'zoneinfo', 'fractions'} & (set(sys.modules) - before)))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]"


def test_result_hints_of_these_types_do_not_stop_a_function():
    def count(text: str) -> collections.Counter[str]:
        return Counter(text)

    def groups(text: str) -> defaultdict:
        return defaultdict(None, a=text)

    assert build_spec(count).returns.kind == "dict"
    assert build_spec(groups).call({"text": "x"}, None) == {"a": "x"}
