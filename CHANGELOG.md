# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.0] - 2026-12-11

### Added
- `Decimal` and `UUID` parameters are supported in every interface. Both travel as JSON strings, so a money value keeps its exact decimal form instead of a float's rounding. Non-finite values such as `NaN` and `Infinity` are refused with a clear error. Thanks to @Hadikashif456 (#62).
- Dataclass and Pydantic model parameters, with one input per field. The CLI gets an option per field (`--size-width`), the web form groups the fields in a fieldset, and the REST API and MCP take a nested object. The function receives an instance, defaults come from the class or a default instance, and validator errors are shown like other input errors. The core still imports without pydantic (#6).
- A web form run that takes more than two seconds moves to a page that refreshes every second until it finishes, with no JavaScript. Functions can report real progress through a parameter typed `anyface.Progress`: the web form shows a progress bar, the CLI prints updates to stderr, and MCP clients get progress notifications (#7).
- Four new examples: a unit converter with an `Enum` dropdown, a QR code generator that returns PNG bytes, Markdown to HTML with a file upload and download, and an `async def` page fetch (#5).
- `--open` opens the web form, or the API docs for `--api` alone, in your browser once the server is listening. A port that is already taken opens nothing, and with `--reload` the page opens once, not on every restart (#3).
- The web form offers returned `bytes` as a download, named from their content (`result.png`, `result.pdf`, `result.zip`), so returned images show inline (#14).
- Each existing file in a returned list gets its own download link and image preview in the web form. Other items in the list are still shown as text (#15).
- `tuple[X, ...]`, `set[X]` and `frozenset[X]` parameters work like lists in every interface, and the function receives the type it asked for (#13).
- Pre-commit hooks for contributors (`pre-commit install`) that run the same ruff checks as CI, plus whitespace, end-of-file and YAML checks. Thanks to @Mustikx (#27).
- Parameter help text is also read from `Annotated[..., Field(description="...")]` (pydantic) and `Annotated[..., Doc("...")]` (`typing_extensions`), in the command line, web form, REST API and MCP tools. A plain string still wins if a parameter has both, and the core still imports without pydantic. Thanks to @guestgituser67 (#56).
- `--reload` restarts `--web`, `--api` or both whenever the script, or a `.py` file next to it, is saved. A save with a syntax error prints the error and waits for the next save. Thanks to @mrigankad (#50).
- Each web form result shows the same call as a command line, and as a `curl` request with `--web --api`, so a run that worked in the browser can go straight into a script. The token is read from its environment variable and never shown. Thanks to @mrigankad (#48).
- `--version` prints the version from `anyface.__version__` and exits. Thanks to @interset-wq (#47).
- `GET /health` (and `HEAD`) on the web form and the REST API returns `{"status": "ok"}` for Docker, Kubernetes and load balancer checks. It works with or without a token and never calls a user function. Thanks to @Furox-Art (#37).

### Changed
- Returned `bytes` are written as they are by the CLI when the output is redirected, and sent as base64 by the REST API and MCP, instead of as Python's `b'...'` text.
- Functions with a positional-only parameter (`def f(x, /)`) are refused with a clear message when they are registered, instead of failing on every call, since anyface passes every value by name.

### Fixed
- Web form fields now link their help text and validation errors for screen readers. Thanks to @limeefun (#39).
- The command line shown under a web form result works when a value starts with `-` or an optional list comes before a positional argument. When a list item such as `-a` can't be written for argparse at all, the line is left out instead of shown wrong.

## [0.2.0] - 2026-12-09

### Added
- `--token-env [NAME]` requires a token, read from an environment variable (`ANYFACE_TOKEN` by default), before `--web` or `--api` runs anything. The web form gets a login page with an `HttpOnly`, `SameSite=Strict` session cookie, and the REST API takes `Authorization: Bearer <token>`, with an Authorize button in `/docs`.
- `datetime.date` and `datetime.datetime` parameters work in the CLI, web form, REST API and MCP tools. Thanks to @HashniKavindhya (#26).
- `--web --api` serves the web form and the REST API from one process on one port, with the API under `/api` and its docs at `/api/docs`.

### Changed
- Results that are dataclasses, Pydantic models, generators, dates or times are shown as JSON instead of their Python repr.

### Fixed
- `Optional[Annotated[str, "help"]]` parameters are accepted and keep their help text.
- A parameter named `command` no longer breaks apps that have several functions.
- The web form keeps an unchecked box unchecked after a run, and passes text exactly as typed, including leading and trailing spaces.
- The web form answers `HEAD` requests instead of returning 501.
- `Path`, `Enum` and `list[Path]` defaults appear as plain strings in the OpenAPI schema, without serializer warnings.

## [0.1.0] - 2026-12-08

The first public release, published on PyPI as `anyface-py` (`pip install anyface-py`). The import name and the command are `anyface`.

### Added
- `@anyface` decorator and `anyface.run()`, which turn one function into a CLI, a web form (`--web`), a REST API (`--api`) and an MCP server (`--mcp`).
- An `anyface script.py:func` command that serves functions from an existing file or module without changing its code.
- Support for `str`, `int`, `float`, `bool`, `Path`, `Literal`, `Enum`, `list[...]` and `Optional` parameters.
- Help text read from `Annotated[...]` or from Google- or NumPy-style docstrings.
- Multiple-file uploads for `list[Path]` parameters in the web form.
- MCP support for both MCP SDK 1.x (`FastMCP`) and 2.x (`MCPServer`).

### Security
- Servers listen on localhost by default and reject foreign `Host` headers, which blocks DNS rebinding.
- The web form rejects cross-site submissions, limits upload size, and sends strict security headers.
- A warning is printed when a server listens on a non-local address.

[Unreleased]: https://github.com/Tejo0507/anyface/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/Tejo0507/anyface/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Tejo0507/anyface/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Tejo0507/anyface/releases/tag/v0.1.0
