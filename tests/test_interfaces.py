import asyncio
import csv
import io
import re
import sys
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum
from html import escape, unescape
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode

import pytest
from web_helpers import post_form

from anyface import App, Limits, register_type
from anyface.convert import closest_name
from anyface.forms import FormState, render_inputs, title_case
from anyface.output import to_text
from anyface.results import file_block, output_block, result_parts, table_block, table_csv, text_block
from anyface.web import WebApp


class Case(Enum):
    upper = "upper"
    lower = "lower"


def make_app() -> App:
    app = App(title="Tools")

    @app
    def shout(
        text: Annotated[str, "What to say."],
        times: int = 1,
        exclaim: bool = False,
        case: Case = Case.upper,
    ) -> str:
        said = " ".join([getattr(text, case.value)()] * times)
        return said + "!" if exclaim else said

    @app
    def line_count(file: Path, words: list[str] | None = None, style: Literal["short", "long"] = "short") -> dict:
        lines = file.read_text().splitlines()
        return {"lines": len(lines), "words": words or [], "style": style}

    return app


def test_cli_subcommands_options_and_output(capsys, tmp_path):
    app = make_app()

    app.run(["shout", "hi", "--times", "2", "--exclaim", "--case", "lower"])
    assert capsys.readouterr().out == "hi hi!\n"

    data = tmp_path / "data.txt"
    data.write_text("a\nb\n")
    app.run(["line-count", str(data), "--words", "x", "y", "--style", "long"])
    assert '"lines": 2' in capsys.readouterr().out


def test_cli_errors_in_a_command_show_that_commands_usage(capsys):
    app = App()

    @app
    def scale(size: int = 1) -> int:
        return size

    @app
    def rotate(degrees: int = 90) -> int:
        return degrees

    with pytest.raises(SystemExit) as error:
        app.run(["scale", "--sise", "3"], prog="tools.py")
    assert error.value.code == 2
    assert capsys.readouterr().err == (
        "usage: tools.py scale [-h] [--size SIZE]\n"
        "tools.py scale: error: unrecognized arguments: --sise 3. Did you mean '--size'?\n"
    )

    with pytest.raises(SystemExit) as error:
        app.run(["scale", "--size", "wide"], prog="tools.py")
    assert error.value.code == 2
    assert capsys.readouterr().err == (
        "usage: tools.py scale [-h] [--size SIZE]\ntools.py scale: error: --size: 'wide' is not a whole number\n"
    )


def test_cli_errors_with_one_function_still_show_the_program_usage(capsys):
    app = App()

    @app
    def scale(size: int = 1) -> int:
        return size

    with pytest.raises(SystemExit) as error:
        app.run(["--sise", "3"], prog="tools.py")
    assert error.value.code == 2
    assert capsys.readouterr().err == (
        "usage: tools.py [-h] [--size SIZE]\n"
        "tools.py: error: unrecognized arguments: --sise 3. Did you mean '--size'?\n"
    )


def test_cli_suggests_the_closest_command(capsys):
    app = App()

    @app
    def count_file(file: str) -> int:
        return len(file.splitlines())

    @app
    def count_lines(file: str) -> int:
        return len(file.splitlines())

    @app
    def loud(text: str) -> str:
        return text.upper()

    with pytest.raises(SystemExit) as error:
        app.run(["cuont-file", "notes.txt"], prog="tools.py")
    assert error.value.code == 2
    assert "Did you mean 'count-file'?" in capsys.readouterr().err

    with pytest.raises(SystemExit) as error:
        app.run(["zzzz", "notes.txt"], prog="tools.py")
    assert error.value.code == 2
    assert "Did you mean" not in capsys.readouterr().err


def test_cli_suggests_the_closest_option(capsys):
    app = App()

    @app
    def scale(size: int = 1) -> int:
        return size

    @app
    def rotate(degrees: int = 90) -> int:
        return degrees

    with pytest.raises(SystemExit):
        app.run(["scale", "--sise=3"], prog="tools.py")
    assert "Did you mean '--size'?" in capsys.readouterr().err

    with pytest.raises(SystemExit) as error:
        app.run(["scale", "--zzzz", "3"], prog="tools.py")
    assert error.value.code == 2
    err = capsys.readouterr().err
    assert "unrecognized arguments: --zzzz 3\n" in err
    assert "Did you mean" not in err

    with pytest.raises(SystemExit):
        app.run(["rotate", "--sise", "3"], prog="tools.py")
    assert "Did you mean" not in capsys.readouterr().err


def test_cli_suggests_the_closest_choice(capsys):
    app = App()

    @app
    def paint(style: Literal["short", "long", "bright"] = "short") -> str:
        return style

    with pytest.raises(SystemExit) as error:
        app.run(["--style", "shrot"], prog="tools.py")
    assert error.value.code == 2
    assert capsys.readouterr().err.endswith(
        "tools.py: error: --style: 'shrot' is not one of: short, long, bright. Did you mean 'short'?\n"
    )

    with pytest.raises(SystemExit) as error:
        app.run(["--style", "zzzz"], prog="tools.py")
    assert error.value.code == 2
    err = capsys.readouterr().err
    assert "--style: 'zzzz' is not one of: short, long, bright\n" in err
    assert "Did you mean" not in err


def test_a_very_long_name_is_not_compared(monkeypatch):
    def compare(*args, **options):
        raise AssertionError("compared")

    monkeypatch.setattr("anyface.convert.difflib.get_close_matches", compare)
    assert closest_name("x" * 1_000_000, ["short"]) is None


def test_cli_suggests_the_closest_server_option(capsys):
    from anyface.app import parse_server_options

    with pytest.raises(SystemExit) as error:
        parse_server_options(["--web", "--prot", "9000"], "tools.py")
    assert error.value.code == 2
    err = capsys.readouterr().err
    assert err.endswith("tools.py: error: unrecognized arguments: --prot 9000. Did you mean '--port'?\n")

    with pytest.raises(SystemExit) as error:
        parse_server_options(["--web", "--zzzz", "9000"], "tools.py")
    assert error.value.code == 2
    assert "Did you mean" not in capsys.readouterr().err


def test_mcp_stdio_warns_when_port_or_host_has_no_effect(capsys):
    from anyface.app import parse_server_options

    parse_server_options(["--mcp", "--port", "9000"], "tools.py")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--port" in captured.err
    assert "--http" in captured.err

    parse_server_options(["--mcp", "--host", "0.0.0.0"], "tools.py")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--host" in captured.err
    assert "--http" in captured.err


def test_an_unused_option_is_not_mentioned_next_to_an_error(capsys):
    from anyface.app import parse_server_options

    with pytest.raises(SystemExit):
        parse_server_options(["--mcp", "--port", "9000", "--open"], "tools.py")
    captured = capsys.readouterr()
    assert "--open works with" in captured.err
    assert "--port has no effect" not in captured.err


def test_effective_server_options_print_nothing(capsys):
    from anyface.app import parse_server_options

    for argv in (
        ["--mcp"],
        ["--mcp", "--http", "--port", "9000"],
        ["--web", "--port", "9000", "--host", "0.0.0.0"],
    ):
        parse_server_options(argv, "tools.py")
        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


def test_cli_help_displays_docstring_examples(capsys):
    app = App()

    @app
    def greet(name: str) -> str:
        """Greet someone.

        Examples:
            greet Ada
            greet Grace
        """
        return f"Hello {name}"

    with pytest.raises(SystemExit) as error:
        app.run(["--help"])
    assert error.value.code == 0
    help_text = capsys.readouterr().out
    assert "Examples:" in help_text
    assert "greet Ada\ngreet Grace" in help_text


def test_cli_help_shows_a_percent_sign_once(capsys):
    app = App()

    @app
    def add_tax(price: float, rate: Annotated[float, "Tax rate, e.g. 5%."] = 0.05) -> float:
        "Add 5% tax."
        return price * (1 + rate)

    with pytest.raises(SystemExit):
        app.run(["--help"])
    help_text = capsys.readouterr().out
    assert "Add 5% tax." in help_text
    assert "Tax rate, e.g. 5%." in help_text
    assert "%%" not in help_text


def test_cli_help_shows_a_percent_sign_once_with_several_functions(capsys):
    app = App()

    @app
    def add_tax(price: float) -> float:
        "Add 5% tax."
        return price * 1.05

    @app
    def greet(name: str) -> str:
        "Greet someone."
        return f"Hello {name}"

    with pytest.raises(SystemExit):
        app.run(["--help"])
    list_text = capsys.readouterr().out
    assert "Add 5% tax." in list_text
    assert "%%" not in list_text

    with pytest.raises(SystemExit):
        app.run(["add-tax", "--help"])
    help_text = capsys.readouterr().out
    assert "Add 5% tax." in help_text
    assert "%%" not in help_text


def test_cli_help_keeps_a_literal_prog_placeholder(capsys):
    app = App()

    @app
    def explain() -> None:
        "Write %(prog)s for the name, 100% of the time."

    with pytest.raises(SystemExit):
        app.run(["--help"], prog="tool")
    assert "Write %(prog)s for the name, 100% of the time." in capsys.readouterr().out


def test_web_form_displays_docstring_examples_and_omits_empty_section():
    app = App()

    @app
    def documented(name: str) -> str:
        """Greet someone.

        Examples:
            documented Ada
        """
        return name

    @app
    def undocumented(name: str) -> str:
        return name

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        documented_page = web.form_page(app.specs["documented"]).body.decode()
        undocumented_page = web.form_page(app.specs["undocumented"]).body.decode()

    assert '<section class="examples"><h2>Examples</h2><pre dir="ltr">documented Ada</pre></section>' in documented_page
    assert '<section class="examples">' not in undocumented_page


def test_cli_parameter_named_command_does_not_clash_with_subcommands(capsys):
    app = make_app()

    @app
    def run_shell(command: str) -> str:
        return f"ran {command}"

    app.run(["run-shell", "ls"])
    assert capsys.readouterr().out == "ran ls\n"


def test_cli_version_flag_prints_the_app_version_and_stops(capsys):
    app = App(title="Tools", version="2.1")
    called = []

    @app
    def shout(text: str = "hi") -> str:
        called.append(text)
        return text.upper()

    with pytest.raises(SystemExit) as error:
        app.run(["--version"], prog="tools.py")
    assert error.value.code == 0
    assert capsys.readouterr().out == "tools.py 2.1\n"
    assert called == []


def test_cli_version_flag_prints_a_percent_sign_as_it_is(capsys):
    app = App(title="Tools", version="2.1 (90% done)")

    @app
    def shout(text: str = "hi") -> str:
        return text.upper()

    with pytest.raises(SystemExit) as error:
        app.run(["--version"], prog="tools.py")
    assert error.value.code == 0
    assert capsys.readouterr().out == "tools.py 2.1 (90% done)\n"


def test_cli_version_flag_works_with_several_functions(capsys):
    app = App(title="Tools", version="2.1")

    @app
    def shout(text: str = "hi") -> str:
        return text.upper()

    @app
    def whisper(text: str = "hi") -> str:
        return text.lower()

    with pytest.raises(SystemExit) as error:
        app.run(["--version"], prog="tools.py")
    assert error.value.code == 0
    assert capsys.readouterr().out == "tools.py 2.1\n"


def test_cli_without_an_app_version_has_no_version_option(capsys):
    app = App(title="Tools")

    @app
    def shout(text: str = "hi") -> str:
        return text.upper()

    with pytest.raises(SystemExit) as error:
        app.run(["--version"], prog="tools.py")
    assert error.value.code == 2
    assert "unrecognized arguments: --version" in capsys.readouterr().err

    with pytest.raises(SystemExit):
        app.run(["--help"], prog="tools.py")
    assert "--version" not in capsys.readouterr().out


def test_cli_help_lists_the_version_option_when_the_app_has_a_version(capsys):
    app = App(title="Tools", version="2.1")

    @app
    def shout(text: str = "hi") -> str:
        return text.upper()

    with pytest.raises(SystemExit):
        app.run(["--help"], prog="tools.py")
    out = capsys.readouterr().out
    assert "--version" in out
    assert "show the version and exit" in out


def test_cli_keeps_a_functions_own_version_option(capsys):
    app = App(title="Tools", version="2.1")

    @app
    def deploy(version: str = "latest") -> str:
        return version

    app.run(["--version", "1.2"], prog="tools.py")
    assert capsys.readouterr().out == "1.2\n"

    with pytest.raises(SystemExit):
        app.run(["--help"], prog="tools.py")
    help_text = capsys.readouterr().out
    assert "--version VERSION" in help_text
    assert "show the version and exit" not in help_text


