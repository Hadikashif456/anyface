from __future__ import annotations

import base64
import collections.abc
import dataclasses
import datetime
import enum
import io
import json
import math
from pathlib import Path
from typing import Any

from anyface.convert import duration_text, range_text
from anyface.errors import well_formed
from anyface.registry import CUSTOM_TYPES, format_custom

FILE_SIGNATURES = (
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"\xff\xd8\xff", ".jpg"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"%PDF-", ".pdf"),
    (b"PK\x03\x04", ".zip"),
    (b"ID3", ".mp3"),
    (b"\xff\xe2", ".mp3"),
    (b"\xff\xe3", ".mp3"),
    (b"\xff\xf2", ".mp3"),
    (b"\xff\xf3", ".mp3"),
    (b"\xff\xfa", ".mp3"),
    (b"\xff\xfb", ".mp3"),
    (b"OggS", ".ogg"),
    (b"fLaC", ".flac"),
)
PLAIN_TYPES = (int, bool, type(None))
TOO_DEEP = "the result is nested too deeply, so it can't be written as JSON"
LISTED_TYPES = (
    collections.abc.Sequence,
    collections.abc.Set,
    collections.abc.Iterator,
    collections.abc.ValuesView,
)


def buffer_contents(value: Any) -> Any:
    if isinstance(value, (io.BytesIO, io.StringIO)) and not value.closed:
        return value.getvalue()
    return value


def to_jsonable(value: Any, as_input: bool = False) -> Any:
    try:
        return jsonable_value(value, frozenset(), as_input)
    except RecursionError:
        raise ValueError(TOO_DEEP) from None


def jsonable_value(value: Any, parents: frozenset[int], as_input: bool) -> Any:
    value = buffer_contents(value)
    if isinstance(value, (io.BytesIO, io.StringIO)):
        return well_formed(str(value))
    if type(value) in PLAIN_TYPES:
        return value
    if type(value) is str:
        return well_formed(value)
    if isinstance(value, enum.Enum):
        return value.name
    if CUSTOM_TYPES:
        known, formatted = format_custom(value)
        if known:
            return jsonable_value(formatted, parents, as_input)
    if isinstance(value, float):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return well_formed(value)
    if isinstance(value, Path):
        return well_formed(str(value))
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat() if value == value else None
    if isinstance(value, datetime.timedelta):
        return duration_text(value) if value == value else None
    if as_input and isinstance(value, range):
        return range_text(value)

    if id(value) in parents:
        raise ValueError("the result contains itself, so it can't be written as JSON")
    parents = parents | {id(value)}
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: jsonable_value(getattr(value, field.name), parents, as_input)
            for field in dataclasses.fields(value)
        }
    if hasattr(value, "model_dump") and not isinstance(value, type):
        return jsonable_value(value.model_dump(), parents, as_input)
    if isinstance(value, collections.abc.Mapping):
        return {key_text(key, as_input): jsonable_value(item, parents, as_input) for key, item in value.items()}
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return jsonable_value(value._asdict(), parents, as_input)
    if isinstance(value, LISTED_TYPES):
        return [jsonable_value(item, parents, as_input) for item in in_order(value)]
    known, plain = plain_data(value)
    return jsonable_value(plain, parents, as_input) if known else well_formed(str(value))


def guess_suffix(content: bytes) -> str:
    for signature, suffix in FILE_SIGNATURES:
        if content.startswith(signature):
            return suffix
    if len(content) >= 22 and content.startswith(b"PK\x05\x06"):
        return ".zip"
    if content[:4] == b"RIFF" and content[8:12] == b"WAVE":
        return ".wav"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    if content[4:8] == b"ftyp":
        brand = content[8:12].strip().lower()
        if brand == b"m4a":
            return ".m4a"
        if brand in (b"heic", b"heix", b"mif1"):
            return ".heic"
        if brand == b"avif":
            return ".avif"
        return ".mp4"
    if len(content) >= 10 and content[:3] == b"\x1f\x8b\x08" and not content[3] & 0xE0:
        return ".gz"
    if is_bmp(content):
        return ".bmp"
    if is_svg(content):
        return ".svg"
    return ".bin"


