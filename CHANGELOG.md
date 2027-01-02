# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- The web form shows dictionaries of matching dictionaries as a table with row names in the first column and in the CSV download.
- JSON results in the web form have colors for names, text and numbers.
- `App(description=...)` shows a text on the start page of the web form and in the API docs.
- Web addresses in descriptions and help texts are links in the web form.
- Result tables in the web form can be copied as Markdown.
- The browser tab shows the name of the function and of the tool.
- With `--web --api`, the web form links to the API docs.
- The web form asks search engines not to list it.
- A function can be called by its Python name on the command line, so `add_images` works as well as `add-images`.
- `--mcp` without `--http` says so when `--host` or `--port` has no effect.
- A misspelled field in the REST API or MCP gets a suggestion, such as `did you mean 'width'?`
- The terminal shows a progress bar when the total is known.
- `App(version=...)` is the version that MCP clients see.
- Docstring examples appear in the REST API docs and in MCP tool descriptions.
- The running page in the web form says how long a function may run, such as "Stops after 10 seconds", using the shorter of the function and server limits.
- The web form shows tables in a returned dictionary under their keys, each with its own CSV download.
- The web form lists the five most recent runs from this browser, with their time and status.
- Arabic, Hebrew, Persian and other right-to-left text is shown in the right direction in the web form.
- Result tables in the web form say how many rows they have.
- Date and date-time fields in the web form have buttons to fill in the local date or current date and time.
- A Reset button restores a changed web form field to its default without clearing the other fields.
- The web form shows upload progress for files totaling at least 1 MiB and keeps the form if the upload fails.
- The web form shows the size of a returned picture in pixels.
- Error messages in the web form have a Copy button.
- Google- and NumPy-style docstring examples appear in CLI help and web forms.
- The web form warns when selected files together exceed the request size limit, before uploading them.
- `Fraction`, `complex`, `timezone`, `ZoneInfo`, `bytearray` and the four address and network types from `ipaddress` work as parameters.
- `deque`, `OrderedDict`, `defaultdict` and `Counter` work as parameters, and the function gets the type it asked for.
- The web form shows a list of dataclasses, Pydantic models or named tuples as a table with a CSV download, like a list of dicts.
- Phones show the number keys for `Decimal` fields that can't be negative.
- Download links in the web form say the size of the file.
- The web form offers files in a returned dict as downloads named after their keys, alongside other values.
- Web addresses in text results and table cells of the web form are links that open in a new tab.
- Web form checkbox lists with five or more choices have All and None buttons.
- Web result tables have a Copy button that copies the displayed rows as tab-separated values for spreadsheets.
- `range` parameters, written as `1:10` or `1:10:2` in every interface. The end is not included, as in Python.
- A `timedelta` can be written with units, such as `2h`, `90 min`, `1h 30m` or `1 day`, in every interface.
- Download all web table rows as an Excel-compatible CSV, including rows beyond the preview.
- `--completion fish` prints a completion script for the fish shell.
- When a function returns an object without readable text, the web form and the command line name its class and suggest a dict, a dataclass or text. The result itself stays the same.
- The web form has a Clear form link that brings back the default values.
- The web form plays returned audio and video files, and its downloads answer `Range` requests, so the player can jump ahead.
- Files can be dropped on the web form. The field that will take them is highlighted, and a file dropped anywhere else no longer replaces the page.
- A result or table cell that is a hex color, such as `#2f6f4e`, shows a small sample of the color in the web form.
- Result pages print with a white background, dark text and multi-page tables with repeated column headings.
- `docs/cli.md` lists the exit codes of the command line.
- A mistyped command, option or choice on the command line suggests the closest name, such as `Did you mean '--size'?`.
- A mistyped function name after a colon, as in `anyface tools.py:reszie`, suggests the closest function and lists the available functions, such as `Did you mean 'resize'?`.
- `App(title=..., version=...)` gives a tool's command line a `--version` option that prints its own version, and shows the same version on the REST API's OpenAPI page.
- Shell completion offers `--version` when the app has a version.

