import re
import socket
import threading
import time
from contextlib import closing
from pathlib import Path
from typing import Annotated

import pytest
from web_helpers import post_form

from anyface import App, Input, Progress
from anyface.execution import Runner
from anyface.results import error_box
from anyface.web import MAX_JOBS, WebApp

FORM = "application/x-www-form-urlencoded"
LOCAL = {"Host": "localhost"}


def web_app(func, **options) -> WebApp:
    app = App()
    app(func)
    return WebApp(list(app.specs.values()), "Tool", **options)


def upload(name: str, content: bytes, field: str = "file") -> tuple[str, bytes]:
    head = f'--b\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n\r\n'
    return "multipart/form-data; boundary=b", head.encode() + content + b"\r\n--b--\r\n"


def files_in(folder: Path) -> list[Path]:
    return [path for path in folder.rglob("*") if path.is_file()]


def raw_request(url: str, data: bytes) -> bytes:
    host, port = url.removeprefix("http://").split(":")
    with socket.create_connection((host, int(port)), timeout=5) as connection:
        connection.sendall(data)
        answer = b""
        while chunk := connection.recv(65536):
            answer += chunk
    return answer


@pytest.fixture
def server():
    app = App()

    @app
    def double(number: int = 1) -> int:
        return number * 2

    with app.serve(web=True, port=0, max_upload_mb=0.001) as running:
        yield running.url


@pytest.mark.parametrize(
    ("headers", "status"),
    [
        (b"Host: localhost\r\nContent-Length: -1", 411),
        (b"Host: localhost\r\nContent-Length: ten", 411),
        (b"Host: localhost\r\nTransfer-Encoding: chunked", 411),
        (b"Host: localhost\r\nContent-Length: 5000", 413),
        (b"Host: evil.example\r\nContent-Length: 0", 400),
        (b"Host: [::1\r\nContent-Length: 0", 400),
        (b"Host: localhost\r\nOrigin: http://evil.example\r\nContent-Length: 0", 403),
        (b"Host: localhost\r\nSec-Fetch-Site: cross-site\r\nContent-Length: 0", 403),
    ],
)
def test_the_web_server_answers_odd_requests_with_an_error(server, headers, status):
    answer = raw_request(server, b"POST /run/double HTTP/1.1\r\n" + headers + b"\r\n\r\n")
    assert answer.startswith(f"HTTP/1.0 {status} ".encode())
    assert b"Server: anyface\r\n" in answer and b"Python" not in answer


@pytest.mark.parametrize("method", [b"PUT", b"DELETE", b"PATCH", b"OPTIONS"])
def test_the_web_server_answers_other_methods_with_405(server, method):
    answer = raw_request(server, method + b" / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n")
    assert answer.startswith(b"HTTP/1.0 405 ")
    assert b"Allow: GET, HEAD, POST\r\n" in answer
    assert b"X-Content-Type-Options: nosniff\r\n" in answer
    assert b"Method not allowed" in answer and b"Python" not in answer
    assert raw_request(server, b"GET /health HTTP/1.1\r\nHost: localhost\r\n\r\n").startswith(b"HTTP/1.0 200 ")


def test_the_web_server_runs_a_form_and_answers_head_without_a_body(server):
    body = b"number=21"
    head = (
        f"POST /run/double HTTP/1.1\r\nHost: localhost\r\nContent-Type: {FORM}\r\nContent-Length: {len(body)}\r\n\r\n"
    )
    posted = raw_request(server, head.encode() + body)
    assert posted.startswith(b"HTTP/1.0 303 ")
    path = re.search(rb"Location: (/jobs/[^\r]+)", posted)[1]
    assert b'<pre dir="auto">42</pre>' in raw_request(server, b"GET " + path + b" HTTP/1.1\r\nHost: localhost\r\n\r\n")
    answer = raw_request(server, b"HEAD /health HTTP/1.1\r\nHost: localhost\r\n\r\n")
    assert b"Content-Length: 16" in answer and answer.endswith(b"\r\n\r\n")


