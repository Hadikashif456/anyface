from __future__ import annotations

import asyncio
import dataclasses
import enum
import inspect
import re
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID

from anyface.progress import Progress

EMPTY = inspect.Parameter.empty

SIMPLE_KINDS = {
    str: "str",
    int: "int",
    float: "float",
    bool: "bool",
    Path: "path",
    datetime: "datetime",
    date: "date",
    Decimal: "decimal",
    UUID: "uuid",
}
LIST_ITEM_KINDS = {"str", "int", "float", "path"}
# These all arrive as a list of values; the function gets back the container it asked for.
CONTAINERS = (list, tuple, set, frozenset)

TRUE_WORDS = {"true", "yes", "y", "1", "on"}
FALSE_WORDS = {"false", "no", "n", "0", "off"}
DATETIME_FRACTION = re.compile(r"^(\d{4}-\d{2}-\d{2}.\d{2}:\d{2}:\d{2})[.,]([0-9]+)")
DATE_THEN_OFFSET = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{8})[+\-Zz]")


class ConversionError(ValueError):
    pass


class UnsupportedTypeError(TypeError):
    pass


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    base_type: Any
    default: Any = EMPTY
    help: str = ""
    choices: tuple[Any, ...] = ()
    item_kind: str | None = None
    optional: bool = False
    container: type = list
    # The inputs of a dataclass or Pydantic model parameter, one per field.
    fields: tuple[Param, ...] = ()

    @property
    def required(self) -> bool:
        return self.default is EMPTY

    @property
    def choice_labels(self) -> list[str]:
        return [choice_label(choice) for choice in self.choices]

    def convert(self, value: Any) -> Any:
        if self.kind == "model":
            return self.build_model(value)
        if self.kind == "list":
            items = value if isinstance(value, CONTAINERS) else [value]
            return self.container(convert_value(item, self.item_kind, self.name) for item in items)
        return convert_value(value, self.kind, self.name, self.choices)

    def build_model(self, value: Any) -> Any:
        if isinstance(value, self.base_type):
            return value
        if hasattr(value, "model_dump"):
            # The MCP SDK passes nested objects on as the validated schema model, not as a dict.
            value = value.model_dump()
        if not isinstance(value, dict):
            names = ", ".join(field.name for field in self.fields)
            raise ConversionError(f"{self.name}: expected an object with the fields {names}")

        values = {}
        for field in self.fields:
            if field.name in value:
                given = value[field.name]
                try:
                    values[field.name] = None if given is None else field.convert(given)
                except ConversionError as error:
                    raise ConversionError(f"{self.name}.{error}") from None
            elif isinstance(self.default, self.base_type):
                values[field.name] = getattr(self.default, field.name)
            elif field.required:
                raise ConversionError(f"{self.name}.{field.name}: this field is required")
            # Otherwise the class fills in its own default, so a default_factory still makes a fresh value.
        try:
            return self.base_type(**values)
        except (TypeError, ValueError) as error:
            # A __post_init__ check or a Pydantic validator can still refuse the values.
            raise ConversionError(model_error(self.name, error)) from None


@dataclass(frozen=True)
class FunctionSpec:
    name: str
    func: Callable[..., Any]
    summary: str
    description: str
    params: tuple[Param, ...]
    # The parameter typed Progress, if any. anyface fills it in, so it is not one of the inputs in params.
    progress_param: str | None = None

    @property
    def cli_name(self) -> str:
        return self.name.replace("_", "-")

    def call(self, values: dict[str, Any], progress: Progress | None = None) -> Any:
        if self.progress_param:
            values = {**values, self.progress_param: progress or Progress()}
        result = self.func(**values)
        if inspect.isawaitable(result):
            result = asyncio.run(result)
        return result


