from __future__ import annotations

import csv
import dataclasses
import io
import math
import re
from collections.abc import Callable, Collection, Mapping
from html import escape
from pathlib import Path
from typing import Any

from anyface.output import buffer_contents, dump_json, frame_rows, key_text, to_jsonable, to_text, unreadable_hint

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac"}
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".m4v", ".ogv"}
MAX_TABLE_ROWS = 500
MAX_DICT_TABLES = 20
WEB_ADDRESS = re.compile(r"""\bhttps?://[^\s<>"\\]+""", re.IGNORECASE)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3}(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{5})?\Z")
JSON_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|\b(?:true|false|null)\b')
JSON_KINDS = {"true": "bool", "false": "bool", "null": "null"}
MAX_COLORED = 200_000
CLOSING_BRACKETS = {")": "(", "]": "[", "}": "{"}

Linker = Callable[["Path | bytes | io.BytesIO", "str | None"], "tuple[str, str]"]


def is_file_result(value: Any) -> bool:
    return (
        isinstance(value, (bytes, bytearray))
        or (isinstance(value, io.BytesIO) and not value.closed)
        or (isinstance(value, Path) and value.is_file())
    )


def result_parts(result: Any, link: Linker) -> str:
    if is_file_result(result):
        return file_block(result, link)
    if isinstance(result, (list, tuple)) and any(is_file_result(item) for item in result):
        return "".join(file_block(item, link) if is_file_result(item) else text_block(item) for item in result)
    if isinstance(result, dict):
        if rows := named_rows(result):
            return table_result(rows, link, "result.csv", original=result)
        tables = {
            key: rows
            for key, item in result.items()
            if not isinstance(item, Mapping) and not has_fields(item) and (rows := table_rows(item)) is not None
        }
        if len(tables) > MAX_DICT_TABLES:
            tables = {}
        if not tables and not any(is_file_result(item) for item in result.values()):
            return text_block(result)
        parts = []
        table_number = 0
        for key, item in result.items():
            if is_file_result(item):
                parts.append(file_block(item, link, key_text(key)))
            elif key in tables:
                table_number += 1
                name = key_text(key)
                if not name.strip():
                    name = f"Table {table_number}"
                parts.append(f'<h3 dir="auto">{escape(name)}</h3>')
                parts.append(table_result(tables[key], link, f"{name}.csv"))
            else:
                parts.append(text_block({key: item}))
        return "".join(parts)
    rows = table_rows(result)
    return table_result(rows, link, "result.csv") if rows is not None else text_block(result)


def table_result(
    rows: list[dict[Any, Any]], link: Linker, filename: str, original: dict[Any, Any] | None = None
) -> str:
    contents = table_csv(rows)
    address, name = link(contents, filename)
    label = f"Download CSV ({size_text(len(contents))})"
    download = f'<p class="table-note" dir="auto"><a href="{escape(address)}" download="{escape(name)}">{label}</a></p>'
    details = text_block(rows if original is None else original)
    return f"{table_block(rows)}{download}<details><summary>JSON</summary>{details}</details>"


def file_block(result: Path | bytes | io.BytesIO, link: Linker, filename: str | None = None) -> str:
    address, name = link(result, filename)
    href, shown = escape(address), escape(name)
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        dimensions = "" if suffix == ".svg" else '<p class="file-dimensions" hidden></p>'
        preview = f'<img src="{href}" alt="{shown}">{dimensions}'
    elif suffix in AUDIO_SUFFIXES:
        preview = f'<audio controls src="{href}"></audio>'
    elif suffix in VIDEO_SUFFIXES:
        preview = f'<video controls src="{href}"></video>'
    else:
        preview = ""
    size = size_text(file_size(result))
    return f'<div class="file">{preview}<a href="{href}" download="{shown}">Download {shown} ({size})</a></div>'


def file_size(result: Path | bytes | io.BytesIO) -> int:
    return result.stat().st_size if isinstance(result, Path) else len(buffer_contents(result))


def size_text(size: int) -> str:
    amount = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if round(amount, 1) < 1024:
            return f"{amount:.1f}".removesuffix(".0") + f" {unit}"
        amount /= 1024
    return f"{amount:.1f}".removesuffix(".0") + " TB"


