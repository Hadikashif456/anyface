from __future__ import annotations

import asyncio
import base64
import contextlib
import importlib
import inspect
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Annotated, Any

from anyface.errors import ConversionError, well_formed
from anyface.execution import Run, Runner, TooManyRuns, public_error
from anyface.network import check_port_free, display_host
from anyface.options import ServerOptions
from anyface.output import buffer_contents, guess_suffix, to_json, to_jsonable, to_line, to_text
from anyface.params import Param
from anyface.rest import RequestGuard, run_server
from anyface.schema import fits, property_schema, read_arguments, result_schema, with_numbers
from anyface.security import bearer_token, is_local, tokens_match, trusted_hosts, warn_if_public
from anyface.spec import FunctionSpec

INSTALL_HINT = 'The MCP server needs extra packages. Install them with: pip install "anyface-py[mcp]"'
UPGRADE_HINT = 'Upgrade it with: pip install --upgrade "anyface-py[mcp]"'
NO_SERVER_PATHS = "this server doesn't open files by path; start it with --allow-server-paths to allow that"
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}


class Omitted:
    pass


OMITTED = Omitted()


@dataclass(frozen=True)
class Access:
    server_paths: bool = True
    show_errors: bool = True


TRUSTED = Access()


def create_mcp(
    specs: list[FunctionSpec],
    title: str,
    *,
    runner: Runner | None = None,
    access: Access = TRUSTED,
    version: str | None = None,
    **options: Any,
) -> Any:
    kind = server_class()
    if version and "version" in inspect.signature(kind).parameters:
        options["version"] = version
        version = None
    server = kind(title, **options)
    if version:
        server._mcp_server.version = version
    shared = runner or Runner()
    for spec in specs:
        server.add_tool(
            make_tool(spec, shared, access),
            name=spec.name,
            description=spec.description_with_examples or spec.name,
            annotations=tool_annotations(spec),
        )
    return server


def server_module() -> Any:
    try:
        return importlib.import_module("mcp.server.mcpserver")
    except ImportError:
        pass
    try:
        return importlib.import_module("mcp.server.fastmcp")
    except ModuleNotFoundError as error:
        raise SystemExit(INSTALL_HINT) from error
    except ImportError as error:
        raise SystemExit(f"anyface: the installed MCP SDK can't be used ({error}). {UPGRADE_HINT}") from error


def server_class() -> Any:
    module = server_module()
    return getattr(module, "MCPServer", None) or module.FastMCP


def tool_error(message: str) -> Exception:
    exceptions = importlib.import_module(f"{server_module().__name__}.exceptions")
    error: Exception = exceptions.ToolError(well_formed(message))
    return error


def tool_annotations(spec: FunctionSpec) -> Any:
    from mcp.types import ToolAnnotations

    hints = {
        "readOnlyHint": spec.read_only,
        "destructiveHint": spec.destructive,
        "idempotentHint": spec.idempotent,
    }
    given = {name: value for name, value in hints.items() if value is not None}
    return ToolAnnotations.model_validate(given) if given else None