def is_bmp(content: bytes) -> bool:
    if len(content) < 26 or not content.startswith(b"BM"):
        return False
    header_size = int.from_bytes(content[14:18], "little")
    pixels_start = int.from_bytes(content[10:14], "little")
    return (
        int.from_bytes(content[2:6], "little") == len(content)
        and content[6:10] == b"\x00\x00\x00\x00"
        and header_size in (12, 16, 40, 52, 56, 64, 108, 124)
        and 14 + header_size <= pixels_start <= len(content)
    )


def is_svg(content: bytes) -> bool:
    text = content[:4096].removeprefix(b"\xef\xbb\xbf").lstrip()
    while True:
        if text.startswith(b"<?"):
            end = text.find(b"?>", 2)
            end = -1 if end == -1 else end + 2
        elif text.startswith(b"<!--"):
            end = text.find(b"-->", 4)
            end = -1 if end == -1 else end + 3
        elif text[:9].lower() == b"<!doctype":
            end = doctype_end(text)
        else:
            break
        if end == -1:
            return False
        text = text[end:].lstrip()
    return text.startswith(b"<svg") and text[4:5] in (b" ", b"\t", b"\r", b"\n", b">", b"/")


def doctype_end(text: bytes) -> int:
    rest = text[9:]
    if not rest[:1].isspace():
        return -1
    rest = rest.lstrip()
    if not rest.startswith(b"svg") or rest[3:4] not in (b" ", b"\t", b"\r", b"\n", b"[", b">"):
        return -1
    brackets = 0
    for index, byte in enumerate(text):
        if byte == ord("["):
            brackets += 1
        elif byte == ord("]"):
            brackets -= 1
        elif byte == ord(">") and brackets == 0:
            return index + 1
    return -1


def in_order(value: Any) -> Any:
    if not isinstance(value, (set, frozenset)):
        return value
    try:
        return sorted(value)
    except TypeError:
        return sorted(value, key=str)


def key_text(key: Any, as_input: bool = False) -> str:
    return well_formed(str(key if isinstance(key, (str, tuple)) or key is None else to_jsonable(key, as_input)))


def plain_data(value: Any) -> tuple[bool, Any]:
    if isinstance(value, type):
        return False, None
    rows = frame_rows(value)
    if rows is not None:
        return True, rows
    if hasattr(value, "dtype"):
        if hasattr(value, "to_dict") and type(getattr(value, "index", None)).__name__ != "RangeIndex":
            return True, value.to_dict()
        for method in ("tolist", "to_list"):
            if callable(getattr(value, method, None)):
                return True, getattr(value, method)()
    if type(value).__name__ == "NAType":
        return True, None
    return False, None


def frame_rows(value: Any) -> list[Any] | None:
    if isinstance(value, (list, tuple, dict, type)) or hasattr(value, "dtype"):
        return None
    try:
        if callable(getattr(value, "to_dicts", None)):
            return list(value.to_dicts())
        if callable(getattr(value, "to_dict", None)):
            rows = value.to_dict(orient="records")
            return rows if isinstance(rows, list) else None
    except (TypeError, ValueError):
        return None
    return None


def to_line(value: Any) -> str:
    value = buffer_contents(value)
    if isinstance(value, str):
        return value
    return to_json(value)


def dump_json(value: Any, *, indent: int | None = None, separators: tuple[str, str] | None = None) -> str:
    try:
        return json.dumps(value, indent=indent, ensure_ascii=False, allow_nan=False, separators=separators)
    except RecursionError:
        raise ValueError(TOO_DEEP) from None


def to_json(value: Any, compact: bool = False) -> str:
    separators = (",", ":") if compact else None
    return dump_json(to_jsonable(value), separators=separators)


def to_text(value: Any) -> str | None:
    value = buffer_contents(value)
    if value is None or type(value) is str:
        return value
    if isinstance(value, float):
        return str(value)
    data = to_jsonable(value)
    if isinstance(data, (dict, list)):
        return dump_json(data, indent=2)
    return str(data)


def unreadable_hint(value: Any) -> str | None:
    kind = type(value)
    if any(name in vars(base) for base in kind.__mro__[:-1] for name in ("__str__", "__repr__")):
        return None
    if not isinstance(to_jsonable(value), str):
        return None
    return f"{kind.__name__} has no readable text. Return a dict, a dataclass or text instead."
