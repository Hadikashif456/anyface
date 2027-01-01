from __future__ import annotations

import collections.abc
import functools
import inspect
import keyword
import re
import sys
import typing
import warnings
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from anyface.convert import choice_label, convert_value, pick_choice
from anyface.docstrings import parse_docstring
from anyface.errors import ConversionError, UnsupportedTypeError
from anyface.params import CONTAINERS, EMPTY, OUTPUT, Param, build_param, unwrap
from anyface.progress import Progress

if TYPE_CHECKING:
    from anyface.execution import Execution

__all__ = [
    "CONTAINERS",
    "ConversionError",
    "FunctionSpec",
    "Param",
    "UnsupportedTypeError",
    "build_spec",
    "choice_label",
    "convert_value",
    "option_name",
]

INTERFACES = ("cli", "web", "api", "mcp")
STREAM_TYPES = (
    collections.abc.Iterator,
    collections.abc.Iterable,
    collections.abc.Generator,
    collections.abc.AsyncIterator,
    collections.abc.AsyncIterable,
    collections.abc.AsyncGenerator,
)


@dataclass(frozen=True)
class FunctionSpec:
    name: str
    func: Callable[..., Any]
    summary: str
    description: str
    params: tuple[Param, ...]
    progress_param: str | None = None
    is_generator: bool = False
    is_async_generator: bool = False
    returns: Param | None = None
    positional: tuple[str, ...] = ()
    variadic: str | None = None
    is_async: bool = False
    timeout: float | None = None
    interfaces: frozenset[str] = frozenset(INTERFACES)
    read_only: bool | None = None
    destructive: bool | None = None
    idempotent: bool | None = None
    examples: str = ""

    @property
    def description_with_examples(self) -> str:
        if not self.examples:
            return self.description
        fence = "`" * max([3, *(len(run) + 1 for run in re.findall(r"`+", self.examples))])
        block = f"Examples:\n\n{fence}text\n{self.examples}\n{fence}"
        return f"{self.description}\n\n{block}" if self.description else block

    @property
    def cli_name(self) -> str:
        return self.name.replace("_", "-")

    @property
    def streams(self) -> bool:
        return self.is_generator or self.is_async_generator

    def start(self, values: dict[str, Any], progress: Progress | None = None) -> Any:
        values = dict(values)
        if self.progress_param:
            values[self.progress_param] = progress or Progress()
        extra = values.pop(self.variadic, ()) if self.variadic else ()
        if extra or any(name in self.positional for name in values):
            defaults = {param.name: param.default for param in self.params}
            given = [name for name in self.positional if name in values]
            needed = self.positional if extra else self.positional[: self.positional.index(given[-1]) + 1]
            args = [values.pop(name) if name in values else defaults[name] for name in needed]
            return self.func(*args, *extra, **values)
        return self.func(**values)

    def iterate(self, values: dict[str, Any], progress: Progress | None = None) -> Iterator[Any]:
        return self.execution(values, progress).iterate()

    def call(self, values: dict[str, Any], progress: Progress | None = None) -> Any:
        from anyface.execution import outside_loop

        call = self.execution(values, progress).call
        return outside_loop(call) if self.is_async else call()

    def execution(self, values: dict[str, Any], progress: Progress | None = None) -> Execution:
        from anyface.execution import Execution

        execution = Execution(self, values)
        if progress is not None:
            execution.progress = progress
        return execution


