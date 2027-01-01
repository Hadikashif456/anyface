from __future__ import annotations

import collections
import collections.abc
import contextlib
import dataclasses
import enum
import inspect
import types
import typing
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

from anyface.convert import CONVERTERS, choice_label, pick_choice, quoted, read_file_bytes, read_json
from anyface.errors import ConversionError, Key, PathPart, UnsupportedTypeError
from anyface.inputs import PLAIN, Input, read_input
from anyface.limits import Limits, read_limits
from anyface.registry import CustomType, custom_type, pydantic_check

EMPTY = inspect.Parameter.empty
JSON = ""
FORM = "form"
COMMAND_LINE = "command line"

SCALAR_KINDS: dict[Any, str] = {
    str: "str",
    int: "int",
    float: "float",
    bool: "bool",
    Path: "path",
    datetime: "datetime",
    date: "date",
    time: "time",
    timedelta: "timedelta",
    Decimal: "decimal",
    UUID: "uuid",
    bytes: "bytes",
    range: "range",
}
TEXT_KINDS = {
    ("fractions", "Fraction"): "fraction",
    ("builtins", "complex"): "complex",
    ("builtins", "bytearray"): "bytes",
    ("datetime", "timezone"): "timezone",
    ("zoneinfo", "ZoneInfo"): "zone",
    ("ipaddress", "IPv4Address"): "ipv4",
    ("ipaddress", "IPv6Address"): "ipv6",
    ("ipaddress", "IPv4Network"): "ipv4network",
    ("ipaddress", "IPv6Network"): "ipv6network",
}
CONTAINERS = (list, tuple, set, frozenset, collections.deque)
DICTS = (dict, collections.OrderedDict, collections.defaultdict, collections.Counter)
FACTORIES = (str, int, float, bool, complex, bytes, Decimal, dict, *CONTAINERS, *DICTS[1:])
VALUE_ERRORS = (TypeError, ValueError, AssertionError, ArithmeticError, LookupError)
ABSTRACT_CONTAINERS: dict[Any, type] = {
    collections.abc.Sequence: list,
    collections.abc.MutableSequence: list,
    collections.abc.Collection: list,
    collections.abc.Iterable: list,
    collections.abc.Set: set,
    collections.abc.MutableSet: set,
}
ABSTRACT_MAPPINGS = (collections.abc.Mapping, collections.abc.MutableMapping)
STRUCTURED_KINDS = {"model", "list", "tuple", "dict", "any"}
KEY_KINDS = {"str", "int", "float", "bool", "date", "datetime", "uuid", "choice", "path", "decimal"}
NATIVE_TYPES: dict[str, tuple[type, ...]] = {
    "str": (str,),
    "int": (int,),
    "float": (float,),
    "bool": (bool,),
    "list": CONTAINERS,
    "tuple": (list, tuple),
    "dict": (dict,),
    "model": (dict,),
}
TEXT_ORDER = {"int": 0, "float": 1, "decimal": 2, "bool": 3, "path": 5, "any": 6, "str": 7}
KIND_WORDS = {
    "str": "text",
    "int": "a whole number",
    "float": "a number",
    "bool": "true or false",
    "path": "a file path",
    "bytes": "a file",
    "datetime": "a date and time",
    "date": "a date",
    "time": "a time",
    "timedelta": "a duration",
    "decimal": "a decimal number",
    "uuid": "a UUID",
    "fraction": "a fraction",
    "complex": "a complex number",
    "timezone": "a timezone offset",
    "zone": "a time zone",
    "ipv4": "an IPv4 address",
    "ipv6": "an IPv6 address",
    "ipv4network": "an IPv4 network",
    "ipv6network": "an IPv6 network",
    "range": "a range",
    "list": "a list",
    "tuple": "a list",
    "dict": "an object",
    "model": "an object",
}
TYPED_DICT_MARKERS = {"Required", "NotRequired", "ReadOnly"}


