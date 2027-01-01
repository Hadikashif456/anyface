import http.client
import re
from contextlib import closing

import pytest

from anyface import App
from anyface.options import ServerOptions
from anyface.web import WebApp, start_web

CONTENT = bytes(range(256)) * 1024
SIZE = len(CONTENT)
RANGES = [
    ({}, 200, CONTENT, None),
    ({"Range": "bytes=0-1"}, 206, CONTENT[:2], f"bytes 0-1/{SIZE}"),
    ({"Range": "bytes=100-"}, 206, CONTENT[100:], f"bytes 100-{SIZE - 1}/{SIZE}"),
    ({"Range": "bytes=-5"}, 206, CONTENT[-5:], f"bytes {SIZE - 5}-{SIZE - 1}/{SIZE}"),
    ({"Range": f"bytes=10-{SIZE * 2}"}, 206, CONTENT[10:], f"bytes 10-{SIZE - 1}/{SIZE}"),
    ({"Range": f"bytes=-{SIZE * 2}"}, 206, CONTENT, f"bytes 0-{SIZE - 1}/{SIZE}"),
    ({"Range": f"bytes={SIZE}-"}, 416, b"", f"bytes */{SIZE}"),
    ({"Range": "bytes=-0"}, 416, b"", f"bytes */{SIZE}"),
    ({"Range": "bytes=5-2"}, 200, CONTENT, None),
    ({"Range": "bytes=-"}, 200, CONTENT, None),
    ({"Range": "bytes=0-1,4-5"}, 200, CONTENT, None),
    ({"Range": "lines=0-1"}, 200, CONTENT, None),
    ({"Range": "bytes=" + "9" * 5000 + "-"}, 200, CONTENT, None),
    ({"Range": "bytes=0-1", "If-Range": '"old"'}, 200, CONTENT, None),
]


def sound_app() -> App:
    app = App()

    @app
    def sound() -> bytes:
        return CONTENT

    return app


def download_link(page: str) -> str:
    return re.search(r'href="(/download/[^"]+)"', page)[1]


def test_the_web_form_sends_the_asked_part_of_a_download():
    server = start_web(list(sound_app().specs.values()), "Tools", ServerOptions(port=0))
    connection = http.client.HTTPConnection(server.url.removeprefix("http://"), timeout=10)
    with server, closing(connection):

        def ask(method, path, headers):
            connection.request(method, path, headers=headers)
            response = connection.getresponse()
            return response, response.read()

        posted, _ = ask("POST", "/run/sound", {"Content-Type": "application/x-www-form-urlencoded"})
        _, page = ask("GET", posted.getheader("Location"), {})
        link = download_link(page.decode())
        for headers, status, body, span in RANGES:
            response, received = ask("GET", link, headers)
            assert (response.status, received, response.getheader("Content-Range")) == (status, body, span), headers
        response, received = ask("HEAD", link, {"Range": "bytes=0-1"})
        assert (response.status, received, response.getheader("Content-Length")) == (200, b"", str(SIZE))
        assert response.getheader("Accept-Ranges") == "bytes"


def test_the_combined_server_sends_the_asked_part_of_a_download():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from anyface.combined import create_combined_app
    from anyface.rest import create_api

    specs = list(sound_app().specs.values())
    with closing(WebApp(specs, "Tools")) as web:
        client = TestClient(create_combined_app(web, create_api(specs, "Tools")), base_url="http://localhost")
        link = download_link(client.post("/run/sound", data={}).text)
        for headers, status, body, span in RANGES:
            response = client.get(link, headers=headers)
            found = (response.status_code, response.content, response.headers.get("Content-Range"))
            assert found == (status, body, span), headers
        response = client.head(link, headers={"Range": "bytes=0-1"})
        assert (response.status_code, response.headers["Content-Length"]) == (200, str(SIZE))
