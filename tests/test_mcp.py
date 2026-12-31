import asyncio
import io
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import pytest

from anyface import App, Limits

pytest.importorskip("mcp")

from anyface.mcp_server import create_mcp  # noqa: E402

SERVER = """
from anyface import anyface, Progress


@anyface(read_only=True)
def noisy(count: int) -> int:
    print("printed by the function", flush=True)
    return count + 1


@anyface(timeout=0.2)
def slow():
    import time

    time.sleep(1)


anyface.run()
"""


@dataclass
class Report:
    title: str
    scores: list[int]


def tools_of(*funcs, **options):
    app = App()
    for func in funcs:
        app(**options)(func)
    server = create_mcp(list(app.specs.values()), "Tool")
    return server, {tool.name: tool for tool in asyncio.run(server.list_tools())}


def field(value, *names):
    return next(getattr(value, name) for name in names if hasattr(value, name))


def call(server, name: str, arguments: dict):
    return asyncio.run(server.call_tool(name, arguments))


def test_tools_describe_and_return_structured_results():
    def report(title: str) -> Report:
        return Report(title, [1, 2])

    def untyped():
        return "text"

    server, tools = tools_of(report, untyped)
    schema = field(tools["report"], "output_schema", "outputSchema")
    assert schema["properties"]["result"]["properties"]["scores"] == {
        "type": "array",
        "items": {"type": "integer"},
        "title": "Scores",
    }
    assert field(tools["untyped"], "output_schema", "outputSchema") is None
    result = call(server, "report", {"title": "a"})
    if hasattr(result, "content"):
        assert field(result, "structured_content", "structuredContent") == {"result": {"title": "a", "scores": [1, 2]}}


def test_input_and_function_errors_reach_the_model():
    def divide(by: Annotated[int, Limits(le=100)]) -> float:
        return 1 / by

    server, _ = tools_of(divide)
    for arguments, message in [
        ({"by": 0}, "ZeroDivisionError: division by zero"),
        ({"by": "x"}, "by: 'x' is not a whole number"),
        ({"by": 101}, "by: must be at most 100"),
    ]:
        with pytest.raises(Exception, match=message):
            call(server, "divide", arguments)


def test_images_are_sent_as_images():
    def picture() -> bytes:
        return b"\x89PNG\r\n\x1a\npixels"

    def drawing() -> io.BytesIO:
        buffer = io.BytesIO(b"\x89PNG\r\n\x1a\npixels")
        buffer.seek(5)
        return buffer

    def note() -> io.StringIO:
        buffer = io.StringIO("hello\nworld")
        buffer.seek(5)
        return buffer

    server, _ = tools_of(picture, drawing, note)
    for name in ("picture", "drawing"):
        result = call(server, name, {})
        content = getattr(result, "content", None) or result
        assert content[0].type == "image" and field(content[0], "mime_type", "mimeType") == "image/png"
    result = call(server, "note", {})
    content = getattr(result, "content", None) or result
    assert content[0].type == "text" and content[0].text == "hello\nworld"


def test_hints_about_a_tool_are_passed_on_only_when_given():
    def look():
        pass

    _, tools = tools_of(look, read_only=True, idempotent=True)
    hints = tools["look"].annotations
    assert field(hints, "read_only_hint", "readOnlyHint") is True
    assert field(hints, "destructive_hint", "destructiveHint") is None
    _, tools = tools_of(look)
    assert tools["look"].annotations is None


@pytest.mark.parametrize("name", ["_private", "model_config", "model_dump", "schema", "copy"])
def test_any_parameter_name_reaches_the_function(name):
    space: dict = {}
    exec(f"def tool({name}: int = 1) -> int:\n    return {name}", space)
    server, tools = tools_of(space["tool"])
    assert name in field(tools["tool"], "input_schema", "inputSchema")["properties"]
    assert "5" in str(call(server, "tool", {name: 5}))


def test_a_real_client_talks_to_the_server_even_if_functions_print(tmp_path: Path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    script = tmp_path / "server.py"
    script.write_text(SERVER, encoding="utf-8")
    parameters = StdioServerParameters(command=sys.executable, args=[str(script), "--mcp"])

    async def talk():
        async with stdio_client(parameters) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return [await session.call_tool("noisy", {"count": 1}), await session.call_tool("slow", {})]

    noisy, slow = asyncio.run(asyncio.wait_for(talk(), 60))
    assert field(noisy, "structured_content", "structuredContent") == {"result": 2}
    assert field(slow, "is_error", "isError") and "took longer than 0.2 seconds" in slow.content[0].text
