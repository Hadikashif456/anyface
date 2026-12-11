import asyncio
import re
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from enum import Enum
from html import unescape
from pathlib import Path
from typing import Annotated, Literal

import pytest

from anyface import App
from anyface.web import WebApp


class Case(Enum):
    upper = "upper"
    lower = "lower"


def make_app() -> App:
    app = App(title="Tools")

    @app
    def shout(
        text: Annotated[str, "What to say."],
        times: int = 1,
        exclaim: bool = False,
        case: Case = Case.upper,
    ) -> str:
        said = " ".join([getattr(text, case.value)()] * times)
        return said + "!" if exclaim else said

    @app
    def line_count(file: Path, words: list[str] | None = None, style: Literal["short", "long"] = "short") -> dict:
        lines = file.read_text().splitlines()
        return {"lines": len(lines), "words": words or [], "style": style}

    return app


def test_cli_subcommands_options_and_output(capsys, tmp_path):
    app = make_app()

    app.run(["shout", "hi", "--times", "2", "--exclaim", "--case", "lower"])
    assert capsys.readouterr().out == "hi hi!\n"

    data = tmp_path / "data.txt"
    data.write_text("a\nb\n")
    app.run(["line-count", str(data), "--words", "x", "y", "--style", "long"])
    assert '"lines": 2' in capsys.readouterr().out


def test_cli_parameter_named_command_does_not_clash_with_subcommands(capsys):
    app = make_app()

    @app
    def run_shell(command: str) -> str:
        return f"ran {command}"

    app.run(["run-shell", "ls"])
    assert capsys.readouterr().out == "ran ls\n"


def test_results_are_shown_as_json_whatever_their_shape():
    import json
    from dataclasses import dataclass

    from anyface.output import to_text

    @dataclass
    class Report:
        day: date
        case: Case
        files: tuple[Path, ...]

    def numbers():
        yield from (1, 2)

    report = Report(date(2026, 12, 8), Case.lower, (Path("a.txt"),))
    assert json.loads(to_text(report)) == {"day": "2026-12-08", "case": "lower", "files": ["a.txt"]}
    assert json.loads(to_text(numbers())) == [1, 2]


def test_cli_rejects_bad_values():
    with pytest.raises(SystemExit):
        make_app().run(["shout", "hi", "--times", "many"])


def test_web_form_runs_function_and_shows_errors():
    with closing(WebApp(list(make_app().specs.values()), "Tools")) as web:
        index = web.handle_get("/").body.decode()
        assert "/run/shout" in index and "/run/line_count" in index

        form = web.handle_get("/run/shout").body.decode()
        assert 'name="times"' in form and 'type="checkbox"' in form and "<option selected>upper</option>" in form

        result = web.handle_post("/run/shout", "application/x-www-form-urlencoded", b"text=hey&times=2&exclaim=on")
        assert "HEY HEY!" in result.body.decode()

        missing = web.handle_post("/run/shout", "application/x-www-form-urlencoded", b"text=&times=2")
        assert "This field is required." in missing.body.decode()

        spaced = web.handle_post("/run/shout", "application/x-www-form-urlencoded", b"text=+a++b+&case=lower")
        assert "<pre> a  b </pre>" in spaced.body.decode()


def test_web_form_links_description_and_error_to_controls():
    app = App()

    @app
    def submit(
        text: Annotated[str, "Required text."],
        file: Annotated[Path, "Upload a file."],
        loud: Annotated[bool, "Make it loud."] = False,
        style: Literal["short", "long"] = "short",
    ) -> None:
        pass

    with closing(WebApp(list(app.specs.values()), "Test")) as web:
        initial = web.handle_get("/run/submit").body.decode()
        response = web.handle_post("/run/submit", "application/x-www-form-urlencoded", b"text=&style=unknown")
    invalid = response.body.decode()
    assert 'name="text" aria-describedby="text-help"' in initial
    assert 'name="loud" aria-describedby="loud-help"' in initial
    assert "aria-invalid=" not in initial
    assert 'name="text" aria-describedby="text-help text-error" aria-invalid="true"' in invalid
    assert 'name="file" aria-describedby="file-help file-error" aria-invalid="true"' in invalid
    assert 'name="style" aria-describedby="style-error" aria-invalid="true"' in invalid
    assert 'id="text-help">Required text.' in invalid
    assert 'id="text-error">This field is required.' in invalid
    assert 'id="file-error"' in invalid
    assert 'id="style-error"' in invalid