def test_uploads_and_results_are_deleted_with_their_run():
    def copy(file: Path) -> bytes:
        return file.read_bytes()

    with closing(web_app(copy)) as web:
        for index in range(MAX_JOBS + 5):
            page = post_form(web, "/run/copy", *upload("a.txt", str(index).encode())).body
            assert b"Download result.bin" in page or b"/download/" in page
        for _ in range(100):
            if len(files_in(web.upload_dir)) == 2 * MAX_JOBS:
                break
            time.sleep(0.02)
        assert len(web.jobs) == len(web.downloads) == MAX_JOBS
        assert len(files_in(web.upload_dir)) == 2 * MAX_JOBS


def test_a_refused_form_leaves_no_upload_behind():
    def read(file: Path, count: int) -> str:
        return file.name

    with closing(web_app(read)) as web:
        page = post_form(web, "/run/read", *upload("a.txt", b"hi")).body
        assert b"This field is required." in page and files_in(web.upload_dir) == []
        cut_short = upload("a.txt", b"hi")[1][:-4]
        assert web.handle_post("/run/read", "multipart/form-data; boundary=b", cut_short).status == 400
        assert web.handle_post("/run/read", "multipart/form-data", b"").status == 400
        assert files_in(web.upload_dir) == []


@pytest.mark.parametrize("name", ["../../etc/passwd", "..\\..\\boot.ini", "/abs/path", "con.txt", "a\x00b", "..."])
def test_upload_names_cannot_leave_the_folder(name):
    def where(file: Path) -> str:
        seen.append(file)
        return "ok"

    seen: list[Path] = []
    with closing(web_app(where)) as web:
        assert post_form(web, "/run/where", *upload(name, b"x")).status == 200
        assert seen[0].resolve().is_relative_to(web.upload_dir.resolve())


def test_live_page_lists_the_latest_items_of_a_running_generator():
    release = threading.Event()

    def count():
        yield from range(60)
        release.wait(10)
        yield "last"

    with closing(web_app(count)) as web:
        web.wait_seconds = 0.2
        address = dict(web.handle_post("/run/count", FORM, b"").headers)["Location"]
        page = web.handle_get(address).body.decode()
        assert "data-live><h2>Running</h2>" in page and "10 earlier items are not shown yet." in page
        assert re.search(r'<pre dir="(?:auto|ltr)">10\n11\n.*\n59</pre>', page, re.DOTALL)
        release.set()
        assert web.jobs[address.rpartition("/")[2]].finished.wait(5)
        page = web.handle_get(address).body.decode()
        assert "<h2>Running</h2>" not in page and "last" in page


@pytest.mark.parametrize(
    ("function_limit", "server_limit", "shown"),
    [
        (10, None, "Stops after 10 seconds."),
        (None, 20, "Stops after 20 seconds."),
        (30, 20, "Stops after 20 seconds."),
        (None, None, None),
    ],
)
def test_running_page_says_how_long_a_function_may_run(function_limit, server_limit, shown):
    release = threading.Event()

    def wait():
        release.wait(10)

    app = App()
    app(wait, timeout=function_limit)
    with closing(WebApp(list(app.specs.values()), "Tool", runner=Runner(timeout=server_limit))) as web:
        web.wait_seconds = 0.2
        address = dict(web.handle_post("/run/wait", FORM, b"").headers)["Location"]
        page = web.handle_get(address).body.decode()
        assert (shown in page) if shown else ("Stops after" not in page)
        release.set()


def test_a_busy_or_slow_server_says_so():
    release = threading.Event()

    def wait():
        release.wait(10)

    with closing(web_app(wait, runner=Runner(timeout=0.1, max_runs=1))) as web:
        assert "took longer than 0.1 seconds" in post_form(web, "/run/wait", FORM, b"").body.decode()
        assert web.handle_post("/run/wait", FORM, b"").status == 503
        release.set()


