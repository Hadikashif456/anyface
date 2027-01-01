import json
import sys
import threading
import time
from pathlib import Path

import pytest

from anyface import App
from anyface.execution import Runner

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from anyface.rest import create_api  # noqa: E402


def client_for(*funcs, **options) -> TestClient:
    app = App()
    for func in funcs:
        app(func)
    api = create_api(list(app.specs.values()), "Tool", **options)
    return TestClient(api, base_url="http://localhost", raise_server_exceptions=False)


def size(file: Path) -> int:
    folders.append(file)
    return file.stat().st_size


folders: list[Path] = []


def test_openapi_includes_app_description():
    app = App(description="Escaped <text> & more")
    api = create_api(list(app.specs.values()), "Tool", description=app.description)
    client = TestClient(api, base_url="http://localhost")
    assert client.get("/openapi.json").json()["info"]["description"] == "Escaped <text> & more"
    plain = TestClient(create_api([], "Tool"), base_url="http://localhost")
    assert "description" not in plain.get("/openapi.json").json()["info"]


def test_a_file_can_be_uploaded_and_is_deleted_after_the_call():
    folders.clear()
    client = client_for(size)
    response = client.post("/size", files={"file": ("../a.txt", b"hello")})
    assert response.json() == {"result": 5}
    assert folders[0].name == "a.txt"
    for _ in range(100):
        if not folders[0].exists():
            break
        time.sleep(0.02)
    assert not folders[0].exists()
    schema = client.get("/openapi.json").json()["paths"]["/size"]["post"]["requestBody"]["content"]
    assert schema["multipart/form-data"]["schema"]["properties"]["file"]["format"] == "binary"


def test_uploads_mix_with_other_fields_and_lists():
    def tag(files: list[Path], names: list[str], count: int = 1, data: bytes = b"") -> list:
        return [[file.read_text() for file in files], names, count, len(data)]

    response = client_for(tag).post(
        "/tag",
        files=[("files", ("a", b"1")), ("files", ("b", b"2")), ("data", ("c", b"abc"))],
        data={"names": ["x", "y"], "count": "3"},
    )
    assert response.json() == {"result": [["1", "2"], ["x", "y"], 3, 3]}


def test_a_public_server_wants_uploads_instead_of_its_own_paths(tmp_path):
    own = tmp_path / "own.txt"
    own.write_text("abc")
    named = {"file": str(own)}
    assert client_for(size).post("/size", json=named).json() == {"result": 3}

    public = client_for(size, bind_host="0.0.0.0")
    response = public.post("/size", json=named)
    assert response.status_code == 422 and "multipart/form-data" in response.json()["detail"][0]["msg"]
    assert public.post("/size", data=named, files={"other": ("a", b"")}).status_code == 422
    assert public.post("/size", files={"file": ("a", b"12")}).json() == {"result": 2}
    allowed = client_for(size, bind_host="0.0.0.0", allow_server_paths=True)
    assert allowed.post("/size", json=named).json() == {"result": 3}


def ran() -> str:
    calls.append(1)
    return "ran"


calls: list[int] = []


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "http://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "http://evil.example", "Content-Type": "application/json"},
        {"Host": "evil.example"},
    ],
)
def test_other_sites_cannot_run_a_function(headers):
    calls.clear()
    response = client_for(ran).post("/ran", content=b"{}", headers=headers)
    assert response.status_code in (400, 403) and calls == []


def test_a_named_origin_and_plain_clients_may_run_it():
    client = client_for(ran, cors_origins=["http://app.example"])
    assert client.post("/ran", headers={"Origin": "http://app.example"}).status_code == 200
    assert client.post("/ran").json() == {"result": "ran"}


def test_requests_that_are_too_large_or_not_json_are_refused():
    client = client_for(size, max_body=100)
    assert client.post("/size", files={"file": ("a", b"x" * 200)}).status_code == 413
    assert client.post("/size", content=iter([b"x" * 60] * 3)).status_code == 413
    assert client.post("/size", content=b"{", headers={"Content-Type": "application/json"}).status_code == 422
    assert client.post("/size", content=b"[1]", headers={"Content-Type": "application/json"}).status_code == 422


def test_errors_are_shown_locally_and_hidden_on_a_public_server():
    def fail(leave: bool = False):
        if leave:
            sys.exit("bye")
        raise ValueError("inner detail")

    local, public = client_for(fail), client_for(fail, bind_host="0.0.0.0")
    assert local.post("/fail").json() == {"detail": "ValueError: inner detail"}
    assert "sys.exit" in local.post("/fail", json={"leave": True}).json()["detail"]
    assert public.post("/fail").json() == {"detail": "The function raised an error."}


