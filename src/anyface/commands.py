from __future__ import annotations

import json
import re
import shlex
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from anyface.output import to_jsonable
from anyface.spec import FunctionSpec, Param, choice_label, option_name

# argparse reads these as values, not options; every other word starting with "-" looks like an option to it.
NEGATIVE_NUMBER = re.compile(r"^-\d+$|^-\d*\.\d+$")


def cli_command(prefix: Sequence[str], spec: FunctionSpec, values: dict[str, Any], subcommand: bool) -> str | None:
    options: list[str] = []
    positionals: list[str] = []
    ends_with_list = False
    for param, flag, value, positional in command_inputs(spec, values):
        if value is None:
            continue
        if param.kind == "bool":
            if param.required or value != param.default:
                options.append(flag if value else "--no-" + flag[2:])
                ends_with_list = False
            continue
        if not param.required and value == param.default:
            continue
        words = [cli_text(item) for item in value] if param.kind == "list" else [cli_text(value)]
        if positional:
            positionals.extend(words)
        elif param.kind == "list":
            # A list option takes every word up to the next option, so an item like "-a" can't be written at all.
            if any(looks_like_option(word) for word in words):
                return None
            options.extend([flag, *words])
            ends_with_list = True
        else:
            # "--name=-x" keeps a value that starts with "-" from being read as an option.
            word = words[0]
            options.extend([f"{flag}={word}"] if word.startswith("-") else [flag, word])
            ends_with_list = False

    # "--" stops a list option from taking the positionals, and keeps a value such as "-x" from being read as an option.
    if positionals and (ends_with_list or any(word.startswith("-") for word in positionals)):
        positionals.insert(0, "--")
    command = [*prefix, spec.cli_name] if subcommand else list(prefix)
    return shlex.join([*command, *options, *positionals])


def command_inputs(spec: FunctionSpec, values: dict[str, Any]) -> list[tuple[Param, str, Any, bool]]:
    # Each input with its option and value. A model's fields are always options, such as --size-width;
    # other required parameters are positional.
    inputs = []
    for param in spec.params:
        value = values.get(param.name)
        if param.kind != "model":
            inputs.append((param, option_name(param), value, param.required))
            continue
        if value is None:
            continue
        for field in param.fields:
            inputs.append((field, option_name(field, param), getattr(value, field.name), False))
    return inputs


def curl_command(api_url: str, spec: FunctionSpec, values: dict[str, Any], token_env: str | None = None) -> str:
    body = json.dumps(to_jsonable(values))
    command = shlex.join(
        ["curl", "-X", "POST", f"{api_url}/{quote(spec.name)}", "-H", "Content-Type: application/json"]
    )
    if token_env:
        # Double quotes so the shell fills in the variable; the real token never appears in the page.
        command += f' -H "Authorization: Bearer ${token_env}"'
    return f"{command} -d {shlex.quote(body)}"


def cli_text(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return choice_label(value)


def looks_like_option(word: str) -> bool:
    return word.startswith("-") and not NEGATIVE_NUMBER.match(word)
