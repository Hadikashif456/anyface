from __future__ import annotations

import inspect
import re
import textwrap

PARAM_SECTIONS = {"args", "arguments", "parameters", "params"}
OTHER_SECTIONS = {
    "attributes",
    "example",
    "examples",
    "note",
    "notes",
    "raises",
    "references",
    "return",
    "returns",
    "see also",
    "todo",
    "warning",
    "warnings",
    "warns",
    "yield",
    "yields",
}
ENTRY_PATTERN = re.compile(r"^\*{0,2}(?P<name>\w+)\s*(\(.*?\))?\s*:\s*(?P<text>.*)$")
NUMPY_PATTERN = re.compile(r"^\*{0,2}(?P<name>\w+)(?:\s*,\s*\*{0,2}\w+)*\s*(?::.*)?$")
SPHINX_PARAM = re.compile(
    r"^:(?:param|parameter|arg|argument|key)\s+(?:[^:]*\s)?\*{0,2}(?P<name>\w+)\s*:\s*(?P<text>.*)$"
)
SPHINX_FIELD = re.compile(r"^:\w+(?:\s+[^:]+)?:")


def parse_docstring(doc: str | None) -> tuple[str, dict[str, str], str]:
    if not doc:
        return "", {}, ""

    lines = inspect.cleandoc(doc).splitlines()
    intro: list[str] = []
    help_by_name: dict[str, str] = {}
    examples: list[str] = []
    section: str | None = None
    numpy_style = False
    entry_indent: int | None = None
    current: str | None = None
    skip_numpy_underline = False

    for index, line in enumerate(lines):
        if skip_numpy_underline:
            skip_numpy_underline = False
            continue

        stripped = line.strip()
        header = stripped.rstrip(":").lower()
        next_line = lines[index + 1].strip() if index + 1 < len(lines) else ""
        underlined = bool(next_line) and set(next_line) == {"-"}

        sphinx = SPHINX_PARAM.match(stripped)
        if sphinx or (SPHINX_FIELD.match(stripped) and (section == "sphinx" or not line[:1].isspace())):
            section = "sphinx"
            current = sphinx["name"] if sphinx else None
            if sphinx:
                help_by_name[sphinx["name"]] = sphinx["text"].strip()
            continue
        if section == "sphinx":
            if current and stripped:
                help_by_name[current] = f"{help_by_name[current]} {stripped}".strip()
            continue

        if header in PARAM_SECTIONS | OTHER_SECTIONS and (stripped.endswith(":") or underlined):
            section = "examples" if header in {"example", "examples"} else header
            numpy_style, entry_indent, current = underlined, None, None
            skip_numpy_underline = underlined and not stripped.endswith(":")
            continue
        if section is None:
            intro.append(line)
            continue
        if section == "examples":
            examples.append(line)
            continue
        if section not in PARAM_SECTIONS or not stripped or set(stripped) == {"-"}:
            continue

        indent = len(line) - len(line.lstrip())
        if entry_indent is None:
            entry_indent = indent
        match = (NUMPY_PATTERN if numpy_style else ENTRY_PATTERN).match(stripped)
        if indent == entry_indent and match:
            current = match["name"]
            help_by_name[current] = "" if numpy_style else match["text"].strip()
        elif current:
            help_by_name[current] = f"{help_by_name[current]} {stripped}".strip()

    example_text = textwrap.dedent("\n".join(examples)).strip("\n")
    return "\n".join(intro).strip(), help_by_name, example_text