def test_web_form_remembers_an_unchecked_box():
    app = App()

    @app
    def greet(loud: bool = True) -> str:
        return f"loud={loud}"

    page = WebApp(list(app.specs.values()), "Greet").handle_post("/run/greet", "application/x-www-form-urlencoded", b"")
    assert "loud=False" in page.body.decode() and " checked" not in page.body.decode()


def test_web_health_endpoint_returns_ok_with_and_without_token():
    with closing(WebApp(list(make_app().specs.values()), "Tools")) as web:
        response = web.handle_get("/health")
        assert response.status == 200
        assert response.body == b'{"status": "ok"}'
        assert response.content_type == "application/json"

    with closing(WebApp(list(make_app().specs.values()), "Tools", token=TOKEN)) as web:
        assert web.guard("GET", "/health", {"Host": "localhost:8000"}) is None
        response = web.handle_get("/health")
        assert response.status == 200
        assert response.body == b'{"status": "ok"}'


def test_rest_health_endpoint_returns_ok():
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client_no_token = TestClient(create_api(list(make_app().specs.values()), "Tools"), base_url="http://localhost")
    response = client_no_token.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    client_with_token = TestClient(
        create_api(list(make_app().specs.values()), "Tools", token=TOKEN), base_url="http://localhost"
    )
    response = client_with_token.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_web_form_accepts_file_uploads():
    web = WebApp(list(make_app().specs.values()), "Tools")
    boundary = "XyZ"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="../../notes.txt"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "one\ntwo\nthree\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="words"\r\n\r\n'
        "alpha\nbeta\r\n"
        f"--{boundary}--\r\n"
    ).encode()

    response = web.handle_post("/run/line_count", f"multipart/form-data; boundary={boundary}", body)
    page = response.body.decode()
    assert "&quot;lines&quot;: 3" in page
    assert "alpha" in page and "beta" in page

    saved = [path for path in web.upload_dir.rglob("*") if path.is_file()]
    assert [path.name for path in saved] == ["notes.txt"]
    web.close()
    assert not web.upload_dir.exists()


def test_web_form_blocks_other_sites_and_foreign_hosts():
    web = WebApp(list(make_app().specs.values()), "Tools", bind_host="127.0.0.1")

    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "http://127.0.0.1:8080"}) is None
    assert web.check_request("POST", {"Host": "localhost:8080"}) is None
    assert (
        web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "null", "Sec-Fetch-Site": "same-origin"}) is None
    )
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "https://evil.example"}).status == 403
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Origin": "null"}).status == 403
    assert web.check_request("POST", {"Host": "127.0.0.1:8080", "Sec-Fetch-Site": "cross-site"}).status == 403
    assert web.check_request("GET", {"Host": "evil.example:8080"}).status == 400


TOKEN = "correct-horse-battery-staple"


def test_web_form_with_a_token_asks_to_log_in():
    web = WebApp(list(make_app().specs.values()), "Tools", token=TOKEN)
    host = {"Host": "localhost:8000"}

    assert web.guard("GET", "/", host).headers == (("Location", "/login"),)
    assert web.guard("POST", "/run/shout", host).status == 401
    assert web.guard("GET", "/login", host) is None

    assert web.handle_post("/login", "application/x-www-form-urlencoded", b"token=guess").status == 401
    logged_in = web.handle_post("/login", "application/x-www-form-urlencoded", f"token={TOKEN}".encode())
    cookie = dict(logged_in.headers)["Set-Cookie"]
    assert logged_in.status == 303 and "HttpOnly" in cookie and "SameSite=Strict" in cookie and TOKEN not in cookie

    assert web.guard("GET", "/", {**host, "Cookie": cookie.split(";")[0]}) is None
    assert web.guard("POST", "/run/shout", {**host, "Authorization": f"Bearer {TOKEN}"}) is None


