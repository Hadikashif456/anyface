# Needs httpx: pip install httpx
#
# async def functions work in every interface, the same as normal ones.
#
#   python examples/page_title.py https://www.python.org
#   python examples/page_title.py --web

import re
from html import unescape
from typing import Annotated

import httpx

from anyface import anyface

TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


@anyface
async def page_title(
    url: Annotated[str, "The address of the page, starting with http:// or https://."],
    timeout: Annotated[float, "Seconds to wait for an answer."] = 10.0,
) -> dict[str, str | int | None]:
    async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
        response = await client.get(url)
    match = TITLE.search(response.text)
    return {
        "status": response.status_code,
        "final url": str(response.url),
        "title": unescape(match[1]).strip() if match else None,
        "size in bytes": len(response.content),
    }


if __name__ == "__main__":
    anyface.run()
