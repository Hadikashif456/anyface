# Needs Markdown: pip install markdown
#
# Upload a Markdown file in the web form and download the HTML page it becomes.
#
#   python examples/markdown_to_html.py notes.md --title "My notes"
#   python examples/markdown_to_html.py --web

from html import escape
from pathlib import Path
from typing import Annotated

import markdown

from anyface import anyface

PAGE = """<!DOCTYPE html>
<html lang="en">
<meta charset="utf-8">
<title>{title}</title>
<body>
{body}
</body>
</html>
"""


@anyface
def markdown_to_html(
    document: Annotated[Path, "A Markdown file."],
    title: Annotated[str, "The page title. Leave it empty to use the file name."] = "",
    tables: Annotated[bool, "Also convert Markdown tables."] = True,
) -> Path:
    extensions = ["tables"] if tables else []
    body = markdown.markdown(document.read_text(encoding="utf-8"), extensions=extensions)
    output = document.with_suffix(".html")
    output.write_text(PAGE.format(title=escape(title or document.stem), body=body), encoding="utf-8")
    return output


if __name__ == "__main__":
    anyface.run()
