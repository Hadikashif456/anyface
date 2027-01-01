from __future__ import annotations

import base64
import binascii
import difflib
import enum
import json
import math
import re
import sys
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

from anyface.errors import ConversionError

TRUE_WORDS = {"true", "yes", "y", "1", "on"}
FALSE_WORDS = {"false", "no", "n", "0", "off"}
DATETIME_FRACTION = re.compile(r"^(\d{4}-\d{2}-\d{2}.\d{2}:\d{2}:\d{2})[.,]([0-9]+)")
DATE_THEN_OFFSET = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{8})[+\-Zz]")
TIME_FRACTION = re.compile(r"^(\d{2}:\d{2}:\d{2})[.,]([0-9]+)")
CLOCK_DURATION = re.compile(r"^(?:(?P<d>\d+) days?, )?(?P<h>\d+):(?P<m>[0-5]\d)(?::(?P<s>[0-5]\d(?:\.\d+)?))?$")
ISO_DURATION = re.compile(
    r"^P(?:(?P<w>\d+(?:\.\d+)?)W)?(?:(?P<d>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<h>\d+(?:\.\d+)?)H)?(?:(?P<m>\d+(?:\.\d+)?)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?$"
)
WORD_DURATION = re.compile(
    r"^(?:\d+(?:\.\d+)?\s*(?:days?|hours?|hrs?|minutes?|mins?|seconds?|secs?|[dhms])"
    r"\s*(?:,\s*)?)+$",
    re.IGNORECASE | re.ASCII,
)
DURATION_UNITS = {
    "d": "days",
    "day": "days",
    "days": "days",
    "h": "hours",
    "hr": "hours",
    "hrs": "hours",
    "hour": "hours",
    "hours": "hours",
    "m": "minutes",
    "min": "minutes",
    "mins": "minutes",
    "minute": "minutes",
    "minutes": "minutes",
    "s": "seconds",
    "sec": "seconds",
    "secs": "seconds",
    "second": "seconds",
    "seconds": "seconds",
}
TIMEZONE_OFFSET = re.compile(r"^(?:UTC)?(?P<sign>[+-])(?P<h>\d{1,2}):?(?P<m>[0-5]\d)(?::(?P<s>[0-5]\d))?$")
LOOKS_NUMERIC = re.compile(r"^\s*[+-]?\d[\d,._]*(?:[eE][+-]?\d+)?\s*$")
EXPONENT = re.compile(r"[eE][+-]?([\d_]+)")
MAX_EXPONENT = 1000
LONGEST_NAME = 200
MAX_SHOWN = 80


def quoted(value: Any) -> str:
    text = repr(value) if not isinstance(value, str) else f"'{value}'"
    return text if len(text) <= MAX_SHOWN else text[: MAX_SHOWN - 3] + "..."


def to_str(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError(f"expected text, got {quoted(value)}")
    return value


def number_hint(value: Any) -> str:
    if isinstance(value, str) and LOOKS_NUMERIC.match(value) and not value.strip().isdigit():
        return ". Write it with digits only, for example 1000 or 1_000"
    return ""


def to_int(value: Any) -> int:
    if isinstance(value, bool):
        raise TypeError(f"expected a whole number, got {value}")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            pass
    raise ValueError(f"{quoted(value)} is not a whole number{number_hint(value)}")


def to_float(value: Any) -> float:
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        try:
            result = float(value)
        except OverflowError:
            raise ValueError(f"{quoted(value)} is too large") from None
        except ValueError:
            pass
        else:
            if (
                math.isinf(result)
                and isinstance(value, str)
                and value.strip().lstrip("+-").lower() not in ("inf", "infinity")
            ):
                raise ValueError(f"{quoted(value)} is too large")
            return result
    raise ValueError(f"{quoted(value)} is not a number{number_hint(value)}")


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise ValueError(f"{quoted(value)} is not true or false")


def to_path(value: Any) -> Path:
    if isinstance(value, Path):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a file path, got {quoted(value)}")
    if "\0" in value:
        raise ValueError("a file path can't contain a null character")
    return Path(value)


def to_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected an ISO 8601 date and time, got {quoted(value)}")
    if DATE_THEN_OFFSET.match(value):
        raise ValueError(f"a timezone needs a time before it, as in 2026-12-08T00:00+05:30, got {value!r}")
    text = DATETIME_FRACTION.sub(lambda match: f"{match[1]}.{match[2][:6].ljust(6, '0')}", value)
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{quoted(value)} is not a date and time such as 2026-12-08T14:30") from None


def to_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected an ISO 8601 date, got {quoted(value)}")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{quoted(value)} is not a date such as 2026-12-08") from None