### Fixed
- Starting a server with a wrong `--host` now names the host instead of blaming the port. A taken port still gives the message about the port.
- The message about a skipped function names the function once.
- Large web uploads reach the right address even when a parameter is named `action`.
- The web form answers many people at the same moment instead of letting some connections time out.
- A wide result table in the web form can be scrolled with the keyboard.
- Listening on `0.0.0.0` shows an address that works on this computer, and one for other devices in the network.
- The option for a parameter named after a Python keyword, such as `class_`, is `--class`. `--class-` still works.
- A key given twice in a dict parameter is refused instead of dropped.
- The REST API refuses JSON that has the same name twice, instead of silently using the last one.
- JSON that is not UTF-8 is refused with a clear message.
- Result tables and their CSV show infinity and NaN instead of an empty cell.
- The error for numbers such as `1,000` or `1e3` says how to write them.
- A default of the wrong type, such as `times: int = "three"`, gives a warning when the function is registered.
- The web form no longer selects the first choice when the default is not one of the choices.
- A default that is not one of the choices gives a warning when the function is registered.
- A default outside its own limits gives a warning when the function is registered.
- `Limits` that no value can meet, such as `ge=5, le=1`, are refused when the function is registered.
- The web form answers `PUT`, `DELETE`, `PATCH` and `OPTIONS` with 405 and an `Allow` header, in its own page style, instead of Python's default error page.
- Result table cells preserve line breaks while still wrapping long text.
- A result table shows a gray "(no name)" above a column without a name, so people and screen readers notice it.
- Sending `GET` (or another non-`POST` method) to a REST API function still answers 405 with `Allow: POST`, and now says to use `POST` with JSON and points to the docs.
- Names such as `maxWidth` and `userID` are split into words in the web form, as in "Max width" and "User ID".
- A deeply nested result no longer ends in a long `RecursionError` traceback; every interface reports that it is nested too deeply.
- Ctrl+C stops a command-line function quietly with exit status 130 instead of printing a `KeyboardInterrupt` traceback.
- In a script with several functions, a mistake in an option shows the usage of that function.
- A percent sign in a function's description is shown once in `--help`, not twice.
- Cutting off CLI output, as in `tool.py | head -1`, no longer prints a `BrokenPipeError` traceback; the tool just stops.
- The web form keeps a line break at the start of a result or of a text box.
- Validation messages from Pydantic `ValueError` and `AssertionError` validators no longer start with `Value error, ` or `Assertion failed, `.
- The web form keeps empty items and line breaks in the default of a list.
- When the server is busy, the web form keeps typed values except secrets and asks users to reselect uploaded files.
- Reloading a quick web result shows the saved result without running the function again.
- CLI `--help` combines parameter limits and default values into one pair of parentheses.
- Numbers that overflow to infinity are rejected with a clear error instead of becoming `inf`.
- `Literal` and `Enum` choices accept different letter case when there is a single match.
- After a run, the web form moves to the result or the error instead of the first field.
- Empty ZIP archives returned as bytes download as `result.zip` instead of `result.bin`.
- Returned MP3, OGG, FLAC and MP4 bytes download as `result.mp3`, `result.ogg`, `result.flac` and `result.mp4` instead of `result.bin`.
- Returned SVG, BMP and gzip bytes download as `result.svg`, `result.bmp` and `result.gz` instead of `result.bin`, and the web form shows the SVG and BMP as pictures.
- Returned M4A, HEIC and AVIF bytes download as `result.m4a`, `result.heic` and `result.avif` instead of `result.bin`, and the web form shows the AVIF as a picture and plays the M4A.
- A returned `io.BytesIO` is offered as a file like returned `bytes`, and a returned `io.StringIO` is shown as text like a returned `str`, in every interface.
- A value that starts with a minus and a digit, such as `-3/4` or `-1+2j`, is no longer read as an option on the command line.
- Errors for a wrong value on the command line name the option as it is typed, such as `--size-width`, instead of the Python parameter.

## [1.0.2] - 2026-12-28

These problems came up in live use on Windows, in new programs written for the purpose, and in thousands of randomly generated functions.

