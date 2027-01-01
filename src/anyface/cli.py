from __future__ import annotations

import argparse
import contextlib
import errno
import os
import re
import shutil
import sys
from collections.abc import Iterator, Sequence
from typing import Any, NoReturn

from anyface.convert import choice_label, closest_name, duration_text, range_text
from anyface.errors import ConversionError, Key
from anyface.output import buffer_contents, to_json, to_line, to_text, unreadable_hint
from anyface.params import COMMAND_LINE, CONTAINERS, Param, has_values
from anyface.progress import Progress, progress_line, progress_text
from anyface.shell import powershell_rewrites_output, uses_powershell
from anyface.spec import FunctionSpec, legacy_option_name, option_name

COMMAND_DEST = "anyface command"
TEXT_FORMATS = {
    "date": "YYYY-MM-DD",
    "datetime": "YYYY-MM-DDTHH:MM[:SS][Z or +HH:MM]",
    "time": "HH:MM[:SS]",
    "timedelta": "PT1H30M, 1:30:00 or seconds",
    "range": "START:END[:STEP], END not included",
    "timezone": "Z or +HH:MM",
}
METAVARS = {"bytes": "FILE", "model": "JSON", "dict": "JSON", "tuple": "JSON", "any": "JSON", "list": "JSON"}
STARTS_WITH_MINUS = re.compile(r"^-\.?\d")
SERVER_HINT = "Run with --web for a browser form, --api for a REST API or --mcp for an MCP server."
UNRECOGNIZED_ARGUMENTS = "unrecognized arguments: "


class ClashingOptions(ValueError):
    pass


def option_suggestion(parser: argparse.ArgumentParser, message: str) -> str | None:
    if not message.startswith(UNRECOGNIZED_ARGUMENTS):
        return None
    options = [name for action in parser._actions for name in action.option_strings]
    suggestions: list[str] = []
    for word in message.removeprefix(UNRECOGNIZED_ARGUMENTS).split():
        flag = word.split("=", 1)[0]
        if not flag.startswith("-") or STARTS_WITH_MINUS.match(flag):
            continue
        match = closest_name(flag, options)
        if match is not None and match not in suggestions:
            suggestions.append(match)
    if not suggestions:
        return None
    if len(suggestions) == 1:
        return f"Did you mean {suggestions[0]!r}?"
    return "Did you mean " + " or ".join(repr(name) for name in suggestions) + "?"


class Parser(argparse.ArgumentParser):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._negative_number_matcher = STARTS_WITH_MINUS
        self.command_parsers: dict[str, argparse.ArgumentParser] = {}

    def _print_message(self, message: str, file: Any = None) -> None:
        try:
            super()._print_message(message, file)
        except UnicodeEncodeError:
            write_raw(message.encode("utf-8", errors="replace"))

    def error(self, message: str) -> NoReturn:
        suggestion = option_suggestion(self, message)
        super().error(f"{message}. {suggestion}" if suggestion else message)

    def _check_value(self, action: argparse.Action, value: Any) -> None:
        try:
            super()._check_value(action, value)
        except argparse.ArgumentError as error:
            if action.choices is None or "meant" in error.message:
                raise
            names = [str(choice) for choice in action.choices]
            match = closest_name(str(value), names)
            if match is None:
                raise
            raise argparse.ArgumentError(action, f"{error.message}. Did you mean {match!r}?") from None


def add_all(parser: argparse.ArgumentParser, spec: FunctionSpec) -> None:
    try:
        add_arguments(parser, spec)
    except argparse.ArgumentError as error:
        flag = error.message.rpartition(" ")[2]
        raise ClashingOptions(f"{spec.name}(): two inputs would both use the option {flag}.") from None


