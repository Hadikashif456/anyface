import io
import sys

from anyface import App, Progress
from anyface.progress import progress_line


def test_the_bar_fills_up_with_the_progress():
    assert progress_line(0, 4, "a", 80) == "anyface: [--------------------] 0/4 (0%) a"
    assert progress_line(2, 4, "a", 80) == "anyface: [##########----------] 2/4 (50%) a"
    assert progress_line(4, 4, "a", 80) == "anyface: [####################] 4/4 (100%) a"


def test_a_run_without_a_total_has_no_bar():
    assert progress_line(3, None, "a", 80) == "anyface: 3 a"


def test_a_narrow_terminal_gets_a_shorter_bar_and_never_wraps():
    for width in range(1, 80):
        assert len(progress_line(40, 120, "photo-40.jpg", width)) < max(width, 2)
    assert "[" in progress_line(40, 120, "", 40)
    assert "[" not in progress_line(40, 120, "", 25)


def test_a_long_message_is_cut_short():
    line = progress_line(1, 2, "x" * 200, 50)
    assert len(line) == 49 and line.endswith("...")


def test_output_to_a_file_keeps_the_plain_lines(capsys):
    app = App()

    @app
    def crunch(progress: Progress) -> str:
        progress(1, 2, "item 1")
        return "done"

    app.run([], prog="tools.py")
    assert capsys.readouterr().err == "anyface: 1/2 (50%) item 1\n"


def test_a_terminal_gets_the_bar_on_one_line(monkeypatch):
    class Live(io.StringIO):
        def isatty(self) -> bool:
            return True

    live = Live()
    monkeypatch.setattr(sys, "stderr", live)
    monkeypatch.setenv("COLUMNS", "70")
    app = App()

    @app
    def crunch(progress: Progress) -> str:
        progress(40, 120, "photo-40.jpg")
        return "done"

    app.run([], prog="tools.py")
    assert live.getvalue() == "\r\x1b[Kanyface: [#######-------------] 40/120 (33%) photo-40.jpg\n"


def test_a_long_message_keeps_the_bar_and_is_cut_instead():
    line = progress_line(1, 4, "x" * 55, 80)
    assert line.startswith("anyface: [#####---------------]") and line.endswith("...") and len(line) <= 79


def test_no_bar_for_negative_or_nan_totals():
    assert "[" not in progress_line(1, -4, "a", 80)
    assert "[" not in progress_line(1, float("nan"), "a", 80)