def build_spec(func: Callable[..., Any]) -> FunctionSpec:
    intro, docstring_help = parse_docstring(func.__doc__)
    try:
        hints = typing.get_type_hints(func, include_extras=True)
    except NameError as error:
        raise UnsupportedTypeError(f"{func.__name__}(): a type hint could not be resolved ({error}).") from None
    params = []
    progress_param = None

    for parameter in inspect.signature(func).parameters.values():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            raise UnsupportedTypeError(
                f"{func.__name__}() uses *{parameter.name}. anyface needs named parameters "
                "so every interface can show the same inputs."
            )
        if parameter.kind is parameter.POSITIONAL_ONLY:
            raise UnsupportedTypeError(
                f"{func.__name__}() has a positional-only parameter '{parameter.name}'. "
                "anyface passes every value by name, so remove the '/' from the signature."
            )
        annotation = hints.get(parameter.name, EMPTY)
        if split_annotated(annotation)[0] is Progress:
            progress_param = parameter.name
            continue
        params.append(build_param(parameter, annotation, docstring_help.get(parameter.name, "")))

    check_flags_are_unique(func.__name__, params)
    summary = intro.split("\n\n")[0].replace("\n", " ").strip()
    return FunctionSpec(func.__name__, func, summary, intro, tuple(params), progress_param)


def option_name(param: Param, owner: Param | None = None) -> str:
    # A model's fields become options named after the parameter, such as --size-width.
    name = f"{owner.name}_{param.name}" if owner else param.name
    return "--" + name.replace("_", "-")


def check_flags_are_unique(function: str, params: list[Param]) -> None:
    seen: set[str] = set()
    for param in params:
        for flag in [option_name(param), *(option_name(field, param) for field in param.fields)]:
            if flag in seen:
                raise UnsupportedTypeError(f"{function}(): two inputs would both use the option {flag}.")
            seen.add(flag)


def build_param(parameter: inspect.Parameter, annotation: Any, docstring_help: str) -> Param:
    annotation, outer_help = split_annotated(annotation)
    if annotation is EMPTY or annotation is Any:
        annotation = infer_type(parameter.default)

    annotation, optional = split_optional(annotation)
    # Optional[Annotated[str, "help"]] keeps its help text inside the Optional.
    annotation, inner_help = split_annotated(annotation)
    help_text = outer_help or inner_help or docstring_help
    if is_model(annotation):
        fields = model_params(annotation, parameter.name, parameter.default)
        return Param(
            parameter.name, "model", annotation, parameter.default, help_text, optional=optional, fields=fields
        )
    kind, base_type, choices, item_kind = classify(annotation, parameter.name)

    return Param(
        name=parameter.name,
        kind=kind,
        base_type=base_type,
        default=parameter.default,
        help=help_text,
        choices=choices,
        item_kind=item_kind,
        optional=optional,
        container=container_of(annotation) if kind == "list" else list,
    )


def model_error(name: str, error: Exception) -> str:
    # Pydantic lists each problem with where it happened; one short line per problem reads better.
    problems = error.errors() if hasattr(error, "errors") else None
    if not problems:
        return f"{name}: {error}"
    return "; ".join(f"{'.'.join(map(str, [name, *problem['loc']]))}: {problem['msg']}" for problem in problems)


def is_model(annotation: Any) -> bool:
    if not inspect.isclass(annotation):
        return False
    # Pydantic models are recognised by their methods, so the core never has to import pydantic.
    return dataclasses.is_dataclass(annotation) or (
        hasattr(annotation, "model_fields") and hasattr(annotation, "model_validate")
    )


def model_params(model: type, owner: str, default: Any) -> tuple[Param, ...]:
    # With a model instance as the default, its values become the fields' defaults.
    instance = default if isinstance(default, model) else None
    params = []
    for name, annotation, field_default, help_text in model_fields(model):
        if instance is not None:
            field_default = getattr(instance, name)
        field = build_param(
            inspect.Parameter(name, inspect.Parameter.KEYWORD_ONLY, default=field_default), annotation, help_text
        )
        if field.kind == "model":
            raise UnsupportedTypeError(
                f"Parameter '{owner}': {model.__name__}.{name} is a model too, and models inside models "
                "are not supported yet."
            )
        params.append(field)
    return tuple(params)


