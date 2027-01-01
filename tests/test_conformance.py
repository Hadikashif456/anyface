import asyncio
import base64
import io
import json
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal
from urllib.parse import quote, urlencode

import pytest
from web_helpers import post_form

from anyface import App, Limits
from anyface.output import to_json, to_jsonable
from anyface.web import WebApp

pytest.importorskip("fastapi")
pytest.importorskip("mcp")

BLOCKED = "refused"


class Color(Enum):
    red = 1
    blue = 2


@dataclass
class Size:
    width: Annotated[int, Limits(ge=1)]
    height: int = 600


@dataclass
class Thumbnail:
    size: Size
    label: str = "small"


class Everywhere:
    def __init__(self, func) -> None:
        self.seen = []
        self.app = App()
        self.app(func)
        self.spec = next(iter(self.app.specs.values()))
        self.name = self.spec.name

    def cli(self, words: list[str], capsys):
        try:
            result = self.app.run(words, prog="tool")
        except SystemExit:
            return BLOCKED
        finally:
            capsys.readouterr()
        return to_jsonable(result)

    def web(self, fields: list[tuple[str, str]]):
        with closing(WebApp([self.spec], "Tool")) as web:
            body = urlencode(fields).encode()
            page = post_form(web, f"/run/{quote(self.name)}", "application/x-www-form-urlencoded", body)
            if b'class="field-error"' in page.body:
                return BLOCKED
            (job,) = web.jobs.values()
            assert job.run.state == "done", job.run.error
            return to_jsonable(job.run.result)

    def api(self, arguments: dict):
        from fastapi.testclient import TestClient

        from anyface.rest import create_api

        client = TestClient(create_api([self.spec], "Tool"), base_url="http://localhost")
        response = client.post(f"/{self.name}", json=arguments)
        return BLOCKED if response.status_code == 422 else response.json()["result"]

    def mcp(self, arguments: dict):
        from anyface.mcp_server import create_mcp

        server = create_mcp([self.spec], "Tool")
        try:
            result = asyncio.run(server.call_tool(self.name, arguments))
        except Exception as error:
            assert type(error).__name__ == "ToolError"
            return BLOCKED
        content = getattr(result, "content", None) or result[0]
        text = content[0].text
        try:
            return json.loads(text)
        except ValueError:
            return text


def echo_number(value: Annotated[int, Limits(ge=1, le=10)], twice: bool = False) -> int:
    return value * 2 if twice else value


def echo_choice(color: Color, mode: Literal["fast", "best"] = "fast") -> list:
    return [color.name, mode]


def echo_model(thumb: Thumbnail) -> Thumbnail:
    return thumb


def echo_lists(names: list[str], scores: list[int]) -> dict:
    return {"names": names, "scores": scores}


def echo_moment(day: date, length: timedelta = timedelta(minutes=5), price: Decimal = Decimal("1.50")) -> list:
    return [day, length, price]


def echo_range(rows: range = range(1, 4)) -> list:
    return [type(rows).__name__, rows.start, rows.stop, rows.step]


def echo_pairs(counts: dict[str, int], corner: tuple[int, int] = (1, 2)) -> dict:
    return {"counts": counts, "corner": corner}


def report_file() -> io.BytesIO:
    report = io.BytesIO(b"%PDF-1.4 contents")
    report.seek(5)
    return report


def report_text() -> io.StringIO:
    report = io.StringIO("hello\nworld")
    report.seek(5)
    return report


def echo_unusual_names(
    x: int = 1,
    _id: str = "a",
    class_: str = "c",
    maxWidth: int = 2,
    größe: str = "g",
    名前: str = "n",
) -> dict:
    return {
        "x": x,
        "_id": _id,
        "class_": class_,
        "maxWidth": maxWidth,
        "größe": größe,
        "名前": 名前,
    }


def _rename(func, name: str):
    clone = type(func)(func.__code__, func.__globals__, name, func.__defaults__, func.__closure__)
    clone.__annotations__ = dict(func.__annotations__)
    return clone


UNUSUAL_NAMES = ("größe", "名前", "class_", "_id", "x", "maxWidth")
UNUSUAL_WORDS = [
    "--x",
    "1",
    "---id",
    "b",
    "--class-",
    "d",
    "--maxWidth",
    "3",
    "--größe",
    "g2",
    "--名前",
    "n2",
]
UNUSUAL_FIELDS = [
    ("x", "1"),
    ("_id", "b"),
    ("class_", "d"),
    ("maxWidth", "3"),
    ("größe", "g2"),
    ("名前", "n2"),
]
UNUSUAL_ARGS = {
    "x": 1,
    "_id": "b",
    "class_": "d",
    "maxWidth": 3,
    "größe": "g2",
    "名前": "n2",
}


