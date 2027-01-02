# Web form

```bash
python app.py --web
python app.py --web --open      # and open it in your browser
```

The form uses only the standard library, so it works with a plain `pip install anyface-py`. It follows the light or dark theme of the system.

## Inputs

Every parameter becomes a field, labelled with its name and help text:

- `Path` becomes a file upload, and `list[Path]` a multi-file upload.
- A file can also be dropped on the page. A form with one file field takes it anywhere, and with more than one it goes to the field it is dropped on. The field that will take it is highlighted.
- `Literal` and `Enum` become a dropdown, and a list of them becomes one checkbox per choice.
- `date`, `time` and `datetime` become date and time pickers.
- Lists take one item per line, and `dict[str, X]` one `key=value` per line. Text in a list keeps the spaces around it, empty lines are left out, and spaces around a key or a value are ignored. Lists of models take JSON.
- A dataclass or Pydantic model groups its fields under the parameter's name, and a model inside it gets its own group.
- [Limits](types.md#limits) are set on the inputs, so the browser helps before anything is sent, and checked again on the server.
- [`Input`](types.md#how-an-input-looks) changes a field's label and placeholder, or makes it a large text box or a password box.

A rejected submit keeps what was typed, shows the error under the field, and moves the focus to the first field with an error. Ctrl+Enter (Cmd+Enter on macOS) submits the form from any field.

## Results

- Text is shown with a Copy button.
- `http://` and `https://` addresses in text and table cells are links that open in a new tab. Copy still gives the plain text.
- A list of dicts with the same keys, a list of dataclasses, Pydantic models or named tuples with the same fields, or a pandas DataFrame, is shown as a table with one column per key. The first 500 rows are shown, and the full JSON sits in a collapsed section under the table. **Download CSV** saves every row in the first row's column order. The file is UTF-8 with a BOM for Excel. Missing values are empty. To discourage spreadsheet formulas, text cells and headings starting with `=`, `+`, `-` or `@` after leading whitespace get a leading apostrophe. Negative numbers stay numeric.
- A dictionary of dictionaries with the same nonempty set of keys becomes one table. For example, `{"apple": {"price": 2}, "pear": {"price": 3}}` puts **apple** and **pear** in the first column of the table and CSV. The column is called `key`, or `key_2`, `key_3` and so on if the name is taken. The JSON keeps the original dictionary. Rows with different keys stay JSON.
- If a dictionary contains tables at the top level, each table appears under its key with a separate CSV download. For example, `{"total": 2, "rows": [{"name": "Ada"}, {"name": "Grace"}]}` shows the total and a table with a **rows.csv** download. Blank keys use the position of the table, such as **Table 1**. A dictionary with more than 20 tables is shown as JSON.
- A returned `Path` or `bytes` can be downloaded, and the link says the size of the file. Images show inline, and audio and video files get a player above their download link. The player can jump ahead without loading the whole file first. Each file in a returned list gets its own link.
- A generator's items appear while it is still running. If it raised halfway through, the items produced before the error stay above it.

Under each result, the form shows the same call as a command line, and as a `curl` request when the API is served too, so a run that worked in the browser can go straight into a script. On Windows both lines are written for PowerShell, unless the server was started from Git Bash. With `--token-env`, the `curl` line reads the token from `$ANYFACE_TOKEN` and never shows it. Runs that uploaded a file skip both lines, because the file only exists on the server, and so do functions with a [secret input](types.md#how-an-input-looks).

The server keeps the last 100 runs. Older ones are removed together with their uploads and downloads, and everything is deleted when the server stops.

## Slow functions

A run that takes more than two seconds moves to its own page, which updates in place with the time, the progress and a generator's last 50 items until the result is ready. Without JavaScript the page reloads itself every second instead. The address stays valid, so you can come back to it. To show real progress, give the function a parameter typed `Progress` and call it as the work goes on:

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

anyface fills the parameter in, and it never shows up as an input. The web form shows a progress bar, the command line prints each update to stderr, and MCP clients get progress notifications. A plain `Progress()` default reports nowhere, so the function still works when you call it yourself.

`--timeout 60` gives up on a run after 60 seconds, and `@anyface(timeout=60)` does the same for one function. See [what a timeout can stop](troubleshooting.md#a-run-takes-too-long-or-never-ends).

## Several functions

With more than one function, the form starts with a page that links to each of them.

## The form and the API together

`python app.py --web --api` serves both from one process on one port. The form stays at `/`, and the API moves under `/api`, with its docs at `/api/docs`. `--token-env` protects both.

Every web-form page and download sends `X-Robots-Tag: noindex` so search engines do not index a shared tool. That is only a hint to crawlers, not access control: anyone who can reach the address can still open the form, so use `--token-env` to keep it private.

## Health check

`GET /health` returns `{"status": "ok"}` with status 200, for Docker, Kubernetes and load balancer checks. It works with or without a token and never calls one of your functions.
