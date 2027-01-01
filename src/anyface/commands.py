from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence
from typing import Any, NoReturn
from urllib.parse import quote

from anyface.cli import Parser, add_all, item_text, positional_names, read_values
from anyface.errors import ConversionError
from anyface.output import dump_json, to_json, to_jsonable
from anyface.params import Param
from anyface.shell import shell_line
from anyface.spec import FunctionSpec, option_name

NEGATIVE_NUMBER = re.compile(r"^-\d+$|^-\d*\.\d+$")


def cli_command(
    prefix: Sequence[str], spec: FunctionSpec, values: dict[str, Any], subcommand: bool, powershell: bool = False
) -> str | None:
    options: list[str] = []
    positionals: list[str] = []
    ends_with_list = False
    for param, flag, value, positional in command_inputs(spec, values):
        if value is None and param.default is None:
            continue
        if not param.required and same_value(value, param.default):
            continue
        if param.kind == "bool" and value is not None:
            options.append(flag if value else "--no-" + flag[2:])
            ends_with_list = False
            continue
        words = value_words(param, value)
        if words is None:
            return None
        if positional:
            positionals.extend(words)
        elif param.kind in ("list", "dict", "tuple"):
            if any(looks_like_option(word) for word in words) or (param.kind == "dict" and not words):
                return None
            options.extend([flag, *words])
            ends_with_list = param.kind != "tuple"
        else:
            word = words[0]
            options.extend([f"{flag}={word}"] if word.startswith("-") else [flag, word])
            ends_with_list = False

    if positionals and (ends_with_list or any(word.startswith("-") for word in positionals)):
        positionals.insert(0, "--")
    if not repeats(spec, values, [*options, *positionals]):
        return None
    command = [*prefix, spec.cli_name] if subcommand else list(prefix)
    return shell_line([*command, *options, *positionals], powershell)


class CheckingParser(Parser):
    def error(self, message: str) -> NoReturn:
        raise ValueError(message)


def repeats(spec: FunctionSpec, values: dict[str, Any], words: list[str]) -> bool:
    parser = CheckingParser(prog="", add_help=False)
    try:
        add_all(parser, spec)
        reread, errors = read_values(spec, parser.parse_args(words))
    except ValueError:
        return False
    if errors:
        return False
    pairs = [(reread.get(param.name, param.default), values.get(param.name, param.default)) for param in spec.params]
    return all(same_value(first, second) or to_json(first) == to_json(second) for first, second in pairs)


def value_words(param: Param, value: Any) -> list[str] | None:
    if value is None or param.kind == "bytes" or param.item_kind == "bytes":
        return None
    try:
        words = written_words(param, value)
        if "\n" in "".join(words) and param.kind == "dict":
            return None
        reread = param.parse(words if param.kind in ("list", "dict", "tuple") else words[0])
    except (ConversionError, ValueError, TypeError, AttributeError):
        return None
    return words if same_value(reread, value) else None


def written_words(param: Param, value: Any) -> list[str]:
    if param.kind == "dict":
        return [f"{item_text(key)}={item_text(item)}" for key, item in value.items()]
    if param.kind == "list" or (param.kind == "tuple" and not any(field.is_structured for field in param.fields)):
        return [item_text(item) if isinstance(item, (str, int, float)) else structured_text(item) for item in value]
    return [structured_text(value)]


def structured_text(value: Any) -> str:
    plain = to_jsonable(value, as_input=True)
    return (
        plain if isinstance(plain, str) else dump_json(plain) if isinstance(plain, (dict, list)) else item_text(value)
    )


def same_value(first: Any, second: Any) -> bool:
    try:
        return type(first) is type(second) and bool(first == second)
    except (TypeError, ValueError):
        return False


def command_inputs(spec: FunctionSpec, values: dict[str, Any]) -> Iterator[tuple[Param, str, Any, bool]]:
    positional = positional_names(spec.params)
    for param in spec.params:
        value = values.get(param.name, None if param.required else param.default)
        if param.kind != "model":
            yield param, option_name(param), value, param.name in positional
        elif value is not None:
            yield from model_inputs(param, value, param.name)


def model_inputs(param: Param, value: Any, owner: str) -> Iterator[tuple[Param, str, Any, bool]]:
    for field in param.fields:
        inner = field.value_in(value)
        if field.kind != "model":
            yield field, option_name(field, owner), inner, False
        elif inner is not None:
            yield from model_inputs(field, inner, f"{owner}_{field.name}")


def curl_command(
    api_url: str,
    spec: FunctionSpec,
    values: dict[str, Any],
    token_env: str | None = None,
    powershell: bool = False,
) -> str:
    body = json.dumps(to_jsonable(dict(values), as_input=True))
    if powershell:
        body = body.replace("|", "\\u007c").replace("%", "\\u0025")
    program = "curl.exe" if powershell else "curl"
    words = [program, "-X", "POST", f"{api_url}/{quote(spec.name)}", "-H", "Content-Type: application/json"]
    command = shell_line(words, powershell) or ""
    if token_env:
        command += f' -H "Authorization: Bearer ${"env:" if powershell else ""}{token_env}"'
    return f"{command} {shell_line(['-d', body], powershell)}"


def looks_like_option(word: str) -> bool:
    return word.startswith("-") and not NEGATIVE_NUMBER.match(word)
