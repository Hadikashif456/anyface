import subprocess
import sys
import textwrap

import pytest

TOOL = textwrap.dedent(
    """
    from anyface import App

    app = App(title="Tools")


    @app
    def slow() -> str:
        raise KeyboardInterrupt


    @app
    def stream():
        yield 0
        raise KeyboardInterrupt


    @app
    async def slow_async() -> str:
        raise KeyboardInterrupt


    @app
    async def stream_async():
        yield 0
        raise KeyboardInterrupt


    app.run()
    """
)


@pytest.mark.parametrize(
    ("command", "expected_out"),
    [
        ("slow", ""),
        ("stream", "0\n"),
        ("slow-async", ""),
        ("stream-async", "0\n"),
    ],
)
def test_keyboard_interrupt_stops_quietly_in_subprocess(tmp_path, command, expected_out):
    tool = tmp_path / "tool.py"
    tool.write_text(TOOL, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(tool), command],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 130
    assert result.stdout == expected_out
    assert result.stderr == ""
