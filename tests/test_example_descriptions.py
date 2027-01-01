import pytest

from anyface import App
from anyface.spec import build_spec


def shout(text: str) -> str:
    """Make it loud.

    Examples:
        shout "hi"
        shout "use ``` fences"
    """
    return text.upper()


def quiet(text: str) -> str:
    """Make it quiet."""
    return text


def test_examples_follow_the_description_in_a_code_block():
    text = build_spec(shout).description_with_examples
    assert text.startswith("Make it loud.\n\nExamples:\n\n````text\n")
    assert 'shout "hi"' in text and text.endswith("\n````")


def test_a_fence_in_an_example_does_not_end_the_block():
    text = build_spec(shout).description_with_examples
    assert "```" in text and text.count("````") == 2


def test_without_examples_the_description_is_unchanged():
    spec = build_spec(quiet)
    assert spec.description_with_examples == spec.description == "Make it quiet."


def test_docs_page_shows_the_examples():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from anyface.rest import create_api

    app = App()
    app(shout)
    app(quiet)
    api = create_api(list(app.specs.values()), "Tools")
    schema = TestClient(api, base_url="http://localhost").get("/openapi.json").json()
    assert 'shout "hi"' in schema["paths"]["/shout"]["post"]["description"]
    assert schema["paths"]["/quiet"]["post"]["description"] == "Make it quiet."


def test_mcp_tools_get_the_examples_too():
    pytest.importorskip("mcp")
    import asyncio

    from anyface.mcp_server import create_mcp

    server = create_mcp([build_spec(shout), build_spec(quiet)], "Tools")
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert 'shout "hi"' in tools["shout"].description
    assert tools["quiet"].description == "Make it quiet."


def plain(text: str) -> str:
    """Repeat it.

    Examples:
        plain "hi"
    """
    return text


def test_examples_without_backticks_use_a_three_backtick_fence():
    text = build_spec(plain).description_with_examples
    assert "```text\n" in text and "````" not in text
