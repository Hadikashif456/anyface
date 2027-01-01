import asyncio

import pytest

from anyface import App
from anyface.options import ServerOptions
from anyface.server import bind_socket, start_uvicorn

httpx = pytest.importorskip("httpx")
pytest.importorskip("mcp")

from anyface.mcp_server import create_mcp, create_mcp_http  # noqa: E402

INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}},
}
HEADERS = {"Accept": "application/json, text/event-stream"}


def server_version(version):
    app = App(version=version)

    @app
    def one() -> int:
        return 1

    options = ServerOptions(version=version)
    asgi = create_mcp_http(list(app.specs.values()), "Tools", options)
    sock = bind_socket("127.0.0.1", 0)
    url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"

    async def ask():
        async with httpx.AsyncClient() as http:
            return (await http.post(url, json=INITIALIZE, headers=HEADERS)).text

    with start_uvicorn(asgi, "127.0.0.1", sock, url):
        return asyncio.run(ask())


def test_a_client_sees_the_version_of_the_app_over_http():
    assert '"version":"2.1"' in server_version("2.1").replace(" ", "")


def test_without_a_version_the_sdk_default_stays():
    assert '"version":"2.1"' not in server_version(None).replace(" ", "")


def test_create_mcp_sets_the_version():
    server = create_mcp([], "Tools", version="3.4")
    low = getattr(server, "_mcp_server", None) or server
    assert low.version == "3.4" or server.version == "3.4"