def run_cli(specs: list[FunctionSpec], argv: Sequence[str], prog: str, version: str | None = None) -> Any:
    try:
        parser = build_parser(specs, prog, version)
    except ClashingOptions as error:
        raise SystemExit(f"anyface: {error}") from None
    if len(specs) == 1:
        args = parser.parse_args(argv)
        spec = specs[0]
        command_parser: argparse.ArgumentParser = parser
    else:
        args, extras = parser.parse_known_args(argv)
        command = getattr(args, COMMAND_DEST)
        spec = next(s for s in specs if command in (s.cli_name, s.name))
        command_parser = parser.command_parsers[spec.cli_name]
        if extras:
            command_parser.error(f"unrecognized arguments: {' '.join(extras)}")
    values, errors = read_values(spec, args)
    if errors:
        positional = positional_names(spec.params)
        command_parser.error("; ".join(format_error(spec, error, positional) for error in errors))
    if spec.streams:
        return stream_to_stdout(spec, values)

    try:
        with progress_reporter(spec) as progress:
            result = spec.call(values, progress)
    except TypeError as error:
        explain(spec, values, error)
        raise
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    contents = buffer_contents(result)
    if isinstance(contents, (bytes, bytearray)):
        write_bytes(bytes(contents))
        return result
    try:
        text = to_text(result)
        hint = unreadable_hint(result)
    except ValueError as error:
        raise SystemExit(f"anyface: {error}") from None
    if hint:
        print(f"anyface: {hint}", file=sys.stderr)
    if text is not None:
        write_line(text)
    return result


def explain(spec: FunctionSpec, values: dict[str, Any], error: TypeError) -> None:
    from anyface.execution import untyped_text_advice

    advice = untyped_text_advice(spec, values, error)
    if advice and hasattr(error, "add_note"):
        error.add_note(f"\nanyface: {advice}")
    elif advice:
        print(f"anyface: {advice}", file=sys.stderr)


def read_values(spec: FunctionSpec, args: argparse.Namespace) -> tuple[dict[str, Any], list[ConversionError]]:
    values: dict[str, Any] = {}
    errors: list[ConversionError] = []
    for param in spec.params:
        try:
            values[param.name] = cli_value(param, args)
        except ConversionError as error:
            errors.append(error)
    return values, errors


def format_error(spec: FunctionSpec, error: ConversionError, positional: set[str]) -> str:
    if not error.path:
        return str(error)
    param = next((item for item in spec.params if item.name == error.path[0]), None)
    if param is None or param.name in positional:
        return str(error)
    shown = error.path[:-1] if len(error.path) > 1 and isinstance(error.path[-1], int) else error.path
    current = param
    owner = ""
    index = 1
    while current.kind == "model" and index < len(shown):
        part = shown[index]
        if isinstance(part, (int, Key)):
            break
        field = next((item for item in current.fields if item.name == part), None)
        if field is None:
            break
        owner = f"{owner}_{current.name}" if owner else current.name
        current = field
        index += 1
    if current.kind == "model":
        return str(error)
    suffix = "".join(f"[{part}]" if isinstance(part, (int, Key)) else f".{part}" for part in shown[index:])
    return f"{option_name(current, owner)}{suffix}: {error.message}"


def cli_value(param: Param, args: argparse.Namespace) -> Any:
    if param.kind == "model":
        given = model_values(param, args, param.name)
        if not given and not param.required:
            return param.default
        return param.parse(given, COMMAND_LINE)
    value = getattr(args, param.name)
    if value is param.default:
        return param.container(value) if param.kind == "list" and value is not None else value
    return param.parse(value, COMMAND_LINE)


def model_values(param: Param, args: argparse.Namespace, prefix: str) -> dict[str, Any]:
    given: dict[str, Any] = {}
    for field in param.fields:
        dest = f"{prefix}.{field.name}"
        if field.kind == "model":
            inner = model_values(field, args, dest)
            if inner or (field.required and not param.optional and not has_values(param.default, param.base_type)):
                given[field.name] = inner
        elif getattr(args, dest) is not None:
            given[field.name] = getattr(args, dest)
    return given


def stream_to_stdout(spec: FunctionSpec, values: dict[str, Any]) -> list[Any]:
    from anyface.execution import in_running_loop, outside_loop

    items: list[Any] = []
    try:
        with progress_reporter(spec) as progress:
            stream = spec.iterate(values, progress)
            if spec.is_async and in_running_loop():
                stream = iter(outside_loop(lambda: list(spec.iterate(values, progress))))
            for item in stream:
                write_line(to_line(item))
                items.append(item)
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except Exception as error:
        print(f"anyface: error: {type(error).__name__}: {error}", file=sys.stderr)
        raise SystemExit(1) from None
    return items


def is_broken_pipe(error: OSError) -> bool:
    return isinstance(error, BrokenPipeError) or (sys.platform == "win32" and error.errno == errno.EINVAL)


def exit_on_broken_pipe() -> NoReturn:
    with contextlib.suppress(OSError, ValueError):
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    raise SystemExit(1) from None


def write_line(text: str) -> None:
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        write_raw(text.encode("utf-8", errors="replace") + b"\n")
    except OSError as error:
        if is_broken_pipe(error):
            exit_on_broken_pipe()
        raise