def matching_rows(rows: Collection[Any]) -> bool:
    first = next(iter(rows), None)
    if not isinstance(first, dict) or not first:
        return False
    return all(isinstance(row, dict) and row.keys() == first.keys() for row in rows)


def named_rows(result: dict[Any, Any]) -> list[dict[Any, Any]] | None:
    if not matching_rows(result.values()):
        return None
    columns = {key_text(key) for key in next(iter(result.values()))}
    heading = "key"
    number = 2
    while heading in columns:
        heading = f"key_{number}"
        number += 1
    return [{heading: key_text(name), **row} for name, row in result.items()]


def table_rows(result: Any) -> list[dict[Any, Any]] | None:
    rows = frame_rows(result)
    rows = result if rows is None else rows
    if not isinstance(rows, (list, tuple)) or has_fields(rows):
        return None
    rows = [to_jsonable(row) if has_fields(row) else row for row in rows]
    return rows if matching_rows(rows) else None


def has_fields(value: Any) -> bool:
    return not isinstance(value, type) and (
        dataclasses.is_dataclass(value)
        or hasattr(value, "model_dump")
        or (isinstance(value, tuple) and hasattr(value, "_asdict"))
    )


def table_value(value: Any) -> Any:
    plain = to_jsonable(value)
    if plain is None and isinstance(value, float) and not math.isfinite(value):
        return float(value)
    return plain


def csv_cell(value: Any) -> str:
    plain = table_value(value)
    if plain is None:
        return ""
    if isinstance(plain, float):
        return str(plain)
    if isinstance(plain, str):
        return "'" + plain if plain.lstrip().startswith(("=", "+", "-", "@")) else plain
    return dump_json(plain)


def table_delimited(rows: list[dict[Any, Any]], delimiter: str) -> str:
    keys = list(rows[0])
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=delimiter)
    writer.writerow(csv_cell(key_text(key)) for key in keys)
    for row in rows:
        writer.writerow(csv_cell(row[key]) for key in keys)
    return output.getvalue()


def table_csv(rows: list[dict[Any, Any]]) -> bytes:
    return table_delimited(rows, ",").encode("utf-8-sig")


def markdown_cell(value: Any) -> str:
    plain = table_value(value)
    if plain is None:
        return ""
    text = plain if isinstance(plain, str) else str(plain) if isinstance(plain, float) else dump_json(plain)
    shown = escape(text, quote=False).replace("|", "\\|")
    return shown.replace("\r\n", "<br>").replace("\r", "<br>").replace("\n", "<br>")


def table_markdown(rows: list[dict[Any, Any]]) -> str:
    keys = list(rows[0])
    head = "| " + " | ".join(markdown_cell(key_text(key)) for key in keys) + " |"
    rule = "| " + " | ".join("---" for _ in keys) + " |"
    body = ["| " + " | ".join(markdown_cell(row[key]) for key in keys) + " |" for row in rows]
    return "\n".join([head, rule, *body])


def table_heading(key: Any, numeric: bool) -> str:
    named = bool(str(key).strip())
    classes = " ".join(name for name, used in (("number", numeric), ("no-name", not named)) if used)
    given = f' class="{classes}"' if classes else ""
    return f'<th scope="col" dir="auto"{given}>{escape(str(key)) if named else "(no name)"}</th>'


def table_block(rows: list[dict[Any, Any]]) -> str:
    keys = list(rows[0])
    numeric = {key for key in keys if all(is_number(row[key]) or row[key] is None for row in rows)}
    head = "".join(table_heading(key, key in numeric) for key in keys)
    shown = rows[:MAX_TABLE_ROWS]
    body = "".join("<tr>" + "".join(table_cell(row[key]) for key in keys) + "</tr>" for row in shown)
    if len(rows) > MAX_TABLE_ROWS:
        left_out = len(rows) - MAX_TABLE_ROWS
        note = (
            f'<p class="table-note" dir="auto">Showing the first {MAX_TABLE_ROWS} of {len(rows)} rows; '
            f"{left_out} more are in the CSV and the JSON.</p>"
        )
    else:
        unit = "row" if len(rows) == 1 else "rows"
        note = f'<p class="table-note" dir="auto">{len(rows)} {unit}.</p>'
    table = (
        '<div class="table-wrap" tabindex="0" role="region" aria-label="Result table">'
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{note}"
    )
    return output_block(table_delimited(shown, "\t"), table, table_markdown(shown))


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def color_swatch(text: str) -> str:
    if HEX_COLOR.fullmatch(text) is None:
        return ""
    return (
        '<span aria-hidden="true" style="display:inline-block;width:1em;height:1em;vertical-align:middle;'
        f'margin-right:.4em;border:1px solid currentColor;background-color:{text}"></span>'
    )


