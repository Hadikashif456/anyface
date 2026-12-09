from __future__ import annotations

import json
import shlex
from collections.abc import Sequence
from typing import Any
from urllib.parse import quote

from anyface.output import to_jsonable
from anyface.security import DEFAULT_TOKEN_ENV
from anyface.spec import FunctionSpec, choice_label


def cli_command(prefix: Sequence[str], spec: FunctionSpec, values: dict[str, Any], subcommand: bool) -> str:
    options: list[str] = []
    positionals: list[str] = []
    for param in spec.params:
        value = values.get(param.name)
        if value is None:
            continue
        flag = "--" + param.name.replace("_", "-")
        if param.kind == "bool":
            if param.required or value != param.default:
                options.append(flag if value else "--no-" + flag[2:])
            continue
        if not param.required and value == param.default:
            continue
        words = [cli_text(item) for item in value] if param.kind == "list" else [cli_text(value)]
        if param.required:
            positionals.extend(words)
        else:
            options.extend([flag, *words])

    # Without "--", argparse would read a value such as "-x" as an option.
    if any(word.startswith("-") for word in positionals):
        positionals.insert(0, "--")
    command = [*prefix, spec.cli_name] if subcommand else list(prefix)
    return shlex.join([*command, *options, *positionals])


def curl_command(api_url: str, spec: FunctionSpec, values: dict[str, Any], with_token: bool) -> str:
    body = json.dumps(to_jsonable(values))
    command = shlex.join(
        ["curl", "-X", "POST", f"{api_url}/{quote(spec.name)}", "-H", "Content-Type: application/json"]
    )
    if with_token:
        # Double quotes so the shell fills in the variable; the real token never appears in the page.
        command += f' -H "Authorization: Bearer ${DEFAULT_TOKEN_ENV}"'
    return f"{command} -d {shlex.quote(body)}"


def cli_text(value: Any) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return choice_label(value)
