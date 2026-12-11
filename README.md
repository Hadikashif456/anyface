<div align="center">

# anyface

**Write a Python function once. Get a CLI, a web form, a REST API and an MCP tool.**

[Quick Start](#2-quick-start) · [Usage](#4-usage) · [Security](#6-security) · [Contributing][contributing-link] · [Issues][issues-link]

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
- **Ready for AI assistants.** The MCP server publishes a proper JSON schema built from your type hints and help text. It works with MCP SDK 1.x and 2.x.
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
| `src/anyface/spec.py` | Reads a function's signature, type hints and help text into a `FunctionSpec`, which every interface uses. |
| `src/anyface/cli.py` | The command line, built on `argparse`. |
| `src/anyface/web.py` | The web form, using only the standard library. The page template lives in `templates/`. |
| `src/anyface/rest.py` | The REST API, built on FastAPI. |
| `src/anyface/mcp_server.py` | The MCP server. |
| `src/anyface/security.py` | Host and origin checks, and the warning for public addresses. |
| `src/anyface/launcher.py` | The `anyface` command for serving existing scripts. |
| `examples/` | Runnable demos: image resizing, CSV summaries, text tools, a unit converter, QR codes, Markdown to HTML and an async page fetch. |
| `tests/` | The test suite. |

## `4` [Usage](#4-usage)

### Interfaces

| Run with | Result |
| --- | --- |
| *(no flag)* | A command line. Required parameters are positional and the rest are `--options`. Booleans become `--flag` / `--no-flag`. Several functions become subcommands. |
| `--web` | A web form. `Path` becomes a file upload and choices become dropdowns. A returned `Path`, `bytes` or list of files can be downloaded, and images show inline. |
| `--api` | A REST API. Each function becomes `POST /<function>` with a JSON body, and interactive docs are at `/docs`. |
| `--mcp` | An MCP server over stdio, for Claude, Cursor and other MCP clients. |

`--web` and `--api` also accept `--host` and `--port`. The default is `127.0.0.1:8000`. Add `--open` to open the web form, or the API docs for `--api` alone, in your browser once the server is listening.

Use both flags, `--web --api`, to serve the form and the API from one process on one port. The form stays at `/` and the API moves under `/api`, with its docs at `/api/docs`.

Under each result, the web form shows the same call as a command line, and as a `curl` request when the API is served too, so a run that worked in the browser can go straight into a script. With `--token-env`, the `curl` line reads the token from `$ANYFACE_TOKEN` and never shows it. Runs that uploaded a file skip both lines, because the file only exists on the server.

Add `--reload` to `--web`, `--api` or both while you are building a tool. The server restarts on the same host, port and token whenever the script, or a `.py` file next to it, is saved. A save with a syntax error prints the error and waits for the next save instead of exiting. `--reload` does not work with `--mcp`, because MCP clients start and restart a stdio server themselves.

### No-code mode

Use the `anyface` command to serve functions from a file or module you don't want to edit:

```bash
anyface tools.py --web                     # every public function in tools.py
anyface tools.py:resize photo.jpg          # one function, on the command line
anyface tools.py:resize,crop --api         # several functions
anyface mypackage.images:resize --mcp      # a function from an installed module
```

Functions with parameter types anyface doesn't support yet, such as `dict`, are skipped with a short note.

### Calling the REST API

```bash
curl -X POST http://127.0.0.1:8000/resize \
     -H "Content-Type: application/json" \
     -d '{"image": "photo.jpg", "width": 400}'
# {"result": "photo-400px.jpg"}
```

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

### Several functions in one file

```bash
python text_tools.py word-count "the quick brown fox"
python text_tools.py slugify "Hello World" --separator _
python text_tools.py --web     # a start page links to each function
```

### Using it from code

`anyface` is a ready-made `App`. Create your own when you want a separate set of functions or a custom title:

```python
from anyface import App

app = App(title="Image tools")

@app
def resize(...): ...

app.run(["--web", "--port", "9000"])
```

## `5` [Supported Types](#5-supported-types)

| Type hint | CLI | Web form | REST API and MCP |
| --- | --- | --- | --- |
| `str`, `int`, `float` | value | text or number box | string, integer, number |
| `bool` | `--flag` / `--no-flag` | checkbox | boolean |
| `Path` | file path | file upload | string path |
| `datetime.date` | `2026-12-08` | date picker | string (`date`) |
| `datetime.datetime` | `2026-12-08T14:30:00Z` | local date and time picker | string (`date-time`) |
| `Decimal`, `UUID` | value | text box | string |
| `Literal["a", "b"]` or an `Enum` | one of the choices | dropdown | enum |
| `list[str]`, `list[int]`, `list[float]` | several values | one item per line | array |
| `list[Path]` | several paths | multi-file upload | array of paths |
| `tuple[X, ...]`, `set[X]`, `frozenset[X]` | like a list | like a list | array |
| a dataclass or Pydantic model | `--size-width` per field | grouped fields | object |
| `X \| None` or `Optional[X]` | optional | optional | nullable |

A dataclass or Pydantic model parameter gets one input per field, and the function receives an instance of it:

```python
@dataclass
class Size:
    width: Annotated[int, "Width in pixels."]
    height: int = 600

@anyface
def resize(image: Path, size: Size) -> Path: ...
```

On the command line each field is an option named after the parameter (`--size-width 800 --size-height 400`), the web form groups the fields under the parameter's name, and the REST API and MCP take a nested object (`{"size": {"width": 800}}`). Defaults come from the class, or from a default instance such as `size: Size = Size(800, 600)`. Pydantic validators and `__post_init__` checks run as usual, and their errors are shown like any other input error. Fields can use every type in the table except another model.

Tuples and sets take the same values as a list, and the function gets back the type it asked for, so a `set[str]` drops repeated items. Fixed-length tuples such as `tuple[int, int]` are not supported yet.

Datetimes are passed on with or without a timezone, as given. The web picker has no timezone, so it starts blank for a timezone-aware default, and a blank field uses that default.

`async def` functions work in every interface. Parameters without a type hint are treated as `str`, or take the type of their default value.

A function can return `bytes`, for an image or a PDF made in memory. The CLI writes them as they are when the output is redirected (`python app.py > out.png`), the web form offers them as a download, and the REST API and MCP send them as base64.

### Progress for slow functions

In the web form, a run that takes more than two seconds moves to a page that refreshes every second until the result is ready, so a slow function never looks stuck. To show real progress, give the function a parameter typed `Progress` and call it as the work goes on:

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

Or keep the docstrings you already have. Google and NumPy styles both work. The first paragraph becomes the function's description, and the `Args:` or `Parameters` section gives each parameter its help text.

## `6` [Security](#6-security)

anyface is built for running your own functions on your own machine, and the defaults reflect that.

| Protection | What it prevents |
| --- | --- |
| Listens on `127.0.0.1` only | Other machines on the network reaching your functions |
| Rejects requests not addressed to localhost | DNS rebinding, where a malicious site points its domain at your machine |
| Same-origin check on form submissions | Cross-site request forgery from other websites |
| Optional token with `--token-env` | Strangers running your functions on a shared network |
| JSON-only REST API | HTML forms on other sites calling the API |
| Private upload folder, deleted on shutdown | Uploads escaping their folder, and leftover files |
| 200 MB request limit | A single request exhausting memory |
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
> Without `--token-env`, anyone who can reach a server on `--host 0.0.0.0` can run your functions, and anyface prints a warning when you do this. anyface serves plain HTTP, so on an untrusted network put a TLS proxy such as Caddy in front, or the token can be read in transit. `Path` parameters are real file paths, so through the REST API and MCP, the caller chooses which file your function reads.

The full policy, and how to report a vulnerability privately, are in [SECURITY.md][security-link].

## `7` [Comparison](#7-comparison)

| | CLI | Web form | REST API | MCP | Works from plain type hints | Core dependencies |
| --- | :-: | :-: | :-: | :-: | :-: | :-: |
| **anyface** | Yes | Yes | Yes | Yes | Yes | None |
| Typer | Yes | — | — | — | Yes | A few |
| FastAPI | — | — | Yes | — | Yes | Several |
| MCP SDK / FastMCP | — | — | — | Yes | Yes | Several |
| Gradio | — | Yes | Yes | Yes | No, you declare components | Many |

Gradio and Streamlit are the better choice for a custom-designed app. anyface is for making a function available everywhere with no interface code at all.

## `8` [FAQ](#8-faq)

**Does my function change?**
No. `@anyface` registers the function and returns it unchanged.

**Can the web form and the API run at the same time?**
Yes. `python app.py --web --api` serves the form at `/` and the API at `/api` on the same port. `--token-env` protects both, and the API still expects the `Authorization: Bearer` header.

**Port 8000 fails on Windows.**
Windows sometimes reserves that port range. anyface reports this clearly. Choose another port with `--port 8080`.

**What happens with an unsupported parameter type?**
You get a clear error when the function is registered, naming the parameter and its type. The `anyface` command skips that function with a note instead.

**Can I deploy it publicly?**
Yes, with `--token-env` and behind a TLS proxy, or on a VPN. See [Requiring a token](#requiring-a-token).

## `9` [Roadmap](#9-roadmap)

- [x] Pydantic models and dataclasses as parameters
- [x] Progress reporting for long-running functions in the web form
- [ ] Enforce min, max and length limits from `Annotated` metadata (#16)
- [ ] MCP over Streamable HTTP with `--mcp --http` (#17)
- [x] Serving `--web` and `--api` from one process
- [x] Optional token authentication for servers on public addresses

Suggestions are welcome in [Issues][issues-link].

## `10` [Contributing](#10-contributing)

Contributions of all kinds are welcome: bug reports, ideas, documentation and code.

- **New here?** Issues labelled [good first issue][good-first-issue-link] are small, well-defined starting points.
- **Want something bigger?** Issues labelled [help wanted][help-wanted-link] follow the [roadmap](#9-roadmap).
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
[status-shield]: https://img.shields.io/badge/status-alpha-orange?style=flat-square
[issues-link]: https://github.com/Tejo0507/anyface/issues
