from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar, overload

from anyface.spec import INTERFACES, FunctionSpec, build_spec

if TYPE_CHECKING:
    from anyface.options import ServerOptions
    from anyface.server import RunningServer

F = TypeVar("F", bound=Callable[..., Any])

SERVER_FLAGS = ("--web", "--api", "--mcp")
RESERVED_NAMES = {"web", "api", "mcp", "help", "completion"}
NOTHING_REGISTERED = "No functions registered. Decorate at least one function with @anyface."


class App:
    def __init__(self, title: str | None = None, version: str | None = None, description: str | None = None) -> None:
        self.title = title
        self.version = version
        self.description = description
        self.specs: dict[str, FunctionSpec] = {}

    @overload
    def __call__(self, func: F, /) -> F: ...

    @overload
    def __call__(
        self,
        func: None = None,
        /,
        *,
        name: str | None = None,
        description: str | None = None,
        timeout: float | None = None,
        interfaces: Iterable[str] = INTERFACES,
        read_only: bool | None = None,
        destructive: bool | None = None,
        idempotent: bool | None = None,
    ) -> Callable[[F], F]: ...

    def __call__(self, func: Callable[..., Any] | None = None, /, **options: Any) -> Any:
        if func is not None:
            return self.add(func, **options)
        return lambda decorated: self.add(decorated, **options)

    def add(self, func: F, **options: Any) -> F:
        spec = build_spec(func, **options)
        if spec.name in self.specs:
            raise ValueError(f"A function named '{spec.name}' is already registered.")
        clashing = RESERVED_NAMES & {param.name for param in spec.params}
        if clashing:
            raise ValueError(f"{spec.name}(): parameter names {sorted(clashing)} are reserved by anyface.")
        self.specs[spec.name] = spec
        return func

    def specs_for(self, interface: str) -> list[FunctionSpec]:
        if not self.specs:
            raise RuntimeError(NOTHING_REGISTERED)
        specs = [spec for spec in self.specs.values() if interface in spec.interfaces]
        if not specs:
            raise SystemExit(f"anyface: no registered function allows the '{interface}' interface.")
        return specs

    def run(
        self,
        argv: Sequence[str] | None = None,
        prog: str | None = None,
        command: Sequence[str] | None = None,
        restart: Sequence[str] | None = None,
        script: Path | None = None,
    ) -> Any:
        argv = list(sys.argv[1:] if argv is None else argv)
        if not self.specs:
            raise RuntimeError(NOTHING_REGISTERED)
        prog = prog or program_name() or "app"
        title = self.title or Path(program_name()).stem or "anyface"

        if argv[:1] == ["--completion"]:
            print(completion(self.specs_for("cli"), argv[1:], prog, self.version), end="")
            return None
        words = argv[: argv.index("--")] if "--" in argv else argv
        if not any(flag in words for flag in SERVER_FLAGS):
            from anyface.cli import run_cli

            return run_cli(self.specs_for("cli"), argv, prog=prog, version=self.version)

        from anyface.options import parse_server_options

        parsed = parse_server_options(argv, prog)
        if parsed.reload and reload_in_child(parsed, argv, restart, script):
            return None
        command = list(command) if command else (["python", sys.argv[0]] if sys.argv[0] else [])
        self.serve_until_stopped(parsed, title, server_options(parsed, command, self.version, self.description))
        return None

    def serve_until_stopped(self, parsed: argparse.Namespace, title: str, options: ServerOptions) -> None:
        if parsed.web and parsed.api:
            from anyface.combined import serve_web_and_api

            serve_web_and_api(self.specs_for("web"), self.specs_for("api"), title, options)
        elif parsed.web:
            from anyface.web import serve_web

            serve_web(self.specs_for("web"), title, options)
        elif parsed.api:
            from anyface.rest import serve_api

            serve_api(self.specs_for("api"), title, options)
        elif parsed.http:
            from anyface.mcp_server import serve_mcp_http

            serve_mcp_http(self.specs_for("mcp"), title, options)
        else:
            from anyface.mcp_server import serve_mcp

            serve_mcp(
                self.specs_for("mcp"),
                title,
                timeout=options.timeout,
                max_runs=options.max_runs,
                version=options.version,
            )

    def serve(
        self,
        *,
        web: bool = False,
        api: bool = False,
        host: str = "127.0.0.1",
        port: int = 8000,
        token_env: str | bool | None = None,
        timeout: float | None = None,
        max_runs: int | None = None,
        max_upload_mb: float | None = None,
        allowed_hosts: Iterable[str] = (),
        allow_server_paths: bool = False,
    ) -> RunningServer:
        from anyface.options import DEFAULT_MAX_RUNS, DEFAULT_MAX_UPLOAD_MB, MEGABYTE, ServerOptions
        from anyface.security import DEFAULT_TOKEN_ENV, read_token

        if not self.specs:
            raise RuntimeError(NOTHING_REGISTERED)
        if not web and not api:
            raise ValueError("serve() needs web=True, api=True, or both.")
        if not 0 <= port <= 65535:
            raise ValueError(f"port must be between 0 and 65535, not {port}.")
        for name, value in (("timeout", timeout), ("max_runs", max_runs), ("max_upload_mb", max_upload_mb)):
            if value is not None and not value > 0:
                raise ValueError(f"{name} must be above 0, not {value!r}.")
        token_name = DEFAULT_TOKEN_ENV if token_env is True else token_env or None
        options = ServerOptions(
            host=host,
            port=port,
            token=read_token(token_name) if token_name else None,
            token_env=token_name,
            timeout=timeout,
            max_runs=max_runs or DEFAULT_MAX_RUNS,
            max_body=int((max_upload_mb or DEFAULT_MAX_UPLOAD_MB) * MEGABYTE),
            allowed_hosts=(allowed_hosts,) if isinstance(allowed_hosts, str) else tuple(allowed_hosts),
            allow_server_paths=allow_server_paths,
            version=self.version,
            description=self.description,
        )
        title = self.title or "anyface"
        if web and api:
            from anyface.combined import start_web_and_api

            return start_web_and_api(self.specs_for("web"), self.specs_for("api"), title, options)
        if web:
            from anyface.web import start_web

            return start_web(self.specs_for("web"), title, options)
        from anyface.rest import start_api

        return start_api(self.specs_for("api"), title, options)


