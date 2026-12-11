from __future__ import annotations

import email.policy
import hashlib
import hmac
import mimetypes
import secrets
import tempfile
import traceback
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from email.parser import BytesParser
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import parse_qs, quote, unquote

from anyface.commands import cli_command, curl_command
from anyface.output import to_text
from anyface.security import (
    DEFAULT_TOKEN_ENV,
    bearer_token,
    is_same_origin,
    is_trusted_host,
    tokens_match,
    trusted_hosts,
    warn_if_public,
)
from anyface.spec import ConversionError, FunctionSpec, Param, choice_label

PAGE = Template(resources.files("anyface").joinpath("templates/page.html").read_text(encoding="utf-8"))
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp"}
# The first bytes of common formats, so returned bytes get a name that previews and opens correctly.
FILE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"%PDF-", ".pdf"),
    (b"PK\x03\x04", ".zip"),
)
MAX_BODY_BYTES = 200 * 1024 * 1024
SESSION_COOKIE = "anyface_session"
OPEN_PATHS = {"/login", "/favicon.ico", "/health"}

SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    # same-origin, not no-referrer: with no-referrer, browsers send "Origin: null" on the form's own posts.
    ("Referrer-Policy", "same-origin"),
    (
        "Content-Security-Policy",
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'; form-action 'self'; frame-ancestors 'none'",
    ),
)

Fields = dict[str, list[str]]
Files = dict[str, list[tuple[str, bytes]]]


@dataclass
class Response:
    status: int
    body: bytes
    content_type: str = "text/html; charset=utf-8"
    headers: tuple[tuple[str, str], ...] = ()


