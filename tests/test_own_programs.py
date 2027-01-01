import gzip
import io
import os
import struct
import subprocess
import sys
import wave
import zipfile
from contextlib import closing
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

import pytest
from web_helpers import post_form

from anyface import App, ConversionError
from anyface.commands import cli_command
from anyface.output import guess_suffix
from anyface.results import file_block, result_parts
from anyface.web import WebApp


@dataclass
class Ratio:
    top: int
    bottom: int

    def __post_init__(self):
        assert self.top >= 0, "top can't be negative"
        self.value = {1: "one"}[self.top] if self.bottom == 7 else self.top / self.bottom


def share(ratio: Ratio) -> str:
    return str(ratio.value)


def only_spec(func):
    app = App()
    app(func)
    return app, next(iter(app.specs.values()))


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"top": -1, "bottom": 1}, "top can't be negative"),
        ({"top": 1, "bottom": 0}, "ZeroDivisionError: "),
        ({"top": 5, "bottom": 7}, "KeyError: 5"),
    ],
)
def test_a_failed_check_in_a_model_is_an_input_error_everywhere(body, message, capsys):
    app, spec = only_spec(share)
    with pytest.raises(ConversionError, match="ratio: .*" + message):
        spec.params[0].read(body)
    with pytest.raises(SystemExit):
        app.run(["--ratio-top", str(body["top"]), "--ratio-bottom", str(body["bottom"])], prog="tool")
    assert message in capsys.readouterr().err
    form = f"ratio.top={body['top']}&ratio.bottom={body['bottom']}".encode()
    with closing(WebApp([spec], "Tool")) as web:
        page = post_form(web, "/run/share", "application/x-www-form-urlencoded", form)
    assert 'class="field-error"' in page.body.decode()
    assert message.replace("'", "&#x27;") in page.body.decode()


def test_the_api_answers_422_for_a_failed_check_in_a_model():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    _, spec = only_spec(share)
    client = TestClient(create_api([spec], "Tool"), base_url="http://localhost")
    answer = client.post("/share", json={"ratio": {"top": 1, "bottom": 0}})
    assert answer.status_code == 422
    assert "ZeroDivisionError" in answer.json()["detail"][0]["msg"]


def test_a_custom_type_may_fail_with_an_arithmetic_error():
    from anyface import register_type
    from anyface.registry import CUSTOM_TYPES

    register_type(Fraction, parse=Fraction, format=str)
    try:

        def halve(part: Fraction) -> Fraction:
            return part / 2

        _, spec = only_spec(halve)
        assert spec.params[0].read("1/2") == Fraction(1, 2)
        with pytest.raises(ConversionError, match="part: ZeroDivisionError"):
            spec.params[0].read("1/0")
    finally:
        CUSTOM_TYPES.pop(Fraction, None)


@dataclass
class Trim:
    colour: str | None
    shiny: bool


def test_an_optional_group_with_a_checkbox_can_stay_empty_in_the_web_form():
    def paint(trim: Trim | None = None, pair: tuple[bool, int] | None = None) -> list:
        return [trim, pair]

    _, spec = only_spec(paint)
    with closing(WebApp([spec], "Tool")) as web:
        for form, expected in (
            (b"trim.colour=&pair.2=", [None, None]),
            (b"trim.colour=red&trim.shiny=on&pair.2=4", [Trim("red", True), (False, 4)]),
        ):
            web.jobs.clear()
            post_form(web, "/run/paint", "application/x-www-form-urlencoded", form)
            (job,) = web.jobs.values()
            assert job.run.result == expected


def test_a_shown_command_always_repeats_the_same_call():
    def paint(trim: Trim = Trim("red", True), size: Ratio | None = Ratio(1, 2)) -> list:
        return [trim, size]

    _, spec = only_spec(paint)
    given = {"trim": Trim("blue", False), "size": Ratio(1, 2)}
    assert cli_command(["tool"], spec, given, subcommand=False) == "tool --trim-colour blue --no-trim-shiny"
    assert cli_command(["tool"], spec, {**given, "trim": Trim(None, True)}, subcommand=False) is None
    assert cli_command(["tool"], spec, {**given, "size": None}, subcommand=False) is None