### Fixed
- The commands under a web form result work when pasted into PowerShell on Windows, where quotes in JSON used to get lost. A line that PowerShell cannot express is left out.
- Saving an image or a PDF with `>` in Windows PowerShell damaged the file without a word. anyface now warns, and shows the command that works: `cmd /c --% python app.py > out.png`.
- A function that promises a number and returns `True` or `False` works over MCP, which sends it as `1` or `0`.
- Ctrl+C stops `--api`, `--web --api` and `--mcp --http` without a traceback.
- A failed `assert`, a division by zero or a missing key in a model's own checks, or in a type added with `register_type()`, is reported as an input error. The REST API used to answer with a bare 500, and the web form failed.
- Lines typed into a web form list keep the spaces at their start and end. They used to be cut off, which could change the result without a word. Empty lines are still left out.
- An optional group with a checkbox can be left empty in the web form.
- The command shown under a result is read back before it is shown, so it always repeats the same call.
- `--help` works on Windows when it holds text the code page does not know, such as Hindi, Japanese or emoji, and the output is redirected.
- Two inputs that need the same option, such as `color` and `no_color`, give one clear line on the command line instead of a traceback.
- A returned WAV sound downloads as `result.wav` instead of `result.bin`.

## [1.0.1] - 2026-12-28

Running anyface on about 1,500 functions from public repositories turned up these problems.

### Fixed
- A generator with a return type hint, such as `-> Iterator[int]`, works over MCP. Every call used to fail with "doesn't match its return type hint".
- A function that promises a `tuple` and returns a named tuple works over MCP.
- The REST API and MCP take numbers, lists and other JSON values for parameters without a type hint and for a plain `list` or `dict`. They used to accept only text there, so `def bmi(weight, height)` refused `70`. Text from the command line and the web form still arrives as text.
- `anyface math:sqrt` and other functions from built-in modules start instead of crashing.
- `anyface module:name` prints one clear line when the function can't be used, instead of a traceback.

### Changed
- When a function raises a `TypeError` after values without a precise type hint arrived as text, the message says so and suggests a hint.

## [1.0.0] - 2026-12-28