class WebApp:
    def __init__(
        self,
        specs: list[FunctionSpec],
        title: str,
        bind_host: str = "127.0.0.1",
        token: str | None = None,
        command: Sequence[str] | None = None,
        api_url: str | None = None,
        token_env: str | None = None,
    ) -> None:
        self.specs = {spec.name: spec for spec in specs}
        self.title = title
        # How to run the same call outside the browser; each line is shown only when it is set.
        self.command = list(command) if command else None
        self.api_url = api_url
        # The variable the token came from, so the curl line can read it instead of showing it.
        self.token_env = (token_env or DEFAULT_TOKEN_ENV) if token else None
        self.allowed_hosts = trusted_hosts(bind_host)
        self.token = token
        self.session = session_value(token) if token else None
        self.downloads: dict[str, Path] = {}
        self._upload_dir = tempfile.TemporaryDirectory(prefix="anyface-")
        self.upload_dir = Path(self._upload_dir.name)

    def close(self) -> None:
        self._upload_dir.cleanup()

    def guard(self, method: str, path: str, headers: Mapping[str, str]) -> Response | None:
        return self.check_request(method, headers) or self.require_login(method, path, headers)

    def check_request(self, method: str, headers: Mapping[str, str]) -> Response | None:
        if not is_trusted_host(headers.get("Host"), self.allowed_hosts):
            return message_page(400, "Bad request", "This server only answers requests addressed to localhost.")
        same_origin = is_same_origin(headers.get("Origin"), headers.get("Host"), headers.get("Sec-Fetch-Site"))
        if method == "POST" and not same_origin:
            return message_page(403, "Blocked", "This form can only be submitted from its own page.")
        return None

    def require_login(self, method: str, path: str, headers: Mapping[str, str]) -> Response | None:
        if self.token is None or clean_path(path) in OPEN_PATHS or self.is_logged_in(headers):
            return None
        if method == "POST":
            return message_page(401, "Log in first", "Your session has ended. Log in again, then run the form.")
        return redirect("/login")

    def is_logged_in(self, headers: Mapping[str, str]) -> bool:
        cookie = SimpleCookie(headers.get("Cookie") or "").get(SESSION_COOKIE)
        if cookie is not None and tokens_match(cookie.value, self.session):
            return True
        return tokens_match(bearer_token(headers.get("Authorization")), self.token)

    def log_in(self, fields: Fields) -> Response:
        if not tokens_match(first(fields, "token").strip(), self.token):
            return login_page("That token is not right.", status=401)
        # HttpOnly hides the cookie from scripts; SameSite=Strict keeps other sites from sending it.
        cookie = f"{SESSION_COOKIE}={self.session}; HttpOnly; SameSite=Strict; Path=/"
        return redirect("/", (("Set-Cookie", cookie),))

    def handle_get(self, path: str) -> Response:
        path = clean_path(path)
        if path == "/health":
            return Response(200, b'{"status": "ok"}', content_type="application/json")
        if path == "/login":
            return login_page() if self.token else redirect("/")
        if path == "/":
            if len(self.specs) == 1:
                return self.form_page(next(iter(self.specs.values())))
            return self.index_page()
        if path.startswith("/run/") and path[5:] in self.specs:
            return self.form_page(self.specs[path[5:]])
        if path.startswith("/download/"):
            return self.download(path[10:])
        if path == "/favicon.ico":
            return Response(204, b"")
        return not_found()

    def handle_post(self, path: str, content_type: str, body: bytes) -> Response:
        path = clean_path(path)
        if path == "/login" and self.token:
            return self.log_in(parse_form(content_type, body)[0])
        spec = self.specs.get(path.removeprefix("/run/")) if path.startswith("/run/") else None
        if spec is None:
            return not_found()

        fields, files = parse_form(content_type, body)
        values, errors = self.collect_values(spec, fields, files)
        if errors:
            return self.form_page(spec, fields, errors=errors)

        try:
            result = spec.call(values)
        except Exception as error:
            traceback.print_exc()
            message = f"{type(error).__name__}: {error}"
            return self.form_page(spec, fields, result_html=error_box(message))
        return self.form_page(spec, fields, result_html=self.result_box(result, self.commands_html(spec, values)))

    def collect_values(self, spec: FunctionSpec, fields: Fields, files: Files) -> tuple[dict[str, Any], dict[str, str]]:
        values: dict[str, Any] = {}
        errors: dict[str, str] = {}

        for param in spec.params:
            if param.kind == "bool":
                values[param.name] = param.name in fields
                continue

            raw = self.raw_value(param, fields, files)
            if raw is None:
                if param.required:
                    errors[param.name] = "This field is required."
                continue

            try:
                values[param.name] = param.convert(raw)
            except ConversionError as error:
                errors[param.name] = str(error)

        return values, errors

    def raw_value(self, param: Param, fields: Fields, files: Files) -> Any:
        if is_file_input(param):
            saved = [self.save_upload(name, content) for name, content in files.get(param.name, [])]
            if not saved:
                return None
            return saved if param.kind == "list" else saved[0]

        text = first(fields, param.name)
        if param.kind == "list":
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            return lines or None
        if not text.strip():
            return None
        # Text is passed on exactly as typed; only numbers, paths and choices are trimmed.
        return text if param.kind == "str" else text.strip()

    def save_upload(self, filename: str, content: bytes) -> Path:
        folder = self.upload_dir / secrets.token_hex(4)
        folder.mkdir()
        # Only the last part of the name is kept, so an upload can never escape its folder.
        target = folder / (Path(filename.replace("\\", "/")).name or "upload")
        target.write_bytes(content)
        return target

    def commands_html(self, spec: FunctionSpec, values: dict[str, Any]) -> str:
        # An uploaded file only exists on this server, so neither command could repeat the call.
        if any(is_file_input(param) and values.get(param.name) is not None for param in spec.params):
            return ""
        parts = []
        line = cli_command(self.command, spec, values, subcommand=len(self.specs) > 1) if self.command else None
        if line:
            parts.append(f"<p>Command line</p><pre>{escape(line)}</pre>")
        if self.api_url:
            line = curl_command(self.api_url, spec, values, self.token_env)
            parts.append(f"<p>REST API</p><pre>{escape(line)}</pre>")
        if not parts:
            return ""
        return f'<div class="commands"><h3>Run it again</h3>{"".join(parts)}</div>'

    def result_box(self, result: Any, commands_html: str = "") -> str:
        if is_file_result(result):
            parts = [self.file_link(result)]
        elif isinstance(result, (list, tuple)) and any(is_file_result(item) for item in result):
            # Each file gets its own link; anything else in the list is still shown as text.
            parts = [self.file_link(item) if is_file_result(item) else text_block(item) for item in result]
        else:
            parts = [text_block(result)]
        return f'<section class="card result"><h2>Result</h2>{"".join(parts)}{commands_html}</section>'

    def file_link(self, result: Path | bytes) -> str:
        file = result if isinstance(result, Path) else self.save_result_bytes(bytes(result))
        token = secrets.token_urlsafe(16)
        self.downloads[token] = file
        link = f"/download/{token}"
        name = escape(file.name)
        image = f'<img src="{link}" alt="{name}">' if file.suffix.lower() in IMAGE_SUFFIXES else ""
        return f'<div class="file">{image}<a href="{link}" download="{name}">Download {name}</a></div>'

    def save_result_bytes(self, content: bytes) -> Path:
        # Kept in the app's private folder next to uploads, and removed with it when the server stops.
        return self.save_upload("result" + guess_suffix(content), content)

    def form_page(
        self,
        spec: FunctionSpec,
        fields: Fields | None = None,
        errors: dict[str, str] | None = None,
        result_html: str = "",
    ) -> Response:
        submitted = fields is not None
        fields = fields or {}
        errors = errors or {}
        back = '<header><a href="/">&larr; All functions</a></header>' if len(self.specs) > 1 else ""
        description = f'<p class="description">{escape(spec.description)}</p>' if spec.description else ""
        inputs = "".join(render_field(param, fields, errors.get(param.name), submitted) for param in spec.params)
        body = (
            f"{back}<h1>{escape(title_case(spec.name))}</h1>{description}"
            f'<form class="card" method="post" action="/run/{quote(spec.name)}" enctype="multipart/form-data">'
            f'{inputs}<button type="submit">Run</button></form>{result_html}'
        )
        return page(title_case(spec.name), body)

    def index_page(self) -> Response:
        links = "".join(
            f'<a href="/run/{quote(spec.name)}">{escape(title_case(spec.name))}<span>{escape(spec.summary)}</span></a>'
            for spec in self.specs.values()
        )
        body = f'<h1>{escape(self.title)}</h1><nav class="card functions">{links}</nav>'
        return page(self.title, body)

    def download(self, token: str) -> Response:
        file = self.downloads.get(token)
        if file is None or not file.is_file():
            return not_found()
        content_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        # Always a download, never rendered as a page, so a returned HTML or SVG file can't run scripts here.
        disposition = f"attachment; filename*=UTF-8''{quote(file.name)}"
        return Response(200, file.read_bytes(), content_type, (("Content-Disposition", disposition),))


