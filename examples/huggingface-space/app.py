# The tool the Hugging Face Spaces guide (docs/huggingface-spaces.md) puts online.
# Any anyface script works the same way.

import re
from typing import Annotated

from anyface import anyface


@anyface
def word_count(text: Annotated[str, "Any text."]) -> dict[str, int]:
    words = re.findall(r"\w+", text)
    return {"words": len(words), "characters": len(text)}


if __name__ == "__main__":
    anyface.run()
