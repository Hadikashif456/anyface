from __future__ import annotations

import difflib
import enum
from typing import Any

from anyface.errors import ConversionError
from anyface.output import to_jsonable
from anyface.params import Param
from anyface.spec import FunctionSpec

SCALAR_SCHEMAS: dict[str, dict[str, Any]] = {
    "str": {"type": "string"},
    "int": {"type": "integer"},
    "float": {"type": "number"},
    "bool": {"type": "boolean"},
    "path": {"type": "string"},
    "datetime": {"type": "string", "format": "date-time"},
    "date": {"type": "string", "format": "date"},
    "time": {"type": "string", "format": "time"},
    "timedelta": {"type": "string", "format": "duration"},
    "decimal": {"type": "string"},
    "uuid": {"type": "string", "format": "uuid"},
    "range": {"type": "string", "description": "START:END or START:END:STEP, such as 1:10. END is not included."},
    "bytes": {"type": "string", "contentEncoding": "base64"},
    "fraction": {"type": "string"},
    "complex": {"type": "string"},
    "timezone": {"type": "string"},
    "zone": {"type": "string"},
    "ipv4": {"type": "string", "format": "ipv4"},
    "ipv6": {"type": "string", "format": "ipv6"},
    "ipv4network": {"type": "string"},
    "ipv6network": {"type": "string"},
    "none": {"type": "null"},
    "any": {},
}
UNLIMITED_KINDS = {"bytes", "path", "decimal", "fraction"}
JSON_TYPES: dict[type, str] = {str: "string", bool: "boolean", int: "integer", float: "number"}
PYTHON_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
    "null": (type(None),),
    "array": (list,),
    "object": (dict,),
}


def json_schema(param: Param, output: bool = False) -> dict[str, Any]:
    schema = type_schema(param, output)
    nullable = param.optional or (output and param.kind == "float")
    if nullable and schema:
        options = schema["anyOf"] if set(schema) == {"anyOf"} else [schema]
        return {"anyOf": [*options, {"type": "null"}]}
    return schema


def type_schema(param: Param, output: bool) -> dict[str, Any]:
    schema = precise_schema(param, output)
    may_be_named = output and param.container is tuple and schema.get("type") == "array"
    return {"anyOf": [schema, {"type": "object"}]} if may_be_named else schema


def precise_schema(param: Param, output: bool) -> dict[str, Any]:
    if param.loose:
        return {}
    if param.kind == "model":
        return {"title": param.base_type.__name__, **fields_schema(param.fields, output)}
    if param.kind == "choice":
        return choice_schema(param)
    if param.kind == "union":
        return {"anyOf": [json_schema(option, output) for option in param.options]}
    if param.kind == "custom":
        return dict(param.custom.schema) if param.custom else {}
    if param.kind == "range" and output:
        return {"type": "array", "items": {"type": "integer"}}
    if param.kind == "tuple":
        items = [json_schema(field, output) for field in param.fields]
        return {"type": "array", "prefixItems": items, "minItems": len(items), "maxItems": len(items)}

    schema = dict(SCALAR_SCHEMAS.get(param.kind, {}))
    if param.kind == "list":
        schema = {"type": "array", "items": described(param.item, output)}
    elif param.kind == "dict":
        schema = {"type": "object", "additionalProperties": described(param.item, output)}
        if param.key is not None and param.key.kind == "choice":
            schema["propertyNames"] = {"enum": param.key.choice_labels}
    if param.limits and "type" in schema and "format" not in schema and param.kind not in UNLIMITED_KINDS:
        schema.update(param.limits.json_schema(schema["type"]))
    return schema


def described(param: Param | None, output: bool) -> dict[str, Any]:
    if param is None:
        return {}
    schema = json_schema(param, output)
    return {**schema, "description": param.help} if param.help else schema


def choice_schema(param: Param) -> dict[str, Any]:
    values = [choice.name if isinstance(choice, enum.Enum) else choice for choice in param.choices]
    kinds = {JSON_TYPES.get(type(value)) for value in values}
    return {"enum": values, "type": kinds.pop()} if len(kinds) == 1 and None not in kinds else {"enum": values}