CASES = [
    (echo_number, ["5"], [("value", "5")], {"value": 5}, 5),
    (echo_number, ["5", "--twice"], [("value", "5"), ("twice", "on")], {"value": 5, "twice": True}, 10),
    (echo_number, ["11"], [("value", "11")], {"value": 11}, BLOCKED),
    (echo_number, ["five"], [("value", "five")], {"value": "five"}, BLOCKED),
    (echo_number, ["1.5"], [("value", "1.5")], {"value": 1.5}, BLOCKED),
    (echo_number, [], [], {}, BLOCKED),
    (echo_choice, ["blue"], [("color", "blue"), ("mode", "fast")], {"color": "blue"}, ["blue", "fast"]),
    (echo_choice, ["green"], [("color", "green"), ("mode", "fast")], {"color": "green"}, BLOCKED),
    (
        echo_model,
        ["--thumb-size-width", "3"],
        [("thumb.size.width", "3")],
        {"thumb": {"size": {"width": 3}}},
        {"size": {"width": 3, "height": 600}, "label": "small"},
    ),
    (
        echo_model,
        ["--thumb-size-width", "0"],
        [("thumb.size.width", "0")],
        {"thumb": {"size": {"width": 0}}},
        BLOCKED,
    ),
    (
        echo_lists,
        ["a", "b", "--scores", "1", "2"],
        [("names", "a\nb"), ("scores", "1\n2")],
        {"names": ["a", "b"], "scores": [1, 2]},
        {"names": ["a", "b"], "scores": [1, 2]},
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "PT1H"],
        [("day", "2026-12-28"), ("length", "PT1H"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "PT1H"},
        ["2026-12-28", "PT1H", "1.50"],
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "1h 30m"],
        [("day", "2026-12-28"), ("length", "1h 30m"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "90 min"},
        ["2026-12-28", "PT1H30M", "1.50"],
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "2h"],
        [("day", "2026-12-28"), ("length", "2h"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "2 hours"},
        ["2026-12-28", "PT2H", "1.50"],
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "2 fortnights"],
        [("day", "2026-12-28"), ("length", "2 fortnights"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "2 fortnights"},
        BLOCKED,
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "1 day"],
        [("day", "2026-12-28"), ("length", "1 day"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "1 day"},
        ["2026-12-28", "P1D", "1.50"],
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "1h30m"],
        [("day", "2026-12-28"), ("length", "1h30m"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "1 Hour, 30 Min"},
        ["2026-12-28", "PT1H30M", "1.50"],
    ),
    (
        echo_moment,
        ["2026-12-28", "--length", "5 ſ"],
        [("day", "2026-12-28"), ("length", "5 ſ"), ("price", "1.50")],
        {"day": "2026-12-28", "length": "1 day" + " " * 100000 + "x"},
        BLOCKED,
    ),
    (echo_range, ["--rows", "1:10"], [("rows", "1:10")], {"rows": "1:10"}, ["range", 1, 10, 1]),
    (echo_range, ["--rows", "1:10:2"], [("rows", "1:10:2")], {"rows": "1:10:2"}, ["range", 1, 10, 2]),
    (echo_range, ["--rows=-5:5"], [("rows", "-5:5")], {"rows": "-5:5"}, ["range", -5, 5, 1]),
    (echo_range, [], [("rows", "1:4")], {}, ["range", 1, 4, 1]),
    (echo_range, ["--rows", "1:10:0"], [("rows", "1:10:0")], {"rows": "1:10:0"}, BLOCKED),
    (echo_range, ["--rows", "5"], [("rows", "5")], {"rows": 5}, BLOCKED),
    (echo_moment, ["28/12/2026"], [("day", "28/12/2026")], {"day": "28/12/2026"}, BLOCKED),
    (
        echo_pairs,
        ["--counts", "a=1", "--corner", "3", "4"],
        [("counts", "a=1"), ("corner.1", "3"), ("corner.2", "4")],
        {"counts": {"a": 1}, "corner": [3, 4]},
        {"counts": {"a": 1}, "corner": [3, 4]},
    ),
    (report_file, [], [], {}, base64.b64encode(b"%PDF-1.4 contents").decode("ascii")),
    (report_text, [], [], {}, "hello\nworld"),
    *[
        (_rename(echo_unusual_names, name), UNUSUAL_WORDS, UNUSUAL_FIELDS, UNUSUAL_ARGS, UNUSUAL_ARGS)
        for name in UNUSUAL_NAMES
    ],
]


