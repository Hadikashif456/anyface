from __future__ import annotations

from collections.abc import Callable

Reporter = Callable[[float, float | None, str], None]


class Progress:
    # Give a function a parameter typed Progress and call it as the work goes on:
    #
    #     def resize_all(folder: Path, progress: Progress) -> int:
    #         for done, image in enumerate(images, start=1):
    #             ...
    #             progress(done, len(images), image.name)
    #
    # anyface fills the parameter in and shows the progress in each interface. It is never an input.
    # A plain Progress() reports nowhere, so the function still works when called directly.

    def __init__(self, reporter: Reporter | None = None) -> None:
        self.reporter = reporter

    def __call__(self, done: float, total: float | None = None, message: str = "") -> None:
        if self.reporter is not None:
            self.reporter(done, total, message)


def progress_text(done: float, total: float | None, message: str = "") -> str:
    count = f"{done:g}/{total:g} ({min(done / total, 1):.0%})" if total else f"{done:g}"
    return f"{count} {message}".strip()
