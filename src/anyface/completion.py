from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from anyface.cli import positional_names
from anyface.spec import FunctionSpec, Param, option_params

SHELLS = ("bash", "zsh", "fish", "powershell")
SERVER_FLAGS = ("--web", "--api", "--mcp")
SERVE = "--serve"
SAFE_WORD = re.compile(r"[A-Za-z0-9._:/@+=-]+")


@dataclass
class Words:
    options: list[str] = field(default_factory=lambda: ["--help"])
    values: dict[str, list[str]] = field(default_factory=dict)
    positional: list[str] = field(default_factory=list)

    @property
    def all(self) -> list[str]:
        return self.options + self.positional


def completion_script(
    specs: list[FunctionSpec], prog: str, shell: str, server_options: list[str], version: str | None = None
) -> str:
    commands = {"" if len(specs) == 1 else spec.cli_name: command_words(spec) for spec in specs}
    top = commands[""].all if len(specs) == 1 else [*commands, "--help"]
    if version and "--version" not in top:
        top = [*top, "--version"]
    commands[""] = Words(options=[*top, *SERVER_FLAGS], values=commands.get("", Words()).values)
    commands[SERVE] = Words(options=server_options)
    if shell == "bash":
        return bash_script(commands, prog)
    if shell == "zsh":
        return zsh_script(commands, prog)
    if shell == "fish":
        return fish_script(commands, prog)
    return powershell_script(commands, prog)


def command_words(spec: FunctionSpec) -> Words:
    words = Words()
    positional = positional_names(spec.params)
    for param in spec.params:
        if param.name in positional:
            words.positional.extend(choice_words(param))
            continue
        for flag, item in option_params(param):
            add_option(words, item, flag)
    return words


def add_option(words: Words, param: Param, flag: str) -> None:
    words.options.append(flag)
    if param.kind == "bool":
        words.options.append("--no-" + flag[2:])
    elif choice_words(param):
        words.values[flag] = choice_words(param)


def choice_words(param: Param) -> list[str]:
    if param.kind != "choice" and not (param.kind == "list" and param.item_kind == "choice"):
        return []
    return [label for label in param.choice_labels if SAFE_WORD.fullmatch(label)]


def function_name(prog: str) -> str:
    return "_anyface_" + re.sub(r"\W", "_", prog)


def shell_cases(commands: dict[str, Words], assign: Callable[[list[str]], str]) -> tuple[str, str, str]:
    names = "|".join(name for name in commands if name and name != SERVE)
    pick = f'            {names}) [[ -z "$command" ]] && command="$word" ;;\n' if names else ""
    values = "".join(
        f'        "{name}|{flag}") {assign(choices)} ;;\n'
        for name, words in commands.items()
        for flag, choices in words.values.items()
    )
    per_command = "".join(
        f'                "{name}") {assign(words.all)} ;;\n' for name, words in commands.items() if name
    )
    return pick, values, per_command + f"                *) {assign(commands[''].all)} ;;\n"


def bash_script(commands: dict[str, Words], prog: str) -> str:
    name = function_name(prog)
    pick, values, per_command = shell_cases(commands, lambda words: f'words="{" ".join(words)}"')
    return f"""# bash completion for {prog}, made by anyface. Load it in ~/.bashrc with:
#   source <({prog} --completion bash)
{name}() {{
    local cur="${{COMP_WORDS[COMP_CWORD]}}" previous="${{COMP_WORDS[COMP_CWORD-1]}}" command="" word="" words="" i
    for ((i = 1; i < COMP_CWORD; i++)); do
        word="${{COMP_WORDS[i]}}"
        case "$word" in
            --web|--api|--mcp) command="{SERVE}"; break ;;
{pick}        esac
    done
    case "$command|$previous" in
{values}        *)
            case "$command" in
{per_command}            esac ;;
    esac
    COMPREPLY=($(compgen -W "$words" -- "$cur"))
}}
complete -o default -F {name} {prog}
"""


def zsh_script(commands: dict[str, Words], prog: str) -> str:
    name = function_name(prog)
    pick, values, per_command = shell_cases(commands, lambda words: f"choices=({' '.join(words)})")
    return f"""#compdef {prog}
# zsh completion for {prog}, made by anyface. Load it in ~/.zshrc, after compinit, with:
#   source <({prog} --completion zsh)
{name}() {{
    local command="" word="" previous="${{words[CURRENT-1]}}"
    local -a choices
    for word in "${{(@)words[2,CURRENT-1]}}"; do
        case "$word" in
            --web|--api|--mcp) command="{SERVE}"; break ;;
{pick}        esac
    done
    case "$command|$previous" in
{values}        *)
            case "$command" in
{per_command}            esac ;;
    esac
    compadd -a choices || _files
}}
compdef {name} {prog}
"""


def fish_script(commands: dict[str, Words], prog: str) -> str:
    serve = (
        "contains -- --web (commandline -opc); or contains -- --api (commandline -opc); "
        "or contains -- --mcp (commandline -opc)"
    )
    not_serve = f"not begin; {serve}; end"
    has_commands = any(name and name != SERVE for name in commands)

    def condition(name: str) -> str:
        if name == SERVE:
            return serve
        if name:
            return f"__fish_seen_subcommand_from {name}; and {not_serve}"
        return f"__fish_use_subcommand; and {not_serve}" if has_commands else not_serve

    lines = []
    for name, words in commands.items():
        guard = condition(name)
        if words.values:
            guard += "; and not __fish_prev_arg_in " + " ".join(words.values)
        lines.append(f'complete -c {prog} -f -n "{guard}" -a "{" ".join(words.all)}"')
        for flag, choices in words.values.items():
            lines.append(
                f'complete -c {prog} -f -n "{condition(name)}; and __fish_prev_arg_in {flag}" -a "{" ".join(choices)}"'
            )
    body = "\n".join(lines)
    return f"""# fish completion for {prog}, made by anyface. Load it in ~/.config/fish/config.fish with:
#   {prog} --completion fish | source
{body}
"""


def powershell_script(commands: dict[str, Words], prog: str) -> str:
    def array(words: list[str]) -> str:
        return "@(" + ", ".join(f"'{word}'" for word in words) + ")"

    table = "\n".join(f"        '{name}' = {array(words.all)}" for name, words in commands.items())
    values = "\n".join(
        f"        '{name}|{flag}' = {array(choices)}"
        for name, words in commands.items()
        for flag, choices in words.values.items()
    )
    names = sorted({prog, prog.removesuffix(".py")})
    return f"""# PowerShell completion for {prog}, made by anyface. Load it in your $PROFILE with:
#   {prog} --completion powershell | Out-String | Invoke-Expression
Register-ArgumentCompleter -Native -CommandName {", ".join(f"'{item}'" for item in names)} -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)
    $commands = @{{
{table}
    }}
    $values = @{{
{values}
    }}
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 | ForEach-Object {{ $_.ToString() }})
    if ($wordToComplete) {{ $words = @($words | Select-Object -SkipLast 1) }}
    $command = ''
    foreach ($word in $words) {{
        if ($word -in '--web', '--api', '--mcp') {{ $command = '{SERVE}'; break }}
        if (-not $command -and $word -notlike '-*' -and $commands.ContainsKey($word)) {{ $command = $word }}
    }}
    $previous = if ($words.Count) {{ $words[-1] }} else {{ '' }}
    $choices = $values["$command|$previous"]
    if (-not $choices) {{ $choices = $commands[$command] }}
    $choices | Where-Object {{ $_ -like "$wordToComplete*" }} | ForEach-Object {{
        [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
    }}
}}
"""