def test_cli_subcommand_keeps_its_own_version_option(capsys):
    app = App(title="Tools", version="2.1")

    @app
    def deploy(version: str = "latest") -> str:
        return version

    @app
    def status() -> str:
        return "ok"

    with pytest.raises(SystemExit) as error:
        app.run(["--version"], prog="tools.py")
    assert error.value.code == 0
    assert capsys.readouterr().out == "tools.py 2.1\n"

    app.run(["deploy", "--version", "1.2"], prog="tools.py")
    assert capsys.readouterr().out == "1.2\n"


def test_api_mode_hands_the_app_version_to_the_server(monkeypatch):
    from anyface import rest

    app = App(title="Tools", version="2.1")

    @app
    def shout(text: str = "hi") -> str:
        return text.upper()

    seen = {}
    monkeypatch.setattr(
        rest, "serve_api", lambda specs, title, options: seen.update(title=title, version=options.version)
    )
    app.run(["--api"], prog="tools.py")
    assert seen == {"title": "Tools", "version": "2.1"}


def test_cli_errors_name_options_as_typed(capsys):
    from dataclasses import dataclass

    @dataclass
    class Size:
        max_width: int

    @dataclass
    class Box:
        size: Size

    app = App()

    @app
    def greet(name: str, count: int, box: Box, mood: Literal["happy", "sad"] = "happy") -> str:
        return f"{name} {count} {box.size.max_width} {mood}"

    with pytest.raises(SystemExit):
        app.run(["Bo", "many", "--box-size-max-width", "wide", "--mood", "angry"], prog="tools.py")
    err = capsys.readouterr().err
    assert "count: 'many' is not a whole number" in err
    assert "--box-size-max-width: 'wide' is not a whole number" in err
    assert "--mood: 'angry' is not one of: happy, sad" in err


def test_image_preview_has_a_hidden_dimensions_placeholder():
    def link(_result, _filename):
        return "/download/result.png", "result.png"

    html = file_block(b"image bytes", link)

    assert '<img src="/download/result.png" alt="result.png">' in html
    assert '<p class="file-dimensions" hidden></p>' in html


def test_svg_preview_has_no_dimensions_because_it_scales():
    html = file_block(b"<svg/>", lambda _result, _filename: ("/download/logo.svg", "logo.svg"))

    assert '<img src="/download/logo.svg" alt="logo.svg">' in html
    assert "file-dimensions" not in html


def test_results_are_shown_as_json_whatever_their_shape():
    import json
    from dataclasses import dataclass

    from anyface.output import to_text

    @dataclass
    class Report:
        day: date
        case: Case
        files: tuple[Path, ...]

    def numbers():
        yield from (1, 2)

    report = Report(date(2026, 12, 8), Case.lower, (Path("a.txt"),))
    assert json.loads(to_text(report)) == {"day": "2026-12-08", "case": "lower", "files": ["a.txt"]}
    assert json.loads(to_text(numbers())) == [1, 2]


def test_a_result_without_readable_text_gets_a_hint_naming_its_class(capsys):
    class Report:
        pass

    class Named:
        def __str__(self) -> str:
            return "named result"

    class Shown:
        def __repr__(self) -> str:
            return "shown result"

    hint = "Report has no readable text. Return a dict, a dataclass or text instead."
    report = Report()
    assert to_text(report) == str(report)
    page = text_block(report)
    assert hint in page and escape(str(report)) in page

    app = App()

    @app
    def report_it():
        return report

    assert app.run([], prog="tool") is report
    shown = capsys.readouterr()
    assert shown.out == f"{report}\n"
    assert shown.err == f"anyface: {hint}\n"

    for readable in (Named(), Shown(), "text", 3, {"a": 1}, [1]):
        assert "no readable text" not in text_block(readable)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(float("inf"), "inf"), (float("-inf"), "-inf"), (float("nan"), "nan"), (None, "")],
)
def test_web_table_distinguishes_nonfinite_floats_from_none(value, expected):
    rows = [{"value": value}]
    table = table_block(rows)
    assert re.findall(r"<td\b[^>]*>(.*?)</td>", table) == [expected]
    assert list(csv.reader(io.StringIO(table_csv(rows).decode("utf-8-sig")))) == [["value"], [expected]]


def test_web_form_shows_rows_of_dicts_and_dataframes_as_tables():
    class Frame:
        # Stands in for a pandas DataFrame, which is only recognised by its to_dict method.
        def to_dict(self, orient: str) -> list[dict]:
            assert orient == "records"
            return [{"city": "Pune", "people": 3}]

    app = App()

    @app
    def customers(count: int = 2, frame: bool = False) -> list[dict]:
        if frame:
            return Frame()
        return [{"name": f"<b>{n}</b>", "spent": n * 1.5, "tags": ["new"], "vip": None} for n in range(count)]

    @app
    def ragged() -> list[dict]:
        return [{"a": 1}, {"b": 2}]

    with closing(WebApp(list(app.specs.values()), "Shop")) as web:
        page = post_form(web, "/run/customers", "application/x-www-form-urlencoded", b"count=2").body.decode()
        assert '<th scope="col" dir="auto">name</th><th scope="col" dir="auto" class="number">spent</th>' in page
        assert (
            '<td dir="auto">&lt;b&gt;1&lt;/b&gt;</td>'
            '<td class="number" dir="auto">1.5</td>'
            '<td dir="auto">[&quot;new&quot;]</td><td dir="auto"></td>' in page
        )
        assert '<p class="table-note" dir="auto">2 rows.</p>' in page
        assert "<details><summary>JSON</summary>" in page and "<b>" not in page

        single = post_form(web, "/run/customers", "application/x-www-form-urlencoded", b"count=1").body.decode()
        assert '<p class="table-note" dir="auto">1 row.</p>' in single

        long = post_form(web, "/run/customers", "application/x-www-form-urlencoded", b"count=501").body.decode()
        assert (
            long.count("<tr>") == 501
            and "Showing the first 500 of 501 rows; 1 more are in the CSV and the JSON." in long
        )

        frame = post_form(web, "/run/customers", "application/x-www-form-urlencoded", b"frame=on").body.decode()
        assert '<td dir="auto">Pune</td><td class="number" dir="auto">3</td>' in frame

        # Rows with different keys stay plain JSON.
        assert "<table>" not in post_form(web, "/run/ragged", "application/x-www-form-urlencoded", b"").body.decode()


@pytest.mark.parametrize("name", ["", "   "])
def test_a_column_without_a_name_gets_a_gray_heading(name):
    shown = table_block([{name: 1, "price": 2}])
    assert '<th scope="col" dir="auto" class="number no-name">(no name)</th>' in shown
    assert '<th scope="col" dir="auto" class="number">price</th>' in shown
    assert f"{name}\tprice\r\n1\t2\r\n</pre>" in shown
    assert table_csv([{name: 1, "price": 2}]).decode("utf-8-sig") == f"{name},price\r\n1,2\r\n"
    assert '<th scope="col" dir="auto" class="no-name">(no name)</th>' in table_block([{name: "x"}])


def test_a_column_that_is_really_called_no_name_looks_like_any_other():
    shown = table_block([{"(no name)": "x"}])
    assert '<th scope="col" dir="auto">(no name)</th>' in shown
    assert "no-name" not in shown


@pytest.mark.parametrize("extra", [{}, {"scores": [{"score": 8}]}, {"notes.txt": b"hello"}])
def test_web_dict_tables_have_headings_and_separate_downloads(extra):
    app = App()

    @app
    def report() -> dict:
        return {"total": 2, "rows": [{"name": "Ada"}, {"name": "Grace"}], **extra}

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        assert '"total": 2' in unescape(page)
        assert page.count("<table>") == (2 if "scores" in extra else 1)
        assert page.index(">rows</h3>") < page.index("<table>")
        links = re.findall(r'href="(/download/[^"]+)" download="([^"]+)"', page)
        files = {name: web.handle_get(url).file.read_bytes() for url, name in links}
        assert files["rows.csv"].decode("utf-8-sig").splitlines() == ["name", "Ada", "Grace"]
        if "scores" in extra:
            assert ">scores</h3>" in page
            assert files["scores.csv"].decode("utf-8-sig").splitlines() == ["score", "8"]
        if "notes.txt" in extra:
            assert files["notes.txt"] == b"hello"


def test_web_dict_of_dicts_keeps_row_names_in_the_table_and_csv():
    app = App()
    fruit = {"apple": {"price": 2, "stock": 10}, "pear": {"stock": 4, "price": 3}}

    @app
    def prices() -> dict:
        return fruit

    with closing(WebApp(list(app.specs.values()), "Shop")) as web:
        page = post_form(web, "/run/prices", "application/x-www-form-urlencoded", b"").body.decode()
        assert '<th scope="col" dir="auto">key</th>' in page
        assert '<tr><td dir="auto">apple</td>' in page
        assert '<tr><td dir="auto">pear</td>' in page
        assert f"<summary>JSON</summary>{text_block(fruit)}" in page
        url = re.search(r'href="(/download/[^"]+)" download="result.csv"', page)[1]
        data = web.handle_get(url).file.read_bytes().decode("utf-8-sig")
        assert data.splitlines() == ["key,price,stock", "apple,2,10", "pear,3,4"]


def test_web_row_name_does_not_overwrite_existing_columns():
    files = {}

    def link(contents, name):
        files[name] = contents
        return "/download/result", name

    result = {"=apple": {"key": "A", "key_2": None}}
    result_parts(result, link)
    assert files["result.csv"].decode("utf-8-sig").splitlines() == ["key_3,key,key_2", "'=apple,A,"]


@pytest.mark.parametrize("result", [{"a": {"x": 1}, "b": {"y": 2}}, {"a": {}, "b": {}}])
def test_web_dict_without_matching_columns_stays_json(result):
    assert result_parts(result, lambda *_: pytest.fail("unexpected download")) == text_block(result)


def test_web_dict_tables_only_split_the_first_level():
    result = {"count": 1, "nested": {"rows": [{"id": 1}]}}
    assert result_parts(result, lambda *_: pytest.fail("unexpected download")) == text_block(result)


def test_web_dict_with_very_many_tables_is_shown_as_json():
    result = {f"customer {number}": [{"id": number}] for number in range(21)}
    assert result_parts(result, lambda *_: pytest.fail("unexpected download")) == text_block(result)
    names = []
    result.popitem()
    page = result_parts(result, lambda contents, name: (names.append(name) or "/download/x", name))
    assert page.count("<table>") == len(names) == 20


def test_web_dict_tables_use_readable_names_and_escape_headings():
    app = App()

    @app
    def report() -> dict:
        return {"": [{"n": 1}], "  ": [{"n": 2}], "<rows>": [{"n": 3}]}

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        assert re.findall(r'<h3 dir="auto">(.*?)</h3>', page) == ["Table 1", "Table 2", "&lt;rows&gt;"]
        assert 'download="Table 1.csv"' in page and 'download="Table 2.csv"' in page


def test_web_dict_records_do_not_call_unrelated_frame_methods():
    from collections import UserDict
    from dataclasses import dataclass

    @dataclass
    class Record:
        count: int

        def to_dict(self, **kwargs):
            raise KeyError("not a data frame")

    class Metadata(UserDict):
        def to_dict(self, **kwargs):
            pytest.fail("a mapping is not a data frame")

    result = {"record": Record(2), "metadata": Metadata(source="survey")}
    assert result_parts(result, lambda *_: pytest.fail("unexpected download")) == text_block(result)


def test_web_dict_tables_keep_downloads_separate_after_filename_cleanup():
    app = App()

    @app
    def report() -> dict:
        return {"rows": [{"n": 1}], "other/rows": [{"n": 2}]}

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        urls = re.findall(r'href="(/download/[^"]+)" download="rows.csv"', page)
        assert [web.handle_get(url).file.read_bytes().decode("utf-8-sig").splitlines() for url in urls] == [
            ["n", "1"],
            ["n", "2"],
        ]


def test_web_csv_includes_all_rows_and_protects_spreadsheet_text():
    app = App()

    @app
    def report() -> list[dict]:
        first = {"=name": 'Café, "سلام"\nnext', "value": None}
        rest = [{"value": -3, "=name": text} for text in ("=1", " +1", "-1", "@name")]
        return [first, *rest, *[{"value": i, "=name": "last"} for i in range(496)]]

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        url = re.search(r'href="(/download/[^"]+)" download="result.csv">Download CSV', page)[1]
        response = web.handle_get(url)
        assert "result.csv" in response.headers[0][1]
        data = response.file.read_bytes()
        assert data.startswith(b"\xef\xbb\xbf")
        rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
        assert len(rows) == 502
        assert rows[0] == ["'=name", "value"]
        assert rows[1] == ['Café, "سلام"\nnext', ""]
        assert rows[2:6] == [["'" + text, "-3"] for text in ("=1", " +1", "-1", "@name")]
        assert rows[-1] == ["last", "495"]


