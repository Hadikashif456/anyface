from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import io
import mimetypes
import re
import secrets
import socket
import sys
import tempfile
import threading
import time
from collections.abc import Generator, Mapping, Sequence
from dataclasses import dataclass, replace
from html import escape
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import quote, unquote

from anyface.commands import cli_command, curl_command
from anyface.execution import Run, Runner, TooManyRuns
from anyface.forms import FormState, read_inputs, render_inputs, title_case
from anyface.network import check_port_free, display_host, local_url, other_devices_note, port_message, proxy_note
from anyface.options import DEFAULT_MAX_UPLOAD_MB, MEGABYTE, ServerOptions, clean_root_path
from anyface.output import buffer_contents, guess_suffix, to_line
from anyface.params import Param
from anyface.progress import progress_text
from anyface.results import error_box, linked_text, result_parts
from anyface.security import (
    DEFAULT_TOKEN_ENV,
    bearer_token,
    is_https,
    is_local,
    is_same_origin,
    is_trusted_host,
    tokens_match,
    trusted_hosts,
    warn_if_public,
)
from anyface.server import RunningServer, port_error
from anyface.shell import uses_powershell
from anyface.spec import FunctionSpec
from anyface.uploads import Fields, Files, Folder, FormError, FormReader, safe_filename

__all__ = ["WebApp", "check_port_free", "display_host", "local_url", "serve_web", "start_web"]

TEMPLATES = resources.files("anyface").joinpath("templates")
PAGE = Template(TEMPLATES.joinpath("page.html").read_text(encoding="utf-8"))
PAGE_SCRIPT = TEMPLATES.joinpath("page.js").read_text(encoding="utf-8")
PAGE_SCRIPT_HASH = "sha256-" + base64.b64encode(hashlib.sha256(PAGE_SCRIPT.encode()).digest()).decode("ascii")

BYTE_RANGE = re.compile(r"bytes=(?P<first>\d{0,18})-(?P<last>\d{0,18})", re.ASCII)
QUICK_RUN_SECONDS = 2.0
REFRESH_SECONDS = 1
MAX_JOBS = 100
MAX_LIVE_ITEMS = 50
MAX_LOGIN_BYTES = 64 * 1024
UNREAD_STATUSES = (411, 413)
DISCARD_SECONDS = 20
SILENCE_SECONDS = 2
CHUNK_BYTES = 64 * 1024
SOCKET_TIMEOUT_SECONDS = 60
RUN_COOKIE = "anyface_runs"
SESSION_COOKIE = "anyface_session"
OPEN_PATHS = {"/login", "/logout", "/favicon.ico", "/health"}

SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("X-Robots-Tag", "noindex"),
    ("Referrer-Policy", "same-origin"),
    (
        "Content-Security-Policy",
        f"default-src 'none'; script-src '{PAGE_SCRIPT_HASH}'; style-src 'unsafe-inline'; "
        "img-src 'self'; media-src 'self'; connect-src 'self'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'",
    ),
)


@dataclass
class Response:
    status: int
    body: bytes
    content_type: str = "text/html; charset=utf-8"
    headers: tuple[tuple[str, str], ...] = ()
    file: Path | None = None
    part: range | None = None

    @property
    def length(self) -> int:
        if self.part is not None:
            return len(self.part)
        return self.file.stat().st_size if self.file is not None else len(self.body)

    def chunks(self) -> Generator[bytes, None, None]:
        if self.file is None:
            yield self.body
            return
        remaining = self.length
        with self.file.open("rb") as file:
            file.seek(self.part.start if self.part is not None else 0)
            while remaining > 0 and (chunk := file.read(min(remaining, CHUNK_BYTES))):
                remaining -= len(chunk)
                yield chunk


