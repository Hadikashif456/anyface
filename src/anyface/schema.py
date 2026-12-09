import enum
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field

from anyface.output import to_jsonable
from anyface.spec import FunctionSpec, Param

JSON_TYPES = {"str": str, "int": int, "float": float, "bool": bool, "path": str, "decimal": str, "uuid": str}


def json_type(param: Param) -> Any:
    if param.kind == "choice":
        values = tuple(choice.name if isinstance(choice, enum.Enum) else choice for choice in param.choices)
        base = Literal[values]
    elif param.kind == "list":
        base = list[JSON_TYPES[param.item_kind]]
    elif param.kind in ("date", "datetime"):
        base = Annotated[param.base_type, BeforeValidator(param.convert)]
    else:
        base = JSON_TYPES[param.kind]
    return base | None if param.optional else base


def json_default(param: Param) -> Any:
    if param.required:
        return ...
    if param.kind in ("date", "datetime"):
        return param.default
    # Defaults go into the JSON schema as they are, so Path, Decimal, UUID and Enum values become plain strings.
    return to_jsonable(param.default)


def json_field(param: Param) -> Any:
    return Annotated[json_type(param), Field(description=param.help or None)]


def convert_arguments(spec: FunctionSpec, arguments: dict[str, Any]) -> dict[str, Any]:
    values = {}
    for param in spec.params:
        if param.name not in arguments:
            continue
        value = arguments[param.name]
        values[param.name] = None if value is None else param.convert(value)
    return values
