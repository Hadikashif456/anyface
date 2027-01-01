# Supported types

One parameter tree is built from each function's type hints. It reads text, checks JSON and writes the JSON Schema for every interface, so a value that one interface accepts means the same thing in the others.

## Single values

| Type hint | Command line and text | Web form | REST API and MCP |
| --- | --- | --- | --- |
| `str`, `int`, `float` | value | text or number box | string, integer, number |
| `bool` | `--flag` / `--no-flag` | checkbox | boolean |
| `bool \| None` | `--flag` / `--no-flag` | dropdown with an empty choice | boolean or null |
| `Path` | file path | file upload | string path, or an upload in the REST API |
| `bytes`, `bytearray` | path of a file to read | file upload | base64 text, or an upload in the REST API |
| `date`, `time`, `datetime` | ISO 8601, such as `2026-12-08T14:30:00Z` | date and time pickers | string |
| `timedelta` | `PT1H30M`, `1:30:00`, seconds, or units such as `2h`, `90 min`, `1h 30m` and `1 day` | text box | string (`duration`) or seconds |
| `Decimal`, `UUID` | value | text box | string |
| `Fraction` | `3/4` or `0.75` | text box | string |
| `complex` | `3+4j` | text box | string |
| `timezone` | `+05:30`, `UTC` or `Z` | text box | string |
| `ZoneInfo` | a name such as `Asia/Kolkata` | text box | string |
| `IPv4Address`, `IPv6Address`, `IPv4Network`, `IPv6Network` | value | text box | string |
| `range` | `1:10` or `1:10:2` | text box | string |
| `Literal[...]` or an `Enum` | one of the choices | dropdown | enum |
| `X \| None` or `Optional[X]` | optional | optional | nullable |
| `X \| Y` | the first type that fits the text | text box | any of the types |
| `Any` | JSON, or plain text | JSON box | anything |

## Groups of values

| Type hint | Command line | Web form | REST API and MCP |
| --- | --- | --- | --- |
| `list[X]`, `set[X]`, `frozenset[X]`, `deque[X]`, `tuple[X, ...]`, `Sequence[X]`, `Iterable[X]` | several values | one item per line | array |
| `list[Literal[...]]`, `list[Enum]` | several choices | one checkbox per choice | array of enum |
| `list[Path]` | several paths | multi-file upload | array of paths, or uploads in the REST API |
| `tuple[int, str]` | one value per position | one input per position | array of fixed length |
| `dict[str, X]`, `Mapping[str, X]`, `OrderedDict[str, X]`, `defaultdict[str, X]`, `Counter[str]` | `--labels key=value`, repeated | one `key=value` per line | object |
| a dataclass, Pydantic model, `TypedDict` or `NamedTuple` | one option per field, `--size-width` | grouped fields | object |
| `list[Model]`, `list[list[int]]`, `dict[str, list[int]]` | JSON | JSON box | array or object |

Parameters without a type hint take the type of their default value. Without a default either, text from the command line and the web form stays text, and the REST API and MCP pass any JSON value on as it is. The same goes for the items of a plain `list` or `dict`. Add a hint such as `float` or `list[float]` when a function needs numbers. `NewType`, type aliases and `Annotated` are looked through. An unsupported type gives a clear error when the function is registered, naming the parameter and its type.

A `defaultdict` starts missing keys from its value type, so `defaultdict[str, int]` gives `0`. It needs a value type that can be made from nothing, such as `int`, `str` or `list`.

`ZoneInfo` reads the time zones that the computer has. Windows has none, so install them there with `pip install tzdata`.

A whole number must be whole: `1.5` is refused for an `int` instead of being cut to `1`, and `true` is refused for a number.

## Ranges

A `range` is written as `START:END` or `START:END:STEP`, and the function receives a real Python `range`:

```python
@anyface
def read_rows(rows: range = range(1, 10)) -> list[int]:
    return list(rows)
```

| Text | Value | Numbers |
| --- | --- | --- |
| `1:5` | `range(1, 5)` | 1, 2, 3, 4 |
| `1:10:2` | `range(1, 10, 2)` | 1, 3, 5, 7, 9 |
| `5:1:-1` | `range(5, 1, -1)` | 5, 4, 3, 2 |

- **The end is not included**, as in Python. To include 10, write `1:11`.
- The start and the end are both required, so `5`, `:10` and `1:` are refused. A step of 0 is refused too.
- A range can start below zero, as in `--rows -5:5`.
- The REST API and MCP take the same text: `{"rows": "1:10"}`.
- A `range` that a function returns becomes a list of its numbers.
- A short text can stand for a very long range. Check `len(rows)` before you turn it into a list, above all on a server that others can reach.

## Function signatures

