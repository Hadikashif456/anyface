import datetime
from typing import Annotated

import pytest

from anyface import Limits
from anyface.spec import build_spec


def register(annotation, default=...):
    def fn(x: annotation): ...

    return build_spec(fn, name="fn")


@pytest.mark.parametrize(
    "annotation, text",
    [
        (Annotated[int, Limits(ge=5, le=1)], "ge=5 and le=1"),
        (Annotated[int, Limits(gt=5, lt=5)], "gt=5 and lt=5"),
        (Annotated[int, Limits(ge=5, lt=5)], "ge=5 and lt=5"),
        (Annotated[int, Limits(gt=5, le=5)], "gt=5 and le=5"),
        (Annotated[str, Limits(min_length=4, max_length=2)], "min_length=4 and max_length=2"),
        (Annotated[datetime.date, Limits(ge=datetime.date(2030, 1, 2), le=datetime.date(2030, 1, 1))], "ge=2030-01-02"),
        (list[Annotated[int, Limits(ge=3, le=2)]], "ge=3 and le=2"),
    ],
)
def test_limits_no_value_can_meet_are_refused(annotation, text):
    with pytest.raises(ValueError, match=r"'x'.*" + text):
        register(annotation)


@pytest.mark.parametrize(
    "annotation",
    [
        Annotated[int, Limits(ge=5, le=5)],
        Annotated[int, Limits(ge=1, lt=5)],
        Annotated[str, Limits(min_length=2, max_length=2)],
        Annotated[datetime.date, Limits(ge=datetime.date(2030, 1, 1), le=datetime.date(2030, 1, 1))],
    ],
)
def test_limits_a_value_can_meet_are_accepted(annotation):
    register(annotation)
