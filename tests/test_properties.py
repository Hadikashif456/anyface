import csv
import io
import json
import re
import shlex
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path
from typing import Literal

import pytest

pytest.importorskip("hypothesis")

from hypothesis import HealthCheck, example, given, settings  # noqa: E402
from hypothesis import strategies as st  # noqa: E402

from anyface import App, ConversionError  # noqa: E402
from anyface.cli import build_parser, item_text, read_values  # noqa: E402
from anyface.commands import cli_command  # noqa: E402
from anyface.output import to_json, to_jsonable  # noqa: E402
from anyface.params import build_param  # noqa: E402
from anyface.results import linked_text, table_csv  # noqa: E402
from anyface.schema import fits, json_schema  # noqa: E402
from anyface.uploads import Folder, FormError, FormReader, safe_filename  # noqa: E402

fast = settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
words = st.text(st.characters(exclude_categories=["Cs", "Cc"]), max_size=12)
plain_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=False, allow_infinity=False) | words,
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(words, inner, max_size=4),
    max_leaves=12,
)
SCALARS = [
    (int, st.integers()),
    (float, st.floats(allow_nan=False, allow_infinity=False)),
    (bool, st.booleans()),
    (str, words),
    (date, st.dates()),
    (datetime, st.datetimes()),
    (time, st.times()),
    (timedelta, st.timedeltas(timedelta(-(10**6)), timedelta(10**6))),
    (Decimal, st.decimals(allow_nan=False, allow_infinity=False)),
]


@pytest.mark.parametrize(("hint", "values"), SCALARS, ids=lambda item: getattr(item, "__name__", ""))
def test_values_survive_text_and_json(hint, values):
    param = build_param("x", hint)

    @fast
    @given(values)
    def check(value):
        assert param.parse(item_text(value)) == value
        written = json.loads(to_json(value))
        assert param.read(written) == value
        assert fits(written, json_schema(param, output=True))

    check()


@fast
@given(plain_json)
def test_any_json_either_converts_or_raises_a_conversion_error(value):
    for hint in (int, str, list[int], dict[str, float], tuple[int, str], date, int | list[str], Literal["a", 1]):
        param = build_param("x", hint)
        try:
            result = param.read(value)
        except ConversionError:
            continue
        assert fits(to_jsonable(result), json_schema(param, output=True))


def command_app() -> App:
    app = App()

    @app
    def tool(
        text: str,
        names: list[str],
        scores: list[int] | None = None,
        labels: dict[str, str] | None = None,
        ratio: float = 0.5,
        loud: bool = False,
        mode: Literal["fast", "best"] = "fast",
        pair: tuple[int, int] = (1, 2),
    ):
        pass

    return app


@fast
@given(
    st.fixed_dictionaries(
        {"text": words, "names": st.lists(words, min_size=1, max_size=3)},
        optional={
            "scores": st.lists(st.integers(), max_size=3),
            "labels": st.dictionaries(words, words, max_size=3),
            "ratio": st.floats(allow_nan=False, allow_infinity=False),
            "loud": st.booleans(),
            "mode": st.sampled_from(["fast", "best"]),
            "pair": st.tuples(st.integers(), st.integers()),
        },
    )
)
def test_a_suggested_command_always_means_the_same_values(values):
    spec = command_app().specs["tool"]
    line = cli_command(["tool"], spec, values, subcommand=False)
    if line is None:
        return
    parsed, errors = read_values(spec, build_parser([spec], "tool").parse_args(shlex.split(line)[1:]))
    assert errors == []
    defaults = {param.name: param.default for param in spec.params if not param.required}
    assert parsed == {**defaults, **values}