def test_whole_numbers_in_a_list_of_floats_still_get_a_shown_command():
    def mean(numbers: list[float], point: tuple[float, float] = (0, 0)) -> float:
        return sum(numbers) / len(numbers)

    _, spec = only_spec(mean)
    given = {"numbers": [2, 8], "point": (1, 2)}
    assert cli_command(["tool"], spec, given, subcommand=False) == "tool --point 1 2 2 8"


def test_spaces_in_the_lines_of_a_web_list_are_kept():
    def rows(maze: list[str], numbers: list[int]) -> list:
        return [maze, numbers]

    _, spec = only_spec(rows)
    with closing(WebApp([spec], "Tool")) as web:
        form = b"maze=++%23%0D%0A+%23+%0D%0A%0D%0A+++&numbers=+1+%0D%0A++%0D%0A2"
        post_form(web, "/run/rows", "application/x-www-form-urlencoded", form)
        (job,) = web.jobs.values()
        assert job.run.result == [["  #", " # ", "   "], [1, 2]]


def test_inputs_that_clash_on_the_command_line_are_named_in_one_line():
    def paint(color: bool = True, no_color: bool = False) -> bool:
        return color

    app, spec = only_spec(paint)
    with pytest.raises(SystemExit, match=r"^anyface: paint\(\): two inputs would both use the option --no-color\."):
        app.run([], prog="tool")
    with closing(WebApp([spec], "Tool")) as web:
        post_form(web, "/run/paint", "application/x-www-form-urlencoded", b"color=on")
        (job,) = web.jobs.values()
        assert job.run.result is True


def test_help_in_any_language_survives_an_old_code_page(tmp_path):
    script = tmp_path / "words.py"
    script.write_text('def greet(name: str):\n    """नमस्ते 名前 👩."""\n    return name\n', encoding="utf-8")
    environment = {**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}
    done = subprocess.run(
        [sys.executable, "-m", "anyface", str(script), "--help"], capture_output=True, env=environment, timeout=60
    )
    assert done.returncode == 0, done.stderr
    assert "नमस्ते 名前 👩" in done.stdout.decode()


