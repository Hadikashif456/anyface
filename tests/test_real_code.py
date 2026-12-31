import json
from collections import namedtuple
from collections.abc import Generator, Iterable, Iterator

import pytest

from anyface import App
from anyface.execution import Run
from anyface.launcher import run_target
from anyface.output import to_jsonable

Reading = namedtuple("Reading", "name value")


def mcp_answer(func, arguments):
    pytest.importorskip("mcp")
    import asyncio

    from anyface.mcp_server import create_mcp

    app = App()
    app(func)
    server = create_mcp(list(app.specs.values()), "Tool")
    (tool,) = asyncio.run(server.list_tools())
    result = asyncio.run(server.call_tool(func.__name__, arguments))
    schema = getattr(tool, "output_schema", None) or getattr(tool, "outputSchema", None)
    structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    return structured["result"] if structured else None, schema["properties"]["result"] if schema else None


def api_answer(func, arguments):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()
    app(func)
    client = TestClient(create_api(list(app.specs.values()), "Tool"), base_url="http://localhost")
    return client.post(f"/{func.__name__}", json=arguments)


@pytest.mark.parametrize("hint", [Iterator[int], Iterable[int], Generator[int, None, None]])
def test_mcp_returns_the_items_of_a_generator_with_a_return_hint(hint):
    def count(limit: int):
        yield from range(limit)

    count.__annotations__["return"] = hint
    items, schema = mcp_answer(count, {"limit": 3})
    assert items == [0, 1, 2]
    assert (schema["type"], schema["items"]) == ("array", {"type": "integer"})
    assert mcp_answer(count, {"limit": 0})[0] == []


@pytest.mark.parametrize("hint", [tuple, tuple[str, float]])
def test_mcp_returns_a_named_tuple_from_a_function_that_promises_a_tuple(hint):
    def measure():
        return Reading("volts", 2.5)

    measure.__annotations__["return"] = hint
    assert mcp_answer(measure, {})[0] == {"name": "volts", "value": 2.5}

    def pair() -> hint:
        return ("volts", 2.5)

    assert mcp_answer(pair, {})[0] == ["volts", 2.5]


@pytest.mark.parametrize(
    ("hint", "result", "expected"),
    [
        (int, True, 1),
        (float, False, 0),
        (list[int], [True, 2], [1, 2]),
        (dict[str, int], {"a": True}, {"a": 1}),
        (int | None, True, 1),
        (int | bool, True, True),
        (bool, True, True),
        (tuple[int, bool], (True, True), [1, True]),
    ],
)
def test_mcp_accepts_true_and_false_where_a_number_is_promised(hint, result, expected):
    def answer():
        return result

    answer.__annotations__["return"] = hint
    given = mcp_answer(answer, {})[0]
    assert json.dumps(given) == json.dumps(expected)


def test_mcp_still_refuses_a_number_where_true_or_false_is_promised():
    def answer() -> bool:
        return 1

    with pytest.raises(Exception, match="doesn't match its return type hint"):
        mcp_answer(answer, {})


def bmi(weight, height):
    return round(weight / height**2, 1)


def total(prices: list, extra=None):
    return sum(prices) + (extra or 0)


def lookup(items: dict, key):
    return items[key]


def add(*numbers):
    return sum(numbers)


@pytest.mark.parametrize(
    ("func", "arguments", "expected"),
    [
        (bmi, {"weight": 70, "height": 1.75}, 22.9),
        (total, {"prices": [1, 2.5]}, 3.5),
        (total, {"prices": [1], "extra": 2}, 3),
        (lookup, {"items": {"a": [1, None]}, "key": "a"}, [1, None]),
        (add, {"numbers": [1, 2, 3]}, 6),
    ],
)
def test_json_values_reach_inputs_without_a_precise_type_unchanged(func, arguments, expected):
    app = App()
    app(func)
    (spec,) = app.specs.values()
    values = {param.name: param.read(arguments[param.name]) for param in spec.params if param.name in arguments}
    assert to_jsonable(spec.call(values)) == expected
    answer = api_answer(func, arguments)
    assert (answer.status_code, answer.json()) == (200, {"result": expected})
    pytest.importorskip("mcp")
    import asyncio

    from anyface.mcp_server import create_mcp

    result = asyncio.run(create_mcp([spec], "Tool").call_tool(func.__name__, arguments))
    content = getattr(result, "content", None) or result[0]
    assert json.loads(content[0].text) == expected


def test_text_for_inputs_without_a_precise_type_stays_text():
    def show(code, codes: list, labels: dict):
        return [code, codes, labels]

    assert App()(show) is show
    app = App()
    app(show)
    assert app.run(["007", "1", "2", "--labels", "a=1"], prog="tool") == ["007", ["1", "2"], {"a": "1"}]


def test_a_type_error_explains_that_untyped_values_arrived_as_text(capsys):
    app = App()
    app(bmi)
    with pytest.raises(TypeError) as caught:
        app.run(["70", "1.75"], prog="tool")
    notes = "".join(getattr(caught.value, "__notes__", [])) or capsys.readouterr().err
    assert "weight and height arrived as text" in notes

    run = Run(next(iter(app.specs.values())), {"weight": "70", "height": "1.75"})
    run.work()
    assert run.error.startswith("TypeError: unsupported operand")
    assert "weight and height arrived as text" in run.error

    def broken(name: str, count):
        raise TypeError("wrong")

    app = App()
    app(broken)
    run = Run(app.specs["broken"], {"name": "a", "count": 1})
    run.work()
    assert run.error == "TypeError: wrong"


def test_a_function_from_a_built_in_module_runs():
    assert run_target(["sys:getdefaultencoding"]) == "utf-8"


def test_a_named_function_that_cannot_be_served_gives_one_clear_line(tmp_path):
    script = tmp_path / "tools.py"
    script.write_text("def options(**given):\n    return given\n\ndef wave(sample: slice):\n    return sample\n")
    with pytest.raises(SystemExit, match=r"^anyface: can't use options\(\): .*\*\*given"):
        run_target([f"{script}:options"])
    with pytest.raises(SystemExit, match=r"^anyface: can't use wave\(\): .*slice"):
        run_target([f"{script}:wave", "1"])