def build_spec(
    func: Callable[..., Any],
    name: str | None = None,
    description: str | None = None,
    *,
    timeout: float | None = None,
    interfaces: Iterable[str] = INTERFACES,
    read_only: bool | None = None,
    destructive: bool | None = None,
    idempotent: bool | None = None,
) -> FunctionSpec:
    target = signature_source(func)
    name = name or function_name(func)
    if not name.isidentifier():
        raise ValueError(f"{name!r} can't be used as a name. Use letters, digits and underscores.")
    if timeout is not None and not timeout > 0:
        raise ValueError(f"{name}(): timeout must be more than 0 seconds, not {timeout!r}.")
    shown_in = frozenset([interfaces] if isinstance(interfaces, str) else interfaces)
    if not shown_in or not shown_in <= set(INTERFACES):
        raise ValueError(f"{name}(): interfaces must name one or more of {', '.join(INTERFACES)}.")
    signature = inspect.signature(func)
    hints = type_hints(target, name, [*signature.parameters])
    intro, docstring_help, examples = parse_docstring(description or documentation(func, target))
    if description:
        _, original_help, original_examples = parse_docstring(documentation(func, target))
        docstring_help = {**original_help, **docstring_help}
        examples = examples or original_examples

    params: list[Param] = []
    positional: list[str] = []
    positional_only: list[str] = []
    progress_param = variadic = None
    for parameter in signature.parameters.values():
        if parameter.kind is parameter.VAR_KEYWORD:
            raise UnsupportedTypeError(
                f"{name}() uses **{parameter.name}. anyface needs named parameters so every interface can show "
                "the same inputs. A dict parameter can take any keys."
            )
        if parameter.kind in (parameter.POSITIONAL_ONLY, parameter.POSITIONAL_OR_KEYWORD):
            positional.append(parameter.name)
        if parameter.kind is parameter.POSITIONAL_ONLY:
            positional_only.append(parameter.name)
        annotation = hints.get(parameter.name, EMPTY)
        if unwrap(annotation)[0] is Progress:
            progress_param = parameter.name
            continue
        help_text = docstring_help.get(parameter.name, "")
        if parameter.kind is parameter.VAR_POSITIONAL:
            variadic = parameter.name
            params.append(build_variadic(parameter.name, annotation, help_text))
            continue
        params.append(build_param(parameter.name, annotation, parameter.default, help_text))

    check_flags_are_unique(name, params)
    check_limits_can_be_met(name, params)
    warn_default_outside_limits(name, params)
    warn_default_not_a_choice(name, params)
    warn_default_of_wrong_type(name, params)
    is_generator = inspect.isgeneratorfunction(target)
    is_async_generator = inspect.isasyncgenfunction(target)
    return FunctionSpec(
        name,
        func,
        intro.split("\n\n")[0].replace("\n", " ").strip(),
        intro,
        tuple(params),
        progress_param,
        is_generator=is_generator,
        is_async_generator=is_async_generator,
        returns=build_returns(hints.get("return", EMPTY), is_generator or is_async_generator),
        positional=tuple(positional if variadic else positional_only),
        variadic=variadic,
        is_async=is_async_generator or inspect.iscoroutinefunction(target),
        timeout=timeout,
        interfaces=shown_in,
        read_only=read_only,
        destructive=destructive,
        idempotent=idempotent,
        examples=examples,
    )


def build_variadic(name: str, annotation: Any, help_text: str) -> Param:
    item, metadata = unwrap(annotation)
    annotated: Any = typing.Annotated[(item, *metadata)] if metadata else item
    container: Any = tuple if annotation is EMPTY else tuple.__class_getitem__((annotated, ...))
    param = build_param(name, container, (), help_text)
    item_help = param.item.help if param.item else ""
    return replace(param, variadic=True, help=item_help or param.help)


def build_returns(annotation: Any, streams: bool) -> Param | None:
    annotation, _ = unwrap(annotation)
    if streams:
        args = typing.get_args(annotation)
        annotation = args[0] if args and typing.get_origin(annotation) in STREAM_TYPES else EMPTY
    if annotation is EMPTY or annotation is Any:
        return None
    if annotation is None or annotation is type(None):
        return Param("result", "none", None)
    try:
        return build_param("result", annotation, scope=OUTPUT)
    except UnsupportedTypeError:
        return None


def signature_source(func: Callable[..., Any]) -> Any:
    while isinstance(func, functools.partial):
        func = func.func
    if not inspect.isroutine(func) and not inspect.isclass(func) and callable(func):
        return type(func).__call__
    return func


def function_name(func: Any) -> str:
    while isinstance(func, functools.partial):
        func = func.func
    name = getattr(func, "__name__", None)
    if name is None:
        return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", type(func).__name__).lower()
    return "function" if name == "<lambda>" else str(name)


def documentation(func: Any, target: Any) -> str | None:
    text: str | None = target.__doc__
    if isinstance(func, functools.partial) or func is target:
        return text
    return text or type(func).__doc__


