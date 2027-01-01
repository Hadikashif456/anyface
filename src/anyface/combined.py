from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from anyface.execution import Runner
from anyface.network import check_port_free, local_url, other_devices_note, proxy_note
from anyface.options import ServerOptions
from anyface.rest import api_from, run_server
from anyface.security import is_https, warn_if_public
from anyface.server import RunningServer, bind_socket, start_uvicorn
from anyface.spec import FunctionSpec
from anyface.web import SECURITY_HEADERS, Response, WebApp, app_from, asked_part, body_length, message_page

API_PREFIX = "/api"

Receive = Callable[[], Awaitable[Any]]
Send = Callable[[Any], Awaitable[None]]


def create_combined_app(web: WebApp, api: Any) -> Any:
    from starlette.applications import Starlette
    from starlette.responses import RedirectResponse
    from starlette.routing import Mount, Route

    def api_home(request: Any) -> RedirectResponse:
        return RedirectResponse(f"{web.root}{API_PREFIX}/docs")

    return Starlette(routes=[Route(API_PREFIX, api_home), Mount(API_PREFIX, app=api), Mount("/", app=web_asgi(web))])


def web_asgi(web: WebApp) -> Callable[[Any, Receive, Send], Awaitable[None]]:
    from starlette.datastructures import Headers

    async def application(scope: Any, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return
        headers = Headers(scope=scope)
        method = "GET" if scope["method"] == "HEAD" else scope["method"]
        path = scope.get("raw_path", scope["path"].encode()).decode("latin-1")
        if scope.get("query_string"):
            path += "?" + scope["query_string"].decode("latin-1")

        response = web.guard(method, path, headers)
        if response is None and method == "POST":
            response = await receive_form(web, path, headers, receive, scope.get("scheme") == "https")
        elif response is None and method == "GET":
            found = await asyncio.to_thread(web.handle_get, path, headers.get("Cookie", ""))
            response = asked_part(found, headers if scope["method"] == "GET" else {})
        elif response is None:
            response = message_page(405, "Not allowed", "The web form only answers GET and POST.")
        await send_response(send, response, with_body=scope["method"] != "HEAD")

    return application


async def receive_form(web: WebApp, path: str, headers: Any, receive: Receive, secure: bool = False) -> Response:
    limit = web.body_limit(path)
    length = body_length(headers.get("Content-Length"))
    if length is None:
        return message_page(411, "Length required", "The request needs a valid Content-Length.")
    if length > limit:
        return web.too_large(path)
    form = web.open_form(headers.get("Content-Type", ""))
    size = 0
    while True:
        message = await receive()
        if message["type"] == "http.disconnect":
            form.discard()
            return message_page(400, "Bad request", "The request ended too early.")
        chunk = message.get("body", b"")
        size += len(chunk)
        if size > limit:
            form.discard()
            return web.too_large(path)
        form.feed(chunk)
        if not message.get("more_body"):
            return await asyncio.to_thread(
                web.submit, path, form, secure or is_https(headers.get("Origin")), headers.get("Cookie", "")
            )


async def send_response(send: Send, response: Response, with_body: bool) -> None:
    headers = [
        ("Content-Type", response.content_type),
        ("Content-Length", str(response.length)),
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
    if with_body and response.file is not None:
        chunks = response.chunks()
        while chunk := await asyncio.to_thread(next, chunks, b""):
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        await send({"type": "http.response.body", "body": b""})
        return
    await send({"type": "http.response.body", "body": response.body if with_body else b""})


def serve_web_and_api(
    web_specs: list[FunctionSpec], api_specs: list[FunctionSpec], title: str, options: ServerOptions
) -> None:
    check_port_free(options.host, options.port)
    runner = Runner(options.timeout, options.max_runs)
    api = api_from(api_specs, title, options, runner)
    web = app_from(web_specs, title, options, runner, local_url(options.host, options.port) + API_PREFIX)
    app = create_combined_app(web, api)
    warn_if_public(options.host, "server for the web form and REST API", protected=options.token is not None)
    address = local_url(options.host, options.port)
    print(
        f"anyface: web form at {address}, REST API at {address}{API_PREFIX}/docs"
        f"{other_devices_note(options.host, options.port)}  (Ctrl+C to stop)"
        f"{proxy_note(web.root)}",
        flush=True,
    )
    page = local_url(options.host, options.port) if options.open else None
    try:
        run_server(app, options.host, options.port, open_url=page, root_path=web.root)
    finally:
        web.close()


def start_web_and_api(
    web_specs: list[FunctionSpec], api_specs: list[FunctionSpec], title: str, options: ServerOptions
) -> RunningServer:
    runner = Runner(options.timeout, options.max_runs)
    api = api_from(api_specs, title, options, runner)
    sock = bind_socket(options.host, options.port)
    url = local_url(options.host, sock.getsockname()[1])
    web = app_from(web_specs, title, options, runner, url + API_PREFIX)
    warn_if_public(options.host, "server for the web form and REST API", protected=options.token is not None)
    try:
        app = create_combined_app(web, api)
    except BaseException:
        sock.close()
        web.close()
        raise
    running = start_uvicorn(app, options.host, sock, url, on_stop=web.close)
    note = other_devices_note(options.host, sock.getsockname()[1])
    print(f"anyface: web form at {url}, REST API at {url}{API_PREFIX}/docs{note}")
    return running