def test_timeouts_and_busy_servers_have_their_own_status():
    release = threading.Event()

    def wait():
        release.wait(10)

    client = client_for(wait, runner=Runner(timeout=0.1, max_runs=1))
    assert client.post("/wait").status_code == 504
    busy = client.post("/wait")
    assert busy.status_code == 503 and busy.headers["Retry-After"] == "1"
    release.set()


def test_a_client_can_ask_for_the_file_itself():
    def picture() -> bytes:
        return b"\x89PNG\r\n\x1a\npixels"

    client = client_for(picture)
    response = client.post("/picture", headers={"Accept": "application/octet-stream"})
    assert response.content == picture() and response.headers["content-type"] == "image/png"
    assert "result.png" in response.headers["content-disposition"]
    assert isinstance(client.post("/picture").json()["result"], str)


def test_the_return_hint_becomes_the_response_schema():
    def scores(count: int) -> dict[str, float]:
        return {}

    def untyped():
        pass

    document = client_for(scores, untyped).get("/openapi.json").json()
    responses = document["paths"]["/scores"]["post"]["responses"]
    result = responses["200"]["content"]["application/json"]["schema"]["properties"]["result"]
    assert result["type"] == "object" and result["additionalProperties"]["anyOf"][0] == {"type": "number"}
    assert document["paths"]["/untyped"]["post"]["responses"]["200"]["content"]["application/json"]["schema"][
        "properties"
    ] == {"result": {}}


def test_a_stream_reports_a_late_error_as_its_last_line():
    def count():
        yield 1
        yield float("nan")
        raise ValueError("late")

    lines = client_for(count).post("/count").text.splitlines()
    assert [json.loads(line) for line in lines] == [
        {"result": 1},
        {"result": None},
        {"error": "ValueError: late"},
    ]


@pytest.mark.parametrize("name", ["_private", "model_config", "model_dump", "schema", "copy", "json", "self_"])
def test_any_parameter_name_reaches_the_function(name):
    space: dict = {}
    exec(f"def tool({name}: int = 1) -> int:\n    return {name}", space)
    assert client_for(space["tool"]).post("/tool", json={name: 5}).json() == {"result": 5}


def test_the_openapi_page_shows_the_app_version():
    document = client_for(size, version="2.1").get("/openapi.json").json()
    assert document["info"] == {"title": "Tool", "version": "2.1"}


@pytest.mark.parametrize("options", [{}, {"version": ""}])
def test_without_an_app_version_the_openapi_page_keeps_its_default(options):
    info = client_for(size, **options).get("/openapi.json").json()["info"]
    assert info["title"] == "Tool"
    assert isinstance(info["version"], str) and info["version"]


def test_a_misspelled_field_gets_a_suggestion_only_when_one_is_close():
    def resize(width: int = 10) -> int:
        return width

    client = client_for(resize)
    close = client.post("/resize", json={"widht": 20})
    assert close.status_code == 422
    assert close.json()["detail"][0]["msg"].endswith("did you mean 'width'?")
    far = client.post("/resize", json={"zzzzzz": 20})
    assert far.status_code == 422
    assert far.json()["detail"][0]["msg"] == "resize() has no parameter with this name"


def test_a_non_utf8_body_is_refused_with_a_helpful_422():
    def greet(name: str = "") -> str:
        return "Hi " + name

    response = client_for(greet).post(
        "/greet",
        content='{"name": "René"}'.encode("cp1252"),
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"][0]
    assert detail["type"] == "json_invalid"
    assert "UTF-8" in detail["msg"]
    assert "codec" not in detail["msg"]


def test_repeated_json_names_are_refused_with_422_naming_the_field():
    from anyface import App

    app = App()

    @app
    def echo(note: dict, text: str = "") -> dict:
        return {"note": note, "text": text}

    client = TestClient(create_api(list(app.specs.values()), "Tools"), base_url="http://localhost")
    headers = {"Content-Type": "application/json"}

    top = client.post("/echo", content=b'{"text": "first", "text": "second"}', headers=headers)
    assert top.status_code == 422
    assert "'text'" in top.json()["detail"][0]["msg"]

    nested = client.post("/echo", content=b'{"note": {"a": 1, "a": 2}}', headers=headers)
    assert nested.status_code == 422
    assert "'a'" in nested.json()["detail"][0]["msg"]

    normal = client.post("/echo", content=b'{"note": {"a": 1}, "text": "ok"}', headers=headers)
    assert normal.status_code == 200
    assert normal.json() == {"result": {"note": {"a": 1}, "text": "ok"}}