def model_fields(model: type) -> list[tuple[str, Any, Any, str]]:
    if dataclasses.is_dataclass(model):
        hints = typing.get_type_hints(model, include_extras=True)
        fields = []
        for field in dataclasses.fields(model):
            if not field.init:
                continue
            if field.default is not dataclasses.MISSING:
                default = field.default
            elif field.default_factory is not dataclasses.MISSING:
                default = field.default_factory()
            else:
                default = EMPTY
            fields.append((field.name, hints.get(field.name, EMPTY), default, ""))
        return fields

    fields = []
    for name, info in model.model_fields.items():
        default = EMPTY if info.is_required() else info.get_default(call_default_factory=True)
        # Pydantic moves Annotated metadata, such as a help string, out of the type into info.metadata.
        help_text = info.description or " ".join(item for item in info.metadata if isinstance(item, str))
        fields.append((name, info.annotation, default, help_text))
    return fields


def split_annotated(annotation: Any) -> tuple[Any, str]:
    if typing.get_origin(annotation) is not typing.Annotated:
        return annotation, ""
    base, *metadata = typing.get_args(annotation)
    help_text = " ".join(item for item in metadata if isinstance(item, str))
    if help_text:
        return base, help_text
    # No plain string: take the text from objects that carry one, such as
    # pydantic's Field(description=...) or typing_extensions.Doc(...), without importing them.
    described = (getattr(item, "description", None) or getattr(item, "documentation", None) for item in metadata)
    return base, " ".join(text for text in described if isinstance(text, str) and text)


def split_optional(annotation: Any) -> tuple[Any, bool]:
    if typing.get_origin(annotation) not in (typing.Union, types.UnionType):
        return annotation, False
    members = [arg for arg in typing.get_args(annotation) if arg is not type(None)]
    if len(members) != 1:
        raise UnsupportedTypeError(f"Unions of several types are not supported yet: {annotation!r}")
    return members[0], True


def infer_type(default: Any) -> Any:
    if default is EMPTY or default is None:
        return str
    return type(default)


def classify(annotation: Any, name: str) -> tuple[str, Any, tuple[Any, ...], str | None]:
    origin = typing.get_origin(annotation)

    if origin is typing.Literal:
        return "choice", annotation, typing.get_args(annotation), None

    if inspect.isclass(annotation) and issubclass(annotation, enum.Enum):
        return "choice", annotation, tuple(annotation), None

    if container_of(annotation) is not None:
        item_type = item_type_of(annotation, name)
        item_kind = SIMPLE_KINDS.get(item_type)
        if item_kind not in LIST_ITEM_KINDS:
            raise UnsupportedTypeError(f"Parameter '{name}': lists of {item_type!r} are not supported yet.")
        return "list", item_type, (), item_kind

    if annotation in SIMPLE_KINDS:
        return SIMPLE_KINDS[annotation], annotation, (), None

    raise UnsupportedTypeError(
        f"Parameter '{name}' has type {annotation!r}, which anyface can't turn into an input yet."
    )


def container_of(annotation: Any) -> type | None:
    container = typing.get_origin(annotation) or annotation
    return container if container in CONTAINERS else None


def item_type_of(annotation: Any, name: str) -> Any:
    args = typing.get_args(annotation)
    if typing.get_origin(annotation) is not tuple:
        return args[0] if args else str
    if not args:
        return str
    # Only tuple[X, ...] holds any number of items; tuple[int, int] has a fixed shape.
    if len(args) != 2 or args[1] is not Ellipsis:
        raise UnsupportedTypeError(
            f"Parameter '{name}': fixed-length tuples are not supported yet. Use tuple[X, ...] for any number of items."
        )
    return args[0]


def choice_label(choice: Any) -> str:
    return choice.name if isinstance(choice, enum.Enum) else str(choice)