def write_bytes(data: bytes) -> None:
    if sys.stdout.isatty():
        print(f"{len(data)} bytes of binary data. Redirect the output to save it, as in: > result.bin")
        if uses_powershell():
            print("In Windows PowerShell, also put cmd /c --% in front of the command.")
        return
    with contextlib.suppress(OSError, ValueError, AttributeError):
        if powershell_rewrites_output():
            print(
                "anyface: Windows PowerShell changes binary output, so a file saved this way won't open. "
                "Put cmd /c --% in front of the command.",
                file=sys.stderr,
            )
    write_raw(data)


def write_raw(data: bytes) -> None:
    try:
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    except OSError as error:
        if is_broken_pipe(error):
            exit_on_broken_pipe()
        raise


@contextlib.contextmanager
def progress_reporter(spec: FunctionSpec) -> Iterator[Progress | None]:
    if not spec.progress_param:
        yield None
        return
    live = sys.stderr.isatty()
    shown = False

    def report(done: float, total: float | None, message: str) -> None:
        nonlocal shown
        if live:
            line = progress_line(done, total, message, shutil.get_terminal_size().columns)
            print(f"\r\x1b[K{line}", end="", file=sys.stderr, flush=True)
        else:
            print(f"anyface: {progress_text(done, total, message)}", file=sys.stderr)
        shown = True

    try:
        yield Progress(report)
    finally:
        if live and shown:
            print(file=sys.stderr)


def build_parser(specs: list[FunctionSpec], prog: str, version: str | None = None) -> Parser:
    formatter = argparse.RawDescriptionHelpFormatter
    if len(specs) == 1:
        parser = Parser(
            prog=prog,
            description=escape_description(specs[0].description),
            epilog=escape_description(help_epilog(specs[0])),
            formatter_class=formatter,
        )
        add_all(parser, specs[0])
        add_version(parser, version)
        return parser

    parser = Parser(prog=prog, epilog=SERVER_HINT)
    add_version(parser, version)
    commands = parser.add_subparsers(dest=COMMAND_DEST, required=True, metavar="COMMAND")
    for spec in specs:
        command = commands.add_parser(
            spec.cli_name,
            aliases=[spec.name] if spec.name != spec.cli_name else [],
            help=escape_help(spec.summary),
            description=escape_description(spec.description),
            epilog=escape_description(help_epilog(spec)),
            formatter_class=formatter,
        )
        add_all(command, spec)
        parser.command_parsers[spec.cli_name] = command
    return parser


def add_version(parser: argparse.ArgumentParser, version: str | None) -> None:
    if not version or any("--version" in action.option_strings for action in parser._actions):
        return
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {escape_help(version)}", help="show the version and exit"
    )


def help_epilog(spec: FunctionSpec) -> str:
    if not spec.examples:
        return SERVER_HINT
    return "\n\n".join((SERVER_HINT, f"Examples:\n{spec.examples}"))


def escape_help(text: str) -> str:
    return text.replace("%", "%%")


def escape_description(text: str) -> str:
    return escape_help(text) if "%(prog)" in text else text


def positional_names(params: Sequence[Param]) -> set[str]:
    names = set()
    takes_rest = any(param.variadic for param in params)
    for param in params:
        if param.variadic:
            names.add(param.name)
        elif not param.required or param.kind in ("bool", "dict", "model"):
            continue
        elif param.kind != "list" or not takes_rest:
            names.add(param.name)
            takes_rest = takes_rest or param.kind == "list"
    return names


def add_arguments(parser: argparse.ArgumentParser, spec: FunctionSpec) -> None:
    positional = positional_names(spec.params)
    for param in spec.params:
        if param.kind == "model":
            group = parser.add_argument_group(param.name.replace("_", " "), escape_description(param.help) or None)
            add_model_options(group, param, param.name, param.name, param.required)
        elif param.name in positional:
            options = value_options(param)
            if "choice" not in (param.kind, param.item_kind):
                options["metavar"] = param.name
            if param.kind == "list":
                options["nargs"] = "*" if param.variadic else "+"
            parser.add_argument(param.name, default=param.default if param.variadic else None, **options)
        else:
            add_option(
                parser,
                option_name(param),
                param,
                param.name,
                param.required,
                param.default,
                legacy_option_name(param),
            )


