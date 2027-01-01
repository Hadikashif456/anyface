import json
import os
import re
import subprocess
import sys
from contextlib import closing
from html import unescape

import pytest
from web_helpers import post_form

from anyface import App
from anyface.web import WebApp

on_windows = pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256))
SCRIPT = f"""
import json
import sys
from dataclasses import dataclass

from anyface import App

app = App()


@dataclass
class Item:
    name: str
    price: float


@app
def picture() -> bytes:
    return {PNG!r}


@app
def order(customer: str, items: list[Item], note: str = "", discount: float = 0) -> str:
    return json.dumps([customer, [[item.name, item.price] for item in items], note, discount])


app.run()
"""
WORDS = [
    "plain",
    "Asha, Ben",
    "it's",
    "$HOME `n",
    "$it's",
    "-1.5",
    "--tip=-1.5",
    "--",
    "a@b.c",
    "50%",
    "a|b",
    "a;b",
    "(x)",
    "#no",
    "{a}",
    "C:\\x y\\z.txt",
    "two\nlines",
]


def powershell(tmp_path, text):
    script = tmp_path / "typed.ps1"
    script.write_text(
        f"$env:PATH = '{os.path.dirname(sys.executable)};' + $env:PATH\n{text}\n", encoding="utf-8-sig", newline="\n"
    )
    environment = {**os.environ, "PYTHONUTF8": "1"}
    environment.pop("MSYSTEM", None)
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        cwd=tmp_path,
        env=environment,
        timeout=60,
    )


def shown_commands(monkeypatch, form, **options):
    monkeypatch.setattr("anyface.web.uses_powershell", lambda: True)
    namespace = {}
    exec(SCRIPT.replace("app.run()", ""), namespace)
    specs = list(namespace["app"].specs.values())
    with closing(WebApp(specs, "Tools", command=["python", "app.py"], **options)) as web:
        page = post_form(web, "/run/order", "application/x-www-form-urlencoded", form).body.decode()
    return page, [unescape(block) for block in re.findall(r'<pre dir="(?:auto|ltr)">(.*?)</pre>', page, re.S)[1:]]


@on_windows
def test_shown_command_lines_give_the_same_words_in_windows_powershell(tmp_path):
    from anyface.shell import shell_line

    (tmp_path / "words.py").write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
    cases = [WORDS, ['{"a": "b c"}', "", "x y"], ["", "ends\\ with\\"], ["say", '"hi"', "\u201csmart\u201d", "it's"]]
    lines = [shell_line(["python", "words.py", *words], powershell=True) for words in cases]
    done = powershell(tmp_path, "\n".join(lines))
    assert [json.loads(line) for line in done.stdout.splitlines()] == cases, done.stderr


def test_a_line_powershell_cannot_express_is_not_shown():
    from anyface.shell import shell_line

    assert shell_line(["python", "app.py", 'a "b" | c'], powershell=True) is None
    assert shell_line(["python", "app.py", 'a "b"\nc'], powershell=True) is None
    assert shell_line(["python", "app.py", 'a "b" %PATH%'], powershell=True) is None
    assert shell_line(["python", "app.py", 'a "b" | c'], powershell=False) == "python app.py 'a \"b\" | c'"


def test_the_web_form_names_powershell_and_uses_its_quoting(monkeypatch):
    form = b'customer=Asha+Rao&items=[{"name":"50%25|off","price":2}]&note=&discount=0'
    server = {"api_url": "http://127.0.0.1:8000/api", "token_env": "KEY", "token": "s"}
    page, (cli, _) = shown_commands(monkeypatch, form.replace(b"50%25|off", b"Lamp"), **server)
    assert "Command line (PowerShell)" in page and "REST API (PowerShell)" in page
    assert cli.startswith("python app.py order")
    page, (curl,) = shown_commands(monkeypatch, form, **server)
    assert "Command line" not in page
    assert curl.startswith("curl.exe -X POST ") and '"Authorization: Bearer $env:KEY"' in curl
    body = curl.partition("-d --% ")[2]
    assert json.loads(json.loads(body)) == {
        "customer": "Asha Rao",
        "items": [{"name": "50%|off", "price": 2.0}],
        "discount": 0.0,
    }


@on_windows
def test_the_command_from_the_web_form_runs_when_pasted_into_windows_powershell(tmp_path, monkeypatch):
    (tmp_path / "app.py").write_text(SCRIPT, encoding="utf-8")
    form = b'customer=Asha+Rao&items=[{"name":"Red Lamp","price":1200}]&note=it\'s+$5&discount=-1.5'
    _, (cli,) = shown_commands(monkeypatch, form)
    done = powershell(tmp_path, cli)
    assert json.loads(done.stdout) == ["Asha Rao", [["Red Lamp", 1200.0]], "it's $5", -1.5], done.stderr


@on_windows
def test_saving_bytes_from_windows_powershell(tmp_path):
    (tmp_path / "app.py").write_text(SCRIPT, encoding="utf-8")
    done = powershell(
        tmp_path, "cmd /c --% python app.py picture > good.png\npython app.py picture > bad.png\npython app.py --help"
    )
    assert (tmp_path / "good.png").read_bytes() == PNG
    assert (tmp_path / "bad.png").read_bytes() != PNG
    assert done.stderr.count("cmd /c --%") == 1


def test_bytes_shown_in_a_terminal_explain_how_to_save_them(monkeypatch, capsys):
    app = App()

    @app
    def picture() -> bytes:
        return PNG

    monkeypatch.setattr("sys.stdout.isatty", lambda: True)
    monkeypatch.setattr("anyface.cli.uses_powershell", lambda: False)
    app.run([], prog="tool")
    assert capsys.readouterr().out == "264 bytes of binary data. Redirect the output to save it, as in: > result.bin\n"
    monkeypatch.setattr("anyface.cli.uses_powershell", lambda: True)
    app.run([], prog="tool")
    assert "In Windows PowerShell, also put cmd /c --% in front of the command." in capsys.readouterr().out


def test_stopping_a_server_with_ctrl_c_is_quiet(monkeypatch):
    uvicorn = pytest.importorskip("uvicorn")
    from anyface.rest import run_server

    def interrupted(self):
        raise KeyboardInterrupt

    monkeypatch.setattr(uvicorn.Server, "run", interrupted)
    assert run_server(None, "127.0.0.1", 0) is None