def test_web_table_copy_uses_displayed_rows_as_spreadsheet_tsv():
    app = App()

    @app
    def report() -> list[dict]:
        first = {"=name": 'a\tb\n"c" </pre><b>', "value": None}
        formulas = [{"value": -3, "=name": text} for text in ("=1", " +1", "-1", "@name")]
        rest = [{"value": i, "=name": f"row-\r{i}"} for i in range(496)]
        return [first, *formulas, *rest]

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        assert "<b>" not in page
        match = re.search(
            r'<pre hidden dir="auto">(.*?)</pre><button type="button" class="copy" hidden>Copy</button>', page, re.S
        )
        assert match
        rows = list(csv.reader(io.StringIO(unescape(match[1]), newline=""), delimiter="\t"))
        assert rows[0] == ["'=name", "value"]
        assert rows[1] == ['a\tb\n"c" </pre><b>', ""]
        assert rows[2:6] == [["'" + text, "-3"] for text in ("=1", " +1", "-1", "@name")]
        assert rows[6:] == [[f"row-\r{i}", str(i)] for i in range(495)]
        assert r"row-\r495" in page.split("<summary>JSON</summary>")[1]


def web_address_link(address: str) -> str:
    return f'<a href="{address}" target="_blank" rel="noopener noreferrer">{address}</a>'


def test_web_addresses_in_text_and_table_cells_are_links_and_copy_stays_plain():
    app = App()
    hostile = """See https://example.com/a"onclick="x<b>&c='d' or javascript:alert(1)."""

    @app
    def note() -> str:
        return hostile

    @app
    def links() -> list[dict]:
        return [{"site": hostile, "other": "javascript:alert(1)"}]

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/note", "application/x-www-form-urlencoded", b"").body.decode()
        shown = re.search(r'<div class="output"><pre dir="auto">(.*?)</pre>', page, re.S)[1]
        assert shown.startswith(f"See {web_address_link('https://example.com/a')}&quot;onclick=")
        assert shown.count("<a ") == 1 and "<b>" not in shown
        assert unescape(re.sub(r"</?a\b[^>]*>", "", shown)) == hostile

        page = post_form(web, "/run/links", "application/x-www-form-urlencoded", b"").body.decode()
        table, json_part = page.split("<summary>JSON</summary>")
        assert f'<td dir="auto">{shown}</td><td dir="auto">javascript:alert(1)</td>' in table
        copied = re.search(r"<pre hidden dir=\"auto\">(.*?)</pre>", table, re.S)[1]
        assert "<a " not in copied and hostile in next(
            row[0] for row in list(csv.reader(io.StringIO(unescape(copied), newline=""), delimiter="\t"))[1:]
        )
        assert web_address_link("https://example.com/a") in json_part


@pytest.mark.parametrize(
    ("text", "address", "after"),
    [
        ("http://example.com.", "http://example.com", "."),
        ("(see https://example.com/a).", "https://example.com/a", ")."),
        ("https://example.com/Set_(math)", "https://example.com/Set_(math)", ""),
        ("(https://example.com/Set_(math))", "https://example.com/Set_(math)", ")"),
        ("[https://example.com/a], next", "https://example.com/a", "], next"),
        ("http://[::1]:8000/", "http://[::1]:8000/", ""),
        ("HTTPS://example.com/?a=1&b=2!", "HTTPS://example.com/?a=1&b=2", "!"),
    ],
)
def test_a_web_address_ends_before_the_punctuation_around_it(text: str, address: str, after: str):
    shown = text_block(text)
    assert f"{web_address_link(escape(address))}{escape(after)}</pre>" in shown


@pytest.mark.parametrize(
    "text", ["javascript:alert(1)", "ftp://example.com", "https://", "https://...", "nothttps://a.b"]
)
def test_other_text_is_not_a_link(text: str):
    assert "<a " not in text_block(text)


@pytest.mark.parametrize(
    ("text", "lead"),
    [("plain", ""), ("\none", "\n"), ("\n\ntwo", "\n"), ("\r\nthree", "\n")],
)
def test_output_block_keeps_a_leading_line_break(text: str, lead: str):
    assert f'<pre dir="auto">{lead}{escape(text)}</pre>' in text_block(text)
    assert f'<pre hidden dir="auto">{lead}{escape(text)}</pre>' in output_block(text, visible="<table></table>")


def test_a_leading_line_break_still_links_the_addresses_after_it():
    linked = text_block("\nhttps://example.com/x")
    assert '<pre dir="auto">\n\n<a href="https://example.com/x"' in linked
    assert "</a></pre>" in linked


@pytest.mark.parametrize(
    ("value", "lead"),
    [("a\nb", ""), ("\na\nb", "\n"), ("\n\na\nb", "\n"), ("\r\na\r\nb", "\n")],
)
def test_textarea_form_value_keeps_a_leading_line_break(value: str, lead: str):
    app = App()

    @app
    def pick(items: list[str]) -> int:
        return len(items)

    html = render_inputs(app.specs["pick"], FormState(fields={"items": [value]}))
    assert f">{lead}{escape(value)}</textarea>" in html


@pytest.mark.parametrize(
    ("default", "shown"),
    [
        (["a", "", "b"], '[\n  "a",\n  "",\n  "b"\n]'),
        (["a\nb", "c"], '[\n  "a\\nb",\n  "c"\n]'),
        (["a\u2028b"], '[\n  "a\u2028b"\n]'),
        ([], ""),
        (["a", "b"], "a\nb"),
    ],
)
def test_a_list_default_comes_back_from_the_web_form_unchanged(default: list[str], shown: str):
    app = App()

    @app
    def show(parts: list[str] = default) -> list[str]:
        return parts

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = web.handle_get("/run/show").body.decode()
        body = re.search(r'<textarea[^>]*name="parts"[^>]*>(.*?)</textarea>', page, re.S)[1]
        assert unescape(body) == shown
        post_form(web, "/run/show", "application/x-www-form-urlencoded", urlencode({"parts": unescape(body)}).encode())
        (job,) = web.jobs.values()
        assert job.run.state == "done", job.run.error
        assert job.run.result == default


def test_an_empty_item_kept_when_other_items_are_edited():
    app = App()

    @app
    def show(parts: list[str] = ["a", "", "b"]) -> list[str]:  # noqa: B006
        return parts

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        body = urlencode({"parts": '["x", "", "b"]'}).encode()
        post_form(web, "/run/show", "application/x-www-form-urlencoded", body)
        (job,) = web.jobs.values()
        assert job.run.result == ["x", "", "b"]


def test_a_blank_line_added_to_a_list_is_still_left_out():
    app = App()

    @app
    def show(parts: list[str] = ["a", "b"]) -> list[str]:  # noqa: B006
        return parts

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        body = urlencode({"parts": "a\n\nb\n"}).encode()
        post_form(web, "/run/show", "application/x-www-form-urlencoded", body)
        (job,) = web.jobs.values()
        assert job.run.result == ["a", "b"]


def test_plain_lines_still_work_where_a_list_is_shown_as_json():
    app = App()

    @app
    def show(parts: list[str] = ["a", "", "b"]) -> list[str]:  # noqa: B006
        return parts

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        post_form(web, "/run/show", "application/x-www-form-urlencoded", urlencode({"parts": "x\ny"}).encode())
        (job,) = web.jobs.values()
        assert job.run.result == ["x", "y"]


def test_custom_textarea_keeps_a_leading_line_break(monkeypatch):
    from anyface.registry import CUSTOM_TYPES

    class Swatch:
        def __init__(self, value: str) -> None:
            self.value = value

    def parse(text: str) -> Swatch:
        return Swatch(text)

    def fmt(value: Swatch) -> str:
        return value.value

    monkeypatch.setattr("anyface.registry.CUSTOM_TYPES", CUSTOM_TYPES)
    register_type(Swatch, parse=parse, format=fmt, html_input="textarea")
    try:
        app = App()

        @app
        def paint(swatch: Swatch) -> str:
            return swatch.value

        spec = app.specs["paint"]
        assert ">\n\nred</textarea>" in render_inputs(spec, FormState(fields={"swatch": ["\nred"]}))
        assert ">\n\n\nblue</textarea>" in render_inputs(spec, FormState(fields={"swatch": ["\n\nblue"]}))
    finally:
        CUSTOM_TYPES.pop(Swatch, None)


def test_cli_rejects_bad_values():
    with pytest.raises(SystemExit):
        make_app().run(["shout", "hi", "--times", "many"])


def test_start_page_shows_escaped_description_under_title():
    specs = list(make_app().specs.values())
    description = 'Turn <text> & "files" into results'
    with closing(WebApp(specs, "Tools", description=description)) as web:
        index = web.handle_get("/").body.decode()
        assert f'<h1 dir="auto">Tools</h1><p class="description" dir="auto">{escape(description)}</p><nav' in index
        assert "<text>" not in index
    with closing(WebApp(specs, "Tools")) as web:
        index = web.handle_get("/").body.decode()
        assert '<h1 dir="auto">Tools</h1><nav class="card functions"' in index
        assert 'class="description"' not in index


def test_web_form_runs_function_and_shows_errors():
    with closing(WebApp(list(make_app().specs.values()), "Tools")) as web:
        index = web.handle_get("/").body.decode()
        assert "/run/shout" in index and "/run/line_count" in index

        form = web.handle_get("/run/shout").body.decode()
        assert 'name="times"' in form and 'type="checkbox"' in form and "selected>upper</option>" in form

        result = post_form(web, "/run/shout", "application/x-www-form-urlencoded", b"text=hey&times=2&exclaim=on")
        assert "HEY HEY!" in result.body.decode()

        missing = web.handle_post("/run/shout", "application/x-www-form-urlencoded", b"text=&times=2")
        assert "This field is required." in missing.body.decode()

        spaced = post_form(web, "/run/shout", "application/x-www-form-urlencoded", b"text=+a++b+&case=lower")
        assert '<pre dir="auto"> a  b </pre>' in spaced.body.decode()

        assert 'href="/run/shout">Clear form</a>' in result.body.decode()
        cleared = web.handle_get("/run/shout").body.decode()
        assert 'name="text"' in cleared
        assert 'value="hey"' not in cleared

        assert 'href="/run/shout">Clear form</a>' in missing.body.decode()
        cleared = web.handle_get("/run/shout").body.decode()
        assert 'value="hey"' not in cleared

        assert 'value="1"' in cleared
        assert "selected>upper</option>" in cleared
        assert " checked>" not in cleared


def test_web_checklist_actions_require_five_choices():
    app = App()

    @app
    def submit(
        five_choices: list[Literal["a", "b", "c", "d", "e"]],
        four_choices: list[Literal["a", "b", "c", "d"]],
    ) -> None:
        pass

    with closing(WebApp(list(app.specs.values()), "Test")) as web:
        page = web.handle_get("/run/submit").body.decode()

    assert '<div class="checklist-actions" hidden>' in page
    assert '<button type="button" data-checklist="all" aria-label="Select all Five choices">All</button>' in page
    assert '<button type="button" data-checklist="none" aria-label="Select none Five choices">None</button>' in page
    assert 'aria-label="Select all Four choices"' not in page
    assert 'aria-label="Select none Four choices"' not in page
    assert page.count('<button type="button" data-checklist=') == 2


def test_web_form_links_description_and_error_to_controls():
    app = App()

    @app
    def submit(
        text: Annotated[str, "Required text."],
        file: Annotated[Path, "Upload a file."],
        loud: Annotated[bool, "Make it loud."] = False,
        style: Literal["short", "long"] = "short",
    ) -> None:
        pass

    with closing(WebApp(list(app.specs.values()), "Test")) as web:
        initial = web.handle_get("/run/submit").body.decode()
        response = web.handle_post("/run/submit", "application/x-www-form-urlencoded", b"text=&style=unknown")
    invalid = response.body.decode()
    assert 'name="text" aria-describedby="text-help"' in initial
    assert 'name="loud" aria-describedby="loud-help"' in initial
    assert "aria-invalid=" not in initial
    assert 'name="text" aria-describedby="text-help text-error" aria-invalid="true"' in invalid
    assert 'name="file" aria-describedby="file-help file-error" aria-invalid="true"' in invalid
    assert 'name="style" aria-describedby="style-error" aria-invalid="true"' in invalid
    assert 'id="text-help">Required text.' in invalid
    assert 'id="text-error">This field is required.' in invalid
    assert 'id="file-error"' in invalid
    assert 'id="style-error"' in invalid