def make_tool(spec: FunctionSpec, runner: Runner, access: Access = TRUSTED) -> Callable[..., Any]:
    context_name = context_param_name(spec)
    schema = None if holds_bytes(spec.returns) else result_schema(spec)
    if schema is not None and spec.streams:
        schema = {"type": "array", "items": schema}

    async def tool(**arguments: Any) -> Any:
        context = arguments.pop(context_name, None) if context_name else None
        given = {name: value for name, value in arguments.items() if value is not OMITTED}
        values, errors = read_arguments(spec, given)
        if not access.server_paths:
            named = [param.name for param in spec.params if param.names_a_path(given.get(param.name))]
            errors += [ConversionError(NO_SERVER_PATHS, (name,)) for name in named]
        if errors:
            raise tool_error(". ".join(map(str, errors)))
        run = Run(spec, values, render=lambda result: make_result(spec, result, schema))
        await run_to_end(run, runner, context)
        if run.state != "done":
            produced = f" (after {len(run.items)} items)" if spec.streams else ""
            raise tool_error(f"{public_error(run, access.show_errors)}{produced}")
        return run.result

    parameters = [argument(param, index) for index, param in enumerate(spec.params)]
    annotations: dict[str, Any] = {}
    if context_name:
        annotations[context_name] = server_module().Context
        parameters.append(
            inspect.Parameter(context_name, inspect.Parameter.KEYWORD_ONLY, annotation=annotations[context_name])
        )
    annotations["return"] = output_type(spec, schema)
    tool.__name__ = spec.name
    tool.__annotations__ = annotations
    signature = inspect.Signature(parameters, return_annotation=annotations["return"])
    tool.__signature__ = signature  # type: ignore[attr-defined]
    return tool


async def run_to_end(run: Run, runner: Runner, context: Any) -> None:
    loop = asyncio.get_running_loop()
    finished = asyncio.Event()

    if context is not None:

        async def send(done: float, total: float | None, message: str) -> None:
            with contextlib.suppress(Exception):
                await context.report_progress(done, total, well_formed(message) or None)

        def report(done: float, total: float | None, message: str) -> None:
            asyncio.run_coroutine_threadsafe(send(done, total, message), loop)

        if run.spec.streams:
            run.on_item = lambda item: report(len(run.items), None, to_line(item))
        else:
            run.on_progress = report

    def wake(_: Run) -> None:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(finished.set)

    run.when_finished(wake)
    try:
        runner.start(run)
    except TooManyRuns as error:
        raise tool_error(str(error)) from None
    try:
        await finished.wait()
    except asyncio.CancelledError:
        run.stop()
        raise


def make_result(spec: FunctionSpec, result: Any, schema: dict[str, Any] | None) -> Any:
    from mcp.types import CallToolResult

    data: dict[str, Any] = {"content": content_blocks(result)}
    if schema is not None:
        plain = with_numbers(to_jsonable(result), schema)
        if not fits(plain, schema):
            raise TypeError(
                f"{spec.name}() returned {shorten(to_json(result))}, which doesn't match its return type hint. "
                "Fix the hint, or remove it."
            )
        data["structuredContent"] = {"result": plain}
    return CallToolResult.model_validate(data)


def content_blocks(result: Any) -> list[dict[str, Any]]:
    items = result if isinstance(result, (list, tuple)) and any(image_type(item) for item in result) else [result]
    blocks = []
    for item in items:
        mime = image_type(item)
        if mime:
            blocks.append(
                {"type": "image", "data": base64.b64encode(buffer_contents(item)).decode("ascii"), "mimeType": mime}
            )
        else:
            blocks.append({"type": "text", "text": result_text(item)})
    return blocks


def image_type(value: Any) -> str | None:
    contents = buffer_contents(value)
    return IMAGE_TYPES.get(guess_suffix(bytes(contents))) if isinstance(contents, (bytes, bytearray)) else None


def result_text(result: Any) -> str:
    if result is None:
        return "Done."
    plain = to_jsonable(result)
    return to_json(plain) if isinstance(plain, (dict, list)) else well_formed(str(to_text(result)))


def shorten(text: str, length: int = 80) -> str:
    return text if len(text) <= length else text[: length - 3] + "..."


def holds_bytes(param: Param | None) -> bool:
    if param is None:
        return False
    inner = [*param.fields, *param.options, *([param.item] if param.item else [])]
    return param.kind == "bytes" or any(map(holds_bytes, inner))


def output_type(spec: FunctionSpec, schema: dict[str, Any] | None) -> Any:
    from mcp.types import CallToolResult

    if schema is None:
        return CallToolResult
    from pydantic import WithJsonSchema, create_model

    result: Any = Annotated[Any, WithJsonSchema(schema)]
    model = create_model(f"{spec.name}_output", result=(result, ...))
    return Annotated[CallToolResult, model]