The core is rebuilt around one parameter tree and one execution engine, which all four interfaces share. Most programs work unchanged. [Upgrading to 1.0](https://tejo0507.github.io/anyface/migration/) lists what behaves differently.

### Added
- Models inside models, lists of models, nested lists, unions such as `int | str`, fixed-length tuples, `TypedDict`, `NamedTuple`, `time`, `timedelta`, `bytes`, `Any`, `NewType`, type aliases and the abstract types `Sequence`, `Iterable`, `Mapping` and `Set` work as parameters in every interface (#96).
- Positional-only parameters, `*args`, `functools.partial` objects, methods and callable instances can be registered.
- Limits in `Annotated`, from anyface's own `Limits`, annotated-types or Pydantic's `Field`. They are checked in every interface, shown in the help text, set on the web form's inputs and written into the JSON Schema (#16).
- `register_type()` teaches anyface a type of your own. Pydantic types such as `HttpUrl` and `SecretStr` work without registering (#73).
- `Input` gives a parameter a label, a placeholder, a large text box or a password box. A secret is never written back into a page or a suggested command.
- The decorator takes `name`, `description`, `timeout`, `interfaces`, `read_only`, `destructive` and `idempotent` for a single function.
- `--timeout SECONDS` and `--max-runs N` for every server, and `--max-upload-mb MB` for the web form and REST API. Thanks to @Hadikashif456 for the upload limit (#70, #97, #118).
- The REST API takes files for `Path` and `bytes` parameters as `multipart/form-data`, with a file picker in `/docs`, and sends a returned file as it is when the request accepts `application/octet-stream` (#34).
- Return type hints describe the result: a response schema in the OpenAPI document, and an output schema with structured content in MCP (#69).
- MCP sends returned images as images, and passes on hints about a tool's effect.
- The page of a running function updates in place and lists a generator's items as they arrive. It still works without JavaScript (#95).
- A **Log out** button in the web form, and a `Secure` login cookie over HTTPS.
- `--allow-host NAME` limits a public server to the names you list.
- Help text from Sphinx-style docstrings.
- Pages on how anyface works, troubleshooting and upgrading, and an invoice example.
- Every example is run by the test suite, so none of them can break unnoticed. Thanks to @Hadikashif456 (#99, #119).

### Changed
- With two required lists, only the first stays positional and the second becomes a required option, such as `--scores 1 2` (#98).
- `1.9` is refused for an `int` instead of being cut to `1`, and `true` is refused for a number.
- A field that the function doesn't have is refused by the REST API and MCP instead of being ignored.
- On an address other than localhost, the REST API takes uploads for `Path` parameters and no longer paths on the server, unless you pass `--allow-server-paths`. `--mcp --http` follows the same rule, and hides the details of a function's error there.
- A REST request whose body isn't JSON gets status 415 instead of 422.
- An MCP tool that returns a list sends it as one JSON text. It used to send every item as a text of its own.
- A web form run's uploads and results are deleted with the run. The last 100 runs are kept.
- NumPy arrays, pandas and Polars data frames are written as JSON in every interface, and `NaN` as `null`.
- `import anyface` takes about a third of the time, and a 50 MB upload needs under 1 MB of memory instead of more than 500 MB. The numbers and how to measure them are in `benchmarks/`.
- The minimum versions are MCP SDK 1.22 and Uvicorn 0.31.1. Older ones don't install or work with current releases of their own dependencies.

### Fixed
- A percent sign in help text or a default no longer stops the command line from starting.
- Parameters named `_private`, `schema`, `copy`, `model_config` or like any other Pydantic attribute work in the REST API and MCP.
- An error in a function reaches the MCP client with its message on SDK 2, and text printed by a function no longer breaks the connection on SDK 1.
- `async def` functions can be called while an event loop is already running, as in a notebook.
- `sys.exit()` inside a function ends that run with an error instead of disturbing the server.
- A result that contains itself gives a clear error.
- The web form answers malformed requests, such as a negative length or a broken `Host` header, instead of leaving the connection open.
- An upload over the limit, or a form sent by another website, gets its error page. The connection used to be closed first, so the browser showed a network error.
- Text with characters that aren't valid Unicode, as in some Linux file names, no longer makes the servers answer with status 500.
- `--help` shows readable names for the options of a model, and no longer prints an empty default.

### Security
- `--mcp --http` refuses a `POST` sent by another website, like the web form and the REST API.
- Uploads are written to disk as they arrive and never held in memory, and their names are reduced to one safe part on every platform.
- At most 64 functions run at once unless `--max-runs` says otherwise.

## [0.5.0] - 2026-12-28

### Added
- `--mcp --http` serves MCP over Streamable HTTP at `/mcp`, so several clients can share one running server. It has the same host check as the REST API, and `--token-env` asks every request for the token. Plain `--mcp` still uses stdio. Thanks to @easedai (#17, #104).
- `anyface tools.py --web --title "Image tools"` sets the title of the web form, API docs or MCP server, which otherwise is the file's name. It is kept when `--reload` restarts the server. Thanks to @Divyanshgupta2580 (#60, #61).
- The README shows how to run anyface with `uvx` or `pipx`, without installing it, and how to start an MCP server that way. Thanks to @Hadikashif456 (#113).

### Security
- The REST API refuses a `POST` sent by another website before the function runs. FastAPI before 0.132 reads a body without a content type as JSON, so with those versions a website could run a function on a visitor's own machine. Origins named with `--cors-origin` still work, and programs such as `curl` aren't affected.

## [0.4.0] - 2026-12-20

### Fixed
- A boolean parameter whose name starts with `no_`, such as `no_color`, can be switched on again: `--no-color` sets it to True and `--no-no-color` to False. Before, both meant False on Python 3.10 to 3.13, so the command the web form showed gave a different result, and on Python 3.14 the command line refused to start. Thanks to @stan270 for the report (#102).
- `--api` and `--web --api` now print the same one-line message as `--web`, and exit with status 1, when the port is already taken, instead of printing the "running at" line and then uvicorn's raw bind error. `--host ::1 --api` also prints the address with brackets, like `http://[::1]:8000`. Thanks to @Wareeday (#88).
- On Windows, `--web` and `serve(web=True)` now report a port that is already in use. Python's HTTP server turns on `SO_REUSEADDR`, which on Windows lets a second server take a port that is already taken.

### Added
- `--cors-origin ORIGIN` (repeatable) lets browser apps on the named origins call the REST API, with `Authorization` and `Content-Type` allowed. No CORS headers are sent without it, and a wildcard `*` is refused together with `--token-env` (#42).
- `list[Literal[...]]`, `list[Enum]`, `list[date]` and `list[datetime]` parameters work in the CLI, web form, REST API and MCP tools. A list of choices is a set of checkboxes in the web form, and its JSON schema is an array with an `enum` on its items (#44).
- Generator functions (`def ... yield` and `async def ... yield`) stream their output: one line per item on the CLI, newline-delimited JSON from the REST API, and a progress notification per item plus the full list as the result in MCP. The web form shows every item once the function finishes, and an exception halfway through ends the stream with a clear error in each interface (#71).
- `app.serve(web=True, port=8000)` starts the web form in the background and returns at once, for use in a Jupyter notebook where `app.run(["--web"])` would block the cell. It returns a handle with `.url` and `.stop()`; `api=True` serves the REST API, and both together share one port like `--web --api`. The host check, token and public-address warning still apply, a taken port gives a clear error, and `stop()` frees the port so `serve()` can be called again (#52).
- `Decimal` and `UUID` parameters are supported in every interface. Both travel as JSON strings, so a money value keeps its exact decimal form instead of a float's rounding. Non-finite values such as `NaN` and `Infinity` are refused with a clear error. Thanks to @Hadikashif456 (#62).
- `--completion bash|zsh|powershell` prints a shell completion script for the generated command line, covering function names, options, the choices of a `Literal` or `Enum`, and the server options after `--web`, `--api` or `--mcp`. It needs no extra dependency, and `completion` is now a reserved parameter name (#19).
- `dict[str, X]` parameters, where `X` is `str`, `int`, `float` or `bool`. The CLI takes `--labels key=value` pairs, after one option or several, the web form takes one `key=value` per line, and the REST API and MCP take a JSON object. Each value is converted to `X`, and a line without `=` or a value of the wrong type gives an error naming the parameter and the key (#33).
- The web form shows a result that is a list of dicts with the same keys, or a pandas DataFrame, as a table with one column per key. Number columns are right-aligned, every cell is escaped, the first 500 rows are shown with a note saying how many were left out, and the full JSON with its Copy button sits in a collapsed section under the table. pandas is recognised by its `to_dict` method and never imported (#18).
- `--root-path PREFIX` serves `--web`, `--api` or both behind a reverse proxy on a sub-path such as `/tools`. Every link, redirect, form action and the login cookie path in the web form start with the prefix, and the REST API docs fetch their schema from under it (#32).
- A documentation site at https://tejo0507.github.io/anyface/, built with MkDocs Material from `docs/` and published to GitHub Pages on every push to `main`. It has a page per interface, the supported types, security, using anyface from code, and the changelog. `pip install -e ".[docs]"` installs what it needs (#20).
- A deployment guide for running a tool in Docker with token login and Caddy in front for HTTPS, with a Dockerfile, a Caddyfile and a Docker Compose file in `examples/deploy/` (#21).
- A guide for hosting a tool on Hugging Face Spaces, with the Space header, a Dockerfile and the token set up as a Space secret, in `examples/huggingface-space/`. CI builds both guides' containers and checks that they answer (#53).
- Each text result in the web form has a Copy button that copies the exact result text. Ctrl+Enter (Cmd+Enter on macOS) submits the form from any field, including list textareas. The page allows its one script by hash in the Content-Security-Policy, and the Copy button appears only when scripts run.

## [0.3.0] - 2026-12-11

### Added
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

[Unreleased]: https://github.com/Tejo0507/anyface/compare/v1.0.2...HEAD
[1.0.2]: https://github.com/Tejo0507/anyface/compare/v1.0.1...v1.0.2
[1.0.1]: https://github.com/Tejo0507/anyface/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/Tejo0507/anyface/compare/v0.5.0...v1.0.0
[0.5.0]: https://github.com/Tejo0507/anyface/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Tejo0507/anyface/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Tejo0507/anyface/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Tejo0507/anyface/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Tejo0507/anyface/releases/tag/v0.1.0