def add_model_options(group: Any, param: Param, prefix: str, owner: str, required: bool) -> None:
    for field in param.fields:
        dest = f"{prefix}.{field.name}"
        if field.kind == "model":
            add_model_options(group, field, dest, f"{owner}_{field.name}", required and field.required)
        else:
            add_option(
                group,
                option_name(field, owner),
                field,
                dest,
                required and field.required,
                None,
                legacy_option_name(field, owner),
            )


def add_option(
    parser: Any,
    flag: str,
    param: Param,
    dest: str,
    required: bool,
    default: Any,
    alias: str | None = None,
) -> None:
    default = None if required else default
    if param.kind == "bool":
        action = parser.add_argument(
            flag, action=FlagAction, dest=dest, default=default, required=required, help=describe(param)
        )
        if alias:
            parser._option_string_actions[alias] = action
            parser._option_string_actions["--no-" + alias[2:]] = action
        return
    options = value_options(param)
    if param.kind == "dict":
        options.update(action=PairsAction, nargs="+", metavar="KEY=VALUE")
    elif param.kind == "list":
        options["nargs"] = "+" if required else "*"
    action = parser.add_argument(flag, dest=dest, default=default, required=required, **options)
    if alias:
        parser._option_string_actions[alias] = action


def value_options(param: Param) -> dict[str, Any]:
    options: dict[str, Any] = {"help": describe(param), "metavar": param.name.upper()}
    shown = param.item if param.kind == "list" and param.item is not None else param
    if shown.kind == "choice":
        options["metavar"] = "{" + ",".join(shown.choice_labels) + "}"
    elif shown.kind in METAVARS:
        options["metavar"] = METAVARS[shown.kind]
    if param.kind == "tuple" and not any(field.is_structured for field in param.fields):
        options["nargs"] = len(param.fields)
        options["metavar"] = tuple(field.kind.upper() for field in param.fields)
    return options


class FlagAction(argparse.Action):
    def __init__(self, option_strings: Sequence[str], dest: str, **kwargs: Any) -> None:
        flag = option_strings[0]
        super().__init__([flag, "--no-" + flag[2:]], dest, nargs=0, **kwargs)

    def __call__(self, parser: Any, namespace: Any, values: Any, option_string: str | None = None) -> None:
        setattr(namespace, self.dest, not str(option_string).startswith(self.option_strings[1]))

    def format_usage(self) -> str:
        return " | ".join(self.option_strings)


class PairsAction(argparse.Action):
    def __call__(self, parser: Any, namespace: Any, values: Any, option_string: str | None = None) -> None:
        given = getattr(namespace, self.dest)
        earlier = given if given is not self.default else []
        setattr(namespace, self.dest, [*earlier, *values])


def describe(param: Param) -> str | None:
    parts = [param.help] if param.help else []
    shown = param.item if param.kind == "list" and param.item is not None else param
    if shown.kind in TEXT_FORMATS:
        parts.append(f"(format: {TEXT_FORMATS[shown.kind]})")
    elif METAVARS.get(shown.kind) == "JSON" and not has_plain_items(shown):
        parts.append("(format: JSON)")
    limits = ", ".join(
        limit.summary() for limit in (param.limits, shown.limits if shown is not param else None) if limit
    )
    has_default = not param.required and param.default is not None and not param.is_secret
    default = default_text(param) if has_default and param.kind != "bool" and not param.variadic else ""
    meta = [part for part in (limits, f"default: {default}" if default else "") if part]
    if meta:
        parts.append(f"({', '.join(meta)})")
    return escape_help(" ".join(parts)) or None


def has_plain_items(param: Param) -> bool:
    if param.kind == "dict":
        return param.item is not None and not param.item.is_structured
    return param.kind == "tuple" and not any(field.is_structured for field in param.fields)


def default_text(param: Param) -> str:
    default = param.default
    if isinstance(default, dict):
        return ", ".join(f"{item_text(key)}={item_text(item)}" for key, item in default.items())
    if isinstance(default, CONTAINERS) and not hasattr(default, "_fields"):
        return ", ".join(item_text(item) for item in default)
    return item_text(default)


def item_text(item: Any) -> str:
    if hasattr(item, "isoformat"):
        return str(item.isoformat())
    if hasattr(item, "total_seconds"):
        return duration_text(item)
    if isinstance(item, range):
        return range_text(item)
    if isinstance(item, (str, int, float)) or not isinstance(item, (dict, *CONTAINERS)):
        return choice_label(item)
    return to_json(item)