def asked_part(response: Response, headers: Mapping[str, str]) -> Response:
    if response.file is None:
        return response
    size = response.length
    whole = replace(response, headers=(*response.headers, ("Accept-Ranges", "bytes")))
    asked = BYTE_RANGE.fullmatch(headers.get("Range") or "")
    if asked is None or headers.get("If-Range"):
        return whole
    first, last = asked["first"], asked["last"]
    if first:
        start, stop = int(first), min(int(last) + 1, size) if last else size
        if last and int(last) < start:
            return whole
    elif last:
        start, stop = max(size - int(last), 0), size
    else:
        return whole
    if start >= size:
        return Response(416, b"", headers=(("Content-Range", f"bytes */{size}"),))
    span = ("Content-Range", f"bytes {start}-{stop - 1}/{size}")
    return replace(whole, status=206, headers=(*whole.headers, span), part=range(start, stop))


class PostedForm:
    def __init__(self, content_type: str, parent: Path) -> None:
        self.folder = Folder(parent)
        self.error: str | None = None
        self.reader: FormReader | None = None
        try:
            self.reader = FormReader(content_type, self.folder)
        except FormError as error:
            self.error = str(error)

    def feed(self, data: bytes) -> None:
        if self.reader is None or self.error is not None:
            return
        try:
            self.reader.feed(data)
        except FormError as error:
            self.error = str(error)

    def finish(self) -> tuple[Fields, Files]:
        if self.reader is None or self.error is not None:
            raise FormError(self.error or "The form could not be read.")
        return self.reader.finish()

    def discard(self) -> None:
        if self.reader is not None:
            self.reader.abandon()
        self.folder.release()


class Job:
    def __init__(
        self, spec: FunctionSpec, fields: Fields, values: dict[str, Any], folder: Folder, browser: str
    ) -> None:
        self.browser = browser
        self.started_at = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
        self.token = secrets.token_urlsafe(16)
        self.spec = spec
        self.fields = fields
        self.values = values
        self.folder = folder
        folder.holders = 2
        self.run = Run(spec, values, cleanup=folder.release)
        self.finished = self.run.finished
        self.downloads: list[str] = []
        self.result_html: str | None = None