def table_cell(value: Any) -> str:
    plain = table_value(value)
    if plain is None:
        return '<td dir="auto"></td>'
    if is_number(plain):
        return f'<td class="number" dir="auto">{escape(str(plain))}</td>'
    text = plain if isinstance(plain, str) else dump_json(plain)
    return f'<td dir="auto">{color_swatch(text)}{linked_text(text)}</td>'


def linked_text(text: str) -> str:
    parts = []
    position = 0
    for match in WEB_ADDRESS.finditer(text):
        address = without_closing_punctuation(match[0])
        if address.endswith("://"):
            continue
        shown = escape(address)
        parts.append(escape(text[position : match.start()]))
        parts.append(f'<a href="{shown}" target="_blank" rel="noopener noreferrer">{shown}</a>')
        position = match.start() + len(address)
    parts.append(escape(text[position:]))
    return "".join(parts)


def without_closing_punctuation(address: str) -> str:
    unopened = {
        closing: address.count(closing) - address.count(opening) for closing, opening in CLOSING_BRACKETS.items()
    }
    end = len(address)
    while address[end - 1] in ".,;:!?'" or unopened.get(address[end - 1], 0) > 0:
        end -= 1
        if address[end] in unopened:
            unopened[address[end]] -= 1
    return address[:end]


def colored_json(text: str) -> str:
    parts: list[str] = []
    position = 0
    for match in JSON_TOKEN.finditer(text):
        parts.append(escape(text[position : match.start()]))
        token = match[0]
        if token.startswith('"'):
            kind = "key" if text.startswith(":", match.end()) else "string"
        else:
            kind = JSON_KINDS.get(token, "number")
        parts.append(f'<span class="json-{kind}">{linked_text(token)}</span>')
        position = match.end()
    parts.append(escape(text[position:]))
    return "".join(parts)


def is_json_result(value: Any) -> bool:
    value = buffer_contents(value)
    if value is None or isinstance(value, (str, float)):
        return False
    return isinstance(to_jsonable(value), (dict, list))


def output_block(text: str, visible: str = "", markdown: str | None = None) -> str:
    lead = "\n" if text.startswith(("\n", "\r")) else ""
    pre = (
        f'<pre hidden dir="auto">{lead}{escape(text)}</pre>'
        if visible
        else f'<pre dir="auto">{lead}{linked_text(text)}</pre>'
    )
    extra = (
        f'<pre hidden dir="auto" data-copy="markdown">{escape(markdown)}</pre>'
        '<button type="button" class="copy" data-copy="markdown" data-label="Copy as Markdown" hidden>'
        "Copy as Markdown</button>"
        if markdown is not None
        else ""
    )
    return (
        f'<div class="output">{visible}{pre}'
        '<button type="button" class="copy" hidden>Copy</button>'
        f"{extra}"
        '<span class="copy-status sr-only" role="status"></span></div>'
    )


def text_block(value: Any) -> str:
    text = to_text(value)
    if text is None:
        return "<p>Done.</p>"
    if len(text) <= MAX_COLORED and is_json_result(value):
        return output_block(text, f'<pre dir="auto">{colored_json(text)}</pre>')
    swatch = color_swatch(text)
    hint = unreadable_hint(value)
    note = f'<p class="help" dir="auto">{escape(hint)}</p>' if hint else ""
    return (output_block(text, f"{swatch}{escape(text)}") if swatch else output_block(text)) + note


def error_box(message: str, autofocus: bool = False) -> str:
    focus = ' tabindex="-1" autofocus' if autofocus else ""
    return f'<section class="card result error"{focus}><h2>Error</h2>{output_block(message)}</section>'
