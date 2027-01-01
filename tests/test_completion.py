import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pytest

from anyface import App

# Each case is the words typed so far, the last one being completed, and what should be offered.
CASES = [
    (["tool.py", ""], "resize convert --help --web --api --mcp"),
    (["tool.py", "re"], "resize"),
    (["tool.py", "resize", "--fo"], "--format"),
    (["tool.py", "resize", "--format", ""], "png jpg webp"),
    (["tool.py", "resize", "--s"], "--size-width --size-height --sharp"),
    (["tool.py", "convert", ""], "--help --files gray color"),
    (["tool.py", "--web", "--po"], "--port"),
]

BASH_HARNESS = """
source "$1"
COMP_WORDS=("${@:2}")
COMP_CWORD=$((${#COMP_WORDS[@]} - 1))
_anyface_tool_py
echo "${COMPREPLY[*]}"
"""

# compadd and _files only exist inside zsh's completion system, so stand-ins print what would be offered.
ZSH_HARNESS = """
compdef() { }
_files() { }
compadd() { local -a found=(${(P@)2}); print -r -- ${(M)found:#${words[CURRENT]}*} }
source "$1"
words=("${@:2}")
CURRENT=${#words}
_anyface_tool_py
"""


@dataclass
class Size:
    width: int = 800
    height: int = 600


def tool() -> App:
    app = App()

    @app
    def resize(image: Path, format: Literal["png", "jpg", "webp"] = "png", size: Size = Size(), sharp: bool = False):
        pass

    @app
    def convert(mode: Literal["gray", "color", "has space"], files: list[Path] | None = None):
        pass

    return app


def script(tmp_path: Path, capsys: pytest.CaptureFixture[str], shell: str) -> Path:
    tool().run(["--completion", shell], prog="tool.py")
    path = tmp_path / f"completion.{shell}"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    return path


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")
@pytest.mark.parametrize(("typed", "offered"), CASES)
def test_bash_completion_offers_commands_options_and_choices(tmp_path, capsys, typed, offered):
    path = script(tmp_path, capsys, "bash")
    run = subprocess.run(["bash", "-c", BASH_HARNESS, "bash", path, *typed], capture_output=True, text=True)
    assert run.stdout.split() == offered.split(), run.stderr


@pytest.mark.skipif(not shutil.which("zsh"), reason="needs zsh")
@pytest.mark.parametrize(("typed", "offered"), CASES)
def test_zsh_completion_offers_commands_options_and_choices(tmp_path, capsys, typed, offered):
    path = script(tmp_path, capsys, "zsh")
    run = subprocess.run(["zsh", "-fc", ZSH_HARNESS, "zsh", path, *typed], capture_output=True, text=True)
    assert run.stdout.split() == offered.split(), run.stderr


@pytest.mark.skipif(not shutil.which("fish"), reason="needs fish")
@pytest.mark.parametrize(("typed", "offered"), CASES)
def test_fish_completion_offers_commands_options_and_choices(tmp_path, capsys, typed, offered):
    path = script(tmp_path, capsys, "fish")
    run = subprocess.run(
        ["fish", "-c", "source $argv[1]; complete -C $argv[2]", path, " ".join(typed)],
        capture_output=True,
        text=True,
    )
    assert sorted(line.split("\t")[0] for line in run.stdout.splitlines()) == sorted(offered.split()), run.stderr


@pytest.mark.skipif(not shutil.which("fish"), reason="needs fish")
@pytest.mark.parametrize(
    ("typed", "offered"),
    [
        ("tool.py photo.png --s", "--sharp"),
        ("tool.py photo.png --format ", "png jpg"),
        ("tool.py --web --po", "--port"),
    ],
)
def test_fish_completes_a_single_function_after_its_first_value(tmp_path, capsys, typed, offered):
    app = App()

    @app
    def resize(image: Path, format: Literal["png", "jpg"] = "png", sharp: bool = False):
        pass

    app.run(["--completion", "fish"], prog="tool.py")
    path = tmp_path / "completion.fish"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    run = subprocess.run(
        ["fish", "-c", "source $argv[1]; complete -C $argv[2]", path, typed], capture_output=True, text=True
    )
    assert sorted(line.split("\t")[0] for line in run.stdout.splitlines()) == sorted(offered.split()), run.stderr


def test_completion_offers_version_only_when_the_app_has_one(tmp_path, capsys):
    app = App(version="2.1")

    @app
    def resize(image: Path):
        pass

    @app
    def convert(image: Path):
        pass

    for shell in ("bash", "zsh", "fish", "powershell"):
        app.run(["--completion", shell], prog="tool.py")
        assert capsys.readouterr().out.count("--version") == 1, shell
        tool().run(["--completion", shell], prog="tool.py")
        assert "--version" not in capsys.readouterr().out, shell

    @app
    def release(version: str = "1"):
        pass

    for shell in ("bash", "zsh", "fish", "powershell"):
        app.run(["--completion", shell], prog="tool.py")
        assert capsys.readouterr().out.count("--version") == 2, shell

    single = App(version="2.1")

    @single
    def stamp(version: str = "1"):
        pass

    single.run(["--completion", "bash"], prog="tool.py")
    text = capsys.readouterr().out
    assert text.count("--version") == 1
    path = tmp_path / "completion.bash"
    path.write_text(text, encoding="utf-8")
    if shutil.which("bash") and sys.platform != "win32":
        run = subprocess.run(
            ["bash", "-c", BASH_HARNESS, "bash", path, "tool.py", "--v"], capture_output=True, text=True
        )
        assert run.stdout.split() == ["--version"], run.stderr


def test_completion_scripts_leave_out_unsafe_choices_and_name_the_program(tmp_path, capsys):
    for shell in ("bash", "zsh", "fish", "powershell"):
        text = script(tmp_path, capsys, shell).read_text(encoding="utf-8")
        assert "has space" not in text and "gray" in text and "tool.py" in text
    assert "Register-ArgumentCompleter -Native -CommandName 'tool', 'tool.py'" in (
        tmp_path / "completion.powershell"
    ).read_text(encoding="utf-8")

    with pytest.raises(SystemExit, match="usage: tool.py --completion"):
        tool().run(["--completion", "tcsh"], prog="tool.py")
    with pytest.raises(ValueError, match="reserved"):
        App()(lambda completion: None)
