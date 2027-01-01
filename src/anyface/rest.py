from __future__ import annotations

import asyncio
import contextlib
import json
import mimetypes
import threading
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from anyface.convert import read_json
from anyface.errors import ConversionError, Key
from anyface.execution import Run, Runner, TooManyRuns, public_error
from anyface.network import check_port_free, local_url, other_devices_note, proxy_note
from anyface.options import DEFAULT_MAX_UPLOAD_MB, MEGABYTE, ServerOptions, clean_root_path
from anyface.output import buffer_contents, guess_suffix, to_json, to_jsonable
from anyface.params import Param
from anyface.progress import RunCancelled
from anyface.schema import input_schema, read_arguments, result_schema, unknown_parameter
from anyface.security import is_local, is_same_origin, is_trusted_host, tokens_match, trusted_hosts, warn_if_public
from anyface.server import RunningServer, bind_socket, start_uvicorn
from anyface.spec import FunctionSpec
from anyface.uploads import Folder, FormError, FormReader

INSTALL_HINT = 'The REST API needs extra packages. Install them with: pip install "anyface-py[api]"'
BINARY = "application/octet-stream"
STREAM_BUFFER = 64
UPLOAD_ONLY = "send the file itself as multipart/form-data; this server doesn't open files by path"
STATUS_BY_STATE = {"failed": 500, "timed out": 504, "cancelled": 503}


@dataclass(frozen=True)
class RequestLimits:
    max_body: int
    server_paths: bool


class Rejected(Exception):
    def __init__(self, status: int, detail: Any) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def create_api(
    specs: list[FunctionSpec],
    title: str,
    bind_host: str = "127.0.0.1",
    token: str | None = None,
    cors_origins: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
    max_body: int = DEFAULT_MAX_UPLOAD_MB * MEGABYTE,
    allowed_hosts: Sequence[str] = (),
    allow_server_paths: bool = False,
    version: str | None = None,
    description: str | None = None,
) -> Any:
    try:
        from fastapi import Depends, FastAPI
        from fastapi.responses import JSONResponse, RedirectResponse
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error

    origins = list(cors_origins or [])
    if "*" in origins and token:
        raise ValueError("A wildcard CORS origin cannot be combined with a token; name each origin instead.")

    details: dict[str, Any] = {
        name: text for name, text in (("version", version), ("description", description)) if text
    }
    api: Any = FastAPI(title=title, **details)
    if origins:
        from fastapi.middleware.cors import CORSMiddleware

        api.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "HEAD", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        )
    api.add_middleware(RequestGuard, allowed_hosts=trusted_hosts(bind_host, allowed_hosts), origins=origins)

    def home() -> RedirectResponse:
        return RedirectResponse("docs")

    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    api.get("/", include_in_schema=False)(home)
    api.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)(health)

    function_paths = {f"/{spec.name}" for spec in specs}

    async def method_not_allowed(request: Any, error: Any) -> JSONResponse:
        root, local = route_path(request)
        detail = (
            f"Use POST with JSON to call this function. See {root}/docs to try it."
            if local in function_paths
            else getattr(error, "detail", "Method Not Allowed")
        )
        return JSONResponse({"detail": detail}, 405, headers=getattr(error, "headers", None))

    api.add_exception_handler(405, method_not_allowed)

    dependencies = [Depends(token_check(token))] if token else []
    shared = runner or Runner()
    limits = RequestLimits(max_body, allow_server_paths or is_local(bind_host))
    for spec in specs:
        add_route(api, spec, shared, is_local(bind_host), dependencies, limits)
    add_schemas(api, specs)
    return api


def route_path(request: Any) -> tuple[str, str]:
    root = str(request.scope.get("root_path", "")).rstrip("/")
    path = str(request.scope.get("path", ""))
    local = path[len(root) :] if root and path.startswith(f"{root}/") else path
    return root, local


class RequestGuard:
    cross_site = "Another website sent this request. Allow it by name with --cors-origin."

    def __init__(self, app: Any, allowed_hosts: set[str] | None, origins: list[str]) -> None:
        self.app = app
        self.allowed_hosts = allowed_hosts
        self.origins = origins

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from starlette.datastructures import Headers
        from starlette.responses import JSONResponse

        headers = Headers(scope=scope)
        refusal = self.refusal(scope["method"], headers)
        if refusal is not None:
            status, detail = refusal
            extra = {"WWW-Authenticate": "Bearer"} if status == 401 else None
            await JSONResponse({"detail": detail}, status, extra)(scope, receive, send)
            return

        async def send_with_headers(message: Any) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message["headers"], (b"x-content-type-options", b"nosniff")]}
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def refusal(self, method: str, headers: Any) -> tuple[int, str] | None:
        if not is_trusted_host(headers.get("host"), self.allowed_hosts):
            return 400, "This server only answers requests addressed to localhost."
        origin = headers.get("origin")
        if method != "POST" or "*" in self.origins or origin in self.origins:
            return None
        if is_same_origin(origin, headers.get("host"), headers.get("sec-fetch-site")):
            return None
        return 403, self.cross_site


