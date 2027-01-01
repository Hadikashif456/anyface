from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from html import escape
from pathlib import Path
from typing import Any

from anyface.cli import item_text
from anyface.convert import choice_label
from anyface.errors import ConversionError, Key
from anyface.output import to_text
from anyface.params import CONTAINERS, Param
from anyface.results import linked_text
from anyface.spec import FunctionSpec
from anyface.uploads import Fields, Files

REQUIRED = "This field is required."
LIST_HINT = "One item per line"
DICT_HINT = "One key=value per line"
INPUT_TYPES = {"date": "date", "time": "time", "datetime": "datetime-local"}
TEXT_HINTS = {
    "timedelta": "PT1H30M, 1:30:00 or seconds",
    "fraction": "3/4",
    "complex": "3+4j",
    "timezone": "+05:30",
    "zone": "Asia/Kolkata",
    "ipv4": "192.0.2.1",
    "ipv6": "2001:db8::1",
    "ipv4network": "192.0.2.0/24",
    "ipv6network": "2001:db8::/32",
    "range": "START:END[:STEP], END not included",
}
WORD_START = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z0-9])(?=[A-Z](?!s(?![a-z]))[a-z])")


@dataclass(frozen=True)
class FormState:
    fields: Fields = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    submitted: bool = False
    focus: str | None = None


@dataclass(frozen=True)
class Raw:
    value: Any
    touched: bool = True


def title_case(name: str) -> str:
    if "_" in name:
        return name.replace("_", " ").strip().capitalize()
    first, *rest = WORD_START.sub(" ", name).split()
    words = [first if first.isupper() else first.capitalize()]
    words += [word if word.isupper() and len(word) > 1 else word.lower() for word in rest]
    return " ".join(words)


def is_group(param: Param) -> bool:
    return param.kind == "model" or (param.kind == "tuple" and not any(item.is_structured for item in param.fields))


def takes_json(param: Param) -> bool:
    if param.kind in ("list", "dict"):
        return param.item is not None and param.item.is_structured
    return param.is_structured and not is_group(param)


def list_as_json(param: Param) -> bool:
    if param.kind != "list" or not isinstance(param.default, CONTAINERS):
        return False
    return any(text.splitlines() != [text] for text in map(item_text, param.default))


def is_checklist(param: Param) -> bool:
    return param.kind == "list" and param.item_kind == "choice"


def first(fields: Fields, name: str) -> str:
    return (fields.get(name) or [""])[0]


def read_inputs(
    spec: FunctionSpec, fields: Fields, files: Files, server_paths: bool = True
) -> tuple[dict[str, Any], dict[str, str]]:
    values: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for param in spec.params:
        raw = gather(param, param.name, fields, files)
        before = len(errors)
        if not server_paths:
            refuse_paths(param, param.name, fields, errors)
        check(param, param.name, raw, errors)
        if len(errors) > before or raw is None:
            continue
        try:
            values[param.name] = param.parse(raw.value)
        except ConversionError as error:
            errors[input_name(error, param)] = str(error)
    return values, errors


def refuse_paths(param: Param, name: str, fields: Fields, errors: dict[str, str]) -> None:
    if is_group(param):
        for item in param.fields:
            refuse_paths(item, f"{name}.{item.name}", fields, errors)
    elif not param.takes_files and first(fields, name).strip() and param.names_a_path(first(fields, name)):
        errors[name] = "This server doesn't open its own files by path."


def gather(param: Param, name: str, fields: Fields, files: Files) -> Raw | None:
    if is_group(param):
        inner = {item.name: gather(item, f"{name}.{item.name}", fields, files) for item in param.fields}
        given = {key: raw.value for key, raw in inner.items() if raw is not None}
        touched = any(raw.touched for raw in inner.values() if raw is not None)
        return Raw(given, touched) if touched or param.required else None
    if param.kind == "bool" and not param.optional:
        checked = name in fields
        return Raw(checked, checked != (param.default is True))
    if param.takes_files:
        return gather_files(param, files.get(name, []))
    if is_checklist(param):
        return Raw(fields[name]) if fields.get(name) else None

    text = first(fields, name)
    json_list = list_as_json(param) and text.lstrip().startswith("[")
    if param.kind in ("list", "dict") and not takes_json(param) and not json_list:
        keeps_spaces = param.kind == "list" and param.item_kind == "str"
        lines = [line if keeps_spaces else line.strip() for line in text.splitlines()]
        return Raw([line for line in lines if line]) if text.strip() else None
    if param.kind == "str":
        cleared = name in fields and not param.required and bool(param.default) and not param.optional
        return Raw(text) if text.strip() or cleared else None
    return Raw(text.strip()) if text.strip() else None