def test_web_form_focuses_first_field_with_an_error():
    app = App()

    @app
    def submit(text: str, count: int = 1, style: Literal["short", "long"] = "short") -> None:
        pass

    def autofocused(html):
        return [re.search(r'id="([^"]+)"', tag).group(1) for tag in re.findall(r"<[^>]*\bautofocus\b[^>]*>", html)]

    with closing(WebApp(list(app.specs.values()), "Test")) as web:
        initial = web.handle_get("/run/submit").body.decode()
        rejected = web.handle_post("/run/submit", "application/x-www-form-urlencoded", b"text=hi&count=many")
    assert autofocused(initial) == ["text"]
    assert autofocused(rejected.body.decode()) == ["count"]


def test_web_form_remembers_an_unchecked_box():
    app = App()

    @app
    def greet(loud: bool = True) -> str:
        return f"loud={loud}"

    page = post_form(WebApp(list(app.specs.values()), "Greet"), "/run/greet", "application/x-www-form-urlencoded", b"")
    assert "loud=False" in page.body.decode() and " checked" not in page.body.decode()


def test_web_health_endpoint_returns_ok_with_and_without_token():
    with closing(WebApp(list(make_app().specs.values()), "Tools")) as web:
        response = web.handle_get("/health")
        assert response.status == 200
        assert response.body == b'{"status": "ok"}'
        assert response.content_type == "application/json"

    with closing(WebApp(list(make_app().specs.values()), "Tools", token=TOKEN)) as web:
        assert web.guard("GET", "/health", {"Host": "localhost:8000"}) is None
        response = web.handle_get("/health")
        assert response.status == 200
        assert response.body == b'{"status": "ok"}'


def test_rest_health_endpoint_returns_ok():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client_no_token = TestClient(create_api(list(make_app().specs.values()), "Tools"), base_url="http://localhost")
    response = client_no_token.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    client_with_token = TestClient(
        create_api(list(make_app().specs.values()), "Tools", token=TOKEN), base_url="http://localhost"
    )
    response = client_with_token.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_rest_cors_allows_only_the_named_origins():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    specs = list(make_app().specs.values())
    client = TestClient(create_api(specs, "Tools", cors_origins=["http://localhost:5173"]), base_url="http://localhost")
    preflight = {
        "Origin": "http://localhost:5173",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    }
    allowed = client.options("/shout", headers=preflight)
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert "authorization" in allowed.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed.headers["access-control-allow-headers"].lower()

    rejected = client.options("/shout", headers={**preflight, "Origin": "https://other.example"})
    assert "access-control-allow-origin" not in rejected.headers

    plain = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    assert "access-control-allow-origin" not in plain.options("/shout", headers=preflight).headers

    with pytest.raises(ValueError, match="wildcard"):
        create_api(specs, "Tools", token="x" * 16, cors_origins=["*"])


def test_rest_api_refuses_posts_from_other_websites():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()
    calls = []

    @app
    def remember(text: str) -> str:
        calls.append(text)
        return text

    specs = list(app.specs.values())
    client = TestClient(create_api(specs, "Tools", cors_origins=["http://localhost:5173"]), base_url="http://localhost")
    foreign = {"Origin": "https://evil.example"}
    assert client.post("/remember", content=b'{"text": "a"}', headers=foreign).status_code == 403
    assert client.post("/remember", json={"text": "b"}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert calls == []

    for headers in ({}, {"Origin": "http://localhost"}, {"Origin": "http://localhost:5173"}):
        assert client.post("/remember", json={"text": "ok"}, headers=headers).json() == {"result": "ok"}
    assert calls == ["ok"] * 3


def test_an_error_without_a_readable_message_still_ends_the_run():
    from anyface import build_spec
    from anyface.execution import Run, Runner

    class Unreadable(Exception):
        def __str__(self):
            raise RuntimeError("no message")

    def fail():
        raise Unreadable

    run = Runner().start(Run(build_spec(fail), {}))
    assert run.finished.wait(5)
    assert (run.state, run.error) == ("failed", "Unreadable")


def test_text_that_is_not_valid_unicode_still_reaches_every_caller():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    app = App()

    @app
    def names() -> dict:
        return {"a\ud800": ["b\udcff", Path("c\ud800")]}

    @app
    def echo(text: str) -> str:
        return text

    @app
    def fail():
        raise ValueError("bad \ud800")

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        client = TestClient(create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost")
        assert client.post("/api/names").json() == {"result": {"a?": ["b?", "c?"]}}
        json_type = {"Content-Type": "application/json"}
        assert client.post("/api/echo", content=b'{"text": "\\ud800"}', headers=json_type).json() == {"result": "?"}
        assert client.post("/api/echo", content=b'{"\\ud800": 1}', headers=json_type).status_code == 422
        assert client.post("/api/fail").json() == {"detail": "ValueError: bad ?"}
        assert "b?" in client.post("/run/names").text
        assert "ValueError: bad ?" in client.post("/run/fail").text


def test_items_before_an_error_that_cannot_be_shown_do_not_hide_the_error():
    app = App()
    loop: list = []
    loop.append(loop)

    @app
    def items():
        yield loop
        raise ValueError("after the loop")

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/items", "application/x-www-form-urlencoded", b"").body.decode()
    assert "the result contains itself" in unescape(page)
    assert "ValueError: after the loop" in page


def test_max_upload_mb_limits_the_web_form_and_names_the_limit():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.app import parse_server_options
    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    assert parse_server_options(["--web"], "app").max_upload_mb == 200
    assert parse_server_options(["--web", "--api", "--max-upload-mb", "1"], "app").max_upload_mb == 1
    for argv in (
        ["--web", "--max-upload-mb", "0"],
        ["--web", "--max-upload-mb", "-5"],
        ["--mcp", "--max-upload-mb", "1"],
        ["--mcp", "--http", "--max-upload-mb", "1"],
    ):
        with pytest.raises(SystemExit):
            parse_server_options(argv, "app")

    specs = list(make_app().specs.values())
    limit = 1024 * 1024
    with closing(WebApp(specs, "Tools", max_body=limit)) as web:
        api = create_api(specs, "Tools", max_body=limit)
        client = TestClient(create_combined_app(web, api), base_url="http://localhost")
        too_large = client.post("/run/shout", data={"text": "x" * (limit + 1)})
        assert too_large.status_code == 413
        assert "limited to 1 MB" in too_large.text
        assert "HI" in client.post("/run/shout", data={"text": "hi"}).text
        assert client.post("/api/shout", json={"text": "x" * (limit + 1)}).status_code == 413


def test_web_form_shows_the_configured_upload_limit_to_the_browser():
    with closing(WebApp(list(make_app().specs.values()), "Tools", max_body=1572864)) as web:
        page = web.handle_get("/run/line_count").body.decode()
        assert 'data-max-bytes="1572864"' in page
        assert 'data-max-mb="1.5"' in page
        assert 'class="field-error upload-warning" role="alert"' in page


def test_web_form_accepts_file_uploads():
    web = WebApp(list(make_app().specs.values()), "Tools")
    boundary = "XyZ"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="../../notes.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "one\ntwo\nthree\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="words"\r\n\r\n'
        "alpha\nbeta\r\n"
        f"--{boundary}--\r\n"
    ).encode()

    response = post_form(web, "/run/line_count", f"multipart/form-data; boundary={boundary}", body)
    page = response.body.decode()
    assert "&quot;lines&quot;: 3" in page
    assert "alpha" in page and "beta" in page

    saved = [path for path in web.upload_dir.rglob("*") if path.is_file()]
    assert [path.name for path in saved] == ["notes.txt"]
    web.close()
    assert not web.upload_dir.exists()


def test_web_form_blocks_other_sites_and_foreign_hosts():
    web = WebApp(list(make_app().specs.values()), "Tools", bind_host="127.0.0.1")

    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "http://127.0.0.1:8080"}) is None
    assert web.check_request("POST", {"Host": "localhost:8080"}) is None
    assert (
        web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "null", "Sec-Fetch-Site": "same-origin"}) is None
    )
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "https://evil.example"}).status == 403
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "null"}).status == 403
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Sec-Fetch-Site": "cross-site"}).status == 403
    assert web.check_request("GET", {"Host": "evil.example:8080"}).status == 400


TOKEN = "correct-horse-battery-staple"


def test_web_form_with_a_token_asks_to_log_in():
    web = WebApp(list(make_app().specs.values()), "Tools", token=TOKEN)
    host = {"Host": "localhost:8000"}

    assert web.guard("GET", "/", host).headers == (("Location", "/login"),)
    assert web.guard("POST", "/run/shout", host).status == 401
    assert web.guard("GET", "/login", host) is None

    assert web.handle_post("/login", "application/x-www-form-urlencoded", b"token=guess").status == 401
    logged_in = web.handle_post("/login", "application/x-www-form-urlencoded", f"token={TOKEN}".encode())
    cookie = dict(logged_in.headers)["Set-Cookie"]
    assert logged_in.status == 303 and "HttpOnly" in cookie and "SameSite=Strict" in cookie and TOKEN not in cookie

    assert web.guard("GET", "/", {**host, "Cookie": cookie.split(";")[0]}) is None
    assert web.guard("POST", "/run/shout", {**host, "Authorization": f"Bearer {TOKEN}"}) is None


def test_root_path_prefixes_every_link_and_redirect(capsys):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api
    from anyface.web import clean_root_path

    specs = list(make_app().specs.values())
    with closing(WebApp(specs, "Tools", token=TOKEN, root_path="tools/")) as web:
        host = {"Host": "localhost:8000"}
        assert web.guard("GET", "/", host).headers == (("Location", "/tools/login"),)
        assert 'action="/tools/login"' in web.handle_get("/login").body.decode()
        logged_in = web.handle_post("/login", "application/x-www-form-urlencoded", f"token={TOKEN}".encode())
        assert dict(logged_in.headers)["Location"] == "/tools/"
        assert "Path=/tools" in dict(logged_in.headers)["Set-Cookie"]

        index = web.handle_get("/").body.decode()
        assert 'href="/tools/run/shout"' in index
        # A proxy that passes the prefix on reaches the same pages as one that strips it.
        form = web.handle_get("/tools/run/shout").body.decode()
        assert 'action="/tools/run/shout"' in form and 'href="/tools/">' in form
        assert 'href="/tools/run/shout">Clear form</a>' in form
        assert 'href="/tools/">' in web.handle_get("/missing").body.decode()

        client = TestClient(
            create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost", root_path="/tools"
        )
        # uvicorn puts the prefix in front of the path it passes on, so the requests carry it too.
        assert client.get("/tools/api", follow_redirects=False).headers["location"] == "/tools/api/docs"
        assert "/tools/api/openapi.json" in client.get("/tools/api/docs").text
        assert 'action="/tools/login"' in client.get("/tools/").text

    assert clean_root_path("/") == "" and clean_root_path("/a/b/") == "/a/b"
    with pytest.raises(ValueError, match="letters, digits"):
        clean_root_path('/x"><script>')
    with pytest.raises(SystemExit):
        make_app().run(["--web", "--root-path", "/../etc"])
    assert "--root-path can only hold" in capsys.readouterr().err


