from __future__ import annotations

import traceback
from typing import Any

from anyface.output import to_jsonable
from anyface.security import is_local, is_trusted_host, tokens_match, trusted_hosts, warn_if_public
from anyface.spec import ConversionError, FunctionSpec

INSTALL_HINT = 'The REST API needs extra packages. Install them with: pip install "anyface-py[api]"'


def create_api(specs: list[FunctionSpec], title: str, bind_host: str = "127.0.0.1", token: str | None = None) -> Any:
    try:
        from fastapi import Depends, FastAPI, Request
        from fastapi.responses import JSONResponse, RedirectResponse
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error

    api = FastAPI(title=title)
    allowed_hosts = trusted_hosts(bind_host)

    @api.middleware("http")
    async def reject_foreign_hosts(request: Request, call_next: Any) -> Any:
        if not is_trusted_host(request.headers.get("host"), allowed_hosts):
            return JSONResponse({"detail": "This server only answers requests addressed to localhost."}, 400)
        return await call_next(request)

    @api.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        # Relative, so it also lands on /api/docs when the API shares a port with the web form.
        return RedirectResponse("docs")

    @api.api_route("/health", methods=["GET", "HEAD"], include_in_schema=False)
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    dependencies = [Depends(token_check(token))] if token else []
    for spec in specs:
        add_route(api, spec, show_errors=is_local(bind_host), dependencies=dependencies)
    return api


def token_check(token: str) -> Any:
    from fastapi import Depends, HTTPException
    from fastapi.security import HTTPBearer

    # auto_error=False lets us answer with our own message; the scheme still adds the lock in /docs.
    bearer = HTTPBearer(auto_error=False, description="The token from the variable named by --token-env.")

    def require_token(credentials=Depends(bearer)) -> None:
        given = credentials.credentials if credentials else None
        if not tokens_match(given, token):
            detail = "Send the token as 'Authorization: Bearer <token>'."
            raise HTTPException(401, detail, {"WWW-Authenticate": "Bearer"})

    return require_token


def add_route(api: Any, spec: FunctionSpec, show_errors: bool, dependencies: list[Any]) -> None:
    from fastapi import Body, HTTPException
    from pydantic import create_model

    from anyface.schema import convert_arguments, json_default, json_field

    fields = {param.name: (json_field(param), json_default(param)) for param in spec.params}
    model = create_model(f"{spec.name}_input", **fields)

    def endpoint(payload: Any = Body(...)) -> dict[str, Any]:
        try:
            values = convert_arguments(spec, payload.model_dump())
        except ConversionError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None

        try:
            result = spec.call(values)
        except Exception as error:
            traceback.print_exc()
            # Error details can reveal file paths or data, so they are only sent to local callers.
            detail = f"{type(error).__name__}: {error}" if show_errors else "The function raised an error."
            raise HTTPException(status_code=500, detail=detail) from None
        return {"result": to_jsonable(result)}

    # The body model is built at runtime, so it is attached after the function is defined.
    endpoint.__annotations__["payload"] = model
    api.post(
        f"/{spec.name}",
        name=spec.name,
        summary=spec.summary or None,
        description=spec.description or None,
        dependencies=dependencies,
    )(endpoint)


def serve_api(
    specs: list[FunctionSpec],
    title: str,
    host: str,
    port: int,
    token: str | None = None,
    open_browser: bool = False,
) -> None:
    from anyface.web import local_url

    app = create_api(specs, title, bind_host=host, token=token)
    warn_if_public(host, "REST API", protected=token is not None)
    print(f"anyface: REST API running at http://{host}:{port}  (docs at /docs, Ctrl+C to stop)")
    run_server(app, host, port, open_url=local_url(host, port) + "/docs" if open_browser else None)


def run_server(app: Any, host: str, port: int, open_url: str | None = None) -> None:
    try:
        import uvicorn
    except ImportError as error:
        raise SystemExit(INSTALL_HINT) from error

    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    if open_url:
        from anyface.browser import open_when_started

        open_when_started(server, open_url)
    server.run()