def gather_files(param: Param, saved: list[Path]) -> Raw | None:
    if not saved:
        return None
    reads_bytes = "bytes" in (param.kind, param.item_kind)
    given: list[Any] = [path.read_bytes() for path in saved] if reads_bytes else [str(path) for path in saved]
    return Raw(given if param.kind == "list" else given[0])


def check(param: Param, name: str, raw: Raw | None, errors: dict[str, str]) -> None:
    if not is_group(param):
        if raw is None:
            if param.required:
                errors[name] = REQUIRED
            return
        try:
            param.parse(raw.value)
        except ConversionError as error:
            errors[name] = str(error)
        return
    if raw is None:
        return
    for item in param.fields:
        inner = raw.value.get(item.name)
        if inner is None and is_group(item) and item.required:
            check(item, f"{name}.{item.name}", Raw({}), errors)
        else:
            check(item, f"{name}.{item.name}", None if inner is None else Raw(inner), errors)


def input_name(error: ConversionError, param: Param) -> str:
    names = [param.name]
    current = param
    for part in error.path[1:]:
        if isinstance(part, Key) or not is_group(current):
            break
        wanted = str(part + 1) if isinstance(part, int) else part
        inner = next((item for item in current.fields if item.name == wanted), None)
        if inner is None:
            break
        names.append(inner.name)
        current = inner
    return ".".join(names) if not is_group(current) else param.name


def control_names(param: Param, name: str) -> list[tuple[str, str]]:
    if not is_group(param):
        return [(name, param.name)]
    return [pair for item in param.fields for pair in control_names(item, f"{name}.{item.name}")]


def focus_target(spec: FunctionSpec, errors: dict[str, str]) -> str | None:
    names = [(name, param.name) for param in spec.params for name, _ in control_names(param, param.name)]
    flagged = [name for name, owner in names if name in errors or owner in errors]
    return (flagged or [name for name, _ in names] or [None])[0]  # type: ignore[list-item]


def render_inputs(spec: FunctionSpec, state: FormState) -> str:
    focus = None if state.submitted and not state.errors else focus_target(spec, state.errors)
    state = replace(state, focus=focus)
    return "".join(render_input(param, param.name, state) for param in spec.params)


def render_input(param: Param, name: str, state: FormState, label: str = "") -> str:
    label = param.input.label or label or title_case(param.name)
    if not is_group(param):
        return render_field(replace(param, name=name), label, state)

    marker = ' <span class="required">*</span>' if param.required else ""
    help_html = f'<p class="help" dir="auto">{linked_text(param.help)}</p>' if param.help else ""
    inner = "".join(render_input(shown_field(item, param), f"{name}.{item.name}", state) for item in param.fields)
    error = state.errors.get(name)
    error_html = f'<p class="field-error" dir="auto" role="alert">{escape(error)}</p>' if error else ""
    legend = f'<legend dir="auto">{escape(label)}{marker}</legend>'
    return f'<fieldset class="field model">{legend}{help_html}{inner}{error_html}</fieldset>'


def shown_field(item: Param, owner: Param) -> Param:
    default = item.default
    if owner.kind == "tuple" and isinstance(owner.default, tuple):
        default = item.value_in(owner.default)
    elif item.required and not owner.required:
        default = None
    return replace(item, default=default)


def reset_button(param: Param, label: str) -> str:
    if param.required or param.has_secret or param.takes_files:
        return ""
    if is_checklist(param):
        value = json.dumps([choice_label(item) for item in param.default or ()])
    else:
        value = current_text(param, FormState())
    return (
        f'<button type="button" data-default="{escape(value)}" '
        f'aria-label="Reset {label} to default" hidden>Reset</button>'
    )