def download_name(name: str, suffix: str) -> str:
    safe = safe_filename(name)
    return safe if Path(safe).suffix or suffix == ".bin" else safe + suffix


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
        root_path: str = "",
        *,
        runner: Runner | None = None,
        max_body: int = DEFAULT_MAX_UPLOAD_MB * MEGABYTE,
        allowed_hosts: Sequence[str] = (),
        allow_server_paths: bool = False,
        description: str | None = None,
    ) -> None:
        self.specs = {spec.name: spec for spec in specs}
        self.title = title
        self.description = description
        self.root = clean_root_path(root_path)
        self.command = list(command) if command else None
        self.api_url = api_url
        self.token = token
        self.token_env = (token_env or DEFAULT_TOKEN_ENV) if token else None
        self.session = session_value(token) if token else None
        self.allowed_hosts = trusted_hosts(bind_host, allowed_hosts)
        self.server_paths = allow_server_paths or is_local(bind_host)
        self.runner = runner or Runner()
        self.max_body = max_body
        self.downloads: dict[str, tuple[Path, str]] = {}
        self.jobs: dict[str, Job] = {}
        self.jobs_lock = threading.Lock()
        self.wait_seconds = QUICK_RUN_SECONDS
        self._upload_dir = tempfile.TemporaryDirectory(prefix="anyface-", ignore_cleanup_errors=True)
        self.upload_dir = Path(self._upload_dir.name)

    def close(self) -> None:
        for job in list(self.jobs.values()):
            job.run.execution.stop()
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
        if self.token is None or self.local_path(path) in OPEN_PATHS or self.is_logged_in(headers):
            return None
        if method == "POST":
            return message_page(401, "Log in first", "Your session has ended. Log in again, then run the form.")
        return redirect(self.root + "/login")

    def local_path(self, path: str) -> str:
        path = clean_path(path)
        if self.root and (path == self.root or path.startswith(self.root + "/")):
            return path[len(self.root) :] or "/"
        return path

    def is_logged_in(self, headers: Mapping[str, str]) -> bool:
        try:
            cookie = SimpleCookie(headers.get("Cookie") or "").get(SESSION_COOKIE)
        except CookieError:
            cookie = None
        if cookie is not None and tokens_match(cookie.value, self.session):
            return True
        return tokens_match(bearer_token(headers.get("Authorization")), self.token)

    def log_in(self, fields: Fields, secure: bool) -> Response:
        given = (fields.get("token") or [""])[0]
        if not tokens_match(given.strip(), self.token):
            return login_page("That token is not right.", status=401, root=self.root)
        return redirect(self.root + "/", (self.cookie(SESSION_COOKIE, self.session or "", secure),))

    def log_out(self, secure: bool) -> Response:
        cookies = tuple(self.cookie(name, "", secure, "; Max-Age=0") for name in (RUN_COOKIE, SESSION_COOKIE))
        return redirect(self.root + "/login", cookies)

    def cookie(self, name: str, value: str, secure: bool, extra: str = "") -> tuple[str, str]:
        flags = "HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")
        return "Set-Cookie", f"{name}={value}; {flags}; Path={self.root or '/'}{extra}"

    def browser_id(self, cookies: str) -> str | None:
        if not cookies:
            return None
        try:
            cookie = SimpleCookie(cookies).get(RUN_COOKIE)
        except CookieError:
            return None
        if cookie:
            with self.jobs_lock:
                if any(job.browser == cookie.value for job in self.jobs.values()):
                    return cookie.value
        return None

    def handle_get(self, path: str, cookies: str = "") -> Response:
        path = self.local_path(path)
        if path == "/health":
            return Response(200, b'{"status": "ok"}', content_type="application/json")
        if path == "/login":
            return login_page(root=self.root) if self.token else redirect(self.root + "/")
        if path == "/":
            return (
                self.index_page()
                if len(self.specs) > 1
                else self.form_page(next(iter(self.specs.values())), browser=self.browser_id(cookies))
            )
        if path.startswith("/run/") and path[5:] in self.specs:
            return self.form_page(self.specs[path[5:]], browser=self.browser_id(cookies))
        if path.startswith("/download/"):
            return self.download(path[10:])
        if path.startswith("/jobs/"):
            return self.job_page(path[6:], self.browser_id(cookies))
        if path == "/favicon.ico":
            return Response(204, b"")
        return not_found(self.root)

    def body_limit(self, path: str) -> int:
        return MAX_LOGIN_BYTES if self.local_path(path) == "/login" else self.max_body

    def too_large(self, path: str) -> Response:
        limit = self.body_limit(path) / MEGABYTE
        return message_page(413, "Too large", f"Requests here are limited to {limit:g} MB.")

    def open_form(self, content_type: str) -> PostedForm:
        return PostedForm(content_type, self.upload_dir)

    def handle_post(
        self, path: str, content_type: str, body: bytes, secure: bool = False, cookies: str = ""
    ) -> Response:
        form = self.open_form(content_type)
        form.feed(body)
        return self.submit(path, form, secure, cookies)

    def submit(self, path: str, form: PostedForm, secure: bool = False, cookies: str = "") -> Response:
        path = self.local_path(path)
        job: Job | None = None
        try:
            fields, files = form.finish()
            if path == "/login" and self.token:
                return self.log_in(fields, secure)
            if path == "/logout" and self.token:
                return self.log_out(secure)
            spec = self.specs.get(path.removeprefix("/run/")) if path.startswith("/run/") else None
            if spec is None:
                return not_found(self.root)
            browser = self.browser_id(cookies)
            values, errors = read_inputs(spec, fields, files, self.server_paths)
            if errors:
                return self.form_page(spec, FormState(fields, errors, submitted=True), browser=browser)
            try:
                job = self.start_job(Job(spec, fields, values, form.folder, browser or secrets.token_urlsafe(24)))
            except TooManyRuns:
                message = "The server is busy. Try again in a moment."
                if files:
                    message += " Choose your files again before retrying."
                response = self.form_page(spec, FormState(fields, submitted=True), notice=message, browser=browser)
                response.status = 503
                response.headers += (("Retry-After", "1"),)
                return response
        except FormError as error:
            return message_page(400, "Bad request", str(error))
        finally:
            if job is None:
                form.folder.holders = 1
                form.discard()

        job.finished.wait(self.wait_seconds)
        headers = () if browser else (self.cookie(RUN_COOKIE, job.browser, secure),)
        return redirect(f"{self.root}/jobs/{job.token}", headers)

    def start_job(self, job: Job) -> Job:
        self.runner.start(job.run)
        with self.jobs_lock:
            self.jobs[job.token] = job
            finished = [old for old in self.jobs.values() if old.finished.is_set() and old is not job]
            dropped = finished[: max(0, len(self.jobs) - MAX_JOBS)]
            for old in dropped:
                del self.jobs[old.token]
                for token in old.downloads:
                    self.downloads.pop(token, None)
        for old in dropped:
            old.folder.release()
        return job

    def job_page(self, token: str, browser: str | None = None) -> Response:
        job = self.jobs.get(token)
        if job is None:
            return not_found(self.root)
        return self.finished_page(job, browser) if job.finished.is_set() else self.running_page(job)

    def finished_page(self, job: Job, browser: str | None = None) -> Response:
        with self.jobs_lock:
            if job.result_html is None:
                job.result_html = self.render_result(job)
        return self.form_page(job.spec, FormState(job.fields, submitted=True), job.result_html, browser=browser)

    def render_result(self, job: Job) -> str:
        run = job.run
        if run.state == "done":
            return self.shown_result(job, run.result, self.commands_html(job.spec, job.values))
        partial = self.shown_result(job, list(run.items)) if run.items else ""
        return partial + error_box(run.error or "", autofocus=True)

    def shown_result(self, job: Job, result: Any, commands_html: str = "") -> str:
        try:
            return self.result_box(job, result, commands_html)
        except Exception as error:
            return error_box(f"The result can't be shown: {error}.", autofocus=True)

    def result_box(self, job: Job, result: Any, commands_html: str = "") -> str:
        parts = result_parts(result, lambda file, name: self.offer_file(job, file, name))
        return f'<section class="card result" tabindex="-1" autofocus><h2>Result</h2>{parts}{commands_html}</section>'

    def offer_file(self, job: Job, result: Path | bytes | io.BytesIO, name: str | None) -> tuple[str, str]:
        if isinstance(result, Path):
            name = result.name if name is None else download_name(name, result.suffix)
        else:
            contents = bytes(buffer_contents(result))
            suffix = guess_suffix(contents)
            result = job.folder.save("result" + suffix if name is None else download_name(name, suffix), contents)
            name = result.name
        token = secrets.token_urlsafe(16)
        self.downloads[token] = result, name
        job.downloads.append(token)
        return f"{self.root}/download/{token}", name

    def commands_html(self, spec: FunctionSpec, values: dict[str, Any]) -> str:
        if any(holds_file(param, values.get(param.name)) or param.has_secret for param in spec.params):
            return ""
        powershell = uses_powershell()
        shell = " (PowerShell)" if powershell else ""
        parts = []
        if self.command and "cli" in spec.interfaces:
            line = cli_command(self.command, spec, values, len(self.specs) > 1, powershell)
            if line:
                parts.append(f'<p>Command line{shell}</p><pre dir="ltr">{escape(line)}</pre>')
        if self.api_url and "api" in spec.interfaces:
            line = curl_command(self.api_url, spec, values, self.token_env, powershell)
            parts.append(f'<p>REST API{shell}</p><pre dir="ltr">{escape(line)}</pre>')
        if not parts:
            return ""
        return f'<div class="commands"><h3>Run it again</h3>{"".join(parts)}</div>'

    def recent_runs(self, browser: str | None) -> str:
        if not browser:
            return ""
        with self.jobs_lock:
            recent = [job for job in reversed(self.jobs.values()) if job.browser == browser][:5]
        if not recent:
            return ""
        items = []
        for job in recent:
            status = {"done": "Succeeded", "running": "Running"}.get(job.run.state, "Failed")
            name = escape(title_case(job.spec.name))
            items.append(
                f'<li><a href="{escape(self.root)}/jobs/{job.token}">{name}</a> · {job.started_at} · {status}</li>'
            )
        return '<section class="card recent"><h2>Recent runs</h2><ol>' + "".join(items) + "</ol></section>"

    def form_page(
        self,
        spec: FunctionSpec,
        state: FormState | None = None,
        result_html: str = "",
        *,
        browser: str | None = None,
        notice: str = "",
    ) -> Response:
        back = back_header(self.root) if len(self.specs) > 1 else ""
        description = (
            f'<p class="description" dir="auto">{linked_text(spec.description)}</p>' if spec.description else ""
        )
        alert = f'<p class="field-error" role="alert">{escape(notice)}</p>' if notice else ""
        examples = (
            f'<section class="examples"><h2>Examples</h2><pre dir="ltr">{escape(spec.examples)}</pre></section>'
            if spec.examples
            else ""
        )
        body = (
            f'{back}<h1 dir="auto">{escape(title_case(spec.name))}</h1>{description}'
            f'<form class="card" method="post" action="{escape(self.root)}/run/{quote(spec.name)}"'
            f' enctype="multipart/form-data" data-max-bytes="{self.max_body}"'
            f' data-max-mb="{self.max_body / MEGABYTE:g}">'
            f"{render_inputs(spec, state or FormState())}{alert}"
            '<button type="submit" data-busy="Running...">Run</button>'
            '<span class="upload-status" role="status"></span>'
            f'<a class="clear-form" href="{escape(self.root)}/run/{quote(spec.name)}">Clear form</a></form>'
            f"{examples}{result_html}{self.recent_runs(browser)}<script>{PAGE_SCRIPT}</script>"
        )
        response = self.page(self.tab_title(title_case(spec.name)), body)
        if browser:
            response.headers += (("Cache-Control", "private, no-store"),)
        return response

    def tab_title(self, name: str) -> str:
        return self.title if name == self.title else f"{name} - {self.title}"

    def page(self, title: str, body: str, head: str = "") -> Response:
        footer = ""
        if self.token:
            action = f"{escape(self.root)}/logout"
            footer = f'<form method="post" action="{action}"><button type="submit">Log out</button></form>'
        if self.api_url:
            docs = f"{escape(self.root)}/api/docs"
            footer += f'<a class="api-docs" href="{docs}">REST API docs</a>'
        return page(title, body, head=head, footer=footer)

    def running_page(self, job: Job) -> Response:
        run = job.run
        elapsed = f"{run.elapsed:.0f} seconds so far."
        bar, status = "<progress></progress>", "Working on it."
        if run.progress is not None:
            done, total, message = run.progress
            bar = f'<progress value="{done:g}" max="{total:g}"></progress>' if total else bar
            status = progress_text(done, total, message)
        back = back_header(self.root) if len(self.specs) > 1 else ""
        name = title_case(job.spec.name)
        limits = [limit for limit in (job.spec.timeout, self.runner.timeout) if limit]
        stops = f'<p class="help">Stops after {min(limits):g} seconds.</p>' if limits else ""
        body = (
            f'{back}<h1 dir="auto">{escape(name)}</h1>'
            f'<section class="card result running" data-live><h2>Running</h2>{bar}'
            f'<p class="status" role="status" dir="auto">{escape(status)}</p>{live_items(run.items)}{stops}'
            f'<p class="help elapsed">{elapsed} This page updates by itself.</p></section>'
            f"<script>{PAGE_SCRIPT}</script>"
        )
        refresh = f'<noscript><meta http-equiv="refresh" content="{REFRESH_SECONDS}"></noscript>'
        return self.page(self.tab_title(name), body, head=refresh)

    def index_page(self) -> Response:
        links = "".join(
            f'<a href="{escape(self.root)}/run/{quote(spec.name)}">'
            f'{escape(title_case(spec.name))}<span dir="auto">{escape(spec.summary)}</span></a>'
            for spec in self.specs.values()
        )
        intro = f'<p class="description" dir="auto">{linked_text(self.description)}</p>' if self.description else ""
        body = (
            f'<h1 dir="auto">{escape(self.title)}</h1>{intro}'
            f'<nav class="card functions" aria-label="Functions">{links}</nav>'
        )
        return self.page(self.title, body)

    def download(self, token: str) -> Response:
        download = self.downloads.get(token)
        if download is None or not download[0].is_file():
            return not_found(self.root)
        file, name = download
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        disposition = f"attachment; filename*=UTF-8''{quote(name)}"
        return Response(200, b"", content_type, (("Content-Disposition", disposition),), file)


