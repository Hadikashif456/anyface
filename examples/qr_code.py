# Needs qrcode with Pillow: pip install "qrcode[pil]"
#
# Returned bytes become a download in the web form, and a PNG shows inline.
#
#   python examples/qr_code.py --web
#   python examples/qr_code.py --api

import io
from typing import Annotated

import qrcode

from anyface import anyface


@anyface
def qr_code(
    text: Annotated[str, "The text or link to encode."],
    box_size: Annotated[int, "Size of each square, in pixels."] = 10,
    border: Annotated[int, "Width of the quiet zone, in squares."] = 4,
) -> bytes:
    image = qrcode.make(text, box_size=box_size, border=border)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    anyface.run()