def test_busy_form_keeps_text_but_not_secrets_or_files():
    release = threading.Event()

    def save(file: bytes, title: str, key: Annotated[str, Input(secret=True)]):
        release.wait(10)

    kind, body = upload("note.txt", b"contents")
    fields = (
        b'--b\r\nContent-Disposition: form-data; name="title"\r\n\r\nA & B\r\n'
        b'--b\r\nContent-Disposition: form-data; name="key"\r\n\r\nprivate-key\r\n'
    )
    with closing(web_app(save, runner=Runner(max_runs=1))) as web:
        web.wait_seconds = 0
        try:
            assert web.handle_post("/run/save", kind, fields + body).status == 303
            response = web.handle_post("/run/save", kind, fields + body)
            page = response.body.decode()
            assert response.status == 503 and dict(response.headers)["Retry-After"] == "1"
            assert 'value="A &amp; B"' in page and "private-key" not in page
            assert "Choose your files again" in page and "note.txt" not in page
            assert page.index("server is busy") < page.index('type="submit"')
        finally:
            release.set()


def test_login_cookie_is_secure_over_https_and_logout_clears_it():
    def ping():
        pass

    with closing(web_app(ping, token="t" * 20, root_path="/tools")) as web:
        plain = dict(web.handle_post("/login", FORM, b"token=" + b"t" * 20).headers)["Set-Cookie"]
        secure = dict(web.handle_post("/login", FORM, b"token=" + b"t" * 20, secure=True).headers)["Set-Cookie"]
        assert "Secure" not in plain and "; Secure;" in secure
        assert "HttpOnly; SameSite=Strict" in secure and "Path=/tools" in secure
        assert web.guard("GET", "/", {**LOCAL, "Cookie": secure.partition(";")[0]}) is None
        assert 'action="/tools/logout"' in web.handle_get("/").body.decode()
        cleared = [value for name, value in web.handle_post("/logout", FORM, b"").headers if name == "Set-Cookie"]
        assert [value.partition("=")[0] for value in cleared] == ["anyface_runs", "anyface_session"]
        assert all("Max-Age=0" in value and "Path=/tools" in value for value in cleared)
        assert web.guard("GET", "/", {**LOCAL, "Cookie": "anyface_session=\udcff"}).status == 303


