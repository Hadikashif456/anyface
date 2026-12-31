from __future__ import annotations

import csv
import io
import json
import re
from collections.abc import Callable
from html import escape
from pathlib import Path
from typing import Any

from anyface.output import frame_rows, key_text, to_jsonable, to_text

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".avif"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".ogg", ".m4a", ".flac", ".aac"}
VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".m4v", ".ogv"}
MAX_TABLE_ROWS = 500
WEB_ADDRESS = re.compile(r"""\bhttps?://[^\s<>"\\]+""", re.IGNORECASE)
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
    rows = table_rows(result)
    if rows is not None:
        address, name = link(table_csv(rows), "result.csv")
        download = f'<p class="table-note"><a href="{escape(address)}" download="{escape(name)}">Download CSV</a></p>'
        return f"{table_block(rows)}{download}<details><summary>JSON</summary>{text_block(rows)}</details>"
    return text_block(result)


def file_block(result: Path | bytes | io.BytesIO, link: Linker) -> str:
    address, name = link(result, None)
    href, shown = escape(address), escape(name)
    suffix = Path(name).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        preview = f'<img src="{href}" alt="{shown}">'
    elif suffix in AUDIO_SUFFIXES:
        preview = f'<audio controls src="{href}"></audio>'
    elif suffix in VIDEO_SUFFIXES:
        preview = f'<video controls src="{href}"></video>'
    else:
        preview = ""
    return f'<div class="file">{preview}<a href="{href}" download="{shown}">Download {shown}</a></div>'


def table_rows(result: Any) -> list[dict[Any, Any]] | None:
    rows = frame_rows(result)
    rows = result if rows is None else rows
    if not isinstance(rows, (list, tuple)) or not rows or not all(isinstance(row, dict) for row in rows):
        return None
    keys = list(rows[0])
    if not keys or any(set(row) != set(keys) for row in rows):
        return None
    return list(rows)


def csv_cell(value: Any) -> str:
    plain = to_jsonable(value)
    if plain is None:
        return ""
    if isinstance(plain, str):
        return "'" + plain if plain.lstrip().startswith(("=", "+", "-", "@")) else plain
    return json.dumps(plain, ensure_ascii=False)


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


def table_block(rows: list[dict[Any, Any]]) -> str:
    keys = list(rows[0])
    numeric = {key for key in keys if all(is_number(row[key]) or row[key] is None for row in rows)}
    number_class = ' class="number"'
    head = "".join(f'<th scope="col"{number_class if key in numeric else ""}>{escape(str(key))}</th>' for key in keys)
    shown = rows[:MAX_TABLE_ROWS]
    body = "".join("<tr>" + "".join(table_cell(row[key]) for key in keys) + "</tr>" for row in shown)
    note = ""
    if len(rows) > MAX_TABLE_ROWS:
        left_out = len(rows) - MAX_TABLE_ROWS
        note = (
            f'<p class="table-note">Showing the first {MAX_TABLE_ROWS} of {len(rows)} rows; '
            f"{left_out} more are in the CSV and the JSON.</p>"
        )
    table = f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{note}'
    return output_block(table_delimited(shown, "\t"), table)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def table_cell(value: Any) -> str:
    plain = to_jsonable(value)
    if plain is None:
        return "<td></td>"
    if is_number(plain):
        return f'<td class="number">{escape(str(plain))}</td>'
    text = plain if isinstance(plain, str) else json.dumps(plain, ensure_ascii=False)
    return f"<td>{linked_text(text)}</td>"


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


def output_block(text: str, visible: str = "") -> str:
    pre = f"<pre hidden>{escape(text)}</pre>" if visible else f"<pre>{linked_text(text)}</pre>"
    return (
        f'<div class="output">{visible}{pre}'
        '<button type="button" class="copy" hidden>Copy</button>'
        '<span class="copy-status sr-only" role="status"></span></div>'
    )


def text_block(value: Any) -> str:
    text = to_text(value)
    if text is None:
        return "<p>Done.</p>"
    return output_block(text)


def error_box(message: str) -> str:
    return f'<section class="card result error"><h2>Error</h2><pre>{escape(message)}</pre></section>'
