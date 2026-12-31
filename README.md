<div align="center">

# anyface

**Write a Python function once. Get a CLI, a web form, a REST API and an MCP tool.**

[Try it in your browser][demo-link] · [Documentation][docs-link] · [Quick Start](#2-quick-start) · [Usage](#4-usage) · [Security](#6-security) · [Contributing][contributing-link] · [Issues][issues-link]

</div>

<div align="center">

[![][pypi-shield]][pypi-link]
[![][ci-shield]][ci-link]
[![][stars-shield]][stars-link]
[![][python-shield]][python-link]
[![][deps-shield]][deps-link]
[![][mcp-shield]][mcp-link]
[![][license-shield]][license-link]
[![][status-shield]]()

</div>

<div align="center">

![anyface turning one function into a CLI, a web form, a REST API and an MCP tool](https://raw.githubusercontent.com/Tejo0507/anyface/main/docs/demo.gif)

</div>

## `1` [What is anyface?](#1-what-is-anyface)

anyface is a **small Python framework that turns a plain, type-hinted function into four interfaces at once**: a command-line tool, a web form for people, a REST API with OpenAPI docs, and an MCP server that AI assistants can call. It reads the function's type hints, defaults and help text, and builds every interface from them. There is no UI code, routing or schema to write, and the interfaces cannot drift apart, because they all come from the same function.

### Key Highlights

- **One decorator, four interfaces.** `@anyface` plus `anyface.run()` gives a CLI, `--web`, `--api` and `--mcp`.
- **No-code mode.** `anyface tools.py --web` serves functions from an existing script without editing it.
- **Built for people who don't code.** The web form has file uploads, dropdowns, inline image previews and downloads, in light and dark themes.
- **Ready for AI assistants.** The MCP server publishes JSON schemas for inputs and results, built from your type hints and help text. It works with MCP SDK 1.x and 2.x.
- **The same rules everywhere.** Limits, nested models, unions and your own types are checked by one engine, and the tests send the same input through all four interfaces to prove it.
- **Zero dependencies at the core.** The CLI and the web form use only the standard library. FastAPI and the MCP SDK are optional extras.
- **Secure by default.** Servers listen on localhost only and are protected against DNS rebinding and cross-site requests.
- **No lock-in.** The decorator returns your function unchanged, so it stays an ordinary function you can import, test and call.

## `2` [Quick Start](#2-quick-start)

```bash
pip install "anyface-py[all]"
```

```python
# app.py
from pathlib import Path
from typing import Annotated

from anyface import anyface


@anyface
def resize(
    image: Annotated[Path, "The picture to resize."],
    width: Annotated[int, "New width in pixels."] = 800,
    grayscale: bool = False,
) -> Path:
    ...


if __name__ == "__main__":
    anyface.run()
```

```bash
python app.py photo.jpg --width 400 --grayscale   # command line
python app.py --web                               # web form in the browser
python app.py --api                               # REST API, docs at /docs
python app.py --web --api                         # both on one port, API under /api
python app.py --web --reload                      # restart the server when the script changes
python app.py --mcp                               # MCP server for AI assistants
```

The [live demos][demo-link] run in your browser, with nothing to install: edit the Python and see all four interfaces change.

If anyface saves you some work, a star on GitHub helps other people find it.

## `3` [Installation](#3-installation)

anyface needs Python 3.10 or newer.

### Using pip

```bash
pip install anyface-py             # CLI and web form, no dependencies
pip install "anyface-py[api]"      # adds the REST API (FastAPI and Uvicorn)
pip install "anyface-py[mcp]"      # adds the MCP server
pip install "anyface-py[all]"      # everything
```

> [!NOTE]
> The package is called **`anyface-py`** on PyPI, because PyPI treats `anyface` as too close to an unrelated package. Everything else is `anyface`: you write `from anyface import anyface`, and the command is `anyface`.

### Run without installing

You can run anyface without installing it first. With [uv](https://docs.astral.sh/uv/):

```bash
uvx --from "anyface-py[all]" anyface --help
```

Or with [pipx](https://pipx.pypa.io/):

```bash
pipx run --spec "anyface-py[all]" anyface --help
```

Drop `[all]` if you only need the core package:

```bash
uvx --from anyface-py anyface --help
pipx run --spec anyface-py anyface --help
```

### Development installation

```bash
git clone https://github.com/Tejo0507/anyface.git
cd anyface
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # Windows: .venv\Scripts\pip install -e ".[dev]"

pytest -q
ruff check .
```

### Repository layout

| Path | What |
| --- | --- |
| `src/anyface/` | The package. [How it works][architecture-link] explains each part. |
| `examples/` | Runnable demos: image resizing, CSV summaries, invoices, text tools, a unit converter, QR codes, Markdown to HTML and an async page fetch. |
| `examples/deploy/` | The files the deployment guide uses, built and checked in CI. |
| `docs/` | The documentation site, built with MkDocs Material (`pip install -e ".[docs]"`, then `mkdocs serve`). |
| `tests/` | The test suite. |
| `benchmarks/` | Start-up, request and upload measurements, with results. |

## `4` [Usage](#4-usage)

### Interfaces

| Run with | Result |
| --- | --- |
| *(no flag)* | A command line. Required parameters are positional and the rest are `--options`. Booleans become `--flag` / `--no-flag`. Several functions become subcommands. |
| `--web` | A web form. `Path` becomes a file upload and choices become dropdowns. A returned `Path`, `bytes` or list of files can be downloaded, and images show inline. |
| `--api` | A REST API. Each function becomes `POST /<function>` with a JSON body, and interactive docs are at `/docs`. |
| `--mcp` | An MCP server over stdio, for Claude, Cursor and other MCP clients. Add `--http` to share one server over HTTP. |

`--web` and `--api` also accept `--host` and `--port`. The default is `127.0.0.1:8000`. Add `--open` to open the web form, or the API docs for `--api` alone, in your browser once the server is listening.

Use both flags, `--web --api`, to serve the form and the API from one process on one port. The form stays at `/` and the API moves under `/api`, with its docs at `/api/docs`.

The web form and the REST API refuse requests larger than 200 MB. Change that with `--max-upload-mb`, for example `python app.py --web --max-upload-mb 50` on a public server, or a larger number for video files on your own machine.

Under each result, the web form shows the same call as a command line, and as a `curl` request when the API is served too, so a run that worked in the browser can go straight into a script. On Windows both lines are written for PowerShell, unless the server was started from Git Bash. With `--token-env`, the `curl` line reads the token from `$ANYFACE_TOKEN` and never shows it. Runs that uploaded a file skip both lines, because the file only exists on the server.

`--timeout SECONDS`, `--max-runs N` and `--max-upload-mb MB` limit how long a function may take, how many run at once and how large a request may be. The [command line page](https://tejo0507.github.io/anyface/cli/#server-options) lists every option.

A result that is a list of dicts with the same keys, a list of dataclasses, Pydantic models or named tuples with the same fields, or a pandas DataFrame, is shown in the web form as a table with one column per key, and the JSON stays one click away under it. Tables show the first 500 rows.

Add `--reload` to `--web`, `--api` or both while you are building a tool. The server restarts on the same host, port and token whenever the script, or a `.py` file next to it, is saved. A save with a syntax error prints the error and waits for the next save instead of exiting. `--reload` does not work with `--mcp`, because MCP clients start and restart a stdio server themselves.

### Streaming generator output

A generator function streams each item as it is produced, which suits log tailers, batch jobs and token streams:

```python
from pathlib import Path

from anyface import anyface

@anyface
def process(folder: Path):
    for file in sorted(folder.iterdir()):
        yield f"done: {file.name}"
```

`async def ... yield` works the same way. The CLI prints each item on its own line as soon as it arrives, the REST API streams newline-delimited JSON (`application/x-ndjson`, one `{"result": ...}` object per line), and MCP clients get each item as a progress notification and the full list as the result. The web form lists the items while the function is still running. If the function raises halfway through, the items already sent stay sent and the stream ends with a clear error: a message on stderr and exit status 1 on the CLI, an `{"error": ...}` line from the REST API, a tool error in MCP, and the partial output above the error in the web form.

### No-code mode

Use the `anyface` command to serve functions from a file or module you don't want to edit:

```bash
anyface tools.py --web                          # every public function in tools.py
anyface tools.py --web --title "Image tools"    # custom heading, tab title, and MCP name
anyface tools.py:resize photo.jpg               # one function, on the command line
anyface tools.py:resize,crop --api              # several functions
anyface mypackage.images:resize --mcp           # a function from an installed module
```

Functions with parameter types anyface doesn't support yet, such as `complex`, are skipped with a short note.

### Calling the REST API

```bash
curl -X POST http://127.0.0.1:8000/resize \
     -H "Content-Type: application/json" \
     -d '{"image": "photo.jpg", "width": 400}'
# {"result": "photo-400px.jpg"}

curl -X POST http://127.0.0.1:8000/resize -F image=@photo.jpg -F width=400     # upload the file
```

A browser app on another origin, such as a React app on `localhost:5173`, can call the REST API when you name its origin with the repeatable `--cors-origin` option:

```bash
python app.py --api --cors-origin http://localhost:5173 --cors-origin https://myapp.example
```

Only the named origins get CORS headers, and `Authorization` and `Content-Type` are allowed so `--token-env` keeps working from the browser. Without the option no CORS headers are sent. A wildcard `*` is accepted only when no token is set.

Both the web form and the REST API serve `GET /health` for Docker, Kubernetes and load balancer checks. It returns `{"status": "ok"}` with status 200, works with or without a token, and does not call any user function.

### Connecting an MCP client

For Claude Desktop, add the server to `claude_desktop_config.json`, using absolute paths:

```json
{
  "mcpServers": {
    "image-tools": {
      "command": "anyface",
      "args": ["/path/to/tools.py", "--mcp"]
    }
  }
}
```

With uvx, no install is needed. Claude Desktop config:

```json
{
  "mcpServers": {
    "image-tools": {
      "command": "uvx",
      "args": ["--from", "anyface-py[all]", "anyface", "/path/to/tools.py", "--mcp"]
    }
  }
}
```

**Claude Code** ([docs](https://code.claude.com/docs/en/mcp)) registers the server from the command line:

```bash
claude mcp add image-tools -- anyface /path/to/tools.py --mcp
```

**Cursor** ([docs](https://docs.cursor.com/context/model-context-protocol)) reads the same `mcpServers` block as Claude Desktop. Put it in `.cursor/mcp.json` in your project, or in `~/.cursor/mcp.json` to use it everywhere.

**VS Code** ([docs](https://code.visualstudio.com/docs/copilot/customization/mcp-servers)) uses a `servers` key instead, in `.vscode/mcp.json`:

```json
{
  "servers": {
    "image-tools": {
      "type": "stdio",
      "command": "anyface",
      "args": ["/path/to/tools.py", "--mcp"]
    }
  }
}
```

In every client, use absolute paths, and make sure the `anyface` command is on the `PATH` that the client starts with. If it is not, give the full path to it in `command`.

To share a running server with several clients, start Streamable HTTP instead of stdio:

```bash
anyface /path/to/tools.py --mcp --http --host 127.0.0.1 --port 8000 --token-env ANYFACE_TOKEN
```

Set `ANYFACE_TOKEN` to a secret of at least 16 characters in the server environment. Configure the client with the Streamable HTTP URL `http://127.0.0.1:8000/mcp` and send the same secret in the `Authorization: Bearer <token>` header. Omit `--token-env` to run locally without a token.

### Several functions in one file

```bash
python text_tools.py word-count "the quick brown fox"
python text_tools.py slugify "Hello World" --separator _
python text_tools.py --web     # a start page links to each function
```

### Shell completion

`--completion bash`, `zsh`, `fish` or `powershell` prints a completion script for the command line: function names, `--options`, and the choices of a `Literal` or `Enum`, plus the server options after `--web`, `--api` or `--mcp`. It needs no extra package.

```bash
source <(./text_tools.py --completion bash)                     # in ~/.bashrc
source <(./text_tools.py --completion zsh)                      # in ~/.zshrc, after compinit
./text_tools.py --completion fish | source                      # in ~/.config/fish/config.fish
./text_tools.py --completion powershell | Out-String | Invoke-Expression   # in $PROFILE
```

The script completes the program by its own name, so use it when you run the tool as `./text_tools.py` (with `chmod +x` and a `#!/usr/bin/env python3` line) or as a command installed with your package, not as `python text_tools.py`. Choices with spaces or quotes are left out.

### Using it from code

`anyface` is a ready-made `App`. Create your own when you want a separate set of functions or a custom title:

```python
from anyface import App

app = App(title="Image tools")

@app
def resize(...): ...

app.run(["--web", "--port", "9000"])
```

The decorator takes options for a single function, such as another name, a time limit, or the interfaces that may offer it:

```python
@app(name="shrink", timeout=30, interfaces=["cli", "web"])
def resize_to_fit(...): ...
```

### In a notebook

`app.run(["--web"])` blocks the cell until you interrupt the kernel. In Jupyter, use `serve()` instead: it starts the server in the background, prints the address and returns at once, so you can keep working while the form is up.

```python
server = app.serve(web=True, port=8000)
server.url          # 'http://127.0.0.1:8000'
# ... keep working in the notebook ...
server.stop()       # frees the port, so serve() can be called again
```

`serve(api=True)` serves the REST API instead, and `serve(web=True, api=True)` serves both on one port, with the API under `/api`, just like `--web --api`. The same safety applies as on the command line: the server listens on `127.0.0.1` unless you pass `host=`, requests addressed to other hosts are rejected on a local bind, a public bind prints a warning, and `token_env="ANYFACE_TOKEN"` (or `token_env=True` for that default name) requires the token from that environment variable. Calling `serve()` on a port that is already taken raises a clear error instead of a traceback.

## `5` [Supported Types](#5-supported-types)

| Type hint | CLI | Web form | REST API and MCP |
| --- | --- | --- | --- |
| `str`, `int`, `float` | value | text or number box | string, integer, number |
| `bool` | `--flag` / `--no-flag` | checkbox | boolean |
| `Path`, `bytes` | file path | file upload | path or base64 text, or an upload in the REST API |
| `date`, `time`, `datetime` | `2026-12-08T14:30:00Z` | date and time pickers | string |
| `timedelta`, `Decimal`, `UUID` | value | text box | string |
| `Literal["a", "b"]` or an `Enum` | one of the choices | dropdown, or checkboxes for a list | enum |
| `list[X]`, `set[X]`, `tuple[X, ...]` | several values | one item per line | array |
| `tuple[int, str]` | one value per position | one input per position | array of fixed length |
| `dict[str, X]` | `--labels key=value`, repeated | one `key=value` per line | object |
| a dataclass, Pydantic model, `TypedDict` or `NamedTuple` | `--size-width` per field | grouped fields | object |
| lists of models and other nested types | JSON | JSON box | array or object |
| `X \| Y` | the first type that fits | text box | any of the types |
| `X \| None` or `Optional[X]` | optional | optional | nullable |

The [types page][types-link] has the full list.

Limits go in `Annotated`, and every interface enforces them:

```python
from anyface import Limits, anyface

@anyface
def resize(width: Annotated[int, "New width.", Limits(ge=1, le=10_000)] = 800): ...
```

`Ge(1)` from annotated-types and `Field(ge=1)` from Pydantic work the same way. For a type anyface doesn't know, [`register_type()`][register-link] teaches it once for all four interfaces.

A dataclass or Pydantic model parameter gets one input per field, and the function receives an instance of it:

```python
@dataclass
class Size:
    width: Annotated[int, "Width in pixels."]
    height: int = 600

@anyface
def resize(image: Path, size: Size) -> Path: ...
```

On the command line each field is an option named after the parameter (`--size-width 800 --size-height 400`), the web form groups the fields under the parameter's name, and the REST API and MCP take a nested object (`{"size": {"width": 800}}`). Defaults come from the class, or from a default instance such as `size: Size = Size(800, 600)`. Pydantic validators and `__post_init__` checks run as usual, and their errors are shown like any other input error. Models can hold other models, and the option names join up: `--thumb-size-width 200`.

Tuples and sets take the same values as a list, and the function gets back the type it asked for, so a `set[str]` drops repeated items.

Datetimes are passed on with or without a timezone, as given. The web picker has no timezone, so it starts blank for a timezone-aware default, and a blank field uses that default.

`async def` functions work in every interface. Parameters without a type hint take the type of their default value. Without a default, text from the command line and the web form stays text, and the REST API and MCP pass any JSON value on as it is.

A function can return `bytes`, for an image or a PDF made in memory. The CLI writes them as they are when the output is redirected (`python app.py > out.png`), the web form offers them as a download, the REST API sends them as base64 or as a file, and MCP sends images as images. Returning an `io.BytesIO` works the same way, and an `io.StringIO` is shown as text. In Windows PowerShell, save it with `cmd /c --% python app.py > out.png`, because PowerShell changes binary output.

### Progress for slow functions

In the web form, a run that takes more than two seconds moves to its own page, which updates in place until the result is ready, so a slow function never looks stuck. To show real progress, give the function a parameter typed `Progress` and call it as the work goes on:

```python
from anyface import Progress, anyface

@anyface
def resize_all(folder: Path, width: int = 800, progress: Progress = Progress()) -> int:
    images = sorted(folder.glob("*.jpg"))
    for done, image in enumerate(images, start=1):
        ...
        progress(done, len(images), image.name)
    return len(images)
```

anyface fills the parameter in, and it never shows up as an input. The web form shows a progress bar, the CLI prints each update to stderr, and MCP clients get progress notifications. The REST API ignores it. A plain `Progress()` default reports nowhere, so the function still works when you call it yourself.

### Help text

Write help text with `Annotated`:

```python
def resize(width: Annotated[int, "New width in pixels."] = 800): ...
```

`Annotated[int, Field(description="...")]` from pydantic and `Annotated[int, Doc("...")]` from `typing_extensions` work too, and a plain string wins if a parameter has both.

Or keep the docstrings you already have. Google, NumPy and Sphinx styles all work. The first paragraph becomes the function's description, and the parameter section gives each parameter its help text.

## `6` [Security](#6-security)

anyface is built for running your own functions on your own machine, and the defaults reflect that.

| Protection | What it prevents |
| --- | --- |
| Listens on `127.0.0.1` only | Other machines on the network reaching your functions |
| Rejects requests not addressed to localhost | DNS rebinding, where a malicious site points its domain at your machine |
| Same-origin check on every `POST`, to the form and the API | Cross-site request forgery from other websites |
| Optional token with `--token-env` | Strangers running your functions on a shared network |
| Uploads only for `Path` parameters on a public address | Callers reading files of their choice from the server |
| Private upload folder, deleted with its run | Uploads escaping their folder, and leftover files |
| 200 MB request limit, written to disk as it arrives | A single request exhausting memory |
| At most 64 runs at once, and an optional `--timeout` | A burst of slow calls taking over the machine |
| Download-only files, strict CSP, `nosniff`, no framing | Returned HTML or SVG files running scripts, and clickjacking |

### Requiring a token

On a local address no login is needed. Before you listen on another address, put a token in an environment variable and pass `--token-env`:

```bash
export ANYFACE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe())')"
python app.py --web --host 0.0.0.0 --token-env
python app.py --api --host 0.0.0.0 --token-env ANYFACE_TOKEN
```

- The web form shows a login page and keeps you logged in with an `HttpOnly`, `SameSite=Strict` cookie that never contains the token itself.
- The REST API wants `Authorization: Bearer <token>` on every call. The **Authorize** button in `/docs` fills it in for you.
- The token is read only from the environment, never from the command line, where it would show up in shell history and process lists. Tokens shorter than 16 characters are refused, and comparisons run in constant time.

> [!WARNING]
> Without `--token-env`, anyone who can reach a server on `--host 0.0.0.0` can run your functions, and anyface prints a warning when you do this. anyface serves plain HTTP, so on an untrusted network put a TLS proxy such as Caddy in front, or the token can be read in transit. anyface is not a sandbox: a function runs with all the rights of the process that serves it.

### Behind a reverse proxy on a sub-path

When a proxy serves anyface under a sub-path such as `https://example.com/tools/`, pass the same path with `--root-path`, so every link, redirect and form action starts with it, and the API docs fetch their schema from the right place:

```bash
python app.py --web --api --root-path /tools
```

The proxy should strip the prefix before passing a request on, as Caddy's `handle_path /tools/*` and nginx's `proxy_pass http://127.0.0.1:8000/;` do. The web form also accepts requests that still carry it. In Git Bash on Windows, write `--root-path tools`, since Git Bash turns an argument like `/tools` into a Windows path.

The full policy, and how to report a vulnerability privately, are in [SECURITY.md][security-link].

## `7` [Comparison](#7-comparison)

| | CLI | Web form | REST API | MCP | Works from plain type hints | Core dependencies |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| **anyface** | Yes | Yes | Yes | Yes | Yes | None |
| [Typer](https://typer.tiangolo.com) | Yes | — | — | — | Yes | A few |
| [Click](https://click.palletsprojects.com) | Yes | — | — | — | No, you declare types in decorators | None |
| [FastAPI](https://fastapi.tiangolo.com) | — | — | Yes | — | Yes | Several |
| [MCP SDK / FastMCP](https://py.sdk.modelcontextprotocol.io/) | — | — | — | Yes | Yes | Several |
| [Gradio](https://www.gradio.app/docs) | — | Yes | Yes | Yes | No, you declare components | Many |
| [Streamlit](https://docs.streamlit.io) | — | Yes | Experimental | Experimental | No, you write the UI with `st.*` calls | Many |

Streamlit's agent API (its REST and MCP endpoints) is experimental and off by default. Turn it on with `server.enableAgentApi`.

**When to use something else**

- **Typer**: CLIs with nested subcommand groups. anyface makes each function one flat subcommand.
- **Click**: CLIs that need fine control over options, prompts and command groups.
- **FastAPI**: a full web service with its own routes, middleware and authentication.
- **MCP SDK / FastMCP**: MCP servers that need resources or prompts, not only tools.
- **Gradio**: ML demos with rich media, such as image, audio and video input and output.
- **Streamlit**: data dashboards with charts and filters that change as people interact with them.

## `8` [Built with anyface](#8-built-with-anyface)

Tools people have made with anyface, starting with the examples in this repository:

- [CSV summary](examples/csv_summary.py) (CLI, web form, REST API): summarizes each column of a CSV file, with the minimum, maximum and mean for number columns and a count of distinct values for the rest.
- [Image resizer](examples/resize_image.py) (CLI, web form, MCP): resizes a picture to a chosen width, optionally converting it to black and white.
- [Invoice](examples/invoice.py) (CLI, web form, REST API, MCP): adds up a customer's order lines with nested models, limits and exact decimal amounts.
- [Text tools](examples/text_tools.py) (CLI, web form): counts words, makes URL-friendly slugs and changes the case of lines of text, as three functions in one file.

Built something with anyface? Open a pull request adding your tool to this list; small scripts count too. [CONTRIBUTING.md][contributing-link] explains how to add an entry.

## `9` [FAQ](#9-faq)

**Does my function change?**
No. `@anyface` registers the function and returns it unchanged.

**Can the web form and the API run at the same time?**
Yes. `python app.py --web --api` serves the form at `/` and the API at `/api` on the same port. `--token-env` protects both, and the API still expects the `Authorization: Bearer` header.

**Port 8000 fails on Windows.**
Windows sometimes reserves that port range. anyface reports this clearly. Choose another port with `--port 8080`.

**What happens with an unsupported parameter type?**
You get a clear error when the function is registered, naming the parameter and its type. The `anyface` command skips that function with a note instead. You can teach anyface the type with [`register_type()`][register-link].

**Can I stop a function that takes too long?**
`--timeout 30` ends the wait after 30 seconds. An `async def` function is cancelled. Python can't stop a plain function from outside, so it goes on in the background until it returns or reports progress.

**I'm coming from 0.5 or earlier. What changed?**
Most programs work unchanged. [Upgrading to 1.0][migration-link] lists what behaves differently.

**Can I deploy it publicly?**
Yes, with `--token-env` and behind a TLS proxy, or on a VPN. The [Docker and Caddy guide][deploy-link] sets up a container with token login and HTTPS. See also [Requiring a token](#requiring-a-token).

## `10` [Roadmap](#10-roadmap)

**Done in 1.0**

- [x] Limits from `Annotated` metadata, nested models and your own types (#16, #96, #73)
- [x] File uploads and result schemas in the REST API (#34, #69)
- [x] Timeouts, run limits and an upload limit you can change (#70, #97)
- [x] Live output in the web form (#95)

**Next**

- [ ] A Stop button for running jobs in the web form (#100)
- [ ] Players for returned audio and video, and CSV downloads for tables (#125, #127)
- [ ] What a function prints, shown in the web form (#144)
- [ ] Returned Pillow images and Matplotlib figures shown as pictures (#142, #143)
- [ ] Sound and files for AI assistants (#163, #164)
- [ ] fish in `--completion` (#126)

**Being considered**

- Running a function in a separate process, so a timeout can stop it for good
- Results that survive a restart of the web form
- More than one token, each with its own set of functions

Suggestions are welcome in [Issues][issues-link].

## `11` [Contributing](#11-contributing)

Contributions of all kinds are welcome: bug reports, ideas, documentation and code.

- **New here?** Issues labelled [good first issue][good-first-issue-link] are small, well-defined starting points.
- **Want something bigger?** Issues labelled [help wanted][help-wanted-link] follow the [roadmap](#10-roadmap).
- **Have a question, or built something with anyface?** Start a thread in [Discussions][discussions-link].
- **Found a bug or have a concrete feature request?** [Open an issue][new-issue-link].

[CONTRIBUTING.md][contributing-link] covers setup, code style and the branch workflow. Please report security problems privately, as [SECURITY.md][security-link] describes.

### Support the project

If anyface saves you time, please **[star the repository][stars-link]** on GitHub. Stars help other developers find the project and show that it is worth maintaining. Sharing it with a colleague who writes Python scripts helps too.

[![Star History Chart](https://api.star-history.com/svg?repos=Tejo0507/anyface&type=Date)](https://star-history.com/#Tejo0507/anyface&Date)

## License

anyface is [MIT][license-link] licensed. Copyright © 2026 Tejo Sridhar M V S.

<!-- LINK GROUP -->

[pypi-shield]: https://img.shields.io/pypi/v/anyface-py?style=flat-square&label=PyPI&color=3775A9
[pypi-link]: https://pypi.org/project/anyface-py/
[demo-link]: https://anyface-py.vercel.app/demo
[docs-link]: https://tejo0507.github.io/anyface/
[types-link]: https://tejo0507.github.io/anyface/types/
[register-link]: https://tejo0507.github.io/anyface/types/#your-own-types
[architecture-link]: https://tejo0507.github.io/anyface/architecture/
[migration-link]: https://tejo0507.github.io/anyface/migration/
[deploy-link]: https://tejo0507.github.io/anyface/deploy/
[stars-shield]: https://img.shields.io/github/stars/Tejo0507/anyface?style=flat-square&label=stars
[stars-link]: https://github.com/Tejo0507/anyface/stargazers
[good-first-issue-link]: https://github.com/Tejo0507/anyface/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22
[help-wanted-link]: https://github.com/Tejo0507/anyface/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22
[new-issue-link]: https://github.com/Tejo0507/anyface/issues/new/choose
[discussions-link]: https://github.com/Tejo0507/anyface/discussions
[ci-shield]: https://img.shields.io/github/actions/workflow/status/Tejo0507/anyface/ci.yml?branch=main&label=CI&style=flat-square
[ci-link]: https://github.com/Tejo0507/anyface/actions/workflows/ci.yml
[python-shield]: https://img.shields.io/badge/python-3.10%20to%203.14-3776AB?style=flat-square&logo=python&logoColor=white
[python-link]: https://www.python.org/downloads/
[deps-shield]: https://img.shields.io/badge/core%20dependencies-none-2ea44f?style=flat-square
[deps-link]: https://github.com/Tejo0507/anyface/blob/main/pyproject.toml
[mcp-shield]: https://img.shields.io/badge/MCP-supported-5865F2?style=flat-square
[mcp-link]: https://modelcontextprotocol.io/
[license-shield]: https://img.shields.io/badge/license-MIT-blue?style=flat-square
[license-link]: https://github.com/Tejo0507/anyface/blob/main/LICENSE
[contributing-link]: https://github.com/Tejo0507/anyface/blob/main/CONTRIBUTING.md
[security-link]: https://github.com/Tejo0507/anyface/blob/main/SECURITY.md
[status-shield]: https://img.shields.io/badge/status-beta-blue?style=flat-square
[issues-link]: https://github.com/Tejo0507/anyface/issues