def test_rest_api_with_a_token_needs_a_bearer_header():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client = TestClient(create_api(list(make_app().specs.values()), "Tools", token=TOKEN), base_url="http://localhost")

    assert client.post("/shout", json={"text": "hi"}).status_code == 401
    assert client.post("/shout", json={"text": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401
    allowed = client.post("/shout", json={"text": "hi"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert allowed.json() == {"result": "HI"}
    assert "HTTPBearer" in client.get("/openapi.json").json()["components"]["securitySchemes"]


def test_short_or_missing_tokens_are_refused(monkeypatch):
    from anyface.security import read_token

    monkeypatch.setenv("ANYFACE_TOKEN", "short")
    with pytest.raises(SystemExit, match="at least 16"):
        read_token("ANYFACE_TOKEN")
    monkeypatch.delenv("ANYFACE_TOKEN")
    with pytest.raises(SystemExit, match="ANYFACE_TOKEN"):
        read_token("ANYFACE_TOKEN")


def test_rest_api_validates_and_runs():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client = TestClient(create_api(list(make_app().specs.values()), "Tools"), base_url="http://localhost")

    response = client.post("/shout", json={"text": "hi", "times": 3, "case": "upper"})
    assert response.json() == {"result": "HI HI HI"}
    assert client.post("/shout", json={"times": 3}).status_code == 422
    assert client.post("/shout", json={"text": "hi", "case": "sideways"}).status_code == 422
    assert client.post("/shout", json={"text": "hi"}, headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/shout", content='{"text": "hi"}', headers={"Content-Type": "text/plain"}).status_code == 415


def test_rest_api_get_on_function_says_to_use_post_and_names_docs():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    specs = list(make_app().specs.values())
    api = create_api(specs, "Tools")
    client = TestClient(api, base_url="http://localhost")

    wrong_method = client.get("/shout")
    assert wrong_method.status_code == 405
    assert wrong_method.headers["allow"] == "POST"
    detail = wrong_method.json()["detail"]
    assert "POST" in detail and "/docs" in detail

    health = client.post("/health")
    assert health.status_code == 405
    assert "GET" in health.headers["allow"]
    assert health.json() == {"detail": "Method Not Allowed"}

    assert list(api.openapi()["paths"]["/shout"].keys()) == ["post"]

    prefixed = TestClient(api, base_url="http://localhost", root_path="/tools")
    prefixed_answer = prefixed.get("/tools/shout")
    assert prefixed_answer.status_code == 405
    assert prefixed_answer.headers["allow"] == "POST"
    assert "/tools/docs" in prefixed_answer.json()["detail"]

    with closing(WebApp(specs, "Tools", root_path="/tools")) as web:
        combined = TestClient(create_combined_app(web, api), base_url="http://localhost", root_path="/tools")
        combined_answer = combined.get("/tools/api/shout")
        assert combined_answer.status_code == 405
        assert combined_answer.headers["allow"] == "POST"
        assert "/tools/api/docs" in combined_answer.json()["detail"]


def test_web_and_api_share_one_port():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    specs = list(make_app().specs.values())
    with closing(WebApp(specs, "Tools", token=TOKEN)) as web:
        app = create_combined_app(web, create_api(specs, "Tools", token=TOKEN))
        client = TestClient(app, base_url="http://localhost", follow_redirects=False)
        bearer = {"Authorization": f"Bearer {TOKEN}"}

        assert client.get("/").headers["location"] == "/login"
        form = client.get("/run/shout", headers=bearer)
        assert 'action="/run/shout"' in form.text and "Content-Security-Policy" in form.headers
        posted = client.post("/run/shout", data={"text": "hi", "times": "2"}, headers=bearer)
        assert posted.status_code == 303
        assert "HI HI" in client.get(posted.headers["location"], headers=bearer).text
        cross_site = {**bearer, "Origin": "https://evil.example"}
        assert client.post("/run/shout", data={"text": "hi"}, headers=cross_site).status_code == 403

        assert client.post("/api/shout", json={"text": "hi"}).status_code == 401
        assert client.post("/api/shout", json={"text": "hi"}, headers=bearer).json() == {"result": "HI"}
        assert client.get("/api").headers["location"] == "/api/docs"
        assert client.get("/api/").headers["location"] == "docs"
        assert client.get("/api/openapi.json").json()["paths"].keys() == {"/shout", "/line_count"}
        assert client.get("/api/shout", headers={"Host": "evil.example"}).status_code == 400
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_mcp_server_lists_and_calls_tools():
    pytest.importorskip("mcp")
    from anyface.mcp_server import create_mcp

    server = create_mcp(list(make_app().specs.values()), "Tools")

    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    shout = tools["shout"]
    schema = shout.input_schema if hasattr(shout, "input_schema") else shout.inputSchema  # MCP SDK 2.x vs 1.x
    assert schema["required"] == ["text"]
    assert schema["properties"]["text"]["description"] == "What to say."

    result = asyncio.run(server.call_tool("shout", {"text": "hi", "exclaim": True}))
    assert "HI!" in str(result)


@pytest.fixture
def schedule_app():
    app = App()
    schedule_zone = timezone(timedelta(hours=5, minutes=30), "Schedule Time")

    @app
    def schedule(
        day: date,
        starts_at: datetime = datetime(2026, 12, 8, 14, 30, tzinfo=schedule_zone),
        ends_at: datetime | None = datetime(2026, 12, 8, 16, 30, 15),
    ) -> dict:
        assert type(day) is date
        return {"day": day, "starts_at": starts_at, "ends_at": ends_at, "zone": starts_at.tzname()}

    return app


def test_cli_parses_dates_and_utc_timestamps(schedule_app, capsys):
    result = schedule_app.run(["2026-12-08", "--starts-at", "2026-12-08T09:00:00Z"])
    assert result["day"] == date(2026, 12, 8)
    assert result["starts_at"] == datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
    assert '"starts_at": "2026-12-08T09:00:00+00:00"' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        schedule_app.run(["2026-12-08", "--starts-at", "2026-12-08T25:00"])
    assert "--starts-at:" in capsys.readouterr().err


def test_web_date_controls_have_hidden_local_today_buttons_and_date_limits():
    app = App()

    @app
    def schedule(
        day: Annotated[date, Limits(ge=date(2026, 1, 1), le=date(2027, 12, 31))],
        starts_at: datetime,
    ) -> str:
        return "scheduled"

    with closing(WebApp(list(app.specs.values()), "Schedule")) as web:
        form = web.handle_get("/run/schedule").body.decode()

    assert 'type="date" id="day" name="day"' in form
    assert 'min="2026-01-01" max="2027-12-31"' in form
    assert 'type="button" class="today-button" data-fill-today' in form
    assert 'aria-label="Set Day to today\'s date" hidden>Today</button>' in form
    assert 'type="datetime-local" step="any" id="starts_at" name="starts_at"' in form
    assert 'aria-label="Set Starts at to the current date and time" hidden>Now</button>' in form
    assert 'type="submit" class="today-button"' not in form


def test_web_date_controls_parse_values_and_keep_timezone_default(schedule_app):
    path = "/run/schedule"
    content_type = "application/x-www-form-urlencoded"
    with closing(WebApp(list(schedule_app.specs.values()), "Schedule")) as web:
        form = web.handle_get(path).body.decode()
        assert 'type="date" id="day" name="day" autofocus value="" required' in form
        assert 'type="datetime-local" step="any" id="starts_at" name="starts_at" value=""' in form
        assert 'name="ends_at" value="2026-12-08T16:30:15"' in form

        result = post_form(web, path, content_type, b"day=2026-12-08&starts_at=&ends_at=2026-12-08T17%3A45").body
        page = unescape(result.decode())
        assert '"day": "2026-12-08"' in page
        assert '"starts_at": "2026-12-08T14:30:00+05:30"' in page
        assert '"zone": "Schedule Time"' in page
        assert '"ends_at": "2026-12-08T17:45:00"' in page

        invalid = web.handle_post(path, content_type, b"day=2026-02-29&starts_at=2026-12-08T25:00")
        assert 'class="field-error" dir="auto" id="day-error">day:' in invalid.body.decode()
        assert 'class="field-error" dir="auto" id="starts_at-error">starts_at:' in invalid.body.decode()


def test_rest_date_schema_and_validation(schedule_app):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    api = create_api(list(schedule_app.specs.values()), "Schedule")
    schema = api.openapi()["components"]["schemas"]["schedule_input"]
    properties = schema["properties"]
    assert properties["day"]["format"] == "date"
    assert properties["starts_at"]["format"] == "date-time"
    assert properties["starts_at"]["default"] == "2026-12-08T14:30:00+05:30"
    assert {item["type"] for item in properties["ends_at"]["anyOf"]} == {"string", "null"}
    assert properties["ends_at"]["default"] == "2026-12-08T16:30:15"

    client = TestClient(api, base_url="http://localhost")
    response = client.post("/schedule", json={"day": "2026-12-08"})
    assert response.json()["result"]["ends_at"] == "2026-12-08T16:30:15"
    response = client.post("/schedule", json={"day": "2026-12-08", "ends_at": None})
    assert response.json() == {
        "result": {
            "day": "2026-12-08",
            "starts_at": "2026-12-08T14:30:00+05:30",
            "ends_at": None,
            "zone": "Schedule Time",
        }
    }
    response = client.post("/schedule", json={"day": "2026-12-08", "starts_at": "2026-12-08T25:00:00Z"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "starts_at"]


def test_mcp_date_schema_and_validation(schedule_app):
    pytest.importorskip("mcp")
    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        from mcp.server.fastmcp.exceptions import ToolError

    from anyface.mcp_server import create_mcp

    server = create_mcp(list(schedule_app.specs.values()), "Schedule")
    (tool,) = asyncio.run(server.list_tools())
    schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
    assert schema["properties"]["day"]["format"] == "date"
    assert schema["properties"]["starts_at"]["format"] == "date-time"
    assert schema["properties"]["starts_at"]["default"] == "2026-12-08T14:30:00+05:30"

    result = asyncio.run(server.call_tool("schedule", {"day": "2026-12-08", "ends_at": "2026-12-08T11:00:00Z"}))
    assert "Schedule Time" in str(result)
    assert "2026-12-08T11:00:00+00:00" in str(result)
    with pytest.raises(ToolError, match="day"):
        asyncio.run(server.call_tool("schedule", {"day": "2026-02-29"}))


def test_web_text_result_has_a_copy_button_and_the_page_script_is_the_only_one_allowed():
    import base64
    import hashlib

    from anyface.web import SECURITY_HEADERS

    app = make_app()

    @app
    def nothing() -> None:
        pass

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(
            web, "/run/shout", "application/x-www-form-urlencoded", b"text=a+%3Cb%3E&case=lower"
        ).body.decode()
        copy_block = re.search(
            r'<div class="output"><pre dir="auto">(.*?)</pre><button type="button" class="copy" hidden>Copy</button>',
            page,
        )
        assert copy_block and unescape(copy_block[1]) == "a <b>"

        done = post_form(web, "/run/nothing", "application/x-www-form-urlencoded", b"").body.decode()
        assert "<p>Done.</p>" in done and 'class="copy"' not in done

        csp = dict(SECURITY_HEADERS)["Content-Security-Policy"]
        script = re.search(r"<script>(.*?)</script>", page, re.DOTALL)[1]
        digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
        assert f"script-src 'sha256-{digest}';" in csp
        assert "script-src 'unsafe-inline'" not in csp
        assert "media-src 'self';" in csp


def test_web_result_shows_matching_cli_and_curl_commands(capsys, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    monkeypatch.setattr("anyface.web.uses_powershell", lambda: False)
    import json
    import shlex

    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    app = make_app()
    specs = list(app.specs.values())
    form = b"text=it's <b>&times=2&exclaim=on&case=lower"
    api_url = "http://127.0.0.1:8000/api"

    with closing(WebApp(specs, "Tools", command=["python", "app.py"], api_url=api_url)) as web:
        page = post_form(web, "/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert "<b>" not in page and "it&#x27;s &lt;b&gt;" in page
        cli, curl = [unescape(block) for block in re.findall(r'<pre dir="(?:auto|ltr)">(.*?)</pre>', page)[1:]]

        assert cli == "python app.py shout --times 2 --exclaim --case lower 'it'\"'\"'s <b>'"
        app.run(shlex.split(cli)[2:])
        assert capsys.readouterr().out == "it's <b> it's <b>!\n"

        words = shlex.split(curl)
        assert words[:4] == ["curl", "-X", "POST", f"{api_url}/shout"]
        body = json.loads(words[words.index("-d") + 1])
        assert body == {"text": "it's <b>", "times": 2, "exclaim": True, "case": "lower"}
        client = TestClient(create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost")
        assert client.post("/api/shout", json=body).json() == {"result": "it's <b> it's <b>!"}


def test_web_result_commands_follow_the_mode(monkeypatch):
    monkeypatch.setattr("anyface.web.uses_powershell", lambda: False)
    specs = list(make_app().specs.values())
    form = b"text=-hi&exclaim=on"

    with closing(WebApp(specs, "Tools", command=["anyface", "tools.py"])) as web:
        page = unescape(post_form(web, "/run/shout", "application/x-www-form-urlencoded", form).body.decode())
        assert "anyface tools.py shout --exclaim -- -hi" in page and "curl" not in page

    with closing(WebApp(specs, "Tools", token=TOKEN, api_url="http://127.0.0.1:8000/api")) as web:
        posted = post_form(web, "/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert '-H "Authorization: Bearer $ANYFACE_TOKEN"' in unescape(posted) and TOKEN not in posted

    api_url = "http://127.0.0.1:8000/api"
    with closing(WebApp(specs, "Tools", token=TOKEN, api_url=api_url, token_env="MY_SECRET")) as web:
        posted = unescape(post_form(web, "/run/shout", "application/x-www-form-urlencoded", form).body.decode())
        assert '-H "Authorization: Bearer $MY_SECRET"' in posted and "ANYFACE_TOKEN" not in posted

    with closing(WebApp(specs, "Tools")) as web:
        plain = post_form(web, "/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert "Run it again" not in plain


def test_web_form_downloads_dict_files_using_safe_keys(tmp_path):
    source = tmp_path / "original.txt"
    source.write_bytes(b"hello")
    app = App()

    @app
    def export() -> dict:
        return {"../icon.png": b"pixels", "count": 3, "folder/notes.txt": source}

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/export", "application/x-www-form-urlencoded", b"").body.decode()
        links = re.findall(r'href="(/download/[^"]+)" download="([^"]+)"', page)
        assert [name for _, name in links] == ["icon.png", "notes.txt"]
        assert '<img src="/download/' in page and '"count": 3' in unescape(page)
        for (url, name), content in zip(links, [b"pixels", b"hello"], strict=True):
            response = web.handle_get(url)
            assert response.headers[0][1].endswith("''" + name)
            assert response.file.read_bytes() == content


def test_dict_files_without_an_ending_get_the_one_that_fits(tmp_path):
    source = tmp_path / "original.txt"
    source.write_bytes(b"hello")
    app = App()

    @app
    def export() -> dict:
        return {"chart": b"\x89PNG\r\n\x1a\npixels", "notes": source, "README": b"plain"}

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/export", "application/x-www-form-urlencoded", b"").body.decode()
        names = re.findall(r'href="/download/[^"]+" download="([^"]+)"', page)
        assert names == ["chart.png", "notes.txt", "README"]
        assert page.count('<img src="/download/') == 1


def test_web_form_offers_returned_bytes_and_each_returned_file_as_downloads(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"pixels"
    first, second = tmp_path / "one.txt", tmp_path / "two.csv"
    first.write_text("1")
    second.write_text("2")

    app = App()

    @app
    def picture() -> bytes:
        return png

    song, clip = tmp_path / "song.mp3", tmp_path / "clip.mp4"
    song.write_bytes(b"audio")
    clip.write_bytes(b"video")

    @app
    def split() -> list:
        return [first, second, "not a file"]

    @app
    def media() -> list:
        return [song, clip]

    @app
    def report() -> io.BytesIO:
        buffer = io.BytesIO(b"%PDF-1.4 contents")
        buffer.seek(5)
        return buffer

    @app
    def note() -> io.StringIO:
        buffer = io.StringIO("hello\nworld")
        buffer.seek(5)
        return buffer

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/picture", "application/x-www-form-urlencoded", b"").body.decode()
        assert '<img src="/download/' in page and 'download="result.png"' in page
        download = web.handle_get(re.search(r'href="(/download/[^"]+)"', page)[1])
        assert download.file.read_bytes() == png and download.headers[0][1].startswith("attachment")

        page = post_form(web, "/run/split", "application/x-www-form-urlencoded", b"").body.decode()
        links = re.findall(r'href="(/download/[^"]+)" download="([^"]+)"', page)
        assert [name for _, name in links] == ["one.txt", "two.csv"]
        assert [web.handle_get(link).file.read_bytes() for link, _ in links] == [b"1", b"2"]
        assert '<pre dir="auto">not a file</pre>' in page and "<img" not in page

        page = post_form(web, "/run/media", "application/x-www-form-urlencoded", b"").body.decode()
        assert '<audio controls src="/download/' in page and 'download="song.mp3"' in page
        assert '<video controls src="/download/' in page and 'download="clip.mp4"' in page
        assert page.index("<audio") < page.index('download="song.mp3"')
        assert page.index("<video") < page.index('download="clip.mp4"')

        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        assert 'download="result.pdf"' in page
        download = web.handle_get(re.search(r'href="(/download/[^\"]+)"', page)[1])
        assert download.file.read_bytes() == b"%PDF-1.4 contents"

        page = post_form(web, "/run/note", "application/x-www-form-urlencoded", b"").body.decode()
        assert '<pre dir="auto">hello\nworld</pre>' in page


def test_returned_bytes_are_raw_on_the_cli_and_base64_in_the_api(capsysbinary):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import base64

    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()

    @app
    def blob() -> bytes:
        return b"\x00\xffdata"

    app.run([])
    assert capsysbinary.readouterr().out == b"\x00\xffdata"

    client = TestClient(create_api(list(app.specs.values()), "Tools"), base_url="http://localhost")
    assert base64.b64decode(client.post("/blob", json={}).json()["result"]) == b"\x00\xffdata"


def test_returned_buffers_are_raw_on_the_cli_and_plain_in_the_api(capsysbinary):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import base64

    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()

    @app
    def report() -> io.BytesIO:
        buffer = io.BytesIO(b"%PDF-1.4 contents")
        buffer.seek(5)
        return buffer

    @app
    def note() -> io.StringIO:
        buffer = io.StringIO("hello\nworld")
        buffer.seek(5)
        return buffer

    app.run(["report"])
    assert capsysbinary.readouterr().out == b"%PDF-1.4 contents"
    app.run(["note"])
    assert capsysbinary.readouterr().out == b"hello\nworld\n"

    client = TestClient(create_api(list(app.specs.values()), "Tools"), base_url="http://localhost")
    assert base64.b64decode(client.post("/report", json={}).json()["result"]) == b"%PDF-1.4 contents"
    response = client.post("/report", headers={"Accept": "application/octet-stream"})
    assert response.content == b"%PDF-1.4 contents" and "result.pdf" in response.headers["content-disposition"]
    assert client.post("/note", json={}).json() == {"result": "hello\nworld"}


def progress_app(release=None) -> App:
    from anyface import Progress

    app = App()

    @app
    def crunch(count: int, progress: Progress) -> str:
        for done in range(1, count + 1):
            progress(done, count, f"item {done}")
            if release is not None:
                release.wait(5)
        return f"crunched {count}"

    return app


def test_cli_prints_progress_to_stderr_and_the_result_to_stdout(capsys):
    progress_app().run(["2"])
    output = capsys.readouterr()
    assert output.out == "crunched 2\n"
    assert output.err == "anyface: 1/2 (50%) item 1\nanyface: 2/2 (100%) item 2\n"


def test_web_form_follows_a_slow_run_on_a_refreshing_page():
    import threading

    release = threading.Event()
    with closing(WebApp(list(progress_app(release).specs.values()), "Tools", root_path="/tools")) as web:
        web.wait_seconds = 0.2

        answer = web.handle_post("/run/crunch", "application/x-www-form-urlencoded", b"count=3")
        assert answer.status == 303
        location = dict(answer.headers)["Location"]
        assert location.startswith("/tools/jobs/")

        running = web.handle_get(location).body.decode()
        assert '<meta http-equiv="refresh" content="1">' in running
        assert '<progress value="1" max="3"></progress>' in running and "1/3 (33%) item 1" in running

        release.set()
        job = web.jobs[location.removeprefix("/tools/jobs/")]
        assert job.finished.wait(5)
        finished = web.handle_get(location).body.decode()
        assert "crunched 3" in finished and "refresh" not in finished
        assert 'value="3"' in finished
        assert web.handle_get("/jobs/unknown").status == 404


def test_mcp_tools_send_progress_notifications():
    mcp = pytest.importorskip("mcp")
    if not hasattr(mcp, "Client"):
        pytest.skip("the in-process MCP client needs MCP SDK 2")

    from anyface.mcp_server import create_mcp

    server = create_mcp(list(progress_app().specs.values()), "Tools")
    updates = []

    async def record(done, total, message):
        updates.append((done, total, message))

    async def call():
        async with mcp.Client(server) as client:
            tools = await client.list_tools()
            assert list(tools.tools[0].input_schema["properties"]) == ["count"]
            return await client.call_tool("crunch", {"count": 2}, progress_callback=record)

    result = asyncio.run(call())
    assert "crunched 2" in str(result)
    assert updates == [(1, 2, "item 1"), (2, 2, "item 2")]


def test_dataclass_and_pydantic_parameters_work_in_every_interface(capsys):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("mcp")
    from dataclasses import dataclass

    from fastapi.testclient import TestClient
    from pydantic import BaseModel, field_validator

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    @dataclass
    class Size:
        width: int
        height: int = 600
        sharpen: bool = False

    class Window(BaseModel):
        start: date
        days: int = 7

        @field_validator("days")
        @classmethod
        def at_least_one(cls, value: int) -> int:
            if value < 1:
                raise ValueError("needs at least one day")
            return value

    app = App()

    @app
    def plan(size: Size, window: Window | None = None) -> str:
        shown = f"{size.width}x{size.height} sharpen={size.sharpen}"
        return f"{shown} {window.start} +{window.days}" if window else shown

    app.run(["--size-width", "800", "--size-sharpen", "--window-start", "2026-01-02"])
    assert capsys.readouterr().out == "800x600 sharpen=True 2026-01-02 +7\n"
    with pytest.raises(SystemExit):
        app.run(["--size-width", "8", "--window-start", "2026-01-02", "--window-days", "0"])
    err = capsys.readouterr().err
    assert "--window-days: needs at least one day" in err and "Value error," not in err

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools", command=["python", "app.py"])) as web:
        page = web.handle_get("/").body.decode()
        assert page.count("<fieldset") == 2 and 'name="size.width"' in page and 'name="window.start"' in page
        posted = post_form(web, "/run/plan", "application/x-www-form-urlencoded", b"size.width=7").body.decode()
        assert "7x600 sharpen=False" in posted and "python app.py --size-width 7" in unescape(posted)
        missing = web.handle_post("/run/plan", "application/x-www-form-urlencoded", b"size.width=7&window.days=2")
        assert 'id="window.start-error"' in missing.body.decode()

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    answer = client.post("/plan", json={"size": {"width": 3}, "window": {"start": "2026-01-02", "days": 2}})
    assert answer.json() == {"result": "3x600 sharpen=False 2026-01-02 +2"}
    assert (
        client.post("/plan", json={"size": {"width": 3}, "window": {"start": "2026-01-02", "days": 0}}).status_code
        == 422
    )

    server = create_mcp(specs, "Tools")
    result = asyncio.run(server.call_tool("plan", {"size": {"width": 5, "sharpen": True}}))
    assert "5x600 sharpen=True" in str(result)


@pytest.mark.parametrize("kind", ["value", "assertion"])
def test_pydantic_validator_messages_omit_value_and_assertion_prefixes(capsys, kind):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("mcp")
    from typing import Annotated

    from fastapi.testclient import TestClient
    from pydantic import AfterValidator, BaseModel, model_validator

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    class Range(BaseModel):
        lo: int
        hi: int

        @model_validator(mode="after")
        def ordered(self) -> "Range":
            if self.lo > self.hi:
                if kind == "value":
                    raise ValueError("lo is above hi")
                raise AssertionError("lo is above hi")
            return self

    def non_empty(value: str) -> str:
        if not value:
            if kind == "value":
                raise ValueError("name is empty")
            raise AssertionError("name is empty")
        return value

    app = App()

    @app
    def span(r: Range, label: Annotated[str, AfterValidator(non_empty)] = "ok") -> str:
        return f"{label}:{r.lo}-{r.hi}"

    with pytest.raises(SystemExit):
        app.run(["--r-lo", "5", "--r-hi", "1"], prog="tool")
    cli_err = capsys.readouterr().err
    assert "r: lo is above hi" in cli_err
    assert "Value error," not in cli_err and "Assertion failed," not in cli_err

    with pytest.raises(SystemExit):
        app.run(["--r-lo", "1", "--r-hi", "5", "--label", ""], prog="tool")
    label_err = capsys.readouterr().err
    assert "--label: name is empty" in label_err
    assert "Value error," not in label_err and "Assertion failed," not in label_err

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        page = post_form(web, "/run/span", "application/x-www-form-urlencoded", b"r.lo=5&r.hi=1").body.decode()
        assert "lo is above hi" in page
        assert "Value error," not in page and "Assertion failed," not in page

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    response = client.post("/span", json={"r": {"lo": 5, "hi": 1}})
    assert response.status_code == 422
    assert response.json()["detail"] == [{"type": "value_error", "loc": ["body", "r"], "msg": "lo is above hi"}]

    server = create_mcp(specs, "Tools")
    with pytest.raises(Exception) as exc_info:
        asyncio.run(server.call_tool("span", {"r": {"lo": 5, "hi": 1}}))
    mcp_err = str(exc_info.value)
    assert "r: lo is above hi" in mcp_err
    assert "Value error," not in mcp_err and "Assertion failed," not in mcp_err


def test_pydantic_non_validator_error_messages_stay_unchanged():
    pydantic = pytest.importorskip("pydantic")

    from anyface.errors import ConversionError
    from anyface.params import model_error

    class Range(pydantic.BaseModel):
        lo: int
        hi: int = pydantic.Field(gt=0)

    with pytest.raises(pydantic.ValidationError) as exc_info:
        Range(lo="not-a-number", hi=1)  # type: ignore[arg-type]
    parsed = model_error(exc_info.value, ("r",))
    assert isinstance(parsed, ConversionError)
    assert parsed.path == ("r", "lo")
    assert "Input should be a valid integer" in parsed.message

    with pytest.raises(pydantic.ValidationError) as limit_exc:
        Range(lo=1, hi=0)
    limit_error = model_error(limit_exc.value, ("r",))
    assert limit_error.path == ("r", "hi")
    assert "Input should be greater than 0" in limit_error.message


def test_set_and_tuple_parameters_arrive_as_their_own_type(capsys):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()

    @app
    def describe(names: set[str], sizes: tuple[int, ...] = (1, 2)) -> str:
        return f"{type(names).__name__} {sorted(names)} {type(sizes).__name__} {sizes}"

    app.run(["a", "b", "a", "--sizes", "3", "4"])
    assert capsys.readouterr().out == "set ['a', 'b'] tuple (3, 4)\n"

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        page = post_form(web, "/run/describe", "application/x-www-form-urlencoded", b"names=x%0Ay%0Ax&sizes=5")
        assert "set [&#x27;x&#x27;, &#x27;y&#x27;] tuple (5,)" in page.body.decode()

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    response = client.post("/describe", json={"names": ["b", "b"]})
    assert response.json() == {"result": "set ['b'] tuple (1, 2)"}


def test_bool_parameter_whose_name_starts_with_no(capsys):
    app = App()

    @app
    def paint(no_color: bool = False) -> bool:
        return no_color

    for args, expected in [(["--no-color"], "True"), (["--no-no-color"], "False")]:
        app.run(args)
        assert capsys.readouterr().out == expected + "\n", args

    # The command the web form shows for a checked box gives the same result when run.
    with closing(WebApp(list(app.specs.values()), "Tools", command=["python", "app.py"])) as web:
        page = post_form(web, "/run/paint", "application/x-www-form-urlencoded", b"no_color=on").body.decode()
        assert "python app.py --no-color</pre>" in page


def test_cli_command_survives_dashes_and_list_options():
    import shlex

    from anyface.cli import build_parser
    from anyface.commands import cli_command

    app = App()

    @app
    def greet(name: str, prefix: str = "Hi", tags: list[str] | None = None) -> str:
        return name

    spec = app.specs["greet"]
    cases = [
        {"name": "-bob", "prefix": "-x", "tags": None},
        {"name": "bob", "prefix": "Hi", "tags": ["a", "b"]},
        {"name": "bob", "prefix": "Hi", "tags": ["-1", "2.5"]},
    ]
    for values in cases:
        line = cli_command(["prog"], spec, values, subcommand=False)
        args = build_parser([spec], "prog").parse_args(shlex.split(line)[1:])
        assert vars(args) == values, line

    # argparse can't take "-a" as a list item at all, so no command is offered.
    assert cli_command(["prog"], spec, {"name": "bob", "prefix": "Hi", "tags": ["-a"]}, subcommand=False) is None


def test_web_result_hides_commands_for_uploaded_files():
    specs = list(make_app().specs.values())
    boundary = "x"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\none\r\n'
        f"--{boundary}--\r\n"
    ).encode()
    with closing(WebApp(specs, "Tools", command=["python", "app.py"], api_url="http://127.0.0.1:8000/api")) as web:
        page = post_form(web, "/run/line_count", f"multipart/form-data; boundary={boundary}", body).body.decode()
        assert '"lines": 1' in unescape(page) and "Run it again" not in page


def test_lists_of_choices_and_dates_in_every_interface(capsys):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("mcp")
    from fastapi.testclient import TestClient

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    app = App()

    @app
    def tag(
        labels: list[Literal["bug", "docs", "feature"]],
        cases: list[Case] = (Case.upper,),
        days: list[date] = (),
        stamps: list[datetime] = (),
    ) -> dict:
        return {
            "labels": labels,
            "cases": [case.name for case in cases],
            "days": [day.isoformat() for day in days],
            "stamps": [stamp.isoformat() for stamp in stamps],
        }

    result = app.run(["bug", "docs", "--cases", "lower", "--days", "2026-12-08", "--stamps", "2026-12-08T14:30Z"])
    assert result == {
        "labels": ["bug", "docs"],
        "cases": ["lower"],
        "days": ["2026-12-08"],
        "stamps": ["2026-12-08T14:30:00+00:00"],
    }
    capsys.readouterr()
    with pytest.raises(SystemExit):
        app.run(["nope"])
    assert "labels: 'nope' is not one of: bug, docs, feature" in capsys.readouterr().err

    with closing(WebApp(list(app.specs.values()), "Tag")) as web:
        form = web.handle_get("/run/tag").body.decode()
        assert 'type="checkbox" id="labels-bug" name="labels" value="bug"' in form
        assert 'type="checkbox" id="cases-upper" name="cases" value="upper" checked' in form
        result = post_form(
            web,
            "/run/tag",
            "application/x-www-form-urlencoded",
            b"labels=bug&labels=feature&cases=lower&days=2026-12-08",
        )
        assert '"labels": [\n    "bug",\n    "feature"\n  ]' in unescape(result.body.decode())
        invalid = web.handle_post(
            "/run/tag", "application/x-www-form-urlencoded", b"labels=bug&days=not-a-date"
        ).body.decode()
        # The ticked box stays ticked after the failed submit, and the error names the parameter.
        assert 'value="bug" checked' in invalid
        assert 'class="field-error" dir="auto" id="days-error">days:' in invalid

    api = create_api(list(app.specs.values()), "Tag")
    properties = api.openapi()["components"]["schemas"]["tag_input"]["properties"]
    assert properties["labels"]["items"] == {"enum": ["bug", "docs", "feature"], "type": "string"}
    assert properties["cases"]["items"]["enum"] == ["upper", "lower"]
    assert properties["days"]["items"] == {"format": "date", "type": "string"}
    assert properties["stamps"]["items"] == {"format": "date-time", "type": "string"}
    client = TestClient(api, base_url="http://localhost")
    response = client.post("/tag", json={"labels": ["bug"], "days": ["2026-12-08"]})
    assert response.json()["result"]["days"] == ["2026-12-08"]
    assert client.post("/tag", json={"labels": ["nope"]}).status_code == 422
    assert client.post("/tag", json={"labels": [], "days": ["2026-12-08T14:30"]}).status_code == 422

    server = create_mcp(list(app.specs.values()), "Tag")
    (tool,) = asyncio.run(server.list_tools())
    schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
    assert schema["properties"]["labels"]["items"]["enum"] == ["bug", "docs", "feature"]
    assert schema["properties"]["days"]["items"]["format"] == "date"
    result = asyncio.run(server.call_tool("tag", {"labels": ["docs"], "stamps": ["2026-12-08T14:30Z"]}))
    assert "2026-12-08T14:30:00+00:00" in str(result)


def test_dict_parameters_in_every_interface(capsys):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    pytest.importorskip("mcp")
    from fastapi.testclient import TestClient

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    app = App()

    @app
    def stock(counts: dict[str, int], flags: dict[str, bool] | None = None, labels: dict = {"env": "dev"}) -> dict:  # noqa: B006
        return {"total": sum(counts.values()), "flags": flags, "labels": labels}

    assert app.run(["--counts", "apples=3", "pears=4", "--counts", "plums=1"])["total"] == 8
    assert app.run(["--counts", "a=1", "--flags", "fresh=yes"])["flags"] == {"fresh": True}
    capsys.readouterr()
    with pytest.raises(SystemExit):
        app.run(["--counts", "apples=many"])
    assert "--counts[apples]: 'many' is not a whole number" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        app.run(["--counts", "apples"])
    assert "--counts: expected key=value, got 'apples'" in capsys.readouterr().err

    with closing(WebApp(list(app.specs.values()), "Stock", command=["python", "app.py"])) as web:
        form = web.handle_get("/").body.decode()
        assert 'placeholder="One key=value per line"' in form
        assert ">env=dev</textarea>" in form
        page = unescape(
            post_form(web, "/run/stock", "application/x-www-form-urlencoded", b"counts=a%3D2%0D%0Ab%3D5").body.decode()
        )
        assert '"total": 7' in page
        assert "python app.py --counts a=2 b=5" in page
        invalid = web.handle_post("/run/stock", "application/x-www-form-urlencoded", b"counts=a%3Dx").body.decode()
        assert 'id="counts-error">counts[a]:' in invalid

    api = create_api(list(app.specs.values()), "Stock")
    properties = api.openapi()["components"]["schemas"]["stock_input"]["properties"]
    assert properties["counts"] == {"additionalProperties": {"type": "integer"}, "title": "Counts", "type": "object"}
    client = TestClient(api, base_url="http://localhost")
    assert client.post("/stock", json={"counts": {"a": 1, "b": 2}}).json()["result"]["total"] == 3
    assert client.post("/stock", json={"counts": {"a": "x"}}).status_code == 422

    server = create_mcp(list(app.specs.values()), "Stock")
    (tool,) = asyncio.run(server.list_tools())
    schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
    assert schema["properties"]["counts"]["additionalProperties"] == {"type": "integer"}
    # Older MCP SDKs indent the JSON result, newer ones send it compact.
    assert re.search(r'"total": ?9\b', str(asyncio.run(server.call_tool("stock", {"counts": {"a": 4, "b": 5}}))))


def generator_app() -> App:
    app = App(title="Tools")

    @app
    def count(count: int):
        for number in range(1, count + 1):
            yield f"item {number}"

    @app
    async def count_async(count: int):
        for number in range(1, count + 1):
            await asyncio.sleep(0)
            yield {"number": number}

    @app
    def fail(count: int):
        yield "first"
        raise ValueError("boom")

    return app


def test_cli_streams_generator_items_one_per_line(capsys):
    app = generator_app()

    assert app.run(["count", "2"]) == ["item 1", "item 2"]
    assert capsys.readouterr().out == "item 1\nitem 2\n"

    assert app.run(["count-async", "2"]) == [{"number": 1}, {"number": 2}]
    assert capsys.readouterr().out == '{"number": 1}\n{"number": 2}\n'

    with pytest.raises(SystemExit) as exit_info:
        app.run(["fail", "1"])
    output = capsys.readouterr()
    assert exit_info.value.code == 1
    assert output.out == "first\n"
    assert output.err == "anyface: error: ValueError: boom\n"


def test_cli_stops_quietly_with_130_on_keyboard_interrupt(capsys):
    app = App()

    @app
    def slow() -> str:
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as exit_info:
        app.run([], prog="tools.py")
    assert exit_info.value.code == 130
    shown = capsys.readouterr()
    assert shown.err == ""


def test_cli_stops_quietly_with_130_on_async_keyboard_interrupt(capsys):
    app = App()

    @app
    async def slow() -> str:
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as exit_info:
        app.run([], prog="tools.py")
    assert exit_info.value.code == 130
    shown = capsys.readouterr()
    assert shown.err == ""


def test_cli_stops_quietly_with_130_on_stream_keyboard_interrupt(capsys):
    app = App()

    @app
    def stream():
        yield "first"
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as exit_info:
        app.run([], prog="tools.py")
    assert exit_info.value.code == 130
    shown = capsys.readouterr()
    assert shown.out == "first\n"
    assert shown.err == ""


def test_cli_ends_the_progress_line_on_keyboard_interrupt(capsys, monkeypatch):
    from anyface import Progress

    class Live(io.StringIO):
        def isatty(self) -> bool:
            return True

    app = App()
    live = Live()
    monkeypatch.setattr(sys, "stderr", live)
    monkeypatch.setenv("COLUMNS", "60")

    @app
    def slow(progress: Progress) -> str:
        progress(1, 2, "item 1")
        raise KeyboardInterrupt

    with pytest.raises(SystemExit) as exit_info:
        app.run([], prog="tools.py")
    assert exit_info.value.code == 130
    assert live.getvalue() == "\r\x1b[Kanyface: [##########----------] 1/2 (50%) item 1\n"


def test_web_form_shows_all_generator_items_and_partial_output_on_error():
    specs = list(generator_app().specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        page = post_form(web, "/run/count", "application/x-www-form-urlencoded", b"count=2").body.decode()
        assert '"item 1"' in unescape(page) and '"item 2"' in unescape(page)

        page = post_form(web, "/run/count_async", "application/x-www-form-urlencoded", b"count=2").body.decode()
        assert '"number": 1' in unescape(page) and '"number": 2' in unescape(page)

        page = post_form(web, "/run/fail", "application/x-www-form-urlencoded", b"count=1").body.decode()
        assert '"first"' in unescape(page) and "ValueError: boom" in page


def test_rest_api_streams_generator_items_as_ndjson():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import json

    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client = TestClient(create_api(list(generator_app().specs.values()), "Tools"), base_url="http://localhost")

    response = client.post("/count", json={"count": 2})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    assert [json.loads(line) for line in response.text.splitlines()] == [{"result": "item 1"}, {"result": "item 2"}]

    response = client.post("/count_async", json={"count": 2})
    assert [json.loads(line) for line in response.text.splitlines()] == [
        {"result": {"number": 1}},
        {"result": {"number": 2}},
    ]

    response = client.post("/fail", json={"count": 1})
    assert [json.loads(line) for line in response.text.splitlines()] == [
        {"result": "first"},
        {"error": "ValueError: boom"},
    ]


def test_mcp_streams_generator_items_as_progress_and_returns_the_list():
    mcp = pytest.importorskip("mcp")

    from anyface.mcp_server import create_mcp

    server = create_mcp(list(generator_app().specs.values()), "Tools")
    result = asyncio.run(server.call_tool("count", {"count": 2}))
    assert "item 1" in str(result) and "item 2" in str(result)
    result = asyncio.run(server.call_tool("count_async", {"count": 2}))
    assert "number" in str(result)

    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        from mcp.server.fastmcp.exceptions import ToolError

    with pytest.raises(ToolError, match="boom"):
        asyncio.run(server.call_tool("fail", {"count": 1}))

    if not hasattr(mcp, "Client"):
        pytest.skip("the in-process MCP client needs MCP SDK 2")
    updates = []

    async def record(done, total, message):
        updates.append((done, total, message))

    async def call():
        async with mcp.Client(server) as client:
            return await client.call_tool("count", {"count": 2}, progress_callback=record)

    assert "item 2" in str(asyncio.run(call()))
    assert updates == [(1, None, "item 1"), (2, None, "item 2")]


def test_web_form_marks_user_text_with_automatic_direction():
    app = App()

    @app(description="مرحبا بالعالم")
    def greet(name: Annotated[str, "שלום"], note: str = "مرحبا") -> str:
        """Greet.

        Examples:
            greet --name=مرحبا
        """
        return f"مرحبا {name}"

    with closing(WebApp(list(app.specs.values()), "Test")) as web:
        page = web.handle_get("/run/greet").body.decode()
    assert '<h1 dir="auto">' in page
    assert '<p class="description" dir="auto">مرحبا بالعالم</p>' in page
    assert '<label dir="auto" for="name">' in page
    assert '<input dir="auto"' in page
    assert '<pre dir="ltr">greet --name=مرحبا</pre>' in page
    assert "unicode-bidi: plaintext" in page
    assert "text-align: start" in page


@pytest.mark.parametrize(
    ("name", "label"),
    [
        ("max_width", "Max width"),
        ("maxWidth", "Max width"),
        ("userID", "User ID"),
        ("userIDs", "User ids"),
        ("parseHTMLPage", "Parse HTML page"),
        ("maxWidth2", "Max width2"),
        ("width2Max", "Width2 max"),
        ("sha256", "Sha256"),
        ("mp3_file", "Mp3 file"),
        ("API_KEY", "Api key"),
        ("H2O", "H2O"),
        ("URL", "URL"),
        ("x", "X"),
        ("größeMax", "Größe max"),
        ("名前", "名前"),
    ],
)
def test_title_case_splits_camel_case_names_into_words(name, label):
    assert title_case(name) == label


@pytest.mark.parametrize("color", ["#abc", "#2f6f4e", "#2f6f4e80"])
def test_hex_color_results_show_a_preview(color: str):
    shown = text_block(color)
    assert f"background-color:{color}" in shown
    assert f'<pre hidden dir="auto">{color}</pre>' in shown

    table = table_block([{"color": color}])
    assert f"background-color:{color}" in table
    copied = re.search(r"<pre hidden dir=\"auto\">(.*?)</pre>", table, re.S)[1]
    assert color in copied and "<span" not in copied


def test_hex_color_copy_and_csv_keep_the_plain_code():
    color = "#2f6f4e"
    rows = [{"color": color}]
    table = table_block(rows)
    copied = re.search(r"<pre hidden dir=\"auto\">(.*?)</pre>", table, re.S)[1]
    assert copied.replace("\r\n", "\n") == f"color\n{color}\n"
    exported = list(csv.reader(io.StringIO(table_csv(rows).decode("utf-8-sig"), newline="")))
    assert exported == [["color"], [color]]


@pytest.mark.parametrize("value", ["#12", "#fff;x", "#ggg", "prefix #fff"])
def test_text_that_only_looks_like_a_hex_color_has_no_preview(value: str):
    assert "background-color:" not in text_block(value)
    table = table_block([{"color": value}])
    assert "background-color:" not in table
    copied = re.search(r"<pre hidden dir=\"auto\">(.*?)</pre>", table, re.S)[1]
    assert value in copied


def test_web_decimal_fields_use_the_decimal_keypad_when_negative_values_are_excluded():
    app = App()

    @app
    def prices(
        price: Annotated[Decimal, Limits(ge=0)],
        adjustment: Decimal,
    ) -> str:
        return f"{price}:{adjustment}"

    with closing(WebApp(list(app.specs.values()), "Shop")) as web:
        form = web.handle_get("/run/prices").body.decode()
        assert re.search(r'<input[^>]*id="price"[^>]*inputmode="decimal"', form)
        adjustment = re.search(r'<input[^>]*id="adjustment"[^>]*>', form)
        assert adjustment is not None and "inputmode=" not in adjustment.group()

        page = post_form(
            web, "/run/prices", "application/x-www-form-urlencoded", b"price=12.50&adjustment=-1.25"
        ).body.decode()
        assert '<pre dir="auto">12.50:-1.25</pre>' in page


def test_a_default_that_is_not_a_choice_does_not_select_the_first_one():
    app = App()

    with pytest.warns(UserWarning, match="'green'"):

        @app
        def paint(color: Literal["red", "blue"] = "green") -> str:
            return color

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        form = web.handle_get("/run/paint").body.decode()
        assert '<option dir="auto" value="" disabled selected>Choose one</option>' in form
        assert form.count(" selected>") == 1


def test_cli_accepts_underscore_function_name(capsys):
    app = App()

    @app
    def add_images(a: int, b: int) -> int:
        return a + b

    @app
    def shout(text: str) -> str:
        return text.upper()

    app.run(["add_images", "2", "3"], prog="math")
    assert capsys.readouterr().out == "5\n"
    with pytest.raises(SystemExit) as stopped:
        app.run(["add_images", "--help"], prog="math")
    assert stopped.value.code == 0
    assert "usage: math add-images" in capsys.readouterr().out


def test_a_result_table_can_be_scrolled_with_the_keyboard():
    assert '<div class="table-wrap" tabindex="0" role="region" aria-label="Result table">' in table_block([{"a": 1}])


def test_web_responses_ask_search_engines_not_to_index():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api
    from anyface.web import SECURITY_HEADERS

    assert ("X-Robots-Tag", "noindex") in SECURITY_HEADERS

    app = App(title="Tools")

    @app
    def hello() -> str:
        return "hi"

    @app
    def report() -> io.BytesIO:
        buffer = io.BytesIO(b"report")
        buffer.seek(0)
        return buffer

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools", token=TOKEN)) as web:
        client = TestClient(
            create_combined_app(web, create_api(specs, "Tools", token=TOKEN)),
            base_url="http://localhost",
            follow_redirects=False,
        )
        bearer = {"Authorization": f"Bearer {TOKEN}"}
        answers = [
            client.get("/"),
            client.get("/health"),
            client.get("/login"),
            client.get("/run/hello", headers=bearer),
            client.post("/run/hello", data={}, headers=bearer),
        ]
        result = client.post("/run/report", data={}, headers=bearer, follow_redirects=True)
        answers.append(result)
        link = re.search(r'href="(/download/[^"]+)"', result.text)
        assert link
        answers.append(client.get(link[1], headers=bearer))
        for response in answers:
            assert response.headers.get("x-robots-tag") == "noindex"


def test_api_docs_link_in_footer_only_when_the_api_is_mounted():
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    app = App(title="Tools")

    @app
    def shout(text: str) -> str:
        return text.upper()

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        form = web.handle_get("/").body.decode()
        assert "api/docs" not in form

    with closing(WebApp(specs, "Tools", api_url="http://127.0.0.1:8000/api")) as web:
        form = web.handle_get("/").body.decode()
        assert '<a class="api-docs" href="/api/docs">REST API docs</a>' in form

    with closing(WebApp(specs, "Tools", api_url="http://127.0.0.1:8000/api", root_path="tools/")) as web:
        client = TestClient(
            create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost", root_path="/tools"
        )
        page = client.get("/tools/").text
        assert '<a class="api-docs" href="/tools/api/docs">REST API docs</a>' in page
        assert client.get("/tools/api/docs").status_code == 200


def _resize_app(title: str) -> App:
    app = App(title=title)

    @app
    def resize(width: int) -> int:
        return width

    return app


def test_browser_tab_shows_function_and_tool_without_repeating_a_shared_name():
    multi = _resize_app("Photo tools")
    with closing(WebApp(list(multi.specs.values()), "Photo tools")) as web:
        form = web.handle_get("/run/resize").body.decode()
        assert "<title>Resize - Photo tools</title>" in form
        assert '<h1 dir="auto">Resize</h1>' in form

    single = _resize_app("Resize")
    with closing(WebApp(list(single.specs.values()), "Resize")) as web:
        form = web.handle_get("/").body.decode()
        assert "<title>Resize</title>" in form
        assert '<h1 dir="auto">Resize</h1>' in form


def test_web_table_copy_offers_a_markdown_button():
    app = App()

    @app
    def report() -> list[dict]:
        return [
            {"name": "a | b\nc", "count": 2},
            {"name": "<b>safe</b>\r\nd", "count": None},
        ]

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = post_form(web, "/run/report", "application/x-www-form-urlencoded", b"").body.decode()
        assert "<b>safe</b>" not in page
        tsv = re.search(
            r'<pre hidden dir="auto">(.*?)</pre><button type="button" class="copy" hidden>Copy</button>', page, re.S
        )
        assert tsv
        md = re.search(
            r'<pre hidden dir="auto" data-copy="markdown">(.*?)</pre>'
            r'<button type="button" class="copy" data-copy="markdown" data-label="Copy as Markdown" hidden>'
            r"Copy as Markdown</button>",
            page,
            re.S,
        )
        assert md
        text = unescape(md[1])
        assert text == (
            "| name | count |\n"
            "| --- | --- |\n"
            r"| a \| b<br>c | 2 |"
            "\n"
            r"| &lt;b&gt;safe&lt;/b&gt;<br>d |  |"
        )
        rows = list(csv.reader(io.StringIO(unescape(tsv[1]), newline=""), delimiter="\t"))
        assert rows == [["name", "count"], ["a | b\nc", "2"], ["<b>safe</b>\r\nd", ""]]


def test_web_addresses_in_description_and_help_are_clickable():
    address = "https://example.com/docs?a=1&b=2"
    link = web_address_link(escape(address))

    app = App()

    @app(description=f"See {address} for the format.")
    def guide(
        name: Annotated[str, f"See {address} and <script>alert(1)</script>"] = "",
    ) -> str:
        return name

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = web.handle_get("/run/guide").body.decode()
        assert f'<p class="description" dir="auto">See {link} for the format.</p>' in page
        assert (
            f'<p class="help" dir="auto" id="name-help">See {link} and &lt;script&gt;alert(1)&lt;/script&gt;</p>'
            in page
        )
        assert "<script>alert(1)</script>" not in page
        assert "<a " not in "".join(re.findall(r"<label\b.*?</label>", page, re.S))