def fields_schema(params: tuple[Param, ...], output: bool = False) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": {param.name: property_schema(param, output) for param in params},
    }
    required = [param.name for param in params if param.required]
    if required:
        schema["required"] = required
    if not output:
        schema["additionalProperties"] = False
    return schema


def property_schema(param: Param, output: bool = False) -> dict[str, Any]:
    schema = {**json_schema(param, output), "title": param.input.label or param.name.replace("_", " ").title()}
    if param.help:
        note = f" ({SCALAR_SCHEMAS['range']['description']})" if param.kind == "range" and not output else ""
        schema["description"] = param.help + note
    if param.is_secret:
        return schema if output else {**schema, "writeOnly": True}
    if not output and not param.required and (param.default is not None or param.optional):
        schema["default"] = to_jsonable(param.default, as_input=True)
    return schema


def input_schema(spec: FunctionSpec) -> dict[str, Any]:
    return {"title": f"{spec.name}_input", **fields_schema(spec.params)}


def result_schema(spec: FunctionSpec) -> dict[str, Any] | None:
    return described(spec.returns, output=True) if spec.returns is not None else None


def unknown_parameter(spec: FunctionSpec, name: str) -> str:
    close = difflib.get_close_matches(name, [param.name for param in spec.params], n=1)
    hint = f"; did you mean {close[0]!r}?" if close else ""
    return f"{spec.name}() has no parameter with this name{hint}"


def read_arguments(spec: FunctionSpec, arguments: Any) -> tuple[dict[str, Any], list[ConversionError]]:
    if not isinstance(arguments, dict):
        return {}, [ConversionError("the body must be a JSON object with one field per parameter")]
    names = {param.name for param in spec.params}
    errors = [ConversionError(unknown_parameter(spec, name), (name,)) for name in arguments if name not in names]
    values = {}
    for param in spec.params:
        if param.name not in arguments:
            if param.required:
                errors.append(ConversionError("this field is required", (param.name,)))
            continue
        try:
            values[param.name] = param.read(arguments[param.name])
        except ConversionError as error:
            errors.append(error)
    return values, errors


def with_numbers(data: Any, schema: dict[str, Any]) -> Any:
    if "anyOf" in schema:
        if not fits(data, schema):
            for option in schema["anyOf"]:
                changed = with_numbers(data, option)
                if fits(changed, option):
                    return changed
        return data
    kind = schema.get("type")
    if isinstance(data, bool):
        return int(data) if kind in ("integer", "number") and "enum" not in schema else data
    if isinstance(data, list) and kind == "array":
        if "prefixItems" in schema:
            items = schema["prefixItems"]
            return list(map(with_numbers, data, items)) if len(items) == len(data) else data
        return [with_numbers(item, schema.get("items", {})) for item in data]
    if isinstance(data, dict) and kind == "object":
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", {})
        other = extra if isinstance(extra, dict) else {}
        return {name: with_numbers(item, properties.get(name, other)) for name, item in data.items()}
    return data


def fits(data: Any, schema: dict[str, Any]) -> bool:
    if "anyOf" in schema:
        return any(fits(data, option) for option in schema["anyOf"])
    if "enum" in schema:
        return data in schema["enum"]
    kind = schema.get("type")
    if not isinstance(kind, str):
        return True
    if isinstance(data, list) and kind == "array":
        if "prefixItems" in schema:
            items = schema["prefixItems"]
            return len(items) == len(data) and all(map(fits, data, items))
        return all(fits(item, schema.get("items", {})) for item in data)
    if isinstance(data, dict) and kind == "object":
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", {})
        other = extra if isinstance(extra, dict) else {}
        if any(name not in data for name in schema.get("required", ())):
            return False
        return all(fits(item, properties.get(name, other)) for name, item in data.items())
    return isinstance(data, PYTHON_TYPES[kind]) and (kind == "boolean" or not isinstance(data, bool))
