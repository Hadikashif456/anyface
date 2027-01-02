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
        "def needs_slice(data: slice) -> None:",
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
    assert "skipping needs_slice()" in captured.err
    assert "_private" not in captured.err


PHOTO_SCRIPT = "\n".join(
    [
        "def resize(path: str, width: int = 100) -> str:",
        "    return f'{path}:{width}'",
        "",
        "def crop(path: str) -> str:",
        "    return path",
        "",
        "def _hidden() -> None:",
        "    pass",
    ]
)


def test_a_misspelled_function_name_suggests_the_closest_one_and_lists_the_functions(tmp_path):
    import pytest

    script = tmp_path / "tools.py"
    script.write_text(PHOTO_SCRIPT)

    with pytest.raises(SystemExit) as error:
        run_target([f"{script}:reszie", "photo.jpg"])

    message = str(error.value)
    assert message == (
        f"anyface: '{script}' has no function named 'reszie'. Available functions: resize, crop. Did you mean 'resize'?"
    )
    assert "_hidden" not in message


def test_a_function_name_that_is_not_close_lists_the_functions_without_a_suggestion(tmp_path):
    import pytest

    script = tmp_path / "tools.py"
    script.write_text(PHOTO_SCRIPT)

    with pytest.raises(SystemExit) as error:
        run_target([f"{script}:zzzz"])

    assert str(error.value) == (f"anyface: '{script}' has no function named 'zzzz'. Available functions: resize, crop.")


def test_a_long_function_list_is_cut_to_a_sensible_number(tmp_path):
    import pytest

    script = tmp_path / "tools.py"
    script.write_text("\n".join(f"def step_{i}() -> None:\n    pass\n" for i in range(25)))

    with pytest.raises(SystemExit) as error:
        run_target([f"{script}:zzzz"])

    message = str(error.value)
    assert "Did you mean" not in message
    assert "Available functions: " in message
    assert (
        "Available functions: step_0, step_1, step_2, step_3, step_4, step_5, step_6, step_7, step_8, step_9, "
        "and 15 more." in message
    )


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


def test_title_flag_sets_app_title_in_server_modes_and_validates_value(tmp_path, monkeypatch):
    import pytest

    from anyface.app import App

    script = tmp_path / "tools.py"
    script.write_text(SCRIPT)
    seen: list[tuple[str, list[str], list[str]]] = []

    def fake_run(self, argv=None, **kwargs):
        seen.append((self.title, list(argv or []), list(kwargs.get("restart") or [])))
        return None

    monkeypatch.setattr(App, "run", fake_run)

    run_target([str(script), "--web"])
    run_target([str(script), "--web", "--title", "Image tools", "--reload"])
    run_target([str(script), "--title", "Image tools", "--mcp"])
    assert seen == [
        ("tools", ["--web"], [seen[0][2][0], "-m", "anyface", str(script)]),
        (
            "Image tools",
            ["--web", "--reload"],
            [seen[1][2][0], "-m", "anyface", str(script), "--title", "Image tools"],
        ),
        (
            "Image tools",
            ["--mcp"],
            [seen[2][2][0], "-m", "anyface", str(script), "--title", "Image tools"],
        ),
    ]

    with pytest.raises(SystemExit, match="--title requires a value"):
        run_target([str(script), "--web", "--title"])


def test_api_modes_give_a_friendly_error_when_the_port_is_taken(capsys):
    import socket

    import pytest

    from anyface.combined import serve_web_and_api
    from anyface.options import ServerOptions
    from anyface.rest import serve_api

    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        options = ServerOptions(port=port)

        for serve in (
            lambda: serve_api([], "title", options),
            lambda: serve_web_and_api([], [], "title", options),
        ):
            with pytest.raises(SystemExit) as exit_info:
                serve()
            message = str(exit_info.value)
            assert message.startswith(f"anyface: can't use port {port} (")
            assert message.endswith("Pick another one with --port.")

    # The "running at" line is only printed once the port is free.
    assert capsys.readouterr().out == ""


def test_api_running_line_puts_brackets_round_an_ipv6_host(monkeypatch, capsys):
    from anyface import rest
    from anyface.options import ServerOptions

    monkeypatch.setattr(rest, "check_port_free", lambda host, port: None)
    monkeypatch.setattr(rest, "create_api", lambda *args, **kwargs: object())
    monkeypatch.setattr(rest, "run_server", lambda *args, **kwargs: None)

    rest.serve_api([], "title", ServerOptions(host="::1"))
    assert "http://[::1]:8000" in capsys.readouterr().out


def test_cors_origin_needs_the_api_and_no_wildcard_with_a_token():
    import pytest

    from anyface.app import parse_server_options

    options = parse_server_options(
        ["--api", "--cors-origin", "http://localhost:5173", "--cors-origin", "https://myapp.example"], "app"
    )
    assert options.cors_origin == ["http://localhost:5173", "https://myapp.example"]
    with pytest.raises(SystemExit):
        parse_server_options(["--mcp", "--cors-origin", "http://localhost:5173"], "app")
    with pytest.raises(SystemExit):
        parse_server_options(["--api", "--cors-origin", "*", "--token-env"], "app")


def test_skipped_functions_are_named_once_but_explicit_targets_keep_the_name(tmp_path, capsys):
    import pytest

    script = tmp_path / "tools.py"
    script.write_text('def report(x: "Missing"):\n    return x\n\ndef kw(**extra):\n    return extra\n')

    with pytest.raises(SystemExit, match="no usable functions found"):
        run_target([str(script)])

    captured = capsys.readouterr()
    assert captured.err.splitlines() == [
        "anyface: skipping report(): the type hint of 'x' could not be resolved (name 'Missing' is not defined).",
        "anyface: skipping kw(): uses **extra. anyface needs named parameters so every interface can show "
        "the same inputs. A dict parameter can take any keys.",
    ]

    with pytest.raises(SystemExit) as error:
        run_target([f"{script}:report"])

    assert str(error.value) == (
        "anyface: can't use report(): the type hint of 'x' could not be resolved (name 'Missing' is not defined)."
    )
