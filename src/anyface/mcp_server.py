from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections.abc import Callable
from typing import Any

from anyface.output import to_jsonable
from anyface.progress import Progress
from anyface.spec import FunctionSpec

INSTALL_HINT = 'The MCP server needs extra packages. Install them with: pip install "anyface-py[mcp]"'


def create_mcp(specs: list[FunctionSpec], title: str) -> Any:
    server = server_class()(title)
    for spec in specs:
        server.add_tool(make_tool(spec), name=spec.name, description=spec.description or spec.name)
    return server


def server_class() -> Any:
    # The MCP SDK renamed FastMCP to MCPServer in version 2.
    try:
        from mcp.server.mcpserver import MCPServer

        return MCPServer
    except ImportError:
        pass
    try:
        from mcp.server.fastmcp import FastMCP

        return FastMCP
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error


def context_class() -> Any:
    try:
        from mcp.server.mcpserver import Context

        return Context
    except ImportError:
        from mcp.server.fastmcp import Context

        return Context


def make_tool(spec: FunctionSpec) -> Callable[..., Any]:
    from anyface.schema import convert_arguments, json_default, json_field

    context_name = context_param_name(spec)

    async def tool(**arguments: Any) -> Any:
        context = arguments.pop(context_name, None) if context_name else None
        values = convert_arguments(spec, arguments)
        progress = mcp_progress(context, asyncio.get_running_loop()) if context is not None else None
        # Runs in a thread so slow or async user functions never block the MCP event loop.
        result = await asyncio.to_thread(spec.call, values, progress)
        return to_jsonable(result)

    parameters = []
    for param in spec.params:
        default = json_default(param)
        parameters.append(
            inspect.Parameter(
                param.name,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if default is ... else default,
                annotation=json_field(param),
            )
        )

    tool.__name__ = spec.name
    if context_name:
        context_type = context_class()
        parameters.append(inspect.Parameter(context_name, inspect.Parameter.KEYWORD_ONLY, annotation=context_type))
        tool.__annotations__ = {context_name: context_type}
    tool.__signature__ = inspect.Signature(parameters)
    return tool


def context_param_name(spec: FunctionSpec) -> str | None:
    # The MCP SDK hands its request context to the parameter typed Context. It is only asked for when the
    # function reports progress, so other tools stay as they were, and its name stays clear of the inputs.
    if not spec.progress_param:
        return None
    taken = {param.name for param in spec.params}
    name = "anyface_context"
    while name in taken:
        name += "_"
    return name


def mcp_progress(context: Any, loop: asyncio.AbstractEventLoop) -> Progress:
    async def send(done: float, total: float | None, message: str) -> None:
        # Progress is best effort: a client that can't take it must never stop the function.
        with contextlib.suppress(Exception):
            await context.report_progress(done, total, message or None)

    def report(done: float, total: float | None, message: str) -> None:
        # The function runs in a worker thread, so the notification is handed to the server's event loop.
        asyncio.run_coroutine_threadsafe(send(done, total, message), loop)

    return Progress(report)


def serve_mcp(specs: list[FunctionSpec], title: str) -> None:
    # stdout carries the MCP protocol, so nothing else may be printed here.
    create_mcp(specs, title).run()
