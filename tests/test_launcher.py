from anyface import __version__
from anyface.launcher import main, run_target, split_target

SCRIPT = "\n".join(
    [
        "def add(a: int, b: int = 2) -> int:",
        "    return a + b",
        "",
        "def greet(name: str) -> str:",
        "    return f'hello {name}'",
        "",
        "def needs_dict(data: dict) -> None:",
        "    pass",
        "",
        "def _private(x: int) -> int:",
        "    return x",
    ]
)


def test_target_parsing_keeps_windows_paths_whole():
    assert split_target("tools.py") == ("tools.py", [])
    assert split_target("tools.py:add,greet") == ("tools.py", ["add", "greet"])
    assert split_target(r"C:\work\tools.py") == (r"C:\work\tools.py", [])
    assert split_target(r"C:\work\tools.py:add") == (r"C:\work\tools.py", ["add"])
    assert split_target("pkg.module:run") == ("pkg.module", ["run"])


def test_runs_functions_from_an_unchanged_script(tmp_path, capsys):
    script = tmp_path / "tools.py"
    script.write_text(SCRIPT)

    assert run_target([f"{script}:add", "40"]) == 42

    assert main([str(script), "greet", "Tejo"]) is None
    captured = capsys.readouterr()
    assert "hello Tejo" in captured.out
    assert "skipping needs_dict()" in captured.err
    assert "_private" not in captured.err


def test_version_flag_prints_version_and_exits(capsys):
    assert run_target(["--version"]) is None

    captured = capsys.readouterr()
    assert captured.out.strip() == f"anyface {__version__}"


def test_version_flag_in_usage(capsys):
    assert run_target(["--help"]) is None

    captured = capsys.readouterr()
    assert "--version" in captured.out
