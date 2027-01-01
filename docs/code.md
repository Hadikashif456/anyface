# Using anyface from code

## Your own App

`anyface` is a ready-made `App`. Create your own when you want a separate set of functions or a custom title:

```python
from anyface import App

app = App(title="Image tools")

@app
def resize(image: Path, width: int = 800) -> Path: ...

app.run(["--web", "--port", "9000"])
```

`app.run()` reads `sys.argv` when you give it no arguments, so `python app.py --web` and `app.run(["--web"])` do the same thing. Without a server flag it runs the command line and returns the function's result.

With `App(title="Image tools", version="2.1")`, the command line also takes `--version`, which prints the tool's own version and stops, and the REST API's OpenAPI page shows the same version. Without `version=`, neither changes.

Each function needs a unique name, and the parameter names `web`, `api`, `mcp`, `help` and `completion` are reserved.

## Options for one function

The decorator takes options when you call it:

```python
@app(name="shrink", timeout=30, interfaces=["cli", "web"])
def resize_to_fit(image: Path, width: int = 800) -> Path: ...
```

| Option | What it does |
| --- | --- |
| `name` | The name to show instead of the function's own |
| `description` | The text to show instead of the docstring |
| `timeout` | Seconds before a server gives up on a run. It wins over `--timeout` |
| `interfaces` | Which of `cli`, `web`, `api` and `mcp` offer the function. The default is all of them |
| `read_only`, `destructive`, `idempotent` | [Hints for MCP clients](mcp.md#telling-the-assistant-what-a-tool-does) |

`app.add(function, name=...)` does the same without decorator syntax, for functions you import from elsewhere.

## In a notebook

`app.run(["--web"])` blocks until you stop it. In Jupyter, use `serve()` instead: it starts the server in the background, prints the address and returns at once.

```python
server = app.serve(web=True, port=8000)
server.url          # 'http://127.0.0.1:8000'
# ... keep working in the notebook ...
server.stop()       # frees the port, so serve() can be called again
```

`serve(api=True)` serves the REST API instead, and `serve(web=True, api=True)` serves both on one port, with the API under `/api`. The handle also works as a context manager, which stops the server when the block ends.

The same safety applies as on the command line: the server listens on `127.0.0.1` unless you pass `host=`, a public bind prints a warning, and `token_env="ANYFACE_TOKEN"` (or `token_env=True` for that default name) requires the token from that environment variable. `timeout`, `max_runs`, `max_upload_mb`, `allowed_hosts` and `allow_server_paths` work like the options of the same name. A port that is already taken raises a clear error.

## Reading a function's inputs

`build_spec(function)` returns the `FunctionSpec` that every interface is built from: the function's name, summary, description, and one `Param` per input with its kind, default, help text and choices. It raises `UnsupportedTypeError` for a parameter type anyface can't handle, which is a quick way to check a function before serving it.

```python
from anyface import build_spec

spec = build_spec(resize)
[(param.name, param.kind, param.required) for param in spec.params]
# [('image', 'path', True), ('width', 'int', False)]
```

`Param.convert(value)` turns text or JSON into the type the function expects, and raises `ConversionError` with a message naming the parameter when it can't.