def test_a_public_server_checks_named_hosts_and_never_opens_its_own_files(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("secret")

    def read(files: dict[str, Path]) -> str:
        return files["a"].read_text()

    body = f"files=a%3D{secret}".encode()
    with closing(web_app(read, bind_host="0.0.0.0", allowed_hosts=["tools.example"])) as web:
        assert web.guard("GET", "/", {"Host": "tools.example"}) is None
        assert web.guard("GET", "/", {"Host": "other.example"}).status == 400
        assert "open its own files by path" in post_form(web, "/run/read", FORM, body).body.decode()
    with closing(web_app(read)) as web:
        assert '<pre dir="auto">secret</pre>' in post_form(web, "/run/read", FORM, body).body.decode()


def test_input_details_shape_the_control_and_secrets_never_come_back():
    def publish(
        notes: Annotated[str, Input(label="Release notes", placeholder="What changed?", multiline=True)],
        key: Annotated[str, Input(secret=True)] = "default-key",
    ) -> int:
        return len(key)

    with closing(web_app(publish, command=["python", "app.py"])) as web:
        form = web.handle_get("/").body.decode()
        assert '<label dir="auto" for="notes">Release notes' in form
        assert '<textarea dir="auto" id="notes" name="notes" autofocus placeholder="What changed?" required>' in form
        assert '<input dir="auto" type="password" id="key" name="key"' in form and "default-key" not in form
        page = post_form(web, "/run/publish", FORM, b"notes=hi&key=hunter2").body.decode()
        assert '<pre dir="auto">7</pre>' in page and "hunter2" not in page and "Run it again" not in page
        assert '<section class="card result" tabindex="-1" autofocus>' in page
        assert 'name="notes" autofocus' not in page


def test_rejected_form_keeps_the_original_default_without_exposing_secrets():
    def publish(number: int, title: str = 'A & "B"', key: Annotated[str, Input(secret=True)] = "private"):
        return title

    with closing(web_app(publish)) as web:
        page = post_form(web, "/run/publish", FORM, b"number=bad&title=edited&key=hidden-key").body.decode()

    assert 'value="edited"' in page
    assert 'data-default="A &amp; &quot;B&quot;"' in page
    assert 'aria-label="Reset Title to default"' in page
    assert "private" not in page and "hidden-key" not in page


def test_a_rejected_submission_keeps_focus_on_the_first_invalid_field():
    def double(number: int) -> int:
        return number * 2

    with closing(web_app(double)) as web:
        page = post_form(web, "/run/double", FORM, b"number=not-a-number").body.decode()

    number_input = re.search(r'<input\b[^>]*id="number"[^>]*>', page)
    assert number_input is not None
    assert 'aria-invalid="true"' in number_input.group()
    assert "autofocus" in number_input.group()
    assert '<section class="card result"' not in page


def test_a_failed_run_focuses_the_error():
    def fail() -> None:
        raise ValueError("The run failed.")

    with closing(web_app(fail)) as web:
        page = post_form(web, "/run/fail", FORM, b"").body.decode()

    assert '<section class="card result error" tabindex="-1" autofocus>' in page
    assert "The run failed." in page


def test_progress_text_is_escaped_on_the_live_page():
    release = threading.Event()

    def crunch(progress: Progress):
        progress(1, 2, "<script>alert(1)</script>")
        release.wait(10)

    with closing(web_app(crunch)) as web:
        web.wait_seconds = 0.2
        address = dict(web.handle_post("/run/crunch", FORM, b"").headers)["Location"]
        assert "<script>alert(1)" not in web.handle_get(address).body.decode()
        release.set()


def test_error_box_includes_the_copy_button_and_full_message():
    message = "The request failed: <invalid value>\nPlease try again."
    html = error_box(message)

    assert '<section class="card result error"><h2>Error</h2><div class="output">' in html
    assert '<pre dir="auto">The request failed: &lt;invalid value&gt;\nPlease try again.</pre>' in html
    assert '<button type="button" class="copy" hidden>Copy</button>' in html
    assert '<span class="copy-status sr-only" role="status"></span>' in html


def test_table_cells_preserve_line_breaks():
    def notes() -> list[dict[str, str]]:
        return [{"name": "Ana", "address": "Main Street 1\nOslo"}]

    with closing(web_app(notes)) as web:
        page = post_form(web, "/run/notes", FORM, b"").body.decode()
        assert "td { white-space: pre-line; }" in page
        assert "Main Street 1\nOslo" in page


@pytest.mark.parametrize("root", ["", "/tools"])
def test_refreshing_a_quick_result_does_not_repeat_the_run(root):
    calls = []

    def save(number: int) -> int:
        calls.append(number)
        return number

    with closing(web_app(save, root_path=root)) as web:
        path = f"{root}/run/save"
        rejected = web.handle_post(path, FORM, b"number=oops")
        assert rejected.status == 200 and b'value="oops"' in rejected.body
        response = web.handle_post(path, FORM, b"number=42")
        assert response.status == 303
        address = dict(response.headers)["Location"]
        assert address.startswith(f"{root}/jobs/")
        result = web.handle_get(address)
        assert b'<pre dir="auto">42</pre>' in result.body
        assert web.handle_get(address).body == result.body
        assert calls == [42]


def test_recent_runs_belong_to_the_viewer_and_keep_secrets_out_of_links():
    def publish(key: Annotated[str, Input(secret=True)]):
        if key == "fail":
            raise ValueError("private failure")

    with closing(web_app(publish, root_path="/tools")) as web:
        path = "/tools/run/publish"
        empty = web.handle_get(path)
        assert b"Recent runs" not in empty.body and "Set-Cookie" not in dict(empty.headers)
        assert "Set-Cookie" not in dict(web.handle_post(path, FORM, b"").headers)
        first = dict(web.handle_post(path, FORM, b"key=private-key", secure=True).headers)
        cookie = first["Set-Cookie"]
        assert "HttpOnly; SameSite=Strict; Secure; Path=/tools" in cookie
        owner = cookie.partition(";")[0]
        other = dict(web.handle_post(path, FORM, b"key=fail").headers)
        assert "Secure" not in other["Set-Cookie"]
        viewer = other["Set-Cookie"].partition(";")[0]
        address = first["Location"]
        page = web.handle_get("/tools/", owner).body.decode()
        assert f'href="{address}"' in page and address.startswith("/tools/jobs/")
        assert "Publish" in page and "Succeeded" in page and "UTC" in page
        assert "private-key" not in page and owner.split("=")[1] not in page + address
        assert other["Location"] not in page
        assert b"Recent runs" not in web.handle_get(address).body
        shared = web.handle_get(address, viewer).body.decode().split("<h2>Recent runs</h2>")[1]
        assert other["Location"] in shared and address not in shared
        assert "Failed" in shared and "private failure" not in shared


def test_recent_runs_are_newest_first_and_disappear_when_evicted(monkeypatch):
    def ping():
        pass

    monkeypatch.setattr("anyface.web.MAX_JOBS", 6)
    with closing(web_app(ping)) as web:
        first = dict(web.handle_post("/run/ping", FORM, b"").headers)
        owner = first["Set-Cookie"].partition(";")[0]
        links = [first["Location"]]
        for _ in range(5):
            answer = dict(web.handle_post("/run/ping", FORM, b"", cookies=owner).headers)
            assert "Set-Cookie" not in answer
            links.append(answer["Location"])
        page = web.handle_get("/", owner).body.decode()
        assert re.findall(r'href="(/jobs/[^"]+)"', page) == links[:0:-1]
        for _ in range(6):
            web.handle_post("/run/ping", FORM, b"")
        assert b"Recent runs" not in web.handle_get("/", owner).body
        assert web.handle_get(links[-1]).status == 404


def test_many_people_can_use_the_web_form_at_once():
    import concurrent.futures

    release = threading.Event()

    def quick(tag: str = "") -> str:
        return f"quick:{tag}"

    def slow(tag: str = "") -> str:
        release.wait(5)
        return f"slow:{tag}"

    def copy(file: Path) -> bytes:
        return file.read_bytes()

    app = App()
    app(quick)
    app(slow)
    app(copy)

    def post(path: str, body: bytes, content_type: str = FORM) -> bytes:
        request = (
            f"POST {path} HTTP/1.1\r\nHost: localhost\r\nContent-Type: {content_type}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n"
        ).encode() + body
        answer = raw_request(url, request)
        deadline = time.monotonic() + 30
        page = path
        while time.monotonic() < deadline:
            place = re.search(rb"\r\nLocation: ([^\r]+)", answer)
            if not place and b"<h2>Running</h2>" not in answer:
                break
            page = place[1].decode() if place else page
            answer = raw_request(url, f"GET {page} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
        return answer

    def run_one(index: int):
        tag = f"u{index:02d}"
        kind = index % 4
        if kind == 0:
            answer = post("/run/quick", f"tag={tag}".encode())
            assert f"quick:{tag}".encode() in answer
            assert all(f"quick:u{j:02d}".encode() not in answer for j in range(50) if j != index)
        elif kind == 1:
            answer = post("/run/slow", f"tag={tag}".encode())
            assert f"slow:{tag}".encode() in answer
            assert all(f"slow:u{j:02d}".encode() not in answer for j in range(50) if j != index)
        elif kind == 2:
            content_type, body = upload(f"{tag}.txt", tag.encode())
            answer = post("/run/copy", body, content_type)
            link = re.search(rb'href="([^"]*/download/[^"]+)"', answer)
            assert link, answer[:400]
            downloaded = raw_request(url, f"GET {link[1].decode()} HTTP/1.1\r\nHost: localhost\r\n\r\n".encode())
            assert downloaded.rsplit(b"\r\n\r\n", 1)[1] == tag.encode()
        else:
            answer = post("/run/quick", f"tag={tag}".encode())
            assert f"quick:{tag}".encode() in answer
        return index

    with app.serve(web=True, port=0, max_runs=60) as running:
        url = running.url
        with concurrent.futures.ThreadPoolExecutor(max_workers=50) as pool:
            futures = [pool.submit(run_one, i) for i in range(50)]
            release.set()
            assert sorted(f.result() for f in futures) == list(range(50))
