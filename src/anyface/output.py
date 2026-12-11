from __future__ import annotations

import base64
import dataclasses
import datetime
import enum
import json
import types
from pathlib import Path
from typing import Any


def to_jsonable(value: Any) -> Any:
    # Enum comes first because an IntEnum or StrEnum also counts as an int or str.
    if isinstance(value, enum.Enum):
        return value.name
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, (bytes, bytearray)):
        # JSON has no bytes, and base64 is what API clients expect for binary data.
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {field.name: to_jsonable(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if hasattr(value, "model_dump") and not isinstance(value, type):
        return to_jsonable(value.model_dump())
    if isinstance(value, dict):
        return {str(key): to_jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set, frozenset, types.GeneratorType)):
        return [to_jsonable(item) for item in value]
    return str(value)


def to_text(value: Any) -> str | None:
    if value is None:
        return None
    data = to_jsonable(value)
    if isinstance(data, (dict, list)):
        return json.dumps(data, indent=2, ensure_ascii=False)
    return str(data)