def type_hints(target: Any, name: str, params: list[str]) -> dict[str, Any]:
    try:
        return typing.get_type_hints(target, include_extras=True)
    except (NameError, AttributeError, TypeError):
        pass
    hints: dict[str, Any] = {}
    for key in [*params, "return"]:
        try:
            hints.update(single_hint(target, key))
        except (NameError, AttributeError, TypeError) as error:
            if key != "return":
                raise UnsupportedTypeError(
                    f"{name}(): the type hint of '{key}' could not be resolved ({error})."
                ) from None
    return hints


def single_hint(target: Any, key: str) -> dict[str, Any]:
    source = inspect.unwrap(target)
    annotations = raw_annotations(source)
    if key not in annotations:
        return {}
    holder = type("Holder", (), {"__annotations__": {key: annotations[key]}})
    return typing.get_type_hints(holder, getattr(source, "__globals__", {}), None, include_extras=True)


def raw_annotations(source: Any) -> dict[str, Any]:
    if sys.version_info >= (3, 14):
        import annotationlib

        return dict(annotationlib.get_annotations(source, format=annotationlib.Format.FORWARDREF))
    return dict(getattr(source, "__annotations__", {}))


def option_name(param: Param, owner: str = "") -> str:
    name = f"{owner}_{param.name}" if owner else param.name
    if keyword.iskeyword(param.name.removesuffix("_")):
        name = name.removesuffix("_")
    return "--" + name.replace("_", "-")


def legacy_option_name(param: Param, owner: str = "") -> str | None:
    name = f"{owner}_{param.name}" if owner else param.name
    raw = "--" + name.replace("_", "-")
    canonical = option_name(param, owner)
    return raw if raw != canonical else None


def option_params(param: Param, owner: str = "") -> Iterator[tuple[str, Param]]:
    if param.kind != "model":
        yield option_name(param, owner), param
        return
    for field in param.fields:
        yield from option_params(field, f"{owner}_{param.name}" if owner else param.name)


def warn_default_outside_limits(function: str, params: list[Param]) -> None:
    for param in params:
        if param.limits is None or param.default is EMPTY or param.default is None or param.variadic:
            continue
        problem = param.limits.problem(param.default)
        if problem and not problem.startswith("can't be checked"):
            warnings.warn(
                f"{function}(): the default of '{param.name}' ({param.default!r}) {problem}, "
                "so the web form refuses it unless it is changed.",
                stacklevel=2,
            )


def warn_default_not_a_choice(function: str, params: list[Param]) -> None:
    for param in params:
        if param.kind != "choice" or param.default is EMPTY or param.default is None or param.variadic:
            continue
        try:
            pick_choice(param.default, param.choices)
        except ValueError:
            warnings.warn(
                f"{function}(): the default of '{param.name}' ({param.default!r}) is not one of "
                f"{', '.join(param.choice_labels)}, so the web form can't show it.",
                stacklevel=2,
            )


def warn_default_of_wrong_type(function: str, params: list[Param]) -> None:
    for param in params:
        if param.kind not in ("int", "float", "str", "bool") or param.default is EMPTY or param.default is None:
            continue
        try:
            param.convert(param.default)
        except ConversionError:
            if param.limits is None or not param.limits.problem(param.default):
                warnings.warn(
                    f"{function}(): the default of '{param.name}' ({param.default!r}) is not {param.words()}.",
                    stacklevel=2,
                )


def check_limits_can_be_met(function: str, params: list[Param]) -> None:
    for param in params:
        for part in (param, param.item):
            clash = part and part.limits and part.limits.contradiction()
            if clash:
                raise ValueError(f"{function}(): no value can meet the limits of '{param.name}': {clash}.")


def check_flags_are_unique(function: str, params: list[Param]) -> None:
    seen: set[str] = set()
    for param in params:
        flags = {option_name(param), *(flag for flag, _ in option_params(param))}
        for flag in sorted(flags):
            if flag in seen:
                raise UnsupportedTypeError(f"{function}(): two inputs would both use the option {flag}.")
            seen.add(flag)