def to_time(value: Any) -> time:
    if isinstance(value, time):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected an ISO 8601 time, got {quoted(value)}")
    text = TIME_FRACTION.sub(lambda match: f"{match[1]}.{match[2][:6].ljust(6, '0')}", value)
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        return time.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{quoted(value)} is not a time such as 14:30") from None


def to_timedelta(value: Any) -> timedelta:
    if isinstance(value, timedelta):
        return value
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"expected a duration, got {quoted(value)}")
    problem = f"{quoted(value)} is not a duration such as PT1H30M, 1:30:00, 90 (seconds) or 1h 30m"
    try:
        if isinstance(value, (int, float)):
            return timedelta(seconds=value)
        text = value.strip()
        negative = text.startswith("-")
        body = text.lstrip("+-") if text[:1] in ("+", "-") else text
        match = CLOCK_DURATION.match(body) or ISO_DURATION.match(body.upper())
        if match and any(part is not None for part in match.groups()):
            parts = {name: float(part) for name, part in match.groupdict().items() if part is not None}
            duration = timedelta(
                weeks=parts.get("w", 0),
                days=parts.get("d", 0),
                hours=parts.get("h", 0),
                minutes=parts.get("m", 0),
                seconds=parts.get("s", 0),
            )
        elif WORD_DURATION.match(body):
            totals = dict.fromkeys(DURATION_UNITS.values(), 0.0)
            for amount, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", body.lower()):
                totals[DURATION_UNITS[unit]] += float(amount)
            duration = timedelta(**totals)
        else:
            duration = timedelta(seconds=float(body))
        return -duration if negative else duration
    except (ValueError, OverflowError):
        raise ValueError(problem) from None


def duration_text(value: timedelta) -> str:
    micros = value // timedelta(microseconds=1)
    sign = "-" if micros < 0 else ""
    seconds, fraction = divmod(abs(micros), 1_000_000)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    tail = f"{seconds}.{fraction:06d}".rstrip("0") if fraction else str(seconds)
    clock = (f"{hours}H" if hours else "") + (f"{minutes}M" if minutes else "") + (f"{tail}S" if tail != "0" else "")
    text = (f"{days}D" if days else "") + (f"T{clock}" if clock else "")
    return f"{sign}P{text or 'T0S'}"


def to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"expected a decimal number, got {quoted(value)}")
    else:
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            raise ValueError(f"{quoted(value)} is not a valid decimal number") from None
    if not number.is_finite():
        raise ValueError(f"{quoted(value)} is not a finite decimal number")
    return number


def to_uuid(value: Any) -> UUID:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a UUID string, got {quoted(value)}")
    try:
        return UUID(value)
    except ValueError:
        raise ValueError(f"{quoted(value)} is not a UUID") from None


def to_fraction(value: Any) -> Any:
    from fractions import Fraction

    if isinstance(value, Fraction):
        return value
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"expected a fraction, got {quoted(value)}")
    text = str(value)
    exponent = EXPONENT.search(text)
    if exponent and int(exponent[1].replace("_", "")[:9] or 0) > MAX_EXPONENT:
        raise ValueError(f"{quoted(value)} is too large or too small for a fraction")
    try:
        return Fraction(text)
    except ZeroDivisionError:
        raise ValueError(f"{quoted(value)} has a zero below the line") from None
    except ValueError:
        raise ValueError(f"{quoted(value)} is not a fraction such as 3/4") from None


def to_complex(value: Any) -> complex:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, complex)):
        raise TypeError(f"expected a complex number, got {quoted(value)}")
    try:
        return complex(value)
    except (ValueError, OverflowError):
        raise ValueError(f"{quoted(value)} is not a complex number such as 3+4j") from None


def to_timezone(value: Any) -> timezone:
    if isinstance(value, timezone):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a timezone offset, got {quoted(value)}")
    text = value.strip().upper()
    if text in ("Z", "UTC"):
        return timezone.utc
    match = TIMEZONE_OFFSET.match(text)
    if match is None or int(match["h"]) > 23:
        raise ValueError(f"{quoted(value)} is not a timezone offset such as +05:30")
    offset = timedelta(hours=int(match["h"]), minutes=int(match["m"]), seconds=int(match["s"] or 0))
    return timezone(-offset if match["sign"] == "-" else offset)


def to_zone(value: Any) -> Any:
    from zoneinfo import ZoneInfo, available_timezones

    if isinstance(value, ZoneInfo):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected the name of a time zone, got {quoted(value)}")
    try:
        return ZoneInfo(value)
    except (ValueError, LookupError, OSError):
        if not available_timezones():
            raise ValueError("this computer has no time zone data; install it with: pip install tzdata") from None
        raise ValueError(f"{quoted(value)} is not a time zone such as Asia/Kolkata") from None


