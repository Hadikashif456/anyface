import argparse
import contextlib
import http.client
import io
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

import anyface
from anyface import App

TOOL = """
from anyface import anyface


@anyface
def add(first: int, second: int = 1) -> int:
    return first + second


anyface.run()
"""
BOUNDARY = "benchmark"


@dataclass
class Size:
    width: int
    height: int = 600


def resize(
    name: Annotated[str, "What to call it."],
    size: Size,
    tags: list[str] | None = None,
    mode: Literal["fast", "best"] = "fast",
    ratio: float = 1.0,
) -> dict:
    return {"name": name, "width": size.width, "tags": tags, "mode": mode, "ratio": ratio}


def measure(rounds: int, work: Callable[[], object]) -> float:
    times = []
    for _ in range(rounds):
        started = time.perf_counter()
        work()
        times.append(time.perf_counter() - started)
    return statistics.median(times) * 1000


def interpreter(*args: str) -> Callable[[], object]:
    return lambda: subprocess.run([sys.executable, *args], check=True, capture_output=True)


def start_up(rounds: int) -> dict[str, float]:
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "tool.py"
        script.write_text(TOOL, encoding="utf-8")
        empty = measure(rounds, interpreter("-c", "pass"))
        imported = measure(rounds, interpreter("-c", "import anyface"))
        called = measure(rounds, interpreter(str(script), "2"))
        return {
            "import anyface, ms on top of starting Python": imported - empty,
            "run a function from the shell, ms on top of starting Python": called - empty,
        }


def quiet_serve(app: App, **options: object) -> object:
    with contextlib.redirect_stdout(io.StringIO()):
        return app.serve(port=0, **options)


def post(port: int, path: str, content_type: str, body: bytes) -> bytes:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    connection.request("POST", path, body, {"Content-Type": content_type})
    response = connection.getresponse()
    answer = response.read()
    if response.status == 303:
        connection.request("GET", response.headers["Location"])
        response = connection.getresponse()
        answer = response.read()
    connection.close()
    if response.status != 200:
        raise SystemExit(f"{path} answered {response.status}: {answer[:200]!r}")
    return answer


def requests(rounds: int) -> dict[str, float]:
    app = App()
    app(resize)
    arguments = json.dumps({"name": "a", "size": {"width": 3}, "tags": ["x", "y"]}).encode()
    form = b"name=a&size.width=3&size.height=600&tags=x%0Ay&mode=fast&ratio=1.0"
    results = {}
    for label, options, path, kind, body in (
        (
            "one web form run, ms",
            {"web": True},
            "/run/resize",
            "application/x-www-form-urlencoded",
            form,
        ),
        ("one REST request, ms", {"api": True}, "/resize", "application/json", arguments),
    ):
        with quiet_serve(app, **options) as server:
            port = int(server.url.rpartition(":")[2])
            for _ in range(5):
                post(port, path, kind, body)
            results[label] = measure(rounds, lambda: post(port, path, kind, body))  # noqa: B023
    return results


def upload(megabytes: int) -> dict[str, float]:
    app = App()

    @app
    def size(file: Path) -> int:
        return file.stat().st_size

    head = f'--{BOUNDARY}\r\nContent-Disposition: form-data; name="file"; filename="a.bin"\r\n\r\n'
    body = head.encode() + bytes(megabytes * 1024 * 1024) + f"\r\n--{BOUNDARY}--\r\n".encode()
    kind = f"multipart/form-data; boundary={BOUNDARY}"
    with quiet_serve(app, web=True) as server:
        port = int(server.url.rpartition(":")[2])
        seconds = measure(3, lambda: post(port, "/run/size", kind, body)) / 1000
        tracemalloc.start()
        post(port, "/run/size", kind, body)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
    return {
        f"upload {megabytes} MB to the web form, MB per second": megabytes / seconds,
        f"upload {megabytes} MB to the web form, MB of memory at the peak": peak / 1024 / 1024,
    }


def register(count: int) -> dict[str, float]:
    def one_app() -> None:
        app = App()
        for index in range(count):
            clone = type(resize)(resize.__code__, resize.__globals__, f"tool_{index}", resize.__defaults__)
            clone.__annotations__ = dict(resize.__annotations__)
            app(clone)

    return {f"register {count} functions, ms": measure(5, one_app)}


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure anyface on this machine.")
    parser.add_argument("--rounds", type=int, default=200, help="requests per server measurement")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    options = parser.parse_args()

    results = {**start_up(15), **register(100), **requests(options.rounds), **upload(50)}
    if options.json:
        print(json.dumps(results, indent=2))
        return
    print(f"anyface {anyface.__version__}, Python {platform.python_version()}, {platform.system()}")
    for name, value in results.items():
        print(f"{value:10.2f}  {name}")


if __name__ == "__main__":
    main()