def holds_file(param: Param, value: Any) -> bool:
    if value is None:
        return False
    if param.takes_files:
        return bool(value)
    if param.kind in ("model", "tuple"):
        return any(holds_file(field, field.value_in(value)) for field in param.fields)
    return False


def live_items(items: list[Any]) -> str:
    if not items:
        return '<div class="items"></div>'
    earlier = len(items) - MAX_LIVE_ITEMS
    note = f'<p class="help" dir="auto">{earlier} earlier items are not shown yet.</p>' if earlier > 0 else ""
    lines = "\n".join(live_line(item) for item in items[-MAX_LIVE_ITEMS:])
    return f'<div class="items">{note}<pre dir="auto">{escape(lines)}</pre></div>'


def live_line(item: Any) -> str:
    try:
        return to_line(item)
    except ValueError as error:
        return f"({error})"


def page(title: str, body: str, status: int = 200, head: str = "", footer: str = "") -> Response:
    html = PAGE.safe_substitute(title=escape(title), body=body, head=head, footer=footer)
    return Response(status, html.encode("utf-8", "replace"))


def message_page(status: int, title: str, message: str) -> Response:
    return page(title, f'<h1 dir="auto">{escape(title)}</h1><p>{escape(message)}</p>', status=status)


def back_header(root: str) -> str:
    return f'<header><a href="{escape(root)}/">&larr; All functions</a></header>'


