# Needs Pillow: pip install pillow
#
#   python examples/resize_image.py photo.jpg --width 400
#   python examples/resize_image.py --web
#   python examples/resize_image.py --mcp

from pathlib import Path
from typing import Annotated

from PIL import Image

from anyface import anyface


@anyface
def resize(
    image: Annotated[Path, "The picture to resize."],
    width: Annotated[int, "New width in pixels."] = 800,
    grayscale: Annotated[bool, "Also convert it to black and white."] = False,
) -> Path:
    with Image.open(image) as opened:
        height = round(opened.height * width / opened.width)
        picture = opened.resize((width, height))
    if grayscale:
        picture = picture.convert("L")

    output = image.with_name(f"{image.stem}-{width}px{image.suffix}")
    picture.save(output)
    return output


if __name__ == "__main__":
    anyface.run()
