from __future__ import annotations

from collections.abc import Callable

Reporter = Callable[[float, "float | None", str], None]


class RunCancelled(BaseException):
    pass


class Progress:
    def __init__(self, reporter: Reporter | None = None, stopped: Callable[[], bool] | None = None) -> None:
        self.reporter = reporter
        self.stopped = stopped

    @property
    def cancelled(self) -> bool:
        return self.stopped is not None and self.stopped()

    def __call__(self, done: float, total: float | None = None, message: str = "") -> None:
        if self.cancelled:
            raise RunCancelled("this run was stopped")
        if self.reporter is not None:
            self.reporter(done, total, message)


def progress_text(done: float, total: float | None, message: str = "") -> str:
    count = f"{done:g}/{total:g} ({max(0.0, min(done / total, 1)):.0%})" if total else f"{done:g}"
    return f"{count} {message}".strip()


BAR_SIZE = 20
MIN_BAR = 5


def progress_line(done: float, total: float | None, message: str, width: int) -> str:
    prefix = "anyface: "
    text = progress_text(done, total, message)
    if total is not None and total > 0:
        size = min(BAR_SIZE, width - 1 - len(prefix) - len(progress_text(done, total)) - 3)
        if size >= MIN_BAR:
            filled = round(size * max(0.0, min(done / total, 1)))
            text = f"[{'#' * filled}{'-' * (size - filled)}] {text}"
    line = prefix + text
    limit = max(width - 1, 1)
    return line if len(line) <= limit else line[: max(limit - 3, 0)] + "..."[:limit]