- Required parameters, defaults, positional-only parameters and `*args` all work. `*args` takes the remaining words on the command line and an array elsewhere.
- `async def` functions, generators and async generators work in every interface, also when the caller already runs an event loop.
- Methods, `functools.partial` objects and instances with `__call__` can be registered too.
- `**kwargs` is refused, because there would be no names to show. Use a `dict` parameter for free-form keys.

## Limits

Put limits in `Annotated`. They are checked in every interface, shown in the help text, set on the web form's inputs and written into the JSON Schema:

```python
from typing import Annotated
from anyface import Limits, anyface

@anyface
def resize(
    width: Annotated[int, "New width.", Limits(ge=1, le=10_000)],
    name: Annotated[str, Limits(max_length=80, pattern=r"^\w+$")] = "out",
): ...
```

`Limits` takes `ge`, `gt`, `le`, `lt`, `multiple_of`, `min_length`, `max_length` and `pattern`, and needs no extra package. Metadata from [annotated-types](https://github.com/annotated-types/annotated-types) (`Ge(1)`, `MaxLen(80)`, `Predicate(...)`) and Pydantic's `Field(ge=1)` works the same way, and so do Pydantic validators such as `AfterValidator`.

## Models

A model parameter gets one input per field, and the function receives an instance of it. Models can hold other models:

```python
@dataclass
class Size:
    width: Annotated[int, "Width in pixels."]
    height: int = 600

@dataclass
class Thumbnail:
    size: Size
    quality: int = 85

@anyface
def render(image: Path, thumb: Thumbnail) -> Path: ...
```

- The command line joins the names: `--thumb-size-width 200 --thumb-quality 90`.
- The web form puts a fieldset inside a fieldset.
- The REST API and MCP take `{"thumb": {"size": {"width": 200}}}`.

Defaults come from the class, or from a default instance such as `thumb: Thumbnail = Thumbnail(Size(200))`. Pydantic validators and `__post_init__` checks run as usual, and their errors are shown like any other input error. Unknown fields are refused, unless a Pydantic model sets `extra="allow"`. A model that contains itself is refused.

## Your own types

`register_type()` teaches anyface a type it doesn't know:

```python
import re
from anyface import register_type

register_type(
    re.Pattern,
    parse=re.compile,
    format=lambda pattern: pattern.pattern,
    schema={"type": "string", "format": "regex"},
)
```

- `parse` turns text into the type, and raises `ValueError` or `TypeError` with a message for the user. A failed `assert`, an `ArithmeticError` such as a division by zero, and a `LookupError` such as a missing key are reported as input errors too.
- `format` turns a value back into text, for defaults and results.
- `schema` is the JSON Schema shown in the REST API and MCP. The default is a string.
- `html_input` picks the web form's control: `text`, `email`, `url`, `tel`, `color`, `password`, `search` or `textarea`.

Register a type before the functions that use it. A type you register wins over the way anyface reads it, except for the most basic ones, such as `str`, `int`, `Path`, `date`, `Decimal` and `UUID`, which can't be registered. Pydantic's own types, such as `HttpUrl`, `EmailStr` and `SecretStr`, work without registering when Pydantic is installed.

## How an input looks

`Input` changes how a parameter is shown without changing its value:

```python
from anyface import Input

@anyface
def publish(
    notes: Annotated[str, Input(label="Release notes", placeholder="What changed?", multiline=True)],
    api_key: Annotated[str, Input(secret=True)],
): ...
```

A secret is typed into a password box and marked `writeOnly` in the JSON Schema. It is never written back into the page, its default is left out of the help text, and the web form doesn't suggest a command line that would contain it. On the command line it is an ordinary argument, so it can end up in your shell history.

## Dates and times

Datetimes are passed on with or without a timezone, as given. The web picker has no timezone, so it starts blank for a timezone-aware default, and a blank field uses that default.

## Return values

Results become plain JSON: text, numbers, lists and dicts as they are, and dataclasses, models, `Path`, dates, durations, `Decimal`, `UUID`, `Enum`, NumPy arrays and pandas or Polars data frames in their JSON form. `NaN` and infinity become `null`, because JSON has no word for them. A result that contains itself is a clear error.

A returned `bytes` value is written as it is by the command line, offered as a download by the web form, and sent as base64 by the REST API. MCP sends images as images. A returned `io.BytesIO` behaves like `bytes`, and a returned `io.StringIO` behaves like text.

A return type hint also describes the result: it becomes the response schema in the OpenAPI document and the output schema of the MCP tool.

## Help text

Write help text with `Annotated`:

```python
def resize(width: Annotated[int, "New width in pixels."] = 800): ...
```

`Annotated[int, Field(description="...")]` from Pydantic and `Annotated[int, Doc("...")]` from `typing_extensions` work too, and a plain string wins if a parameter has both.

Or keep the docstrings you already have. Google, NumPy and Sphinx (`:param width:`) styles all work. The first paragraph becomes the function's description.
