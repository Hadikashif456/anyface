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


def test_reload_detects_edits_to_the_script_and_its_neighbours(tmp_path):
    import os

    from anyface.reload import changed_files, snapshot, watched_files

    script = tmp_path / "tools.py"
    helper = tmp_path / "helpers.py"
    script.write_text("x = 1\n")
    helper.write_text("y = 1\n")
    (tmp_path / "notes.txt").write_text("not watched")

    before = snapshot(watched_files(script))
    assert set(before) == {script.resolve(), helper.resolve()}
    assert changed_files(before, snapshot(watched_files(script))) == []

    stat = helper.stat()
    os.utime(helper, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert changed_files(before, snapshot(watched_files(script))) == [helper.resolve()]

    (tmp_path / "extra.py").write_text("z = 1\n")
    assert (tmp_path / "extra.py").resolve() in changed_files(before, snapshot(watched_files(script)))


def test_reload_restarts_the_child_and_survives_a_crash(tmp_path, monkeypatch, capsys):
    import os
    import subprocess

    from anyface import reload

    script = tmp_path / "tools.py"
    script.write_text("x = 1\n")
    children = []

    class FakeChild:
        def __init__(self, command, env):
            self.command, self.child_flag, self.code = command, env[reload.CHILD_ENV], None
            children.append(self)

        def poll(self):
            return self.code

        def terminate(self):
            self.code = -15

        def wait(self, timeout=None):
            return self.code

    def touch():
        stat = script.stat()
        os.utime(script, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))

    def crash():
        children[-1].code = 1  # a broken save makes the server exit on import

    def interrupt():
        raise KeyboardInterrupt

    steps = iter([touch, crash, touch, interrupt])
    monkeypatch.setattr(subprocess, "Popen", FakeChild)
    reload.run_reloader(["python", str(script), "--web"], script, sleep=lambda _: next(steps)())

    assert len(children) == 3
    assert all(child.command == ["python", str(script), "--web"] and child.child_flag == "1" for child in children)
    assert children[0].code == -15 and children[-1].code == -15
    log = capsys.readouterr().err
    assert log.count("tools.py changed, restarting") == 2 and "waiting for the next save" in log


def test_open_flag_opens_the_page_once_the_server_listens(monkeypatch):
    import socket
    import time
    from http.server import ThreadingHTTPServer
    from types import SimpleNamespace

    import pytest

    from anyface import App
    from anyface.app import parse_server_options
    from anyface.browser import open_when_started
    from anyface.reload import child_arguments

    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)

    def stop_at_once(server):
        raise KeyboardInterrupt

    monkeypatch.setattr(ThreadingHTTPServer, "serve_forever", stop_at_once)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    app = App()
    app(lambda text="": text)
    app.run(["--web", "--open", "--port", str(port)])
    assert opened == [f"http://127.0.0.1:{port}"]

    # uvicorn servers open the page only after they report that they have started.
    server = SimpleNamespace(started=False, should_exit=False)
    open_when_started(server, "http://127.0.0.1:9/docs")
    time.sleep(0.3)
    assert len(opened) == 1
    server.started = True
    deadline = time.monotonic() + 5
    while len(opened) == 1 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert opened[-1] == "http://127.0.0.1:9/docs"

    assert child_arguments(["--web", "--reload", "--open", "--port", "9"]) == ["--web", "--port", "9"]
    with pytest.raises(SystemExit):
        parse_server_options(["--mcp", "--open"], "app")


def test_reload_is_refused_with_mcp():
    import pytest

    from anyface.app import parse_server_options

    with pytest.raises(SystemExit):
        parse_server_options(["--mcp", "--reload"], "app")
    assert parse_server_options(["--web", "--reload"], "app").reload
