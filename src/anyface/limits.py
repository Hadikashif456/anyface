from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, fields, replace
from typing import Any

LIMIT_NAMES = ("ge", "gt", "le", "lt", "multiple_of", "min_length", "max_length", "pattern")
SCHEMA_NAMES = {
    "ge": "minimum",
    "gt": "exclusiveMinimum",
    "le": "maximum",
    "lt": "exclusiveMaximum",
    "multiple_of": "multipleOf",
}


@dataclass(frozen=True)
class Limits:
    ge: Any = None
    gt: Any = None
    le: Any = None
    lt: Any = None
    multiple_of: Any = None
    min_length: int | None = None
    max_length: int | None = None
    pattern: str | None = None
    checks: tuple[Callable[[Any], bool], ...] = ()

    def __bool__(self) -> bool:
        return any(getattr(self, field.name) not in (None, ()) for field in fields(self))

    def problem(self, value: Any) -> str | None:
        try:
            return self.range_problem(value) or self.length_problem(value) or self.check_problem(value)
        except TypeError as error:
            return f"can't be checked against its limits ({error})"

    def contradiction(self) -> str | None:
        try:
            for low in ("ge", "gt"):
                for high in ("le", "lt"):
                    a, b = getattr(self, low), getattr(self, high)
                    if a is not None and b is not None and (a > b or (a == b and (low == "gt" or high == "lt"))):
                        return f"{low}={shown(a)} and {high}={shown(b)}"
            if self.min_length is not None and self.max_length is not None and self.min_length > self.max_length:
                return f"min_length={self.min_length} and max_length={self.max_length}"
        except TypeError:
            pass
        return None

    def range_problem(self, value: Any) -> str | None:
        if self.ge is not None and not value >= self.ge:
            return f"must be at least {shown(self.ge)}"
        if self.gt is not None and not value > self.gt:
            return f"must be more than {shown(self.gt)}"
        if self.le is not None and not value <= self.le:
            return f"must be at most {shown(self.le)}"
        if self.lt is not None and not value < self.lt:
            return f"must be less than {shown(self.lt)}"
        if self.multiple_of is not None and not is_multiple(value, self.multiple_of):
            return f"must be a multiple of {shown(self.multiple_of)}"
        return None

    def length_problem(self, value: Any) -> str | None:
        if self.min_length is not None and len(value) < self.min_length:
            return f"must have at least {counted(self.min_length, value)}"
        if self.max_length is not None and len(value) > self.max_length:
            return f"must have at most {counted(self.max_length, value)}"
        if self.pattern is not None and re.search(self.pattern, value) is None:
            return f"must match the pattern {self.pattern}"
        return None

    def check_problem(self, value: Any) -> str | None:
        for check in self.checks:
            if not check(value):
                name = getattr(check, "__name__", "")
                return f"was refused by {name}()" if name.isidentifier() else "is not an accepted value"
        return None

    def json_schema(self, json_type: str) -> dict[str, Any]:
        schema: dict[str, Any] = {}
        if json_type in ("integer", "number"):
            for name, keyword in SCHEMA_NAMES.items():
                value = getattr(self, name)
                if value is not None:
                    schema[keyword] = value if isinstance(value, (int, float)) else float(value)
        lengths = {
            "string": ("minLength", "maxLength"),
            "array": ("minItems", "maxItems"),
            "object": ("minProperties", "maxProperties"),
        }.get(json_type)
        if lengths:
            for keyword, length in zip(lengths, (self.min_length, self.max_length), strict=True):
                if length is not None:
                    schema[keyword] = length
        if json_type == "string" and self.pattern is not None:
            schema["pattern"] = self.pattern
        return schema

    def summary(self) -> str:
        low = self.ge if self.ge is not None else self.gt
        high = self.le if self.le is not None else self.lt
        parts = []
        if self.ge is not None and self.le is not None:
            parts.append(f"{shown(low)} to {shown(high)}")
        else:
            words = {"ge": "at least", "gt": "more than", "le": "at most", "lt": "less than"}
            parts += [f"{word} {shown(getattr(self, name))}" for name, word in words.items() if self.has(name)]
        if self.multiple_of is not None:
            parts.append(f"a multiple of {shown(self.multiple_of)}")
        if self.min_length is not None and self.min_length == self.max_length:
            parts.append(f"length {self.min_length}")
        else:
            if self.min_length is not None and self.min_length > 0:
                parts.append(f"length at least {self.min_length}")
            if self.max_length is not None:
                parts.append(f"length at most {self.max_length}")
        return ", ".join(parts)

    def has(self, name: str) -> bool:
        return getattr(self, name) is not None


def is_multiple(value: Any, step: Any) -> bool:
    if isinstance(value, float) or isinstance(step, float):
        ratio = float(value) / float(step)
        return abs(ratio - round(ratio)) < 1e-9
    return bool(value % step == 0)


def shown(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def counted(length: int, value: Any) -> str:
    unit = "character" if isinstance(value, str) else "byte" if isinstance(value, (bytes, bytearray)) else "item"
    return f"{length} {unit}{'' if length == 1 else 's'}"


def read_limits(metadata: Iterable[Any]) -> Limits | None:
    found: dict[str, Any] = {}
    checks: list[Callable[[Any], bool]] = []
    for item in flatten(metadata):
        if isinstance(item, str):
            continue
        for name in LIMIT_NAMES:
            value = getattr(item, name, None)
            if value is not None and not callable(value):
                found[name] = getattr(value, "pattern", value) if name == "pattern" else value
        checks += getattr(item, "checks", ()) if isinstance(item, Limits) else []
        if type(item).__name__ == "Predicate" and callable(getattr(item, "func", None)):
            checks.append(item.func)
    limits = replace(Limits(**found), checks=tuple(checks))
    return limits or None


def flatten(metadata: Iterable[Any]) -> Iterator[Any]:
    for item in metadata:
        if getattr(item, "__is_annotated_types_grouped_metadata__", False):
            yield from flatten(item)
            if hasattr(item, "pattern"):
                yield item
        elif isinstance(getattr(item, "metadata", None), (list, tuple)):
            yield from flatten(item.metadata)
        else:
            yield item