def is_file_input(param: Param) -> bool:
    return param.kind == "path" or (param.kind == "list" and param.item_kind == "path")


def is_file_result(value: Any) -> bool:
    return isinstance(value, (bytes, bytearray)) or (isinstance(value, Path) and value.is_file())


def guess_suffix(content: bytes) -> str:
    for signature, suffix in FILE_SIGNATURES:
        if content.startswith(signature):
            return suffix
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    return ".bin"


def text_block(value: Any) -> str:
    text = to_text(value)
    return f"<pre>{escape(text)}</pre>" if text is not None else "<p>Done.</p>"


def render_field(param: Param, fields: Fields, error: str | None, submitted: bool = False) -> str:
    label = escape(title_case(param.name))
    marker = ' <span class="required">*</span>' if param.required and param.kind != "bool" else ""
    name = escape(param.name)
    help_html = f'<p class="help" id="{name}-help">{escape(param.help)}</p>' if param.help else ""
    error_html = f'<p class="field-error" id="{name}-error">{escape(error)}</p>' if error else ""
    description_ids = [ident for ident, exists in ((f"{name}-help", param.help), (f"{name}-error", error)) if exists]
    accessibility = f' aria-describedby="{" ".join(description_ids)}"' if description_ids else ""
    if error:
        accessibility += ' aria-invalid="true"'

    if param.kind == "bool":
        checked = param.name in fields if submitted else param.default is True
        control = f'<input type="checkbox" id="{name}" name="{name}"{accessibility}{" checked" if checked else ""}>'
        return f'<div class="field checkbox"><label for="{name}">{control} {label}</label>{help_html}{error_html}</div>'

    control = render_control(param, current_text(param, fields), accessibility)
    return f'<div class="field"><label for="{name}">{label}{marker}</label>{help_html}{control}{error_html}</div>'


