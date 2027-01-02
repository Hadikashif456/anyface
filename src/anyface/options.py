from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from anyface.cli import Parser
from anyface.security import DEFAULT_TOKEN_ENV

DEFAULT_MAX_RUNS = 64
DEFAULT_MAX_UPLOAD_MB = 200
MEGABYTE = 1024 * 1024
ROOT_PATH_PART = re.compile(r"[A-Za-z0-9._~-]+")


@dataclass(frozen=True)
class ServerOptions:
    host: str = "127.0.0.1"
    port: int = 8000
    token: str | None = None
    token_env: str | None = None
    command: tuple[str, ...] = ()
    open: bool = False
    cors_origins: tuple[str, ...] = ()
    root_path: str = ""
    timeout: float | None = None
    max_runs: int = DEFAULT_MAX_RUNS
    max_body: int = DEFAULT_MAX_UPLOAD_MB * MEGABYTE
    allowed_hosts: tuple[str, ...] = ()
    allow_server_paths: bool = False
    version: str | None = None
    description: str | None = None


def server_parser(prog: str) -> argparse.ArgumentParser:
    parser = Parser(prog=prog, description="Serve the registered functions.")
    parser.add_argument("--web", action="store_true", help="open a web form in the browser")
    parser.add_argument("--api", action="store_true", help="serve a REST API with OpenAPI docs (under /api with --web)")
    parser.add_argument("--mcp", action="store_true", help="serve an MCP server over stdio")
    parser.add_argument("--http", action="store_true", help="with --mcp, serve MCP over Streamable HTTP at /mcp")
    parser.add_argument("--host", help="the address to listen on (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, help="the port to listen on (default: 8000)")
    parser.add_argument(
        "--cors-origin",
        action="append",
        default=[],
        metavar="ORIGIN",
        help="allow browser apps on ORIGIN to call the REST API; repeat for several origins",
    )
    parser.add_argument(
        "--token-env",
        nargs="?",
        const=DEFAULT_TOKEN_ENV,
        metavar="NAME",
        help=f"require the token stored in environment variable NAME (default {DEFAULT_TOKEN_ENV})",
    )
    parser.add_argument(
        "--root-path",
        default="",
        metavar="PREFIX",
        help="start every link with PREFIX, for a reverse proxy that serves this under a sub-path such as /tools",
    )
    parser.add_argument(
        "--timeout",
        type=positive_number,
        metavar="SECONDS",
        help="stop waiting for a function after SECONDS and return an error (default: no limit)",
    )
    parser.add_argument(
        "--max-runs",
        type=positive_int,
        default=DEFAULT_MAX_RUNS,
        metavar="N",
        help=f"refuse new runs while N are in progress (default: {DEFAULT_MAX_RUNS})",
    )
    parser.add_argument(
        "--max-upload-mb",
        type=positive_number,
        metavar="MB",
        help=f"refuse requests larger than MB megabytes (default: {DEFAULT_MAX_UPLOAD_MB})",
    )
    parser.add_argument(
        "--allow-host",
        action="append",
        default=[],
        metavar="NAME",
        help="only answer requests addressed to NAME, such as tools.example.com; repeat for several names",
    )
    parser.add_argument(
        "--allow-server-paths",
        action="store_true",
        help="on a non-local --host, let callers name files on this machine for Path parameters",
    )
    parser.add_argument("--reload", action="store_true", help="restart the server when the script changes")
    parser.add_argument("--open", action="store_true", help="open the web form, or the API docs, in your browser")
    return parser


def positive_number(text: str) -> float:
    try:
        number = float(text)
    except ValueError:
        number = 0.0
    if not 0 < number < float("inf"):
        raise argparse.ArgumentTypeError(f"must be a number above 0, not {text!r}")
    return number


def positive_int(text: str) -> int:
    if not text.isdigit() or int(text) < 1:
        raise argparse.ArgumentTypeError(f"must be a whole number of at least 1, not {text!r}")
    return int(text)


def parse_server_options(argv: Sequence[str], prog: str) -> argparse.Namespace:
    parser = server_parser(prog)
    options = parser.parse_args(argv)
    stdio = options.mcp and not options.http
    unused = [
        flag for flag, value in (("--host", options.host), ("--port", options.port)) if stdio and value is not None
    ]
    if options.host is None:
        options.host = "127.0.0.1"
    if options.port is None:
        options.port = 8000
    if options.http and not options.mcp:
        parser.error("--http requires --mcp.")
    if options.open and options.mcp:
        parser.error("--open works with --web and --api; an MCP server has no page to open.")
    if options.reload and options.mcp:
        parser.error("--reload works with --web and --api, not with --mcp.")
    if options.mcp and (options.web or options.api):
        parser.error("--mcp runs on its own; --web and --api can be combined.")
    if stdio and options.token_env:
        parser.error("--token-env protects --web, --api and --mcp --http; an MCP server over stdio is already private.")
    if options.cors_origin and not options.api:
        parser.error("--cors-origin works with --api; the web form and MCP have no cross-origin callers.")
    if "*" in options.cors_origin and options.token_env:
        parser.error("--cors-origin '*' cannot be combined with --token-env; name each origin instead.")
    if stdio and (options.allow_host or options.allow_server_paths):
        parser.error("--allow-host and --allow-server-paths work with --web, --api and --mcp --http, not over stdio.")
    if options.root_path and options.mcp:
        parser.error("--root-path works with --web and --api; an MCP server has no links.")
    if options.max_upload_mb is None:
        options.max_upload_mb = DEFAULT_MAX_UPLOAD_MB
    elif options.mcp:
        parser.error("--max-upload-mb works with --web and --api, not with --mcp.")
    if not 0 <= options.port <= 65535:
        parser.error(f"--port must be between 0 and 65535, not {options.port}.")
    try:
        options.root_path = clean_root_path(options.root_path)
    except ValueError as error:
        parser.error(str(error))
    for flag in unused:
        print(f"{prog}: {flag} has no effect with --mcp alone; add --http to serve over HTTP.", file=sys.stderr)
    return options


def clean_root_path(text: str | None) -> str:
    parts = [part for part in (text or "").split("/") if part]
    for part in parts:
        if not ROOT_PATH_PART.fullmatch(part) or part in (".", ".."):
            raise ValueError(f"--root-path can only hold letters, digits and - . _ ~ between slashes, not {text!r}.")
    return "".join(f"/{part}" for part in parts)