def token_check(token: str) -> Any:
    from fastapi import Depends, HTTPException
    from fastapi.security import HTTPBearer

    bearer = HTTPBearer(auto_error=False, description="The token from the variable named by --token-env.")

    def require_token(credentials: Any = Depends(bearer)) -> None:
        given = credentials.credentials if credentials else None
        if not tokens_match(given, token):
            detail = "Send the token as 'Authorization: Bearer <token>'."
            raise HTTPException(401, detail, {"WWW-Authenticate": "Bearer"})

    return require_token


def add_route(
    api: Any, spec: FunctionSpec, runner: Runner, show_errors: bool, dependencies: list[Any], limits: RequestLimits
) -> None:
    from fastapi import Request
    from fastapi.responses import JSONResponse, Response

    async def endpoint(request: Request) -> Response:
        folder = Folder(holders=2)
        started = False
        try:
            values = await read_request(request, spec, folder, limits)
            answer = prepare_stream if spec.streams else prepare_answer
            run, respond = answer(spec, values, folder, show_errors, request)
            runner.start(run)
            started = True
        except Rejected as rejected:
            return JSONResponse({"detail": to_jsonable(rejected.detail)}, rejected.status)
        except TooManyRuns as error:
            return JSONResponse({"detail": str(error)}, 503, {"Retry-After": "1"})
        finally:
            if not started:
                folder.release()
                folder.release()
        response: Response = await respond()
        return response

    endpoint.__annotations__ = {"request": Request, "return": Response}
    api.post(
        f"/{spec.name}",
        name=spec.name,
        operation_id=spec.name,
        summary=spec.summary or None,
        description=spec.description_with_examples or None,
        dependencies=dependencies,
        response_model=None,
        responses=describe_responses(spec, bool(dependencies)),
        openapi_extra={"requestBody": describe_body(spec)},
    )(endpoint)


async def read_request(request: Any, spec: FunctionSpec, folder: Folder, limits: RequestLimits) -> dict[str, Any]:
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type == "multipart/form-data":
        reader = FormReader(request.headers["content-type"], folder)
        try:
            async for chunk in limited_chunks(request, limits.max_body):
                reader.feed(chunk)
            fields, files = reader.finish()
        except FormError as error:
            raise Rejected(400, str(error)) from None
        finally:
            reader.abandon()
        values, errors = read_form(spec, fields, files)
        given: Any = {name: texts[0] if len(texts) == 1 else texts for name, texts in fields.items()}
    else:
        body = b"".join([chunk async for chunk in limited_chunks(request, limits.max_body)])
        is_json = media_type == "application/json" or media_type.endswith("+json")
        if body and not is_json:
            raise Rejected(415, "Send the arguments as JSON, with 'Content-Type: application/json'.")
        try:
            given = read_json(body, unique_keys=True) if body else {}
        except ValueError as error:
            raise Rejected(422, [{"type": "json_invalid", "loc": ["body"], "msg": str(error)}]) from None
        values, errors = read_arguments(spec, given)
    if not limits.server_paths and isinstance(given, dict):
        named = [param.name for param in spec.params if param.names_a_path(given.get(param.name))]
        errors += [ConversionError(UPLOAD_ONLY, (name,)) for name in named]
    if errors:
        raise Rejected(422, [describe_error(error) for error in errors])
    return values


