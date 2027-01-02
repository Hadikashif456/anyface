from __future__ import annotations

import errno
import socket
from unittest.mock import MagicMock

import pytest

from anyface import App, network
from anyface.options import ServerOptions
from anyface.web import start_web


def one_function_specs() -> list:
    app = App()

    @app
    def tool() -> str:
        return "ok"

    return list(app.specs.values())


def test_web_banner_shows_this_computer_and_the_other_devices_address(monkeypatch, capsys):
    monkeypatch.setattr(network, "lan_ip", lambda: "192.168.1.5")
    server = start_web(one_function_specs(), "Tools", ServerOptions(host="0.0.0.0", port=0))
    server.stop()
    port = server.url.rsplit(":", 1)[1]

    assert (
        f"anyface: web form running at http://127.0.0.1:{port}  (other devices: http://192.168.1.5:{port})"
        in capsys.readouterr().out.splitlines()
    )


def test_banner_for_another_host_has_no_other_devices_address(capsys):
    server = start_web(one_function_specs(), "Tools", ServerOptions(host="127.0.0.1", port=0))
    server.stop()
    port = server.url.rsplit(":", 1)[1]

    assert f"anyface: web form running at http://127.0.0.1:{port}" in capsys.readouterr().out.splitlines()


def test_wildcard_hosts_show_this_computer_and_the_other_devices_address(monkeypatch):
    monkeypatch.setattr(network, "lan_ip", lambda: "192.168.1.5")

    assert network.local_url("0.0.0.0", 8000) == "http://127.0.0.1:8000"
    assert network.local_url("::", 8000) == "http://127.0.0.1:8000"
    assert network.other_devices_note("0.0.0.0", 8000) == "  (other devices: http://192.168.1.5:8000)"


def test_other_hosts_are_shown_as_they_are_with_no_extra_address(monkeypatch):
    monkeypatch.setattr(network, "lan_ip", lambda: "192.168.1.5")

    assert network.local_url("127.0.0.1", 8000) == "http://127.0.0.1:8000"
    assert network.local_url("::1", 8000) == "http://[::1]:8000"
    assert network.other_devices_note("127.0.0.1", 8000) == ""


def test_no_other_devices_address_when_the_computer_has_no_network(monkeypatch):
    monkeypatch.setattr(network, "lan_ip", lambda: None)

    assert network.other_devices_note("0.0.0.0", 8000) == ""


def fail_bind(monkeypatch: pytest.MonkeyPatch, error: OSError) -> None:
    probe = MagicMock()
    probe.__enter__.return_value.bind.side_effect = error
    monkeypatch.setattr(network.socket, "socket", lambda *args: probe)


def test_unknown_host_names_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_bind(monkeypatch, socket.gaierror(socket.EAI_NONAME, "getaddrinfo failed"))
    with pytest.raises(SystemExit, match=r"can't find the host 'nope\.invalid'.*--host"):
        network.check_port_free("nope.invalid", 8123)


def test_address_of_another_computer_names_the_host(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_bind(monkeypatch, OSError(errno.EADDRNOTAVAIL, "Cannot assign requested address"))
    with pytest.raises(SystemExit, match=r"host '192\.0\.2\.10' is not an address of this computer.*--host"):
        network.check_port_free("192.0.2.10", 8123)


def test_taken_port_still_blames_the_port(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_bind(monkeypatch, OSError(errno.EADDRINUSE, "Address already in use"))
    with pytest.raises(SystemExit, match=r"can't use port 8123.*--port"):
        network.check_port_free("127.0.0.1", 8123)
