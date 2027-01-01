# Command line

Run the script with no server flag and you get a command line built on `argparse`.

```bash
python app.py photo.jpg --width 400 --grayscale
python app.py --help
```

- Required parameters are positional, and the rest are `--options`. Only one list can be positional, so a second required list becomes a required option: `pair alice bob --scores 1 2`.
- Booleans become `--flag` and `--no-flag`.
- A `Literal` or `Enum` parameter accepts one of its choices, and `--help` lists them.
- Lists take several values: `--tags a b c`.
- A `dict[str, X]` parameter takes `key=value` pairs: `--labels env=prod team=data`.
- A dataclass or Pydantic model parameter gets one option per field, such as `--size-width 800`, or `--thumb-size-width 800` for a model inside a model.
- `*args` takes the remaining words, a `bytes` parameter takes the path of a file to read, and nested lists and lists of models take JSON.

The result is printed to stdout: text as it is, everything else as JSON. Returned `bytes` are written as they are when the output is redirected (`python app.py > out.png`). Windows PowerShell changes binary output on its way to the file, so put `cmd /c --%` in front there: `cmd /c --% python app.py > out.png`. Progress updates and errors go to stderr, so stdout holds only the result.

## Exit codes

A script that calls a tool can tell how it went from the exit status alone:

| Code | Meaning | Examples |
| --- | --- | --- |
| `0` | The run worked. | A result was printed, or `--help` was shown. |
| `1` | The tool failed while running. | The function raised an exception, a generator stopped halfway with an error, or the program gave up on its own, such as `--completion tcsh`. |
| `2` | The input was wrong. | An unknown option or value, a missing argument, an unknown command, or clashing server flags. This is argparse's own code for a bad command line. |
| `130` | The run was stopped with Ctrl+C. | A function that was running on the command line was interrupted. |

Chain the next command on success with `&&`, which runs the second command only when the first exits `0`:

```bash
python app.py photo.jpg --width 400 && echo done
```

`&&` works in bash, zsh, fish and PowerShell 7. The Windows PowerShell 5.1 that ships with Windows has no `&&`; put the commands on separate lines and check `$LASTEXITCODE`, or use `cmd /c "python app.py ... && echo done"`.

## Several functions in one file

Each function becomes a subcommand, named with dashes:

```bash
python text_tools.py word-count "the quick brown fox"
python text_tools.py slugify "Hello World" --separator _
```

## Streaming output

A generator function (`def ... yield`, or `async def ... yield`) prints each item on its own line as soon as it is produced. If it raises halfway through, the lines already printed stay, the error goes to stderr, and the exit status is 1.

```python
@anyface
def process(folder: Path):
    for file in sorted(folder.iterdir()):
        yield f"done: {file.name}"
```

## Shell completion

`--completion bash`, `zsh`, `fish` or `powershell` prints a completion script for function names, `--options`, the choices of a `Literal` or `Enum`, and the server options after `--web`, `--api` or `--mcp`. It needs no extra package.

```bash
source <(./text_tools.py --completion bash)                                 # in ~/.bashrc
source <(./text_tools.py --completion zsh)                                  # in ~/.zshrc, after compinit
./text_tools.py --completion powershell | Out-String | Invoke-Expression    # in $PROFILE
```

The script completes the program by its own name. Use it when you run the tool as `./text_tools.py`, with `chmod +x` and a `#!/usr/bin/env python3` line, or as a command installed with your package, not as `python text_tools.py`. Choices with spaces or quotes are left out.

## Server options

`--web` and `--api` take these options. `--timeout` and `--max-runs` also work with `--mcp`, and `--mcp --http` takes `--host`, `--port`, `--token-env`, `--allow-host` and `--allow-server-paths` too. `python app.py --web --help` lists them all.

| Option | What it does |
| --- | --- |
| `--host HOST`, `--port PORT` | Where to listen. The default is `127.0.0.1:8000`. |
| `--token-env [NAME]` | Require the token stored in environment variable `NAME` (default `ANYFACE_TOKEN`). See [Security](security.md). |
| `--open` | Open the web form, or the API docs for `--api` alone, in your browser. |
| `--reload` | Restart the server whenever the script, or a `.py` file next to it, is saved. |
| `--cors-origin ORIGIN` | Let a browser app on `ORIGIN` call the REST API. Repeat it for several origins. |
| `--root-path PREFIX` | Start every link with `PREFIX`, for a reverse proxy that serves anyface under a sub-path. |
| `--http` | With `--mcp`, serve MCP over [Streamable HTTP](mcp.md#sharing-one-server-over-http) instead of stdio. |
| `--timeout SECONDS` | Give up on a function after `SECONDS`. The default is no limit. |
| `--max-runs N` | Refuse new runs while `N` are in progress. The default is 64. |
| `--max-upload-mb MB` | Refuse requests larger than `MB` megabytes. The default is 200. |
| `--allow-host NAME` | Only answer requests addressed to `NAME`. Repeat it for several names. |
| `--allow-server-paths` | On a non-local `--host`, let callers name files on the server for `Path` parameters. |
