# Several functions in one file become subcommands, pages, routes and tools.
#
#   python examples/text_tools.py word-count "the quick brown fox"
#   python examples/text_tools.py slugify "Hello World" --separator _
#   python examples/text_tools.py --web

import re
from enum import Enum
from typing import Annotated, Literal

from anyface import anyface


class Case(Enum):
    upper = "upper"
    lower = "lower"
    title = "title"


@anyface
def word_count(text: Annotated[str, "Any text."]) -> dict[str, int]:
    words = re.findall(r"\w+", text)
    return {"words": len(words), "characters": len(text), "unique words": len({w.lower() for w in words})}


@anyface
def slugify(
    title: Annotated[str, "Text to turn into a URL-friendly slug."],
    separator: Literal["-", "_"] = "-",
) -> str:
    words = re.findall(r"[a-z0-9]+", title.lower())
    return separator.join(words)


@anyface
def change_case(
    lines: Annotated[list[str], "One or more lines of text."],
    case: Case = Case.upper,
) -> list[str]:
    return [getattr(line, case.value)() for line in lines]


if __name__ == "__main__":
    anyface.run()
