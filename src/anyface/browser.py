from __future__ import annotations

import socket
import threading
import time
import webbrowser
from typing import Any

WAIT_SECONDS = 30


def open_browser(url: str) -> None:
    print(f"anyface: opening {url} in your browser")
    webbrowser.open(url)


def open_when_started(server: Any, url: str) -> None:
    # uvicorn sets server.started only once its socket is bound, so a port that is taken never opens a page.
    def wait() -> None:
        deadline = time.monotonic() + WAIT_SECONDS
        while not server.started:
            if server.should_exit or time.monotonic() > deadline:
                return
            time.sleep(0.1)
        open_browser(url)

    threading.Thread(target=wait, daemon=True).start()


def open_when_listening(host: str, port: int, url: str) -> None:
    # With --reload the server runs in a child process, so the only sign that it is up is the port answering.
    def wait() -> None:
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((host, port), timeout=1):
                    break
            except OSError:
                time.sleep(0.2)
        else:
            return
        open_browser(url)

    threading.Thread(target=wait, daemon=True).start()
