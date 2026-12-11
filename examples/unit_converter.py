# An Enum becomes a dropdown in the web form and a list of choices everywhere else.
#
#   python examples/unit_converter.py 5 --source mile --target kilometre
#   python examples/unit_converter.py --web

from enum import Enum
from typing import Annotated

from anyface import anyface


class Length(Enum):
    millimetre = 0.001
    centimetre = 0.01
    metre = 1.0
    kilometre = 1000.0
    inch = 0.0254
    foot = 0.3048
    yard = 0.9144
    mile = 1609.344


@anyface
def convert_length(
    amount: Annotated[float, "How many of the source unit."],
    source: Annotated[Length, "The unit you have."] = Length.metre,
    target: Annotated[Length, "The unit you want."] = Length.foot,
    digits: Annotated[int, "Decimal places to round to."] = 3,
) -> str:
    result = amount * source.value / target.value
    return f"{amount:g} {source.name} = {round(result, digits):g} {target.name}"


if __name__ == "__main__":
    anyface.run()