def login_page(error: str = "", status: int = 200, root: str = "") -> Response:
    error_html = f'<p class="field-error" dir="auto" id="token-error">{escape(error)}</p>' if error else ""
    accessibility = ' aria-describedby="token-error" aria-invalid="true"' if error else ""
    body = (
        '<h1 dir="auto">Log in</h1><p>This server asks for a token before it runs anything.</p>'
        f'<form class="card" method="post" action="{escape(root)}/login">'
        '<div class="field"><label dir="auto" for="token">Token</label>'
        f'<input dir="auto" type="password" id="token" name="token"{accessibility}'
        ' autocomplete="current-password" required autofocus>'
        f'{error_html}</div><button type="submit">Log in</button></form>'
    )
    return page("Log in", body, status=status)


def session_value(token: str) -> str:
    return hmac.new(token.encode(), b"anyface web session", hashlib.sha256).hexdigest()


def redirect(location: str, headers: tuple[tuple[str, str], ...] = ()) -> Response:
    return Response(303, b"", headers=(("Location", location), *headers))


def body_length(header_value: str | None) -> int | None:
    text = header_value or "0"
    return int(text) if text.isascii() and text.isdigit() and len(text) < 20 else None


def clean_path(path: str) -> str:
    return unquote(path.split("?")[0])


