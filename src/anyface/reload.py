from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

CHILD_ENV = "ANYFACE_RELOAD_CHILD"
POLL_SECONDS = 1.0

Snapshot = dict[Path, tuple[int, int]]


def is_reload_child() -> bool:
    return os.environ.get(CHILD_ENV) == "1"


def watched_files(script: Path) -> list[Path]:
    # Helper modules usually sit next to the script, so their edits count too.
    folder = script.resolve().parent
    return sorted({script.resolve(), *folder.glob("*.py")})


def snapshot(files: Sequence[Path]) -> Snapshot:
    stamps: Snapshot = {}
    for file in files:
        try:
            info = file.stat()
        except OSError:
            continue
        stamps[file] = (info.st_mtime_ns, info.st_size)
    return stamps


def changed_files(before: Snapshot, after: Snapshot) -> list[Path]:
    return sorted(file for file in before.keys() | after.keys() if before.get(file) != after.get(file))


def run_reloader(
    child_command: Sequence[str],
    script: Path,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    env = {**os.environ, CHILD_ENV: "1"}
    child = subprocess.Popen(list(child_command), env=env)  # noqa: S603 - our own interpreter and arguments
    stamps = snapshot(watched_files(script))
    print(f"anyface: watching {script.resolve().parent} for changes", file=sys.stderr)
    try:
        while True:
            sleep(POLL_SECONDS)
            # Rescanned each time, so a new helper file next to the script is picked up too.
            latest = snapshot(watched_files(script))
            changed = changed_files(stamps, latest)
            if not changed:
                if child is not None and child.poll() is not None:
                    print("anyface: the server stopped; waiting for the next save", file=sys.stderr)
                    child = None
                continue
            stamps = latest
            stop(child)
            print(f"anyface: {changed[0].name} changed, restarting", file=sys.stderr)
            child = subprocess.Popen(list(child_command), env=env)  # noqa: S603
    except KeyboardInterrupt:
        pass
    finally:
        stop(child)


def stop(child: subprocess.Popen | None) -> None:
    if child is None or child.poll() is not None:
        return
    child.terminate()
    try:
        # Waiting here frees the port before the next server starts on it.
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill()
        child.wait()


def child_arguments(argv: Sequence[str]) -> list[str]:
    # The watcher handles both flags itself; the restarted server must not reload or open a page again.
    return [arg for arg in argv if arg not in ("--reload", "--open")]