def test_rest_api_with_a_token_needs_a_bearer_header():
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client = TestClient(create_api(list(make_app().specs.values()), "Tools", token=TOKEN), base_url="http://localhost")

    assert client.post("/shout", json={"text": "hi"}).status_code == 401
    assert client.post("/shout", json={"text": "hi"}, headers={"Authorization": "Bearer nope"}).status_code == 401
    allowed = client.post("/shout", json={"text": "hi"}, headers={"Authorization": f"Bearer {TOKEN}"})
    assert allowed.json() == {"result": "HI"}
    assert "HTTPBearer" in client.get("/openapi.json").json()["components"]["securitySchemes"]


def test_short_or_missing_tokens_are_refused(monkeypatch):
    from anyface.security import read_token

    monkeypatch.setenv("ANYFACE_TOKEN", "short")
    with pytest.raises(SystemExit, match="at least 16"):
        read_token("ANYFACE_TOKEN")
    monkeypatch.delenv("ANYFACE_TOKEN")
    with pytest.raises(SystemExit, match="ANYFACE_TOKEN"):
        read_token("ANYFACE_TOKEN")


def test_rest_api_validates_and_runs():
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    client = TestClient(create_api(list(make_app().specs.values()), "Tools"), base_url="http://localhost")

    response = client.post("/shout", json={"text": "hi", "times": 3, "case": "upper"})
    assert response.json() == {"result": "HI HI HI"}
    assert client.post("/shout", json={"times": 3}).status_code == 422
    assert client.post("/shout", json={"text": "hi", "case": "sideways"}).status_code == 422
    assert client.post("/shout", json={"text": "hi"}, headers={"Host": "evil.example"}).status_code == 400
    assert client.post("/shout", content='{"text": "hi"}', headers={"Content-Type": "text/plain"}).status_code == 422


def test_web_and_api_share_one_port():
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    specs = list(make_app().specs.values())
    with closing(WebApp(specs, "Tools", token=TOKEN)) as web:
        app = create_combined_app(web, create_api(specs, "Tools", token=TOKEN))
        client = TestClient(app, base_url="http://localhost", follow_redirects=False)
        bearer = {"Authorization": f"Bearer {TOKEN}"}

        assert client.get("/").headers["location"] == "/login"
        form = client.get("/run/shout", headers=bearer)
        assert 'action="/run/shout"' in form.text and "Content-Security-Policy" in form.headers
        posted = client.post("/run/shout", data={"text": "hi", "times": "2"}, headers=bearer)
        assert "HI HI" in posted.text
        cross_site = {**bearer, "Origin": "https://evil.example"}
        assert client.post("/run/shout", data={"text": "hi"}, headers=cross_site).status_code == 403

        assert client.post("/api/shout", json={"text": "hi"}).status_code == 401
        assert client.post("/api/shout", json={"text": "hi"}, headers=bearer).json() == {"result": "HI"}
        assert client.get("/api").headers["location"] == "/api/docs"
        assert client.get("/api/").headers["location"] == "docs"
        assert client.get("/api/openapi.json").json()["paths"].keys() == {"/shout", "/line_count"}
        assert client.get("/api/shout", headers={"Host": "evil.example"}).status_code == 400
        assert client.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_mcp_server_lists_and_calls_tools():
    from anyface.mcp_server import create_mcp

    server = create_mcp(list(make_app().specs.values()), "Tools")

    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    shout = tools["shout"]
    schema = shout.input_schema if hasattr(shout, "input_schema") else shout.inputSchema  # MCP SDK 2.x vs 1.x
    assert schema["required"] == ["text"]
    assert schema["properties"]["text"]["description"] == "What to say."

    result = asyncio.run(server.call_tool("shout", {"text": "hi", "exclaim": True}))
    assert "HI!" in str(result)


