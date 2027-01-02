from __future__ import annotations

import errno
import socket
from unittest.mock import MagicMock

import pytest

from anyface import network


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