def render_control(param: Param, text: str, accessibility: str = "") -> str:
    name = escape(param.name)
    attrs = f'id="{name}" name="{name}"{accessibility}'
    required = " required" if param.required else ""

    if is_file_input(param):
        multiple = " multiple" if param.kind == "list" else ""
        return f'<input type="file" {attrs}{multiple}{required}>'
    if param.kind == "choice":
        blank = "" if param.required or param.default is not None else '<option value="">(none)</option>'
        options = "".join(
            f"<option{' selected' if label == text else ''}>{escape(label)}</option>" for label in param.choice_labels
        )
        return f"<select {attrs}>{blank}{options}</select>"
    if param.kind == "list":
        return f'<textarea {attrs} placeholder="One item per line"{required}>{escape(text)}</textarea>'
    if param.kind in ("int", "float"):
        step = "1" if param.kind == "int" else "any"
        return f'<input type="number" step="{step}" {attrs} value="{escape(text)}"{required}>'
    if param.kind == "date":
        return f'<input type="date" {attrs} value="{escape(text)}"{required}>'
    if param.kind == "datetime":
        return f'<input type="datetime-local" step="any" {attrs} value="{escape(text)}"{required}>'
    return f'<input type="text" {attrs} value="{escape(text)}"{required}>'


def current_text(param: Param, fields: Fields) -> str:
    if param.name in fields:
        return first(fields, param.name)
    if param.required or param.default is None:
        return ""
    if param.kind == "list":
        return "\n".join(map(str, param.default))
    if param.kind in ("date", "datetime") and isinstance(param.default, param.base_type):
        if param.kind == "datetime":
            if param.default.utcoffset() is not None or param.default.microsecond % 1000:
                return ""
            timespec = "milliseconds" if param.default.microsecond else "seconds"
            return param.default.isoformat(timespec=timespec)
        return param.default.isoformat()
    return choice_label(param.default)


def error_box(message: str) -> str:
    return f'<section class="card result error"><h2>Error</h2><pre>{escape(message)}</pre></section>'


def page(title: str, body: str, status: int = 200) -> Response:
    html = PAGE.safe_substitute(title=escape(title), body=body)
    return Response(status, html.encode("utf-8"))


def message_page(status: int, title: str, message: str) -> Response:
    return page(title, f"<h1>{escape(title)}</h1><p>{escape(message)}</p>", status=status)


def login_page(error: str = "", status: int = 200) -> Response:
    error_html = f'<p class="field-error" id="token-error">{escape(error)}</p>' if error else ""
    accessibility = ' aria-describedby="token-error" aria-invalid="true"' if error else ""
    body = (
        "<h1>Log in</h1><p>This server asks for a token before it runs anything.</p>"
        '<form class="card" method="post" action="/login">'
        '<div class="field"><label for="token">Token</label>'
        f'<input type="password" id="token" name="token"{accessibility}'
        ' autocomplete="current-password" required autofocus>'
        f'{error_html}</div><button type="submit">Log in</button></form>'
    )
    return page("Log in", body, status=status)


