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
from anyface.spec import UnsupportedTypeError

USAGE = "\n".join(
    [
        "usage: anyface TARGET [ARGS...]",
        "       anyface TARGET --web | --api | --web --api | --mcp [--host HOST] [--port PORT] [--token-env NAME]",
        "                      [--reload] [--open]",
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
        "",
        "examples:",
        "  anyface tools.py --web",
        "  anyface tools.py:resize photo.jpg --width 400",
        "  anyface mypackage.images:resize --mcp",
    ]
)


def main(argv: Sequence[str] | None = None) -> None:
    # The console script passes main()'s return value to sys.exit, so it must return None.
    run_target(list(sys.argv[1:] if argv is None else argv))


def run_target(argv: list[str]) -> Any:
    if not argv or argv[0] in ("-h", "--help"):
        print(USAGE)
        return None

    if argv[0] == "--version":
        print(f"anyface {__version__}")
        return None

    target, rest = argv[0], argv[1:]
    source, names = split_target(target)
    module = load(source)
    app = App(title=module_title(source))

    if names:
        for name in names:
            func = getattr(module, name, None)
            if not callable(func):
                raise SystemExit(f"anyface: '{source}' has no function named '{name}'.")
            app(func)
    else:
        for func in public_functions(module):
            try:
                app(func)
            except (UnsupportedTypeError, ValueError) as error:
                print(f"anyface: skipping {func.__name__}(): {error}", file=sys.stderr)
        if not app.specs:
            raise SystemExit(f"anyface: no usable functions found in '{source}'.")

    # A reload restarts the whole launcher in a child, so the file is imported fresh each time.
    restart = [sys.executable, "-m", "anyface", target]
    script = Path(module.__file__) if getattr(module, "__file__", None) else None
    return app.run(rest, prog=f"anyface {target}", command=["anyface", target], restart=restart, script=script)


def split_target(target: str) -> tuple[str, list[str]]:
    # rpartition keeps Windows drive letters like C:\tools\app.py intact.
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

    # Lets the script import its neighbouring modules, the same as running it with python.
    sys.path.insert(0, str(path.parent))
    module_name = f"anyface_target_{path.stem}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def public_functions(module: ModuleType) -> list[Callable[..., Any]]:
    return [
        func
        for name, func in vars(module).items()
        if inspect.isfunction(func) and func.__module__ == module.__name__ and not name.startswith("_")
    ]


def module_title(source: str) -> str:
    return Path(source).stem if source.endswith(".py") else source.rpartition(".")[2]