@pytest.fixture
def schedule_app():
    app = App()
    schedule_zone = timezone(timedelta(hours=5, minutes=30), "Schedule Time")

    @app
    def schedule(
        day: date,
        starts_at: datetime = datetime(2026, 12, 8, 14, 30, tzinfo=schedule_zone),
        ends_at: datetime | None = datetime(2026, 12, 8, 16, 30, 15),
    ) -> dict:
        assert type(day) is date
        return {"day": day, "starts_at": starts_at, "ends_at": ends_at, "zone": starts_at.tzname()}

    return app


def test_cli_parses_dates_and_utc_timestamps(schedule_app, capsys):
    result = schedule_app.run(["2026-12-08", "--starts-at", "2026-12-08T09:00:00Z"])
    assert result["day"] == date(2026, 12, 8)
    assert result["starts_at"] == datetime(2026, 12, 8, 9, tzinfo=timezone.utc)
    assert '"starts_at": "2026-12-08T09:00:00+00:00"' in capsys.readouterr().out
    with pytest.raises(SystemExit):
        schedule_app.run(["2026-12-08", "--starts-at", "2026-12-08T25:00"])
    assert "starts_at:" in capsys.readouterr().err


def test_web_date_controls_parse_values_and_keep_timezone_default(schedule_app):
    path = "/run/schedule"
    content_type = "application/x-www-form-urlencoded"
    with closing(WebApp(list(schedule_app.specs.values()), "Schedule")) as web:
        form = web.handle_get(path).body.decode()
        assert 'type="date" id="day" name="day" value="" required' in form
        assert 'type="datetime-local" step="any" id="starts_at" name="starts_at" value=""' in form
        assert 'name="ends_at" value="2026-12-08T16:30:15"' in form

        result = web.handle_post(path, content_type, b"day=2026-12-08&starts_at=&ends_at=2026-12-08T17%3A45").body
        page = unescape(result.decode())
        assert '"day": "2026-12-08"' in page
        assert '"starts_at": "2026-12-08T14:30:00+05:30"' in page
        assert '"zone": "Schedule Time"' in page
        assert '"ends_at": "2026-12-08T17:45:00"' in page

        invalid = web.handle_post(path, content_type, b"day=2026-02-29&starts_at=2026-12-08T25:00")
        assert 'class="field-error" id="day-error">day:' in invalid.body.decode()
        assert 'class="field-error" id="starts_at-error">starts_at:' in invalid.body.decode()


def test_rest_date_schema_and_validation(schedule_app):
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    api = create_api(list(schedule_app.specs.values()), "Schedule")
    schema = api.openapi()["components"]["schemas"]["schedule_input"]
    properties = schema["properties"]
    assert properties["day"]["format"] == "date"
    assert properties["starts_at"]["format"] == "date-time"
    assert properties["starts_at"]["default"] == "2026-12-08T14:30:00+05:30"
    assert {item["type"] for item in properties["ends_at"]["anyOf"]} == {"string", "null"}
    assert properties["ends_at"]["default"] == "2026-12-08T16:30:15"

    client = TestClient(api, base_url="http://localhost")
    response = client.post("/schedule", json={"day": "2026-12-08"})
    assert response.json()["result"]["ends_at"] == "2026-12-08T16:30:15"
    response = client.post("/schedule", json={"day": "2026-12-08", "ends_at": None})
    assert response.json() == {
        "result": {
            "day": "2026-12-08",
            "starts_at": "2026-12-08T14:30:00+05:30",
            "ends_at": None,
            "zone": "Schedule Time",
        }
    }
    response = client.post("/schedule", json={"day": "2026-12-08", "starts_at": "2026-12-08T25:00:00Z"})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "starts_at"]