@dataclass(frozen=True)
class Param:
    name: str
    kind: str
    base_type: Any
    default: Any = EMPTY
    help: str = ""
    choices: tuple[Any, ...] = ()
    item: Param | None = None
    key: Param | None = None
    optional: bool = False
    container: type = list
    factory: Any = None
    fields: tuple[Param, ...] = ()
    options: tuple[Param, ...] = ()
    limits: Limits | None = None
    custom: CustomType | None = None
    check: Callable[[Any], Any] | None = None
    attribute: str = ""
    variadic: bool = False
    input: Input = PLAIN
    loose: bool = False

    @property
    def required(self) -> bool:
        return self.default is EMPTY

    @property
    def item_kind(self) -> str | None:
        return self.item.kind if self.item else None

    @property
    def choice_labels(self) -> list[str]:
        return [choice_label(choice) for choice in self.choices]

    @property
    def is_structured(self) -> bool:
        return self.kind in STRUCTURED_KINDS or any(option.is_structured for option in self.options)

    @property
    def is_file(self) -> bool:
        return self.kind in ("path", "bytes")

    @property
    def takes_files(self) -> bool:
        return self.is_file or (self.kind == "list" and self.item is not None and self.item.is_file)

    @property
    def takes_lines(self) -> bool:
        return self.kind == "list" and self.item is not None and not self.item.is_structured

    @property
    def is_secret(self) -> bool:
        return self.input.secret or (self.custom is not None and self.custom.html_input == "password")

    @property
    def has_secret(self) -> bool:
        inner = (*self.fields, *self.options, *(param for param in (self.item, self.key) if param is not None))
        return self.is_secret or any(param.has_secret for param in inner)

    def names_a_path(self, given: Any) -> bool:
        if given is None:
            return False
        if self.kind == "path":
            return True
        if isinstance(given, str) and self.is_structured:
            with contextlib.suppress(ValueError):
                given = read_json(given)
        if self.kind == "union":
            return any(option.names_a_path(given) for option in self.options)
        if self.kind == "model":
            return isinstance(given, dict) and any(field.names_a_path(given.get(field.name)) for field in self.fields)
        if self.kind == "tuple" and isinstance(given, (list, tuple)):
            return any(field.names_a_path(item) for field, item in zip(self.fields, given, strict=False))
        if self.item is None:
            return False
        items = given.values() if isinstance(given, dict) else given if isinstance(given, CONTAINERS) else [given]
        has_path_keys = self.key is not None and self.key.kind == "path" and bool(given)
        return has_path_keys or any(self.item.names_a_path(item) for item in items)

    def got_untyped_text(self, value: Any) -> bool:
        if self.loose:
            return isinstance(value, str)
        if self.item is None or not self.item.loose or not isinstance(value, (dict, *CONTAINERS)):
            return False
        return any(isinstance(item, str) for item in (value.values() if isinstance(value, dict) else value))

    def value_in(self, owner: Any) -> Any:
        if isinstance(owner, dict):
            return owner.get(self.name)
        if isinstance(owner, tuple) and not hasattr(owner, "_fields"):
            return owner[int(self.name) - 1]
        return getattr(owner, self.attribute or self.name)

    def convert(self, value: Any) -> Any:
        if self.kind == "bytes" or self.item_kind == "bytes":
            return self.read(value)
        is_text = isinstance(value, str) or (
            self.takes_lines and isinstance(value, CONTAINERS) and all(isinstance(item, str) for item in value)
        )
        return self.read(value, source=FORM if is_text else JSON)

    def parse(self, text: Any, source: str = FORM) -> Any:
        return self.read(text, source=source)

    def read(self, value: Any, path: tuple[PathPart, ...] | None = None, source: str = JSON) -> Any:
        path = (self.name,) if path is None else path
        if self.loose and source == JSON:
            return value
        if value is None and self.kind != "any":
            if self.optional:
                return None
            raise ConversionError("a value is required, not null", path)
        try:
            result = getattr(self, f"read_{self.kind}", self.read_scalar)(value, path, source)
            if self.check is not None:
                result = self.check(result)
        except ConversionError:
            raise
        except VALUE_ERRORS as error:
            raise ConversionError(error_text(error), path) from None
        problem = self.limits.problem(result) if self.limits else None
        if problem:
            raise ConversionError(problem, path)
        return result

    def read_scalar(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        if self.kind == "bytes" and source and isinstance(value, str):
            value = read_file_bytes(value) if source == COMMAND_LINE else value.encode()
        result = CONVERTERS[self.kind](value)
        return bytearray(result) if self.base_type is bytearray else result

    def read_choice(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        return pick_choice(value, self.choices)

    def read_any(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        if not source or not isinstance(value, str):
            return value
        try:
            return read_json(value)
        except ValueError:
            return value

    def read_custom(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        assert self.custom is not None
        if is_instance(value, self.base_type):
            return value
        if self.custom.takes_text:
            if not isinstance(value, str):
                raise TypeError(f"expected text, got {quoted(value)}")
        elif source and isinstance(value, str):
            value = read_json(value)
        return self.custom.parse(value)

    def read_list(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        assert self.item is not None
        if source and isinstance(value, list) and len(value) == 1 and self.item.kind in ("model", "dict"):
            value = value[0]
        if isinstance(value, str) and source:
            if value.lstrip().startswith("["):
                value, source = read_json(value), JSON
            else:
                value = [value]
        if not isinstance(value, CONTAINERS):
            raise TypeError(f"expected a list, got {quoted(value)}")
        items = [self.item.read(item, (*path, index), source) for index, item in enumerate(value)]
        try:
            return self.container(items)
        except TypeError as error:
            raise ConversionError(f"these items can't be put in a {self.container.__name__} ({error})", path) from None

    def read_tuple(self, value: Any, path: tuple[PathPart, ...], source: str) -> tuple[Any, ...]:
        if isinstance(value, str) and source:
            value, source = read_json(value), JSON
        if isinstance(value, dict):
            value = [value[field.name] for field in self.fields if field.name in value]
        if not isinstance(value, (list, tuple)) or len(value) != len(self.fields):
            got = str(len(value)) if isinstance(value, (list, tuple)) else quoted(value)
            raise TypeError(f"expected {len(self.fields)} values, got {got}")
        return tuple(
            field.read(item, (*path, index), source)
            for index, (field, item) in enumerate(zip(self.fields, value, strict=True))
        )

    def read_dict(self, value: Any, path: tuple[PathPart, ...], source: str) -> dict[Any, Any]:
        assert self.item is not None and self.key is not None
        if isinstance(value, str) and source and value.lstrip().startswith("{"):
            value, source = read_json(value), JSON
        if isinstance(value, dict):
            pairs = list(value.items())
        elif source:
            pairs = [split_pair(line, path) for line in as_lines(value)]
        else:
            raise TypeError(f"expected an object, got {quoted(value)}")
        values: dict[Any, Any] = {}
        for key, item in pairs:
            converted_key = self.key.read(key, path, FORM if isinstance(key, str) else JSON)
            if converted_key in values:
                raise ConversionError(f"duplicate key {quoted(key)}", path)
            values[converted_key] = self.item.read(item, (*path, Key(key)), source)
        if self.container is collections.defaultdict:
            return collections.defaultdict(self.factory, values)
        return values if self.container is dict else self.container(values)

    def read_model(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        if is_instance(value, self.base_type):
            return value
        if isinstance(value, str) and source:
            value, source = read_json(value), JSON
        names = [field.name for field in self.fields]
        if not isinstance(value, dict):
            raise TypeError(f"expected an object with the fields {', '.join(names)}")

        extra = {name: item for name, item in value.items() if name not in names}
        if extra and not allows_extra(self.base_type):
            raise ConversionError(
                f"there is no such field; the fields are {', '.join(names)}", (*path, next(iter(extra)))
            )
        values: dict[str, Any] = dict(extra)
        for field in self.fields:
            if field.name in value:
                values[field.name] = field.read(value[field.name], (*path, field.name), source)
            elif has_values(self.default, self.base_type):
                if not isinstance(self.default, dict) or field.name in self.default:
                    values[field.name] = field.value_in(self.default)
            elif field.required:
                raise ConversionError("this field is required", (*path, field.name))
        try:
            return self.base_type(**values)
        except VALUE_ERRORS as error:
            raise model_error(error, path) from None

    def read_union(self, value: Any, path: tuple[PathPart, ...], source: str) -> Any:
        options = self.text_options(value) if source and isinstance(value, str) else self.json_options(value)
        has_text_option = isinstance(value, str) and any(option.kind in ("str", "any") for option in options)
        errors: list[ConversionError] = []
        for option in options:
            if has_text_option and option.kind == "choice" and value not in option.choices:
                continue
            try:
                return option.read(value, path, source)
            except ConversionError as error:
                errors.append(error)
        if len(errors) == 1:
            raise errors[0]
        raise ConversionError(f"expected {self.words()}, got {quoted(value)}", path)

    def text_options(self, value: str) -> list[Param]:
        looks_like_json = value.lstrip()[:1] in ("[", "{")
        fitting = [
            option
            for option in self.options
            if looks_like_json or option.kind == "any" or option.kind not in STRUCTURED_KINDS
        ]
        return sorted(fitting or self.options, key=lambda option: TEXT_ORDER.get(option.kind, 4))

    def json_options(self, value: Any) -> list[Param]:
        fitting = [option for option in self.options if option.accepts_natively(value)]
        if isinstance(value, str):
            fitting = sorted(fitting, key=lambda option: TEXT_ORDER.get(option.kind, 4))
        return fitting or list(self.options)

    def accepts_natively(self, value: Any) -> bool:
        if self.kind == "any":
            return True
        if isinstance(value, bool):
            return self.kind == "bool" or (self.kind == "choice" and any(value is choice for choice in self.choices))
        if self.kind == "choice":
            return isinstance(value, str) or any(type(item) is type(value) and item == value for item in self.choices)
        if self.kind in NATIVE_TYPES:
            return isinstance(value, NATIVE_TYPES[self.kind]) or is_instance(value, self.base_type)
        return isinstance(value, str) or is_instance(value, self.base_type)

    def words(self) -> str:
        if self.kind == "union":
            words = [option.words() for option in self.options]
            return ", ".join(words[:-1]) + f" or {words[-1]}"
        if self.kind == "choice":
            return f"one of {', '.join(self.choice_labels)}"
        return KIND_WORDS.get(self.kind) or getattr(self.base_type, "__name__", "a value")


def is_instance(value: Any, base_type: Any) -> bool:
    if not inspect.isclass(base_type) or typing.is_typeddict(base_type):
        return False
    return isinstance(value, base_type)


def has_values(default: Any, model: Any) -> bool:
    return isinstance(default, dict) if typing.is_typeddict(model) else is_instance(default, model)


def allows_extra(model: Any) -> bool:
    return hasattr(model, "model_validate") and model.model_config.get("extra") == "allow"


def problem_message(problem: dict[str, Any]) -> str:
    if problem.get("type") in ("value_error", "assertion_error"):
        ctx = problem.get("ctx")
        if isinstance(ctx, dict) and "error" in ctx:
            text = str(ctx["error"])
            if text:
                return text
    return str(problem["msg"])


def problem_text(problem: dict[str, Any]) -> str:
    place = ".".join(map(str, problem["loc"]))
    message = problem_message(problem)
    return f"{place}: {message}" if place else message


def listed_problems(error: Any) -> list[dict[str, Any]]:
    return list(error.errors()) if callable(getattr(error, "errors", None)) else []


def own_words(error: Exception) -> str:
    name = type(error).__name__
    if isinstance(error, (ArithmeticError, LookupError)):
        return f"{name}: {error}"
    return str(error) or name


def error_text(error: Exception) -> str:
    problems = listed_problems(error)
    if problems:
        return "; ".join(problem_text(problem) for problem in problems)
    return own_words(error)


def model_error(error: Exception, path: tuple[PathPart, ...]) -> ConversionError:
    problems = listed_problems(error)
    if not problems:
        return ConversionError(own_words(error), path)
    message = "; ".join([problem_message(problems[0]), *(problem_text(problem) for problem in problems[1:])])
    return ConversionError(message, (*path, *problems[0]["loc"]))


def as_lines(value: Any) -> list[str]:
    if isinstance(value, str):
        return [line for line in value.splitlines() if line.strip()]
    if isinstance(value, CONTAINERS):
        return [str(line) for line in value]
    raise TypeError(f"expected key=value pairs, got {quoted(value)}")


def split_pair(line: str, path: tuple[PathPart, ...]) -> tuple[str, str]:
    key, sign, item = line.partition("=")
    if not sign:
        raise ConversionError(f"expected key=value, got {line!r}", path)
    if not key.strip():
        raise ConversionError(f"a key is missing before the = in {line!r}", path)
    return key.strip(), item.strip()


@dataclass(frozen=True)
class Scope:
    seen: tuple[Any, ...] = ()
    output: bool = False


INPUT = Scope()
OUTPUT = Scope(output=True)


@dataclass(frozen=True)
class Field:
    name: str
    annotation: Any
    default: Any = EMPTY
    help: str = ""
    attribute: str = ""


def build_param(name: str, annotation: Any, default: Any = EMPTY, help: str = "", scope: Scope = INPUT) -> Param:
    annotation, metadata = unwrap(annotation)
    loose = annotation is EMPTY and (default is EMPTY or default is None)
    if annotation is EMPTY:
        annotation, _ = unwrap(infer_type(default))

    annotation, optional = split_optional(annotation)
    if optional:
        annotation, inner = unwrap(annotation)
        metadata = [*metadata, *inner]

    param = classify(name, annotation, default, scope)
    return replace(
        param,
        default=default,
        help=help_from(metadata) or help,
        optional=optional or param.optional,
        limits=read_limits(metadata),
        input=read_input(metadata),
        check=None if scope.output else pydantic_check(annotation, metadata),
        loose=loose,
    )


def classify(name: str, annotation: Any, default: Any, scope: Scope) -> Param:
    origin = typing.get_origin(annotation)

    custom = custom_type(annotation)
    if custom is not None:
        return Param(name, "custom", annotation, custom=custom)
    if annotation is Any or annotation is object:
        return Param(name, "any", Any, optional=True)
    if origin is typing.Literal:
        values = typing.get_args(annotation)
        choices = tuple(value for value in values if value is not None)
        return Param(name, "choice", annotation, choices=choices, optional=None in values)
    if inspect.isclass(annotation) and issubclass(annotation, enum.Enum):
        return Param(name, "choice", annotation, choices=tuple(annotation))
    if origin in (typing.Union, types.UnionType):
        options = tuple(build_param(name, member, scope=scope) for member in typing.get_args(annotation))
        return Param(name, "union", annotation, options=options)
    if is_model(annotation):
        if annotation in scope.seen:
            raise UnsupportedTypeError(
                f"Parameter '{name}': {annotation.__name__} contains itself, which anyface can't turn into inputs."
            )
        inner = replace(scope, seen=(*scope.seen, annotation))
        return Param(name, "model", annotation, fields=model_params(annotation, default, inner))

    base = origin or annotation
    if base in DICTS or base in ABSTRACT_MAPPINGS:
        return classify_dict(name, annotation, base if base in DICTS else dict, scope)
    container = ABSTRACT_CONTAINERS.get(base, base if base in CONTAINERS else None)
    if container is not None:
        return classify_list(name, annotation, container, scope)
    if annotation in SCALAR_KINDS:
        return Param(name, SCALAR_KINDS[annotation], annotation)
    if inspect.isclass(annotation) and (annotation.__module__, annotation.__qualname__) in TEXT_KINDS:
        return Param(name, TEXT_KINDS[annotation.__module__, annotation.__qualname__], annotation)
    raise UnsupportedTypeError(
        f"Parameter '{name}' has type {type_name(annotation)}, which anyface can't turn into an input yet. "
        "Use register_type() to teach it this type."
    )


def classify_dict(name: str, annotation: Any, container: type, scope: Scope) -> Param:
    args = typing.get_args(annotation)
    if container is collections.Counter:
        key_type, value_type = (args or (str,))[0], int
    else:
        key_type, value_type = args or (str, Any if scope.output else EMPTY)
    key = build_param(name, key_type, scope=scope)
    if key.kind not in KEY_KINDS:
        raise UnsupportedTypeError(
            f"Parameter '{name}': {type_name(key_type)} can't be a mapping's key here. Use str, int or an Enum."
        )
    item = build_param(name, value_type, scope=scope)
    factory = default_factory(name, value_type) if container is collections.defaultdict and not scope.output else None
    return Param(name, "dict", item.base_type, item=item, key=key, container=container, factory=factory)


def default_factory(name: str, value_type: Any) -> Any:
    plain, _ = unwrap(value_type)
    factory = typing.get_origin(plain) or plain
    if factory in FACTORIES:
        return factory
    shown = "without a value type" if value_type is EMPTY else f"of {type_name(plain)}"
    raise UnsupportedTypeError(
        f"Parameter '{name}': a defaultdict {shown} has no default to start from. "
        "Use a value type such as int, str or list, as in defaultdict[str, int]."
    )


def classify_list(name: str, annotation: Any, container: type, scope: Scope) -> Param:
    args = typing.get_args(annotation)
    if container is tuple and args and not (len(args) == 2 and args[1] is Ellipsis):
        fields = tuple(build_param(str(index), arg, scope=scope) for index, arg in enumerate(args, start=1))
        return Param(name, "tuple", annotation, fields=fields, container=tuple)
    item = build_param(name, args[0] if args else Any if scope.output else EMPTY, scope=scope)
    return Param(name, "list", item.base_type, item=item, choices=item.choices, container=container)


def unwrap(annotation: Any) -> tuple[Any, list[Any]]:
    metadata: list[Any] = []
    while True:
        origin = typing.get_origin(annotation)
        if origin is typing.Annotated:
            annotation, *extra = typing.get_args(annotation)
            metadata = [*extra, *metadata]
        elif hasattr(annotation, "__supertype__"):
            annotation = annotation.__supertype__
        elif type(annotation).__name__ == "TypeAliasType":
            annotation = annotation.__value__
        elif type(origin).__name__ == "TypeAliasType":
            annotation = origin.__value__[typing.get_args(annotation)]
        elif getattr(origin, "_name", None) in TYPED_DICT_MARKERS:
            annotation = typing.get_args(annotation)[0]
        else:
            return annotation, metadata


def help_from(metadata: list[Any]) -> str:
    text = " ".join(item for item in metadata if isinstance(item, str))
    if text:
        return text
    described = (getattr(item, "description", None) or getattr(item, "documentation", None) for item in metadata)
    return " ".join(text for text in described if isinstance(text, str) and text)


def split_optional(annotation: Any) -> tuple[Any, bool]:
    if typing.get_origin(annotation) not in (typing.Union, types.UnionType):
        return annotation, False
    args = typing.get_args(annotation)
    members = tuple(arg for arg in args if arg is not type(None))
    if len(members) == len(args):
        return annotation, False
    if len(members) == 1:
        return members[0], True
    return typing.Union[members], True  # noqa: UP007


def infer_type(default: Any) -> Any:
    if default is EMPTY or default is None:
        return str
    return type(default)


def type_name(annotation: Any) -> str:
    return annotation.__qualname__ if inspect.isclass(annotation) else str(annotation)


def is_model(annotation: Any) -> bool:
    if not inspect.isclass(annotation):
        return False
    return (
        dataclasses.is_dataclass(annotation)
        or typing.is_typeddict(annotation)
        or is_named_tuple(annotation)
        or (hasattr(annotation, "model_fields") and hasattr(annotation, "model_validate"))
    )


def is_named_tuple(annotation: type) -> bool:
    return issubclass(annotation, tuple) and hasattr(annotation, "_fields") and hasattr(annotation, "_field_defaults")


def model_params(model: Any, default: Any, scope: Scope) -> tuple[Param, ...]:
    params = []
    try:
        fields = output_fields(model) if scope.output else input_fields(model)
    except NameError as error:
        raise UnsupportedTypeError(f"{type_name(model)}: a type hint could not be resolved ({error}).") from None
    for field in fields:
        param = build_param(field.name, field.annotation, field.default, field.help, scope)
        param = replace(param, attribute=field.attribute)
        if has_values(default, model) and (not isinstance(default, dict) or field.name in default):
            param = replace(param, default=param.value_in(default))
        params.append(param)
    return tuple(params)


def input_fields(model: Any) -> list[Field]:
    if hasattr(model, "model_validate"):
        return pydantic_fields(model)
    hints = typing.get_type_hints(model, include_extras=True)
    if typing.is_typeddict(model):
        required = model.__required_keys__
        return [Field(name, hint, EMPTY if name in required else None) for name, hint in hints.items()]
    if not dataclasses.is_dataclass(model):
        defaults = model._field_defaults
        return [Field(name, hints.get(name, EMPTY), defaults.get(name, EMPTY)) for name in model._fields]

    fields = []
    for field in dataclasses.fields(model):
        if not field.init:
            continue
        default: Any = EMPTY
        if field.default is not dataclasses.MISSING:
            default = field.default
        elif field.default_factory is not dataclasses.MISSING:
            default = field.default_factory()
        fields.append(Field(field.name, hints.get(field.name, EMPTY), default))
    return fields


def output_fields(model: Any) -> list[Field]:
    if hasattr(model, "model_validate"):
        computed = [Field(name, info.return_type) for name, info in model.model_computed_fields.items()]
        return [
            Field(name, info.annotation, help=info.description or "") for name, info in model.model_fields.items()
        ] + computed
    if dataclasses.is_dataclass(model):
        hints = typing.get_type_hints(model, include_extras=True)
        return [Field(field.name, hints.get(field.name, Any)) for field in dataclasses.fields(model)]
    return input_fields(model)


def pydantic_fields(model: Any) -> list[Field]:
    by_name = model.model_config.get("populate_by_name") or model.model_config.get("validate_by_name")
    fields = []
    for name, info in model.model_fields.items():
        help_text = info.description or " ".join(item for item in info.metadata if isinstance(item, str))
        limits = [item for item in info.metadata if not hasattr(item, "__get_pydantic_core_schema__")]
        annotation = typing.Annotated[(info.annotation, *limits)] if limits else info.annotation
        alias = info.validation_alias if isinstance(info.validation_alias, str) else info.alias
        shown = name if by_name or not alias else alias
        default = EMPTY if info.is_required() else pydantic_default(info)
        fields.append(Field(shown, annotation, default, help_text, name))
    return fields


def pydantic_default(info: Any) -> Any:
    try:
        return info.get_default(call_default_factory=True)
    except (TypeError, ValueError):
        return None
