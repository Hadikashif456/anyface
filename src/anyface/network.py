from __future__ import annotations

import errno
import socket
import sys


def port_message(port: int, error: OSError) -> str:
    return f"anyface: can't use port {port} ({error.strerror}). Pick another one with --port."


def bind_message(host: str, port: int, error: OSError) -> str:
    if isinstance(error, socket.gaierror):
        return f"anyface: can't find the host {host!r} ({error.strerror}). Check the address given with --host."
    if error.errno in (errno.EADDRNOTAVAIL, 10049):  # 10049 is the Windows code for the same error
        return (
            f"anyface: the host {host!r} is not an address of this computer ({error.strerror}). "
            "Pick another one with --host, such as 127.0.0.1 for this computer only or 0.0.0.0 for other devices too."
        )
    return port_message(port, error)


def check_port_free(host: str, port: int) -> None:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        with socket.socket(family, socket.SOCK_STREAM) as probe:
            if sys.platform != "win32":
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind((host, port))
    except OSError as error:
        raise SystemExit(bind_message(host, port, error)) from None


def local_url(host: str, port: int) -> str:
    return f"http://{display_host(dial_host(host))}:{port}"


def dial_host(host: str) -> str:
    return "127.0.0.1" if is_wildcard(host) else host


def is_wildcard(host: str) -> bool:
    return host in ("", "0.0.0.0", "::")  # noqa: S104


def lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            return str(probe.getsockname()[0])
    except OSError:
        return None


def other_devices_note(host: str, port: int) -> str:
    if not is_wildcard(host):
        return ""
    ip = lan_ip()
    return f"  (other devices: http://{ip}:{port})" if ip else ""


def display_host(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def proxy_note(root: str) -> str:
    return f"\nanyface: links start with {root}, for a reverse proxy that serves this under that path" if root else ""