async def limited_chunks(request: Any, limit: int) -> AsyncIterator[bytes]:
    too_large = Rejected(413, f"Requests are limited to {limit / MEGABYTE:g} MB.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise too_large
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise too_large
        yield chunk


def read_form(
    spec: FunctionSpec, fields: dict[str, list[str]], files: dict[str, list[Path]]
) -> tuple[dict[str, Any], list[ConversionError]]:
    params = {param.name: param for param in spec.params}
    values: dict[str, Any] = {}
    unknown = [name for name in [*fields, *files] if name not in params]
    errors = [ConversionError(unknown_parameter(spec, name), (name,)) for name in unknown]
    for name, param in params.items():
        if name not in fields and name not in files:
            if param.required:
                errors.append(ConversionError("this field is required", (name,)))
            continue
        try:
            values[name] = form_value(param, fields.get(name, []), files.get(name, []))
        except ConversionError as error:
            errors.append(error)
    return values, errors


def form_value(param: Param, texts: list[str], files: list[Path]) -> Any:
    if files:
        if not param.takes_files:
            raise ConversionError("this parameter doesn't take a file", (param.name,))
        reads_bytes = "bytes" in (param.kind, param.item_kind)
        given: list[Any] = [file.read_bytes() for file in files] if reads_bytes else list(files)
        return param.read(given if param.kind == "list" else given[0])
    if param.is_file and param.kind == "bytes":
        return param.read(texts[0].encode())
    if param.kind in ("list", "dict", "tuple") and not (len(texts) == 1 and texts[0].lstrip()[:1] in ("[", "{")):
        return param.parse(texts)
    return param.parse(texts[0])


def describe_error(error: ConversionError) -> dict[str, Any]:
    place = [str(part) if isinstance(part, Key) else part for part in error.path]
    kind = "missing" if error.message == "this field is required" else "value_error"
    return {"type": kind, "loc": ["body", *place], "msg": error.message}


Responder = Callable[[], Awaitable[Any]]


def prepare_answer(
    spec: FunctionSpec, values: dict[str, Any], folder: Folder, show_errors: bool, request: Any
) -> tuple[Run, Responder]:
    from starlette.responses import JSONResponse, Response

    wants_file = BINARY in request.headers.get("accept", "")
    run = Run(spec, values, render=answer_as(wants_file), cleanup=folder.release)

    async def respond() -> Any:
        try:
            finished = await finished_before_disconnect(run, request)
        except BaseException:
            run.stop()
            folder.release()
            raise
        if not finished:
            run.stop()
            response = Response(status_code=499)
        elif run.state != "done":
            response = JSONResponse({"detail": public_error(run, show_errors)}, STATUS_BY_STATE[run.state])
        else:
            response = run.result
        return with_cleanup(response, folder.release)

    return run, respond


def with_cleanup(response: Any, cleanup: Callable[[], None]) -> Any:
    from starlette.responses import Response

    class CleanedResponse(Response):
        def __init__(self) -> None:
            self.status_code = response.status_code
            self.body = getattr(response, "body", b"")
            self.raw_headers = response.raw_headers
            self.background = None

        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            try:
                await response(scope, receive, send)
            finally:
                cleanup()

    return CleanedResponse()


def answer_as(wants_file: bool) -> Any:
    from starlette.responses import FileResponse, Response

    def answer(result: Any) -> Any:
        contents = buffer_contents(result)
        if wants_file and isinstance(contents, (bytes, bytearray)):
            name = "result" + guess_suffix(bytes(contents))
            return Response(bytes(contents), media_type=media_type_of(name), headers=attachment(name))
        if wants_file and isinstance(result, Path) and result.is_file():
            return FileResponse(result, media_type=media_type_of(result.name), headers=attachment(result.name))
        return Response(f'{{"result":{to_json(result, compact=True)}}}', media_type="application/json")

    return answer


def media_type_of(name: str) -> str:
    return mimetypes.guess_type(name)[0] or BINARY


def attachment(name: str) -> dict[str, str]:
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}


async def finished_before_disconnect(run: Run, request: Any) -> bool:
    loop = asyncio.get_running_loop()
    finished = asyncio.Event()

    def wake(_: Run) -> None:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(finished.set)

    run.when_finished(wake)

    async def disconnected() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    waiting = [asyncio.ensure_future(finished.wait()), asyncio.ensure_future(disconnected())]
    try:
        await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in waiting:
            task.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)
    return finished.is_set()


def prepare_stream(
    spec: FunctionSpec, values: dict[str, Any], folder: Folder, show_errors: bool, request: Any
) -> tuple[Run, Responder]:
    from starlette.responses import StreamingResponse

    loop = asyncio.get_running_loop()
    lines: asyncio.Queue[str | None] = asyncio.Queue()
    room = threading.Semaphore(STREAM_BUFFER)

    def put(line: str | None) -> None:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(lines.put_nowait, line)

    def send_item(item: Any) -> None:
        line = f'{{"result": {to_json(item)}}}\n'
        while not room.acquire(timeout=0.2):
            if run.execution.stop_requested.is_set():
                raise RunCancelled("nobody is reading the stream")
        put(line)

    run = Run(spec, values, on_item=send_item, cleanup=folder.release, keep_items=False)

    def finish(ended: Run) -> None:
        if ended.state != "done":
            put(json.dumps({"error": public_error(ended, show_errors)}, ensure_ascii=False) + "\n")
        put(None)

    run.when_finished(finish)

    async def body() -> AsyncIterator[str]:
        while (line := await lines.get()) is not None:
            room.release()
            yield line

    def cleanup() -> None:
        run.stop()
        folder.release()

    async def respond() -> Any:
        return with_cleanup(StreamingResponse(body(), media_type="application/x-ndjson"), cleanup)

    return run, respond


def describe_body(spec: FunctionSpec) -> dict[str, Any]:
    content: dict[str, Any] = {"application/json": {"schema": {"$ref": f"#/components/schemas/{spec.name}_input"}}}
    if any(param.takes_files for param in spec.params):
        content["multipart/form-data"] = {"schema": upload_schema(spec)}
    return {"required": any(param.required for param in spec.params), "content": content}