def program_name() -> str:
    path = Path(sys.argv[0]) if sys.argv and sys.argv[0] else None
    if path is None:
        return ""
    return path.parent.name if path.name == "__main__.py" else path.name


def server_options(
    parsed: argparse.Namespace, command: Sequence[str], version: str | None = None, description: str | None = None
) -> ServerOptions:
    from anyface.options import MEGABYTE, ServerOptions
    from anyface.security import read_token

    return ServerOptions(
        host=parsed.host,
        port=parsed.port,
        token=read_token(parsed.token_env) if parsed.token_env else None,
        token_env=parsed.token_env,
        command=tuple(command),
        open=parsed.open,
        cors_origins=tuple(parsed.cors_origin),
        root_path=parsed.root_path,
        timeout=parsed.timeout,
        max_runs=parsed.max_runs,
        max_body=int(parsed.max_upload_mb * MEGABYTE),
        allowed_hosts=tuple(parsed.allow_host),
        allow_server_paths=parsed.allow_server_paths,
        version=version,
        description=description,
    )


def reload_in_child(
    parsed: argparse.Namespace, argv: Sequence[str], restart: Sequence[str] | None, script: Path | None
) -> bool:
    from anyface.reload import child_arguments, is_reload_child, run_reloader

    if is_reload_child():
        return False
    script = script or (Path(sys.argv[0]) if sys.argv[0] else None)
    if script is None or not script.is_file():
        raise SystemExit("anyface: --reload needs a script file to watch.")
    if parsed.open:
        from anyface.browser import open_when_listening
        from anyface.network import dial_host, local_url

        url = local_url(parsed.host, parsed.port)
        open_when_listening(dial_host(parsed.host), parsed.port, url if parsed.web else url + "/docs")
    run_reloader([*(restart or [sys.executable, str(script)]), *child_arguments(argv)], script)
    return True


def completion(specs: list[FunctionSpec], args: list[str], prog: str, version: str | None = None) -> str:
    from anyface.completion import SHELLS, completion_script
    from anyface.options import server_parser

    if len(args) != 1 or args[0] not in SHELLS:
        raise SystemExit(f"usage: {prog} --completion {{{','.join(SHELLS)}}}")
    flags = [flag for action in server_parser(prog)._actions for flag in action.option_strings if flag != "-h"]
    return completion_script(specs, prog, args[0], flags, version)


def __getattr__(name: str) -> Any:
    if name == "parse_server_options":
        from anyface.options import parse_server_options

        return parse_server_options
    raise AttributeError(f"module 'anyface.app' has no attribute {name!r}")
