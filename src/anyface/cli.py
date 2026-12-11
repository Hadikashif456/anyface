from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from typing import Any

from anyface.output import to_text
from anyface.progress import Progress, progress_text
from anyface.spec import CONTAINERS, ConversionError, FunctionSpec, Param, choice_label, convert_value, option_name

# A space keeps this name apart from every possible Python parameter name.
COMMAND_DEST = "anyface command"

DATE_FORMATS = {"date": "YYYY-MM-DD", "datetime": "YYYY-MM-DDTHH:MM[:SS][Z or +HH:MM]"}

SERVER_HINT = "Run with --web for a browser form, --api for a REST API or --mcp for an MCP server."


def run_cli(specs: list[FunctionSpec], argv: Sequence[str], prog: str) -> Any:
    parser = build_parser(specs, prog)
    args = parser.parse_args(argv)

    spec = specs[0] if len(specs) == 1 else next(s for s in specs if s.cli_name == getattr(args, COMMAND_DEST))
    try:
        values = {param.name: cli_value(param, args) for param in spec.params}
    except ConversionError as error:
        parser.error(str(error))
    result = call_with_progress(spec, values)

    if isinstance(result, (bytes, bytearray)):
        write_bytes(result)
        return result
    text = to_text(result)
    if text is not None:
        print(text)
    return result


def call_with_progress(spec: FunctionSpec, values: dict[str, Any]) -> Any:
    if not spec.progress_param:
        return spec.call(values)

    # Progress goes to stderr, so stdout still holds only the result. A terminal gets one line
    # that updates in place; a log file gets one line per update.
    live = sys.stderr.isatty()
    shown = False

    def report(done: float, total: float | None, message: str) -> None:
        nonlocal shown
        line = f"anyface: {progress_text(done, total, message)}"
        if live:
            print(f"\r\x1b[K{line}", end="", file=sys.stderr, flush=True)
        else:
            print(line, file=sys.stderr)
        shown = True

    try:
        return spec.call(values, Progress(report))
    finally:
        if live and shown:
            print(file=sys.stderr)


def write_bytes(data: bytes) -> None:
    # Raw bytes in a terminal are unreadable and can upset it, so they are only written when redirected.
    if sys.stdout.isatty():
        print(f"{len(data)} bytes of binary data. Redirect the output to save it, as in: > result.bin")
        return
    sys.stdout.flush()
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def cli_value(param: Param, args: argparse.Namespace) -> Any:
    if param.kind == "model":
        given = {}
        for field in param.fields:
            value = getattr(args, field_dest(param, field))
            if value is not None:
                given[field.name] = field.container(value) if field.kind == "list" else value
        if not given and not param.required:
            return param.default
        return param.convert(given)

    value = getattr(args, param.name)
    # argparse collects several values into a list; a set or tuple parameter gets its own type back.
    if param.kind == "list" and value is not None:
        return param.container(value)
    return value


def field_dest(param: Param, field: Param) -> str:
    # The dot keeps a model field apart from every parameter, since a Python name can't contain one.
    return f"{param.name}.{field.name}"


def build_parser(specs: list[FunctionSpec], prog: str) -> argparse.ArgumentParser:
    if len(specs) == 1:
        parser = argparse.ArgumentParser(
            prog=prog,
            description=specs[0].description,
            epilog=SERVER_HINT,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        add_arguments(parser, specs[0])
        return parser

    parser = argparse.ArgumentParser(prog=prog, epilog=SERVER_HINT)
    commands = parser.add_subparsers(dest=COMMAND_DEST, required=True, metavar="COMMAND")
    for spec in specs:
        command = commands.add_parser(
            spec.cli_name,
            help=spec.summary,
            description=spec.description,
            formatter_class=argparse.RawDescriptionHelpFormatter,
        )
        add_arguments(command, spec)
    return parser


def add_arguments(parser: argparse.ArgumentParser, spec: FunctionSpec) -> None:
    for param in spec.params:
        add_argument(parser, param)


def add_model_arguments(parser: argparse.ArgumentParser, param: Param) -> None:
    # Each field is an option such as --size-width. A field is only required when the whole model is,
    # and every default is None so the fields that were left out can be told apart.
    group = parser.add_argument_group(param.name.replace("_", " "), param.help or None)
    for field in param.fields:
        options: dict[str, Any] = {"dest": field_dest(param, field), "default": None, "help": describe(field)}
        required = param.required and field.required
        if field.kind == "bool":
            group.add_argument(
                option_name(field, param), action=argparse.BooleanOptionalAction, required=required, **options
            )
            continue
        if field.kind == "list":
            options["nargs"] = "+" if required else "*"
        if field.kind == "choice":
            options["metavar"] = "{" + ",".join(field.choice_labels) + "}"
        group.add_argument(option_name(field, param), type=text_converter(field), required=required, **options)


def add_argument(parser: argparse.ArgumentParser, param: Param) -> None:
    if param.kind == "model":
        add_model_arguments(parser, param)
        return
    flag = option_name(param)
    help_text = describe(param)

    if param.kind == "bool":
        parser.add_argument(
            flag,
            dest=param.name,
            action=argparse.BooleanOptionalAction,
            default=None if param.required else param.default,
            required=param.required,
            help=help_text,
        )
        return

    options: dict[str, Any] = {"type": text_converter(param), "help": help_text}
    if param.kind == "choice":
        options["metavar"] = "{" + ",".join(param.choice_labels) + "}"

    if param.required:
        if param.kind == "list":
            options["nargs"] = "+"
        parser.add_argument(param.name, **options)
        return

    if param.kind == "list":
        options["nargs"] = "*"
    parser.add_argument(flag, dest=param.name, default=param.default, **options)


def describe(param: Param) -> str | None:
    parts = [param.help] if param.help else []
    if param.kind in DATE_FORMATS:
        parts.append(f"(format: {DATE_FORMATS[param.kind]})")
    if not param.required and param.default is not None and param.kind != "bool":
        default = param.default
        shown = ", ".join(map(str, default)) if isinstance(default, CONTAINERS) else choice_label(default)
        parts.append(f"(default: {shown})")
    return " ".join(parts) or None


def text_converter(param: Param) -> Callable[[str], Any]:
    def convert(text: str) -> Any:
        try:
            if param.kind == "list":
                return convert_value(text, param.item_kind, param.name)
            return param.convert(text)
        except ConversionError as error:
            raise argparse.ArgumentTypeError(str(error)) from None

    convert.__name__ = param.kind
    return convert