def not_found(root: str = "") -> Response:
    return page(
        "Not found", f'<h1 dir="auto">Not found</h1><p><a href="{escape(root)}/">Back to the start</a></p>', status=404
    )


class FormServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"
    daemon_threads = True
    request_queue_size = 128


def make_handler(app: WebApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        timeout = SOCKET_TIMEOUT_SECONDS

        def version_string(self) -> str:
            return "anyface"

        def do_GET(self) -> None:
            headers = self.header_map()
            self.reply(
                app.guard("GET", self.path, headers)
                or asked_part(app.handle_get(self.path, self.headers.get("Cookie", "")), headers)
            )

        def do_HEAD(self) -> None:
            refused = app.guard("GET", self.path, self.header_map())
            self.reply(
                refused or asked_part(app.handle_get(self.path, self.headers.get("Cookie", "")), {}), with_body=False
            )

        def do_POST(self) -> None:
            refused = app.guard("POST", self.path, self.header_map())
            response = refused or self.read_and_submit()
            self.reply(response)
            if refused is not None or response.status in UNREAD_STATUSES:
                self.discard_rest()

        def do_PUT(self) -> None:
            self.method_not_allowed()

        def do_DELETE(self) -> None:
            self.method_not_allowed()

        def do_PATCH(self) -> None:
            self.method_not_allowed()

        def do_OPTIONS(self) -> None:
            self.method_not_allowed()

        def method_not_allowed(self) -> None:
            refused = app.guard(self.command, self.path, self.header_map())
            self.reply(
                refused
                or replace(
                    message_page(405, "Method not allowed", "This page only answers GET, HEAD and POST."),
                    headers=(("Allow", "GET, HEAD, POST"),),
                )
            )
            self.discard_rest()

        def discard_rest(self) -> None:
            self.close_connection = True
            deadline = time.monotonic() + DISCARD_SECONDS
            with contextlib.suppress(OSError):
                self.connection.shutdown(socket.SHUT_WR)
                self.connection.settimeout(SILENCE_SECONDS)
                while time.monotonic() < deadline and self.connection.recv(CHUNK_BYTES):
                    pass

        def header_map(self) -> Mapping[str, str]:
            return self.headers  # type: ignore[return-value]

        def read_and_submit(self) -> Response:
            remaining = body_length(self.headers.get("Content-Length"))
            if remaining is None or self.headers.get("Transfer-Encoding"):
                return message_page(411, "Length required", "The request needs a valid Content-Length.")
            if remaining > app.body_limit(self.path):
                return app.too_large(self.path)
            form = app.open_form(self.headers.get("Content-Type", ""))
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, CHUNK_BYTES))
                if not chunk:
                    form.discard()
                    return message_page(400, "Bad request", "The request ended too early.")
                remaining -= len(chunk)
                form.feed(chunk)
            return app.submit(self.path, form, is_https(self.headers.get("Origin")), self.headers.get("Cookie", ""))

        def reply(self, response: Response, with_body: bool = True) -> None:
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(response.length))
            for key, value in SECURITY_HEADERS + response.headers:
                self.send_header(key, value)
            self.end_headers()
            if not with_body:
                return
            for chunk in response.chunks():
                self.wfile.write(chunk)

        def handle(self) -> None:
            try:
                super().handle()
            except (ConnectionError, TimeoutError):
                self.close_connection = True

    return Handler