def render_field(param: Param, label: str, state: FormState) -> str:
    error = state.errors.get(param.name)
    name = escape(param.name)
    label = escape(label)
    marker = ' <span class="required">*</span>' if param.required and param.kind != "bool" else ""
    hint = ", ".join(limit.summary() for limit in (param.limits, param.item and param.item.limits) if limit)
    help_text = " ".join(part for part in (param.help, f"({hint})" if hint else "") if part)
    help_html = f'<p class="help" dir="auto" id="{name}-help">{linked_text(help_text)}</p>' if help_text else ""
    error_html = f'<p class="field-error" dir="auto" id="{name}-error">{escape(error)}</p>' if error else ""
    described = [ident for ident, exists in ((f"{name}-help", help_text), (f"{name}-error", error)) if exists]
    extra = f' aria-describedby="{" ".join(described)}"' if described else ""
    extra += ' aria-invalid="true"' if error else ""

    field_end = f"{reset_button(param, label)}{error_html}</div>"
    if is_checklist(param):
        control = render_checklist(param, state, param.name == state.focus, label)
        return (
            f'<div class="field" role="group" aria-labelledby="{name}-label"{extra}>'
            f'<span class="field-label" id="{name}-label">{label}{marker}</span>{help_html}{control}{field_end}'
        )
    extra += " autofocus" if param.name == state.focus else ""
    if param.kind == "bool" and not param.optional:
        checked = param.name in state.fields if state.submitted else param.default is True
        checked_attr = " checked" if checked else ""
        control = f'<input dir="auto" type="checkbox" id="{name}" name="{name}"{extra}{checked_attr}>'
        return (
            f'<div class="field checkbox"><label dir="auto" for="{name}">{control} {label}</label>'
            f"{help_html}{field_end}"
        )
    control = render_control(param, current_text(param, state), extra)
    return f'<div class="field"><label dir="auto" for="{name}">{label}{marker}</label>{help_html}{control}{field_end}'


def render_checklist(param: Param, state: FormState, focused: bool, field_label: str) -> str:
    if state.submitted:
        selected = set(state.fields.get(param.name, []))
    elif isinstance(param.default, CONTAINERS):
        selected = {choice_label(item) for item in param.default}
    else:
        selected = set()
    name = escape(param.name)
    boxes = []
    for index, label in enumerate(param.choice_labels):
        box_id = escape(f"{param.name}-{label}")
        attributes = (" autofocus" if focused and index == 0 else "") + (" checked" if label in selected else "")
        boxes.append(
            f'<label class="choice" dir="auto" for="{box_id}">'
            f'<input dir="auto" type="checkbox" id="{box_id}" name="{name}" '
            f'value="{escape(label)}"{attributes}> {escape(label)}</label>'
        )
    if len(boxes) >= 5:
        boxes.insert(
            0,
            '<div class="checklist-actions" hidden>'
            f'<button type="button" data-checklist="all" aria-label="Select all {field_label}">All</button> '
            f'<button type="button" data-checklist="none" aria-label="Select none {field_label}">None</button></div>',
        )
    return "".join(boxes)


def textarea_body(text: str) -> str:
    return ("\n" if text.startswith(("\n", "\r")) else "") + escape(text)


def render_control(param: Param, text: str, extra: str = "") -> str:
    name = escape(param.name)
    attributes = f'id="{name}" name="{name}"{extra}'
    required = " required" if param.required else ""

    if param.takes_files:
        multiple = " multiple" if param.kind == "list" else ""
        return (
            f'<input dir="auto" type="file" {attributes}{multiple}{required}>'
            '<span class="field-error upload-warning" role="alert"></span>'
        )
    if param.kind in ("choice", "bool"):
        return render_select(param, text, attributes, required)
    if takes_json(param) or param.kind in ("list", "dict"):
        as_json = takes_json(param) or list_as_json(param)
        usual = json_hint(param) if as_json else LIST_HINT if param.kind == "list" else DICT_HINT
        hint = param.input.placeholder or usual
        css = ' class="code"' if as_json else ""
        return (
            f'<textarea dir="auto" {attributes} placeholder="{escape(hint)}"{css}{required}>'
            f"{textarea_body(text)}</textarea>"
        )

    limits = limit_attributes(param)
    value = f'value="{escape(text)}"{limits}{required}'
    placeholder = f' placeholder="{escape(param.input.placeholder)}"' if param.input.placeholder else ""
    if param.is_secret:
        return f'<input dir="auto" type="password" {attributes}{placeholder} autocomplete="off"{limits}{required}>'
    if param.kind == "str" and param.input.multiline:
        return f'<textarea dir="auto" {attributes}{placeholder}{limits}{required}>{textarea_body(text)}</textarea>'
    if param.kind in ("int", "float"):
        step = "" if limits and " step=" in limits else ' step="1"' if param.kind == "int" else ' step="any"'
        return f'<input dir="auto" type="number"{step} {attributes}{placeholder} {value}>'
    if param.kind in INPUT_TYPES:
        step = "" if param.kind == "date" else ' step="any"'
        control = f'<input dir="auto" type="{INPUT_TYPES[param.kind]}"{step} {attributes} {value}>'
        if param.kind not in ("date", "datetime"):
            return control
        label = escape(param.input.label or title_case(param.name))
        action = "today's date" if param.kind == "date" else "the current date and time"
        button_text = "Today" if param.kind == "date" else "Now"
        button = (
            f'<button type="button" class="today-button" data-fill-today '
            f'aria-label="Set {label} to {action}" hidden>{button_text}</button>'
        )
        return f'<div class="date-control">{control}{button}</div>'
    if param.custom is not None and param.custom.html_input == "textarea":
        return f'<textarea dir="auto" {attributes}{placeholder}{required}>{textarea_body(text)}</textarea>'
    kind = param.custom.html_input if param.custom is not None else "text"
    hint = TEXT_HINTS.get(param.kind) or (param.words().capitalize() if param.kind == "union" else "")
    placeholder = placeholder or (f' placeholder="{escape(hint)}"' if hint else "")
    inputmode = ' inputmode="decimal"' if param.kind == "decimal" and decimal_keyboard(param) else ""
    return f'<input dir="auto" type="{kind}" {attributes}{inputmode}{placeholder} {value}>'