def convert_value(value: Any, kind: str, name: str, choices: tuple[Any, ...] = ()) -> Any:
    try:
        if kind == "choice":
            return pick_choice(value, choices)
        if kind == "bool":
            return to_bool(value)
        if kind == "int":
            return int(value)
        if kind == "float":
            return float(value)
        if kind == "path":
            return Path(value)
        if kind == "datetime":
            return to_datetime(value)
        if kind == "date":
            return to_date(value)
        if kind == "decimal":
            return to_decimal(value)
        if kind == "uuid":
            return to_uuid(value)
        return str(value)
    except (TypeError, ValueError) as error:
        raise ConversionError(f"{name}: {error}") from None


def to_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected an ISO 8601 date and time, got {value!r}")
    if DATE_THEN_OFFSET.match(value):
        # Python reads "2026-12-08+05:30" as 05:30 with no timezone, so this is refused instead.
        raise ValueError(f"a timezone needs a time before it, as in 2026-12-08T00:00+05:30, got {value!r}")
    # Python 3.10 only accepts 3 or 6 fraction digits and no "Z", so both are normalized first.
    value = DATETIME_FRACTION.sub(lambda match: f"{match[1]}.{match[2][:6].ljust(6, '0')}", value)
    if value[-1:] in ("Z", "z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def to_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected an ISO 8601 date, got {value!r}")
    return date.fromisoformat(value)


def to_decimal(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise TypeError(f"expected a decimal number, got {value!r}")
    else:
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            raise ValueError(f"'{value}' is not a valid decimal number") from None
    if not number.is_finite():
        raise ValueError(f"'{value}' is not a finite decimal number")
    return number


def to_uuid(value: Any) -> UUID:
    if isinstance(value, UUID):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected a UUID string, got {value!r}")
    return UUID(value)


def pick_choice(value: Any, choices: tuple[Any, ...]) -> Any:
    label = choice_label(value)
    for choice in choices:
        if choice_label(choice) == label:
            return choice
    options = ", ".join(choice_label(choice) for choice in choices)
    raise ValueError(f"'{label}' is not one of: {options}")


def to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    word = str(value).strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise ValueError(f"'{value}' is not true or false")


PARAM_SECTIONS = {"args", "arguments", "parameters", "params"}
OTHER_SECTIONS = {"returns", "return", "yields", "raises", "examples", "example", "notes", "note", "see also"}
ENTRY_PATTERN = re.compile(r"^\*{0,2}(?P<name>\w+)\s*(\([^)]*\))?\s*:\s*(?P<text>.*)$")


def parse_docstring(doc: str | None) -> tuple[str, dict[str, str]]:
    # Reads the intro text and per-parameter help from Google or NumPy style docstrings.
    if not doc:
        return "", {}

    lines = inspect.cleandoc(doc).splitlines()
    intro: list[str] = []
    help_by_name: dict[str, str] = {}
    section = None
    numpy_style = False
    entry_indent = None
    current = None

    for index, line in enumerate(lines):
        stripped = line.strip()
        header = stripped.rstrip(":").lower()
        next_line = lines[index + 1].strip() if index + 1 < len(lines) else ""
        underlined = bool(next_line) and set(next_line) == {"-"}

        if header in PARAM_SECTIONS | OTHER_SECTIONS and (stripped.endswith(":") or underlined):
            section, numpy_style, entry_indent, current = header, underlined, None, None
            continue

        if section is None:
            intro.append(line)
            continue

        if section not in PARAM_SECTIONS or not stripped or set(stripped) == {"-"}:
            continue

        indent = len(line) - len(line.lstrip())
        if entry_indent is None:
            entry_indent = indent

        match = ENTRY_PATTERN.match(stripped)
        if indent == entry_indent and match:
            current = match.group("name")
            help_by_name[current] = "" if numpy_style else match.group("text").strip()
        elif current:
            help_by_name[current] = f"{help_by_name[current]} {stripped}".strip()

    return "\n".join(intro).strip(), help_by_name