def ip_converter(class_name: str, words: str) -> Callable[[Any], Any]:
    def convert(value: Any) -> Any:
        import ipaddress

        wanted = getattr(ipaddress, class_name)
        if type(value) is wanted:
            return value
        if not isinstance(value, str):
            raise TypeError(f"expected {words}, got {quoted(value)}")
        try:
            return wanted(value)
        except ValueError as error:
            reason = f" ({error})" if "host bits" in str(error) else ""
            raise ValueError(f"{quoted(value)} is not {words}{reason}") from None

    return convert


def to_bytes(value: Any) -> bytes:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if not isinstance(value, str):
        raise TypeError(f"expected base64 text, got {quoted(value)}")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("the text is not valid base64") from None


def read_file_bytes(text: str) -> bytes:
    if text == "-":
        return sys.stdin.buffer.read()
    try:
        return Path(text).read_bytes()
    except OSError as error:
        raise ValueError(f"can't read {quoted(text)} ({error.strerror or error})") from None


def to_range(value: Any) -> range:
    if isinstance(value, range):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a range such as 1:10, got {quoted(value)}")
    try:
        parts = [int(part) for part in value.split(":")]
    except ValueError:
        parts = []
    if len(parts) not in (2, 3):
        raise ValueError(f"{quoted(value)} is not a range such as 1:10 or 1:10:2")
    if len(parts) == 3 and parts[2] == 0:
        raise ValueError("the step of a range can't be 0")
    return range(*parts)


def range_text(value: range) -> str:
    text = f"{value.start}:{value.stop}"
    return text if value.step == 1 else f"{text}:{value.step}"


CONVERTERS: dict[str, Callable[[Any], Any]] = {
    "str": to_str,
    "int": to_int,
    "float": to_float,
    "bool": to_bool,
    "path": to_path,
    "datetime": to_datetime,
    "date": to_date,
    "time": to_time,
    "timedelta": to_timedelta,
    "decimal": to_decimal,
    "uuid": to_uuid,
    "bytes": to_bytes,
    "fraction": to_fraction,
    "complex": to_complex,
    "timezone": to_timezone,
    "zone": to_zone,
    "ipv4": ip_converter("IPv4Address", "an IPv4 address such as 192.0.2.1"),
    "ipv6": ip_converter("IPv6Address", "an IPv6 address such as 2001:db8::1"),
    "ipv4network": ip_converter("IPv4Network", "an IPv4 network such as 192.0.2.0/24"),
    "ipv6network": ip_converter("IPv6Network", "an IPv6 network such as 2001:db8::/32"),
    "range": to_range,
}


def convert_value(value: Any, kind: str, name: str, choices: Sequence[Any] = ()) -> Any:
    try:
        return pick_choice(value, choices) if kind == "choice" else CONVERTERS[kind](value)
    except (TypeError, ValueError) as error:
        raise ConversionError(str(error), (name,)) from None


def choice_label(choice: Any) -> str:
    return choice.name if isinstance(choice, enum.Enum) else str(choice)


def pick_choice(value: Any, choices: Sequence[Any]) -> Any:
    for choice in choices:
        if type(choice) is type(value) and choice == value:
            return choice
    label = choice_label(value)
    for choice in choices:
        if choice_label(choice) == label:
            return choice
    for choice in choices:
        if isinstance(choice, enum.Enum) and str(choice.value) == label:
            return choice
    folded = label.casefold()
    matches = [choice for choice in choices if choice_label(choice).casefold() == folded]
    if not matches:
        matches = [
            choice for choice in choices if isinstance(choice, enum.Enum) and str(choice.value).casefold() == folded
        ]
    if len(matches) == 1:
        return matches[0]
    labels = [choice_label(choice) for choice in choices]
    message = f"{quoted(label)} is not one of: {', '.join(labels)}"
    match = closest_name(label, labels)
    if match is not None:
        message += f". Did you mean {quoted(match)}?"
    raise ValueError(message)


def closest_name(name: str, names: Sequence[str]) -> str | None:
    if len(name) > LONGEST_NAME:
        return None
    matches = difflib.get_close_matches(name, names, n=1)
    return matches[0] if matches else None


def reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def finite_float(text: str) -> float:
    value = float(text)
    if math.isinf(value):
        raise ValueError(f"{quoted(text)} is too large")
    return value


def reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"{quoted(key)} appears more than once in the JSON object")
        result[key] = value
    return result


def read_json(text: str | bytes, *, unique_keys: bool = False) -> Any:
    try:
        return json.loads(
            text,
            parse_constant=reject_constant,
            parse_float=finite_float,
            object_pairs_hook=reject_duplicate_keys if unique_keys else None,
        )
    except UnicodeDecodeError:
        raise ValueError("the JSON must be UTF-8 text") from None
    except RecursionError:
        raise ValueError("the JSON is nested too deeply") from None
    except json.JSONDecodeError as error:
        raise ValueError(f"not valid JSON ({error.msg} at line {error.lineno}, column {error.colno})") from None
