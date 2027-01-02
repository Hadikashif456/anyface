from __future__ import annotations

import importlib
import importlib.util
import inspect
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from anyface import __version__
from anyface.app import App
from anyface.convert import closest_name
from anyface.spec import UnsupportedTypeError

MAX_LISTED_FUNCTIONS = 10

USAGE = "\n".join(
    [
        "usage: anyface TARGET [ARGS...]",
        "       anyface TARGET --web | --api | --web --api | --mcp [--http] [--title TITLE] [SERVER OPTIONS]",
        "       anyface --version",
        "",
        "Turn functions in an existing file or module into a CLI, web form, REST API or MCP tool,",
        "without changing their code.",
        "",
        "TARGET is one of:",
        "  script.py               every public function defined in the file",
        "  script.py:name          one function (use name1,name2 for several)",
        "  package.module:name     a function from an importable module",
        "",
        "options:",
        "  -h, --help            show this help message and exit",
        "  --version             show the version and exit",
        "  --title TITLE         the title of the web form, API docs or MCP server",
        "",
        "Run 'anyface TARGET --web --help' to see the server options.",
        "",
        "examples:",
        "  anyface tools.py --web",
        "  anyface tools.py:resize photo.jpg --width 400",
        "  anyface mypackage.images:resize --mcp",
    ]
)


def main(argv: Sequence[str] | None = None) -> None:
    run_target(list(sys.argv[1:] if argv is None else argv))


def run_target(argv: list[str]) -> Any:
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE)
        return None

    if argv[0] == "--version":
        print(f"anyface {__version__}")
        return None

    target, rest = argv[0], argv[1:]
    title, rest = extract_title(rest)
    source, names = split_target(target)
    module = load(source)
    app = App(title=title or module_title(source))

    if names:
        for name in names:
            func = getattr(module, name, None)
            if not callable(func):
                available = [func.__name__ for func in public_functions(module)]
                raise SystemExit(missing_function_message(source, name, available))
            try:
                app(func)
            except (UnsupportedTypeError, ValueError) as error:
                reason = str(error).removeprefix(f"{name}()").lstrip(": ")
                raise SystemExit(f"anyface: can't use {name}(): {reason}") from None
    else:
        for func in public_functions(module):
            try:
                app(func)
            except (UnsupportedTypeError, ValueError) as error:
                reason = str(error).removeprefix(f"{func.__name__}()").lstrip(": ")
                print(f"anyface: skipping {func.__name__}(): {reason}", file=sys.stderr)
        if not app.specs:
            raise SystemExit(f"anyface: no usable functions found in '{source}'.")

    restart = [sys.executable, "-m", "anyface", target]
    if title is not None:
        restart.extend(["--title", title])
    module_file = getattr(module, "__file__", None)
    script = Path(module_file) if module_file else None
    return app.run(rest, prog=f"anyface {target}", command=["anyface", target], restart=restart, script=script)


def extract_title(rest: list[str]) -> tuple[str | None, list[str]]:
    if not any(flag in rest for flag in ("--web", "--api", "--mcp")):
        return None, rest
    title: str | None = None
    cleaned: list[str] = []
    i = 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--title":
            if i + 1 >= len(rest) or rest[i + 1].startswith("--"):
                raise SystemExit("anyface: --title requires a value.")
            title = rest[i + 1]
            i += 2
            continue
        if arg.startswith("--title="):
            value = arg.split("=", 1)[1]
            if not value:
                raise SystemExit("anyface: --title requires a value.")
            title = value
            i += 1
            continue
        cleaned.append(arg)
        i += 1
    return title, cleaned


def split_target(target: str) -> tuple[str, list[str]]:
    if target.endswith(".py") or ":" not in target:
        return target, []
    source, _, names = target.rpartition(":")
    return source, [name.strip() for name in names.split(",") if name.strip()]


def load(source: str) -> ModuleType:
    if not source.endswith(".py"):
        try:
            return importlib.import_module(source)
        except ImportError as error:
            raise SystemExit(f"anyface: can't import '{source}' ({error}).") from None

    path = Path(source).resolve()
    if not path.is_file():
        raise SystemExit(f"anyface: file not found: {source}")

    sys.path.insert(0, str(path.parent))
    module_name = f"anyface_target_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"anyface: can't load {source}.")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def missing_function_message(source: str, name: str, available: Sequence[str]) -> str:
    message = f"anyface: '{source}' has no function named '{name}'."
    if available:
        shown = available[:MAX_LISTED_FUNCTIONS]
        listed = ", ".join(shown)
        if len(available) > len(shown):
            listed += f", and {len(available) - len(shown)} more"
        message += f" Available functions: {listed}."
    match = closest_name(name, available)
    if match is not None:
        message += f" Did you mean '{match}'?"
    return message


def public_functions(module: ModuleType) -> list[Callable[..., Any]]:
    return [
        func
        for name, func in vars(module).items()
        if inspect.isfunction(func) and func.__module__ == module.__name__ and not name.startswith("_")
    ]


def module_title(source: str) -> str:
    return Path(source).stem if source.endswith(".py") else source.rpartition(".")[2]