@pytest.mark.parametrize(("func", "words", "fields", "arguments", "expected"), CASES)
def test_every_interface_accepts_refuses_and_returns_the_same(func, words, fields, arguments, expected, capsys):
    tool = Everywhere(func)
    outcomes = {
        "cli": tool.cli(words, capsys),
        "web": tool.web(fields),
        "api": tool.api(arguments),
        "mcp": tool.mcp(arguments),
    }
    assert outcomes == dict.fromkeys(outcomes, expected)


def test_command_line_help_names_every_input(capsys):
    app = App()

    @app
    def tool(
        mode: Literal["a", "b"],
        pair: tuple[int, str],
        lines: list[Size],
        thumb: Thumbnail,
        ratio: Annotated[float, "Take 50% of it."] = 0.5,
        name: str = "",
    ):
        pass

    with pytest.raises(SystemExit) as stopped:
        app.run(["--help"], prog="tool")
    text = " ".join(capsys.readouterr().out.split())
    assert stopped.value.code == 0
    assert "{a,b} pair pair lines [lines ...]" in text and "--thumb-size-width WIDTH" in text
    assert "lines (format: JSON)" in text and "Take 50% of it. (default: 0.5)" in text
    assert "(default: )" not in text


def test_functions_stay_out_of_interfaces_they_do_not_name():
    app = App()

    @app(interfaces="cli")
    def private():
        pass

    @app(interfaces=["web", "api"], name="public_name", description="Shown everywhere.")
    def shared():
        pass

    assert [spec.name for spec in app.specs_for("cli")] == ["private"]
    assert [spec.name for spec in app.specs_for("api")] == ["public_name"]
    with pytest.raises(SystemExit, match="'mcp'"):
        app.specs_for("mcp")
    with pytest.raises(ValueError, match="interfaces must name"):
        app(interfaces=["gui"])(shared)


def test_results_of_scientific_types_are_written_as_plain_json():
    numpy = pytest.importorskip("numpy")
    pandas = pytest.importorskip("pandas")
    assert json.loads(to_json(numpy.array([[1, 2], [3, 4]]))) == [[1, 2], [3, 4]]
    assert json.loads(to_json({"n": numpy.int64(3), "bad": float("nan")})) == {"n": 3, "bad": None}
    assert json.loads(to_json(pandas.DataFrame({"a": [1, 2]}))) == [{"a": 1}, {"a": 2}]


def test_a_result_that_contains_itself_is_a_clear_error():
    loop = []
    loop.append(loop)
    with pytest.raises(ValueError, match="contains itself"):
        to_json(loop)


def test_a_very_deep_result_is_a_clear_error_in_every_interface(tmp_path, capsys):
    import subprocess
    import sys
    import textwrap
    from html import unescape

    from fastapi.testclient import TestClient

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    def make_deep(depth: int = 2000):
        nested: object = 1
        for _ in range(depth):
            nested = [nested]
        return nested

    with pytest.raises(ValueError, match="nested too deeply"):
        to_json(make_deep())

    app = App()

    @app
    def deep() -> object:
        return make_deep()

    @app
    def stream_deep():
        yield make_deep()

    @app
    def ok() -> str:
        return "still alive"

    with pytest.raises(SystemExit) as cli_exit:
        app.run(["deep"], prog="tool")
    assert "nested too deeply" in str(cli_exit.value)

    with pytest.raises(SystemExit) as stream_exit:
        app.run(["stream-deep"], prog="tool")
    assert stream_exit.value.code == 1
    assert "nested too deeply" in capsys.readouterr().err

    script = tmp_path / "deep_tool.py"
    script.write_text(
        textwrap.dedent(
            """
            from anyface import App

            app = App()


            @app
            def deep() -> object:
                nested = 1
                for _ in range(2000):
                    nested = [nested]
                return nested


            app.run()
            """
        ),
        encoding="utf-8",
    )
    proc = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=30, check=False)
    assert proc.returncode == 1
    assert "nested too deeply" in proc.stderr
    assert "Traceback" not in proc.stderr and "RecursionError" not in proc.stderr

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        bad = post_form(web, "/run/deep", "application/x-www-form-urlencoded", b"").body.decode()
        assert "nested too deeply" in unescape(bad)
        good = post_form(web, "/run/ok", "application/x-www-form-urlencoded", b"").body.decode()
        assert "still alive" in good

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    bad_api = client.post("/deep", json={})
    assert bad_api.status_code == 500
    assert "nested too deeply" in bad_api.json()["detail"]
    good_api = client.post("/ok", json={})
    assert good_api.status_code == 200 and good_api.json() == {"result": "still alive"}

    server = create_mcp(specs, "Tools")
    with pytest.raises(Exception) as mcp_err:
        asyncio.run(server.call_tool("deep", {}))
    assert "nested too deeply" in str(mcp_err.value)
    good_mcp = asyncio.run(server.call_tool("ok", {}))
    assert "still alive" in str(good_mcp)