def argument(param: Param, index: int) -> inspect.Parameter:
    from pydantic import BaseModel, Field, PlainValidator, WithJsonSchema

    clashes = param.name.startswith("_") or hasattr(BaseModel, param.name)
    options: dict[str, Any] = {"alias": param.name} if clashes else {}
    if not param.required:
        options["default_factory"] = lambda: OMITTED
    base: Any = Any if param.kind in ("list", "dict", "tuple", "model", "any") else str
    annotation: Any = Annotated[
        base,
        PlainValidator(lambda value: value),
        WithJsonSchema(property_schema(param)),
        Field(**options),
    ]
    name = f"anyface_argument_{index}" if clashes else param.name
    return inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, annotation=annotation)


def context_param_name(spec: FunctionSpec) -> str | None:
    if not spec.progress_param and not spec.streams:
        return None
    return free_name("anyface_context", (param.name for param in spec.params))


def free_name(name: str, taken: Iterable[str]) -> str:
    names = set(taken)
    while name in names:
        name += "_"
    return name


class McpGuard(RequestGuard):
    cross_site = "Another website sent this request."

    def __init__(self, app: Any, allowed_hosts: set[str] | None, token: str | None) -> None:
        super().__init__(app, allowed_hosts, [])
        self.token = token

    def refusal(self, method: str, headers: Any) -> tuple[int, str] | None:
        refusal = super().refusal(method, headers)
        if refusal is None and self.token and not tokens_match(bearer_token(headers.get("authorization")), self.token):
            return 401, "Send the token as 'Authorization: Bearer <token>'."
        return refusal


def create_mcp_http(specs: list[FunctionSpec], title: str, options: ServerOptions) -> Any:
    server_type = server_class()
    if not hasattr(server_type, "streamable_http_app"):
        raise SystemExit(f"anyface: --http needs a newer MCP SDK. {UPGRADE_HINT}")
    local = is_local(options.host)
    settings: dict[str, Any] = {"host": options.host}
    if options.allowed_hosts:
        from mcp.server.transport_security import TransportSecuritySettings

        settings["transport_security"] = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    on_app = "host" in inspect.signature(server_type.streamable_http_app).parameters
    server = create_mcp(
        specs,
        title,
        runner=Runner(options.timeout, options.max_runs),
        access=Access(server_paths=local or options.allow_server_paths, show_errors=local),
        version=options.version,
        **({} if on_app else settings),
    )
    app = server.streamable_http_app(**(settings if on_app else {}))
    return McpGuard(app, trusted_hosts(options.host, options.allowed_hosts), options.token)


def serve_mcp_http(specs: list[FunctionSpec], title: str, options: ServerOptions) -> None:
    check_port_free(options.host, options.port)
    app = create_mcp_http(specs, title, options)
    warn_if_public(options.host, "MCP server", protected=options.token is not None)
    print(
        f"anyface: MCP server running at http://{display_host(options.host)}:{options.port}/mcp  (Ctrl+C to stop)",
        flush=True,
    )
    run_server(app, options.host, options.port)


class ProtocolStdout:
    def __init__(self, stdout: Any) -> None:
        self.buffer = stdout.buffer

    def __getattr__(self, name: str) -> Any:
        return getattr(sys.stderr, name)


def serve_mcp(
    specs: list[FunctionSpec],
    title: str,
    timeout: float | None = None,
    max_runs: int | None = None,
    version: str | None = None,
) -> None:
    server = create_mcp(
        specs, title, runner=Runner(timeout, max_runs) if max_runs else Runner(timeout), version=version
    )
    if type(server).__name__ == "FastMCP" and hasattr(sys.stdout, "buffer"):
        stdout: Any = ProtocolStdout(sys.stdout)
        sys.stdout = stdout
    server.run()