def test_mcp_date_schema_and_validation(schedule_app):
    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        from mcp.server.fastmcp.exceptions import ToolError

    from anyface.mcp_server import create_mcp

    server = create_mcp(list(schedule_app.specs.values()), "Schedule")
    (tool,) = asyncio.run(server.list_tools())
    schema = tool.input_schema if hasattr(tool, "input_schema") else tool.inputSchema
    assert schema["properties"]["day"]["format"] == "date"
    assert schema["properties"]["starts_at"]["format"] == "date-time"
    assert schema["properties"]["starts_at"]["default"] == "2026-12-08T14:30:00+05:30"

    result = asyncio.run(server.call_tool("schedule", {"day": "2026-12-08", "ends_at": "2026-12-08T11:00:00Z"}))
    assert "Schedule Time" in str(result)
    assert "2026-12-08T11:00:00+00:00" in str(result)
    with pytest.raises(ToolError, match="day"):
        asyncio.run(server.call_tool("schedule", {"day": "2026-02-29"}))


def test_web_result_shows_matching_cli_and_curl_commands(capsys):
    import json
    import shlex

    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    app = make_app()
    specs = list(app.specs.values())
    form = b"text=it's <b>&times=2&exclaim=on&case=lower"
    api_url = "http://127.0.0.1:8000/api"

    with closing(WebApp(specs, "Tools", command=["python", "app.py"], api_url=api_url)) as web:
        page = web.handle_post("/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert "<b>" not in page and "it&#x27;s &lt;b&gt;" in page
        cli, curl = [unescape(block) for block in re.findall(r"<pre>(.*?)</pre>", page)[1:]]

        assert cli == "python app.py shout --times 2 --exclaim --case lower 'it'\"'\"'s <b>'"
        app.run(shlex.split(cli)[2:])
        assert capsys.readouterr().out == "it's <b> it's <b>!\n"

        words = shlex.split(curl)
        assert words[:4] == ["curl", "-X", "POST", f"{api_url}/shout"]
        body = json.loads(words[words.index("-d") + 1])
        assert body == {"text": "it's <b>", "times": 2, "exclaim": True, "case": "lower"}
        client = TestClient(create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost")
        assert client.post("/api/shout", json=body).json() == {"result": "it's <b> it's <b>!"}


def test_web_result_commands_follow_the_mode():
    specs = list(make_app().specs.values())
    form = b"text=-hi&exclaim=on"

    with closing(WebApp(specs, "Tools", command=["anyface", "tools.py"])) as web:
        page = unescape(web.handle_post("/run/shout", "application/x-www-form-urlencoded", form).body.decode())
        assert "anyface tools.py shout --exclaim -- -hi" in page and "curl" not in page

    with closing(WebApp(specs, "Tools", token=TOKEN, api_url="http://127.0.0.1:8000/api")) as web:
        posted = web.handle_post("/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert '-H "Authorization: Bearer $ANYFACE_TOKEN"' in unescape(posted) and TOKEN not in posted

    api_url = "http://127.0.0.1:8000/api"
    with closing(WebApp(specs, "Tools", token=TOKEN, api_url=api_url, token_env="MY_SECRET")) as web:
        posted = unescape(web.handle_post("/run/shout", "application/x-www-form-urlencoded", form).body.decode())
        assert '-H "Authorization: Bearer $MY_SECRET"' in posted and "ANYFACE_TOKEN" not in posted

    with closing(WebApp(specs, "Tools")) as web:
        plain = web.handle_post("/run/shout", "application/x-www-form-urlencoded", form).body.decode()
        assert "Run it again" not in plain


def test_web_form_offers_returned_bytes_and_each_returned_file_as_downloads(tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"pixels"
    first, second = tmp_path / "one.txt", tmp_path / "two.csv"
    first.write_text("1")
    second.write_text("2")

    app = App()

    @app
    def picture() -> bytes:
        return png

    @app
    def split() -> list:
        return [first, second, "not a file"]

    with closing(WebApp(list(app.specs.values()), "Tools")) as web:
        page = web.handle_post("/run/picture", "application/x-www-form-urlencoded", b"").body.decode()
        assert '<img src="/download/' in page and 'download="result.png"' in page
        download = web.handle_get(re.search(r'href="(/download/[^"]+)"', page)[1])
        assert download.body == png and download.headers[0][1].startswith("attachment")

        page = web.handle_post("/run/split", "application/x-www-form-urlencoded", b"").body.decode()
        links = re.findall(r'href="(/download/[^"]+)" download="([^"]+)"', page)
        assert [name for _, name in links] == ["one.txt", "two.csv"]
        assert [web.handle_get(link).body for link, _ in links] == [b"1", b"2"]
        assert "<pre>not a file</pre>" in page and "<img" not in page


def test_returned_bytes_are_raw_on_the_cli_and_base64_in_the_api(capsysbinary):
    import base64

    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()

    @app
    def blob() -> bytes:
        return b"\x00\xffdata"

    app.run([])
    assert capsysbinary.readouterr().out == b"\x00\xffdata"

    client = TestClient(create_api(list(app.specs.values()), "Tools"), base_url="http://localhost")
    assert base64.b64decode(client.post("/blob", json={}).json()["result"]) == b"\x00\xffdata"


def progress_app(release=None) -> App:
    from anyface import Progress

    app = App()

    @app
    def crunch(count: int, progress: Progress) -> str:
        for done in range(1, count + 1):
            progress(done, count, f"item {done}")
            if release is not None:
                release.wait(5)
        return f"crunched {count}"

    return app


def test_cli_prints_progress_to_stderr_and_the_result_to_stdout(capsys):
    progress_app().run(["2"])
    output = capsys.readouterr()
    assert output.out == "crunched 2\n"
    assert output.err == "anyface: 1/2 (50%) item 1\nanyface: 2/2 (100%) item 2\n"


def test_web_form_follows_a_slow_run_on_a_refreshing_page():
    import threading

    release = threading.Event()
    with closing(WebApp(list(progress_app(release).specs.values()), "Tools")) as web:
        web.wait_seconds = 0.2
        answer = web.handle_post("/run/crunch", "application/x-www-form-urlencoded", b"count=3")
        assert answer.status == 303
        location = dict(answer.headers)["Location"]
        assert location.startswith("/jobs/")

        running = web.handle_get(location).body.decode()
        assert '<meta http-equiv="refresh" content="1">' in running
        assert '<progress value="1" max="3"></progress>' in running and "1/3 (33%) item 1" in running

        release.set()
        job = web.jobs[location.removeprefix("/jobs/")]
        assert job.finished.wait(5)
        finished = web.handle_get(location).body.decode()
        assert "crunched 3" in finished and "refresh" not in finished
        assert 'value="3"' in finished
        assert web.handle_get("/jobs/unknown").status == 404


def test_mcp_tools_send_progress_notifications():
    mcp = pytest.importorskip("mcp")
    if not hasattr(mcp, "Client"):
        pytest.skip("the in-process MCP client needs MCP SDK 2")

    from anyface.mcp_server import create_mcp

    server = create_mcp(list(progress_app().specs.values()), "Tools")
    updates = []

    async def record(done, total, message):
        updates.append((done, total, message))

    async def call():
        async with mcp.Client(server) as client:
            tools = await client.list_tools()
            assert list(tools.tools[0].input_schema["properties"]) == ["count"]
            return await client.call_tool("crunch", {"count": 2}, progress_callback=record)

    result = asyncio.run(call())
    assert "crunched 2" in str(result)
    assert updates == [(1, 2, "item 1"), (2, 2, "item 2")]


def test_dataclass_and_pydantic_parameters_work_in_every_interface(capsys):
    from dataclasses import dataclass

    from fastapi.testclient import TestClient
    from pydantic import BaseModel, field_validator

    from anyface.mcp_server import create_mcp
    from anyface.rest import create_api

    @dataclass
    class Size:
        width: int
        height: int = 600
        sharpen: bool = False

    class Window(BaseModel):
        start: date
        days: int = 7

        @field_validator("days")
        @classmethod
        def at_least_one(cls, value: int) -> int:
            if value < 1:
                raise ValueError("needs at least one day")
            return value

    app = App()

    @app
    def plan(size: Size, window: Window | None = None) -> str:
        shown = f"{size.width}x{size.height} sharpen={size.sharpen}"
        return f"{shown} {window.start} +{window.days}" if window else shown

    app.run(["--size-width", "800", "--size-sharpen", "--window-start", "2026-01-02"])
    assert capsys.readouterr().out == "800x600 sharpen=True 2026-01-02 +7\n"
    with pytest.raises(SystemExit):
        app.run(["--size-width", "8", "--window-start", "2026-01-02", "--window-days", "0"])
    assert "window.days: Value error, needs at least one day" in capsys.readouterr().err

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools", command=["python", "app.py"])) as web:
        page = web.handle_get("/").body.decode()
        assert page.count("<fieldset") == 2 and 'name="size.width"' in page and 'name="window.start"' in page
        posted = web.handle_post("/run/plan", "application/x-www-form-urlencoded", b"size.width=7").body.decode()
        assert "7x600 sharpen=False" in posted and "python app.py --size-width 7" in unescape(posted)
        missing = web.handle_post("/run/plan", "application/x-www-form-urlencoded", b"size.width=7&window.days=2")
        assert 'id="window.start-error"' in missing.body.decode()

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    answer = client.post("/plan", json={"size": {"width": 3}, "window": {"start": "2026-01-02", "days": 2}})
    assert answer.json() == {"result": "3x600 sharpen=False 2026-01-02 +2"}
    assert (
        client.post("/plan", json={"size": {"width": 3}, "window": {"start": "2026-01-02", "days": 0}}).status_code
        == 422
    )

    server = create_mcp(specs, "Tools")
    result = asyncio.run(server.call_tool("plan", {"size": {"width": 5, "sharpen": True}}))
    assert "5x600 sharpen=True" in str(result)


def test_set_and_tuple_parameters_arrive_as_their_own_type(capsys):
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()

    @app
    def describe(names: set[str], sizes: tuple[int, ...] = (1, 2)) -> str:
        return f"{type(names).__name__} {sorted(names)} {type(sizes).__name__} {sizes}"

    app.run(["a", "b", "a", "--sizes", "3", "4"])
    assert capsys.readouterr().out == "set ['a', 'b'] tuple (3, 4)\n"

    specs = list(app.specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        page = web.handle_post("/run/describe", "application/x-www-form-urlencoded", b"names=x%0Ay%0Ax&sizes=5")
        assert "set [&#x27;x&#x27;, &#x27;y&#x27;] tuple (5,)" in page.body.decode()

    client = TestClient(create_api(specs, "Tools"), base_url="http://localhost")
    response = client.post("/describe", json={"names": ["b", "b"]})
    assert response.json() == {"result": "set ['b'] tuple (1, 2)"}


def test_cli_command_survives_dashes_and_list_options():
    import shlex

    from anyface.cli import build_parser
    from anyface.commands import cli_command

    app = App()

    @app
    def greet(name: str, prefix: str = "Hi", tags: list[str] | None = None) -> str:
        return name

    spec = app.specs["greet"]
    cases = [
        {"name": "-bob", "prefix": "-x", "tags": None},
        {"name": "bob", "prefix": "Hi", "tags": ["a", "b"]},
        {"name": "bob", "prefix": "Hi", "tags": ["-1", "2.5"]},
    ]
    for values in cases:
        line = cli_command(["prog"], spec, values, subcommand=False)
        args = build_parser([spec], "prog").parse_args(shlex.split(line)[1:])
        assert vars(args) == values, line

    # argparse can't take "-a" as a list item at all, so no command is offered.
    assert cli_command(["prog"], spec, {"name": "bob", "prefix": "Hi", "tags": ["-a"]}, subcommand=False) is None


def test_web_result_hides_commands_for_uploaded_files():
    specs = list(make_app().specs.values())
    boundary = "x"
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\none\r\n'
        f"--{boundary}--\r\n"
    ).encode()
    with closing(WebApp(specs, "Tools", command=["python", "app.py"], api_url="http://127.0.0.1:8000/api")) as web:
        page = web.handle_post("/run/line_count", f"multipart/form-data; boundary={boundary}", body).body.decode()
        assert '"lines": 1' in unescape(page) and "Run it again" not in page