def session_value(token: str) -> str:
    # The cookie holds a value derived from the token, so the token itself never sits in the browser.
    return hmac.new(token.encode(), b"anyface web session", hashlib.sha256).hexdigest()


def redirect(location: str, headers: tuple[tuple[str, str], ...] = ()) -> Response:
    return Response(303, b"", headers=(("Location", location), *headers))


def clean_path(path: str) -> str:
    return unquote(path.split("?")[0])


def not_found() -> Response:
    return page("Not found", '<h1>Not found</h1><p><a href="/">Back to the start</a></p>', status=404)


def title_case(name: str) -> str:
    return name.replace("_", " ").strip().capitalize()


def first(fields: Fields, name: str) -> str:
    values = fields.get(name) or [""]
    return values[0]


def parse_form(content_type: str, body: bytes) -> tuple[Fields, Files]:
    if content_type.startswith("application/x-www-form-urlencoded"):
        return parse_qs(body.decode("utf-8", errors="replace"), keep_blank_values=True), {}
    if not content_type.startswith("multipart/form-data"):
        return {}, {}

    header = f"Content-Type: {content_type}\r\n\r\n".encode()
    message = BytesParser(policy=email.policy.HTTP).parsebytes(header + body)
    fields: Fields = {}
    files: Files = {}
    if not message.is_multipart():
        return fields, files

    for part in message.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        content = part.get_payload(decode=True) or b""
        if filename is None:
            fields.setdefault(name, []).append(content.decode("utf-8", errors="replace"))
        elif filename:
            files.setdefault(name, []).append((filename, content))
    return fields, files


def make_handler(app: WebApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send(app.guard("GET", self.path, self.headers) or app.handle_get(self.path))

        def do_HEAD(self) -> None:
            # Link checkers and uptime monitors use HEAD: same headers as GET, no body.
            self.send(app.guard("GET", self.path, self.headers) or app.handle_get(self.path), with_body=False)

        def do_POST(self) -> None:
            rejected = app.guard("POST", self.path, self.headers)
            if rejected:
                self.send(rejected)
                return

            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                self.send(message_page(400, "Bad request", "The request had an invalid Content-Length."))
                return
            if length > MAX_BODY_BYTES:
                limit = MAX_BODY_BYTES // (1024 * 1024)
                self.send(message_page(413, "Too large", f"Uploads are limited to {limit} MB per request."))
                self.close_connection = True
                return

            body = self.rfile.read(length)
            self.send(app.handle_post(self.path, self.headers.get("Content-Type", ""), body))

        def send(self, response: Response, with_body: bool = True) -> None:
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            for key, value in SECURITY_HEADERS + response.headers:
                self.send_header(key, value)
            self.end_headers()
            if with_body:
                self.wfile.write(response.body)

    return Handler


def serve_web(
    specs: list[FunctionSpec],
    title: str,
    host: str,
    port: int,
    token: str | None = None,
    command: Sequence[str] | None = None,
    open_browser: bool = False,
) -> None:
    app = WebApp(specs, title, bind_host=host, token=token, command=command)
    try:
        server = ThreadingHTTPServer((host, port), make_handler(app))
    except OSError as error:
        app.close()
        raise SystemExit(f"anyface: can't use port {port} ({error.strerror}). Pick another one with --port.") from None

    warn_if_public(host, "web form", protected=token is not None)
    print(f"anyface: web form running at http://{display_host(host)}:{port}  (Ctrl+C to stop)")
    if open_browser:
        from anyface.browser import open_browser as open_page

        # The socket is already listening, so the page can open before serve_forever starts.
        open_page(local_url(host, port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()


def local_url(host: str, port: int) -> str:
    return f"http://{display_host(dial_host(host))}:{port}"


def dial_host(host: str) -> str:
    # A wildcard bind can't be dialled on every system, so links and commands point at this machine instead.
    return "127.0.0.1" if host in ("", "0.0.0.0", "::") else host  # noqa: S104


def display_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host
