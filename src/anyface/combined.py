from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from anyface.rest import INSTALL_HINT, create_api
from anyface.security import warn_if_public
from anyface.spec import FunctionSpec
from anyface.web import MAX_BODY_BYTES, SECURITY_HEADERS, Response, WebApp, display_host, local_url, message_page

API_PREFIX = "/api"

Receive = Callable[[], Awaitable[dict[str, Any]]]
Send = Callable[[dict[str, Any]], Awaitable[None]]


def create_combined_app(web: WebApp, api: Any) -> Any:
    from starlette.applications import Starlette
    from starlette.responses import RedirectResponse
    from starlette.routing import Mount, Route

    def api_home(request: Any) -> RedirectResponse:
        return RedirectResponse(f"{API_PREFIX}/docs")

    return Starlette(routes=[Route(API_PREFIX, api_home), Mount(API_PREFIX, app=api), Mount("/", app=web_asgi(web))])


def web_asgi(web: WebApp) -> Callable[[dict[str, Any], Receive, Send], Awaitable[None]]:
    from starlette.datastructures import Headers

    async def application(scope: dict[str, Any], receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        headers = Headers(scope=scope)
        method = "GET" if scope["method"] == "HEAD" else scope["method"]
        # raw_path is still percent-encoded, which is what the web form expects, like http.server gives it.
        path = scope.get("raw_path", scope["path"].encode()).decode("latin-1")
        if scope.get("query_string"):
            path += "?" + scope["query_string"].decode("latin-1")

        response = web.guard(method, path, headers)
        if response is None and method == "POST":
            body = await read_body(receive, headers)
            if isinstance(body, Response):
                response = body
            else:
                content_type = headers.get("Content-Type", "")
                # Functions can be slow, so they run in a thread and never block the server.
                response = await asyncio.to_thread(web.handle_post, path, content_type, body)
        elif response is None and method == "GET":
            response = await asyncio.to_thread(web.handle_get, path)
        elif response is None:
            response = message_page(405, "Not allowed", "The web form only answers GET and POST.")
        await send_response(send, response, with_body=scope["method"] != "HEAD")

    return application


async def read_body(receive: Receive, headers: Any) -> bytes | Response:
    too_large = message_page(
        413, "Too large", f"Uploads are limited to {MAX_BODY_BYTES // (1024 * 1024)} MB per request."
    )
    try:
        if int(headers.get("Content-Length") or 0) > MAX_BODY_BYTES:
            return too_large
    except ValueError:
        return message_page(400, "Bad request", "The request had an invalid Content-Length.")

    chunks = []
    size = 0
    while True:
        message = await receive()
        chunk = message.get("body", b"")
        size += len(chunk)
        # Checked as it arrives too, since a chunked upload has no Content-Length.
        if size > MAX_BODY_BYTES:
            return too_large
        chunks.append(chunk)
        if not message.get("more_body"):
            return b"".join(chunks)


async def send_response(send: Send, response: Response, with_body: bool) -> None:
    headers = [
        ("Content-Type", response.content_type),
        ("Content-Length", str(len(response.body))),
        *SECURITY_HEADERS,
        *response.headers,
    ]
    await send(
        {
            "type": "http.response.start",
            "status": response.status,
            "headers": [(key.lower().encode("latin-1"), value.encode("latin-1")) for key, value in headers],
        }
    )
    await send({"type": "http.response.body", "body": response.body if with_body else b""})


def serve_web_and_api(
    specs: list[FunctionSpec],
    title: str,
    host: str,
    port: int,
    token: str | None = None,
    command: Sequence[str] | None = None,
    token_env: str | None = None,
) -> None:
    try:
        import uvicorn
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error

    api_url = local_url(host, port) + API_PREFIX
    web = WebApp(specs, title, bind_host=host, token=token, command=command, api_url=api_url, token_env=token_env)
    app = create_combined_app(web, create_api(specs, title, bind_host=host, token=token))
    warn_if_public(host, "server for the web form and REST API", protected=token is not None)
    address = f"http://{display_host(host)}:{port}"
    print(f"anyface: web form at {address}, REST API at {address}{API_PREFIX}/docs  (Ctrl+C to stop)")
    try:
        uvicorn.run(app, host=host, port=port, log_level="warning")
    finally:
        web.close()