def app_from(
    specs: list[FunctionSpec], title: str, options: ServerOptions, runner: Runner, api_url: str | None = None
) -> WebApp:
    return WebApp(
        specs,
        title,
        bind_host=options.host,
        token=options.token,
        command=options.command,
        api_url=api_url,
        token_env=options.token_env,
        root_path=options.root_path,
        runner=runner,
        max_body=options.max_body,
        allowed_hosts=options.allowed_hosts,
        allow_server_paths=options.allow_server_paths,
        description=options.description,
    )


def serve_web(specs: list[FunctionSpec], title: str, options: ServerOptions) -> None:
    app = app_from(specs, title, options, Runner(options.timeout, options.max_runs))
    try:
        server = FormServer((options.host, options.port), make_handler(app))
    except OSError as error:
        app.close()
        raise SystemExit(port_message(options.port, error)) from None

    warn_if_public(options.host, "web form", protected=options.token is not None)
    port = server.server_address[1]
    print(
        f"anyface: web form running at {local_url(options.host, port)}"
        f"{other_devices_note(options.host, port)}  (Ctrl+C to stop)"
        f"{proxy_note(app.root)}",
        flush=True,
    )
    if options.open:
        from anyface.browser import open_browser

        open_browser(local_url(options.host, port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()


def start_web(specs: list[FunctionSpec], title: str, options: ServerOptions) -> RunningServer:
    app = app_from(specs, title, options, Runner(options.timeout, options.max_runs))
    try:
        server = FormServer((options.host, options.port), make_handler(app))
    except OSError as error:
        app.close()
        raise port_error(options.port, error) from None

    warn_if_public(options.host, "web form", protected=options.token is not None)
    url = local_url(options.host, server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
    thread.start()
    print(f"anyface: web form running at {url}{other_devices_note(options.host, server.server_address[1])}")

    def stop() -> None:
        server.shutdown()
        server.server_close()
        thread.join()
        app.close()

    return RunningServer(url, stop)