@fast
@given(
    parts=st.lists(st.tuples(st.sampled_from(["a", "b"]), st.booleans(), st.binary(max_size=80)), max_size=5),
    cuts=st.lists(st.integers(0, 2000), max_size=8),
)
def test_forms_read_the_same_however_the_bytes_are_split(tmp_path, parts, cuts):
    boundary = b"xBOUNDARYx"
    if any(boundary in content for _, _, content in parts):
        return
    body = b""
    for name, is_file, content in parts:
        filename = b'; filename="f.bin"' if is_file else b""
        body += b'--%s\r\nContent-Disposition: form-data; name="%s"%s\r\n\r\n' % (boundary, name.encode(), filename)
        body += content + b"\r\n"
    body += b"--" + boundary + b"--\r\n"

    folder = Folder(tmp_path)
    reader = FormReader(f"multipart/form-data; boundary={boundary.decode()}", folder)
    edges = [0, *sorted(cut for cut in cuts if cut < len(body)), len(body)]
    for start, end in zip(edges, edges[1:], strict=False):
        reader.feed(body[start:end])
    fields, files = reader.finish()
    for name in ("a", "b"):
        texts = [content.decode("utf-8", "replace") for part, is_file, content in parts if part == name and not is_file]
        saved = [content for part, is_file, content in parts if part == name and is_file]
        assert fields.get(name, []) == texts
        assert [path.read_bytes() for path in files.get(name, [])] == saved
    folder.release()


@fast
@given(st.binary(max_size=300))
def test_garbage_never_crashes_the_form_reader(tmp_path, body):
    folder = Folder(tmp_path)
    reader = FormReader("multipart/form-data; boundary=b", folder)
    try:
        reader.feed(b"--b\r\n" + body)
        reader.finish()
    except FormError:
        pass
    finally:
        reader.abandon()
        folder.release()


@fast
@given(st.text(max_size=300))
def test_upload_names_are_always_one_plain_path_part(name):
    cleaned = safe_filename(name)
    assert cleaned and Path(cleaned).name == cleaned and cleaned not in (".", "..")
    assert len(cleaned) <= 151


csv_text = st.text(st.characters(exclude_characters="\x00", exclude_categories=["Cs"]), max_size=20)
plain_text = csv_text.filter(lambda s: not s.lstrip().startswith(("=", "+", "-", "@")))
formula_text = st.tuples(st.sampled_from(["", " ", "\t"]), st.sampled_from(["=", "+", "-", "@"]), csv_text).map("".join)
csv_cell = st.one_of(
    plain_text.map(lambda s: (s, s)),
    formula_text.map(lambda s: (s, "'" + s)),
    (st.integers() | st.floats(allow_nan=False, allow_infinity=False)).map(lambda n: (n, str(n))),
    st.just((None, "")),
)


@st.composite
def csv_tables(draw):
    width = draw(st.integers(min_value=1, max_value=5))
    return draw(st.lists(st.lists(csv_cell, min_size=width, max_size=width), min_size=1, max_size=6))


@fast
@example([[('café, "東京"\r\n', 'café, "東京"\r\n'), (-42, "-42"), (" -42", "' -42"), (None, "")]])
@given(csv_tables())
def test_table_csv_roundtrips_through_csv_reader(table):
    headers = [f"column {i}" for i in range(len(table[0]))]
    rows = [dict(zip(headers, (value for value, _ in row), strict=True)) for row in table]
    data = table_csv(rows)
    parsed = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    assert parsed == [headers] + [[expected for _, expected in row] for row in table]


address_bits = st.sampled_from(
    [
        "https://",
        "http://",
        "HTTPS://",
        "://",
        "www.",
        "example.com",
        "/a",
        ".",
        "?",
        "#",
        "&",
        "&amp;",
        "=",
        "(",
        ")",
        "[",
        "]",
        "{",
        "}",
        "<",
        ">",
        '"',
        "'",
        ",",
        ";",
        ":",
        "!",
        " ",
        "\n",
        "\\",
        "a",
        "9",
    ]
)
address_text = st.lists(address_bits, max_size=20).map("".join)


@fast
@given(address_text)
def test_linked_text_only_adds_safe_http_links_and_preserves_text(text):
    written = linked_text(text)
    tags = re.findall(r"<[^>]*>", written)
    for tag in tags:
        assert tag == "</a>" or re.fullmatch(
            r'<a href="https?://[^"]+" target="_blank" rel="noopener noreferrer">',
            tag,
            re.IGNORECASE,
        ), tag
    assert re.sub(r"<[^>]*>", "", written) == escape(text)