def upload_schema(spec: FunctionSpec) -> dict[str, Any]:
    schema = input_schema(spec)
    properties = dict(schema["properties"])
    file = {"type": "string", "format": "binary", "contentMediaType": BINARY}
    for param in spec.params:
        if param.takes_files:
            described = {
                key: properties[param.name][key] for key in ("title", "description") if key in properties[param.name]
            }
            shape = {"type": "array", "items": file} if param.kind == "list" else file
            properties[param.name] = {**shape, **described}
    return {**schema, "title": f"{spec.name}_upload", "properties": properties}


def describe_responses(spec: FunctionSpec, has_token: bool) -> dict[int | str, dict[str, Any]]:
    result = result_schema(spec)
    wrapped = {"type": "object", "properties": {"result": result or {}}, "required": ["result"]}
    problem = {
        "type": "object",
        "properties": {"detail": {"type": "string"}},
        "required": ["detail"],
    }
    media = "application/x-ndjson" if spec.streams else "application/json"
    success: dict[str, Any] = {media: {"schema": wrapped}}
    if spec.returns is not None and spec.returns.is_file:
        success[BINARY] = {"schema": {"type": "string", "format": "binary"}}
    description = "One JSON object per line, as each item is produced" if spec.streams else "The function's result"
    codes = {413: "The request is too large", 500: "The function raised an error", 503: "Too many runs in progress"}
    if has_token:
        codes[401] = "The token is missing or wrong"
    if not spec.streams:
        codes[504] = "The function took too long"
    return {
        200: {"description": description, "content": success},
        422: {
            "description": "An argument is missing or invalid",
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/InputErrors"}}},
        },
        **{
            code: {"description": text, "content": {"application/json": {"schema": problem}}}
            for code, text in sorted(codes.items())
        },
    }


INPUT_ERRORS = {
    "title": "InputErrors",
    "type": "object",
    "properties": {
        "detail": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "loc": {"type": "array", "items": {"anyOf": [{"type": "string"}, {"type": "integer"}]}},
                    "msg": {"type": "string"},
                },
                "required": ["type", "loc", "msg"],
            },
        }
    },
    "required": ["detail"],
}


def add_schemas(api: Any, specs: list[FunctionSpec]) -> None:
    build = api.openapi

    def openapi() -> dict[str, Any]:
        document: dict[str, Any] = build()
        schemas = document.setdefault("components", {}).setdefault("schemas", {})
        schemas["InputErrors"] = INPUT_ERRORS
        for spec in specs:
            schemas[f"{spec.name}_input"] = input_schema(spec)
        return document

    api.openapi = openapi


def serve_api(specs: list[FunctionSpec], title: str, options: ServerOptions) -> None:
    check_port_free(options.host, options.port)
    app = api_from(specs, title, options, Runner(options.timeout, options.max_runs))
    warn_if_public(options.host, "REST API", protected=options.token is not None)
    root = clean_root_path(options.root_path)
    print(
        f"anyface: REST API running at {local_url(options.host, options.port)}"
        f"{other_devices_note(options.host, options.port)}"
        f"  (docs at /docs, Ctrl+C to stop){proxy_note(root)}",
        flush=True,
    )
    page = local_url(options.host, options.port) + "/docs" if options.open else None
    run_server(app, options.host, options.port, open_url=page, root_path=root)


def start_api(specs: list[FunctionSpec], title: str, options: ServerOptions) -> RunningServer:
    app = api_from(specs, title, options, Runner(options.timeout, options.max_runs))
    sock = bind_socket(options.host, options.port)
    warn_if_public(options.host, "REST API", protected=options.token is not None)
    url = local_url(options.host, sock.getsockname()[1])
    running = start_uvicorn(app, options.host, sock, url)
    note = other_devices_note(options.host, sock.getsockname()[1])
    print(f"anyface: REST API running at {url}{note}  (docs at /docs)")
    return running


def api_from(specs: list[FunctionSpec], title: str, options: ServerOptions, runner: Runner) -> Any:
    return create_api(
        specs,
        title,
        bind_host=options.host,
        token=options.token,
        cors_origins=options.cors_origins,
        runner=runner,
        max_body=options.max_body,
        allowed_hosts=options.allowed_hosts,
        allow_server_paths=options.allow_server_paths,
        version=options.version,
        description=options.description,
    )


def run_server(app: Any, host: str, port: int, open_url: str | None = None, root_path: str = "") -> None:
    try:
        import uvicorn
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error

    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning", root_path=root_path))
    if open_url:
        from anyface.browser import open_when_started

        open_when_started(server, open_url)
    with contextlib.suppress(KeyboardInterrupt):
        server.run()