def decimal_keyboard(param: Param) -> bool:
    if param.limits is None:
        return False
    lower = param.limits.ge if param.limits.ge is not None else param.limits.gt
    return lower is not None and lower >= 0


def render_select(param: Param, text: str, attributes: str, required: str) -> str:
    if param.kind == "bool":
        choices = [("true", "Yes"), ("false", "No")]
    else:
        choices = [(label, label) for label in param.choice_labels]
    blank = "" if param.required or param.default is not None else '<option dir="auto" value="">(none)</option>'
    if param.required and not text or not blank and not any(value == text for value, _ in choices):
        blank = '<option dir="auto" value="" disabled selected>Choose one</option>'
    options = ""
    for value, label in choices:
        given = f' value="{escape(value)}"' if value != label else ""
        selected = " selected" if value == text else ""
        options += f'<option dir="auto"{given}{selected}>{escape(label)}</option>'
    return f'<select dir="auto" {attributes}{required}>{blank}{options}</select>'


def limit_attributes(param: Param) -> str:
    limits = param.limits
    if limits is None:
        return ""
    if param.kind in ("int", "float", "date"):
        low, high = limits.ge, limits.le
        if param.kind == "int":
            low = limits.gt + 1 if low is None and isinstance(limits.gt, int) else low
            high = limits.lt - 1 if high is None and isinstance(limits.lt, int) else high
        pairs = {"min": low, "max": high, "step": limits.multiple_of}
    elif param.kind == "str":
        pairs = {"minlength": limits.min_length, "maxlength": limits.max_length}
    else:
        return ""
    return "".join(f' {name}="{escape(item_text(value))}"' for name, value in pairs.items() if value is not None)


def json_hint(param: Param) -> str:
    if param.kind == "list":
        inner = param.item
        if inner is not None and inner.kind == "model":
            return "[{" + ", ".join(f'"{item.name}": ...' for item in inner.fields) + "}, ...]"
        return "A JSON list, such as [[1, 2], [3, 4]]"
    return "A JSON object" if param.kind == "dict" else "A JSON value"


def current_text(param: Param, state: FormState) -> str:
    if param.is_secret:
        return ""
    if param.name in state.fields:
        return first(state.fields, param.name)
    default = param.default
    if param.required or default is None:
        return ""
    if takes_json(param) or list_as_json(param):
        return to_text(default) or ""
    if param.kind == "bool":
        return "true" if default else "false"
    if param.kind == "list":
        return "\n".join(item_text(item) for item in default)
    if param.kind == "dict":
        return "\n".join(f"{item_text(key)}={item_text(item)}" for key, item in default.items())
    if param.kind in ("datetime", "time") and hasattr(default, "isoformat"):
        if default.utcoffset() is not None or default.microsecond % 1000:
            return ""
        return str(default.isoformat(timespec="milliseconds" if default.microsecond else "seconds"))
    if param.kind == "custom":
        return to_text(default) or ""
    return item_text(default)