def test_a_tool_prints_its_own_version_when_run_as_a_script(tmp_path):
    script = tmp_path / "app.py"
    script.write_text(
        "from anyface import App\n\n"
        "app = App(title='Image tools', version='2.1')\n\n"
        "@app\n"
        "def resize(width: int = 800) -> int:\n"
        "    return width\n\n"
        'if __name__ == "__main__":\n'
        "    app.run()\n"
    )
    done = subprocess.run([sys.executable, str(script), "--version"], capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode().strip() == "app.py 2.1"


def test_a_sound_is_offered_as_a_wav_file():
    out = io.BytesIO()
    with wave.open(out, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(1)
        sound.setframerate(8000)
        sound.writeframes(bytes(10))
    assert guess_suffix(out.getvalue()) == ".wav"


@pytest.mark.parametrize(
    ("content", "suffix"),
    [
        (b"ID3\x03\x00\x00\x00\x00\x00\x00", ".mp3"),
        (b"\xff\xfb\x90\x00", ".mp3"),
        (b"\xff\xf3\x90\x00", ".mp3"),
        (b"OggS\x00\x02", ".ogg"),
        (b"fLaC\x00\x00\x00\x22", ".flac"),
        (b"\x00\x00\x00\x18ftypisom", ".mp4"),
        (b"\x00\x00\x00\x18ftypheic", ".heic"),
        (b"\x00\x00\x00\x18ftypheix", ".heic"),
        (b"\x00\x00\x00\x18ftypmif1", ".heic"),
        (b"\x00\x00\x00\x18ftypavif", ".avif"),
        (b"\x00\x00\x00\x18ftypM4A ", ".m4a"),
        (b"ftypisom", ".bin"),
        (b"\xff\x00\x90\x00", ".bin"),
    ],
)
def test_returned_sound_and_video_bytes_keep_their_extension(content, suffix):
    assert guess_suffix(content) == suffix


def test_returned_avif_shows_as_picture_and_m4a_gets_a_player():
    def link(result, name):
        return name, name

    assert '<img src="result.avif"' in file_block(b"picture", lambda result, name: link(result, "result.avif"))
    assert '<audio controls src="result.m4a">' in file_block(b"sound", lambda result, name: link(result, "result.m4a"))
    assert "<img" not in file_block(b"picture", lambda result, name: link(result, "result.heic"))


def test_download_links_say_the_size_of_the_file_and_keep_its_name(tmp_path):
    def link(result, name):
        return "/download/1", name or (result.name if isinstance(result, Path) else "result.bin")

    report = tmp_path / "report.pdf"
    report.write_bytes(bytes(40 * 1024))
    assert 'download="report.pdf">Download report.pdf (40 KB)</a>' in file_block(report, link)

    contents = bytes(1_500_000)
    read_to_the_end = io.BytesIO(contents)
    read_to_the_end.seek(0, io.SEEK_END)
    for result in (contents, bytearray(contents), io.BytesIO(contents), read_to_the_end):
        assert 'download="result.bin">Download result.bin (1.4 MB)</a>' in file_block(result, link)
    assert read_to_the_end.tell() == len(contents)

    assert 'download="result.csv">Download CSV (9 B)</a>' in result_parts([{"a": 1}], link)


@pytest.mark.parametrize(
    ("size", "shown"),
    [(0, "0 B"), (1023, "1023 B"), (1024, "1 KB"), (1536, "1.5 KB"), (1024**2 - 1, "1 MB"), (1024**2, "1 MB")],
)
def test_file_sizes_are_easy_to_read(size, shown):
    assert f"({shown})</a>" in file_block(bytes(size), lambda result, name: ("/download/1", "result.bin"))


@dataclass
class City:
    name: str
    people: int


class Town(NamedTuple):
    name: str
    people: int


class Pair(NamedTuple):
    first: object
    second: object


def city_model(name: str, people: int):
    model = pytest.importorskip("pydantic").create_model("CityModel", name=(str, ...), people=(int, ...))
    return model(name=name, people=people)


def named_link(result, name):
    return "/download/1", name or "result.bin"


@pytest.mark.parametrize("make", [City, Town, city_model])
def test_a_list_of_objects_with_fields_shows_as_a_table_with_a_csv(make):
    offered = []

    def link(result, name):
        offered.append(result)
        return named_link(result, name)

    shown = result_parts([make("<Oslo>", 700_000), make("Lima", 10_000_000)], link)
    assert '<th scope="col" dir="auto">name</th><th scope="col" dir="auto" class="number">people</th>' in shown
    assert '<td dir="auto">&lt;Oslo&gt;</td><td class="number" dir="auto">700000</td>' in shown
    assert 'download="result.csv">Download CSV' in shown
    assert offered == [b"\xef\xbb\xbfname,people\r\n<Oslo>,700000\r\nLima,10000000\r\n"]


def test_a_list_of_objects_and_a_file_still_shows_the_file():
    shown = result_parts([City("Oslo", 700_000), b"contents"], named_link)
    assert 'download="result.bin"' in shown and "<table>" not in shown


@pytest.mark.parametrize(
    "result",
    [
        City("Oslo", 700_000),
        Pair(City("Oslo", 700_000), City("Lima", 10_000_000)),
        [City("Oslo", 700_000), Ratio(1, 2)],
        [City("Oslo", 700_000), "Lima"],
        [City, City],
    ],
)
def test_objects_that_are_not_rows_stay_as_text(result):
    assert "<table>" not in result_parts(result, named_link)


def test_returned_svg_bmp_and_gzip_bytes_keep_their_extension():
    bmp = b"BM" + struct.pack("<IHHI", 58, 0, 0, 54) + struct.pack("<IiiHH", 40, 1, 1, 1, 24)
    bmp += bytes(24) + b"\x00\x00\xff\x00"
    cases = [
        (b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"><rect width="9" height="9"/></svg>', ".svg"),
        (b'<?xml version="1.0" encoding="UTF-8"?>\n<svg xmlns="http://www.w3.org/2000/svg"></svg>', ".svg"),
        (b" \n\t<svg></svg>", ".svg"),
        (b"\xef\xbb\xbf<!-- drawn --><!DOCTYPE svg><svg/>", ".svg"),
        (b"<!--x-->" * 100 + b"<svg/>", ".svg"),
        (b"<!--x-->" * 1000 + b"<svg/>", ".bin"),
        (bmp, ".bmp"),
        (gzip.compress(b"hello"), ".gz"),
        (b"<svgx></svgx>", ".bin"),
        (b'<?xml version="1.0"?><html><svg></svg></html>', ".bin"),
        (b"<!DOCTYPE html><svg></svg>", ".bin"),
        (b"BM this is ordinary text, not a picture", ".bin"),
        (b"BM" + struct.pack("<IHHI", 26, 0, 0, 26) + struct.pack("<I", 40) + bytes(8), ".bin"),
        (b"\x1f\x8b\x08", ".bin"),
        (b"\x1f\x8b\x07" + bytes(7), ".bin"),
        (b"\x1f\x8b\x08\xe0" + bytes(6), ".bin"),
    ]
    for content, suffix in cases:
        assert guess_suffix(content) == suffix, content


def test_empty_zip_download_keeps_its_extension():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w"):
        pass
    assert guess_suffix(out.getvalue()) == ".zip"
    assert guess_suffix(out.getvalue()[:4]) == ".bin"


def test_a_script_under_optimized_python_shows_help_without_descriptions_and_runs(tmp_path):
    script = tmp_path / "optimized.py"
    script.write_text(
        "import anyface\n"
        'app = anyface.App(title="Tools")\n'
        "@app\n"
        "def shout(text: str):\n"
        '    """Shout it loud."""\n'
        "    return text.upper()\n"
        "app.run()\n",
        encoding="utf-8",
    )
    help_done = subprocess.run(
        [sys.executable, "-OO", str(script), "--help"], capture_output=True, text=True, timeout=60
    )
    assert help_done.returncode == 0, help_done.stderr
    assert "text" in help_done.stdout and "Shout it loud." not in help_done.stdout
    run_done = subprocess.run([sys.executable, "-OO", str(script), "hi"], capture_output=True, text=True, timeout=60)
    assert run_done.returncode == 0, run_done.stderr
    assert "HI" in run_done.stdout


def test_a_script_under_optimized_python_serves_the_web_form(tmp_path):
    script = tmp_path / "optimized_web.py"
    script.write_text(
        "import socket, threading, time, urllib.request, anyface\n"
        'app = anyface.App(title="Tools")\n'
        "@app\n"
        "def shout(text: str):\n"
        '    """Shout it loud."""\n'
        "    return text.upper()\n"
        "probe = socket.socket()\n"
        "probe.bind(('127.0.0.1', 0))\n"
        "port = probe.getsockname()[1]\n"
        "probe.close()\n"
        "threading.Thread(target=app.run, args=(['--web', '--host', '127.0.0.1', '--port', str(port)],), "
        "daemon=True).start()\n"
        "for _ in range(300):\n"
        "    try:\n"
        "        with urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=5) as response:\n"
        "            assert response.status == 200\n"
        "        with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=5) as response:\n"
        "            page = response.read().decode()\n"
        "        assert '<form' in page and 'Shout it loud.' not in page\n"
        "        break\n"
        "    except OSError:\n"
        "        time.sleep(0.1)\n"
        "else:\n"
        "    raise SystemExit('web form did not start')\n",
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, "-OO", str(script)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
