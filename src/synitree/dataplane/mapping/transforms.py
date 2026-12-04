"""Built-in transforms: `forward` turns an A-side value into its B-side form, `backward` undoes it.

For a reversible transform, `backward(forward(x)) == x` for every value already in canonical form
(a normalised date, a stripped string list, ...). Property tests hold every transform to that.
"""

import datetime as dt
import re
from collections.abc import Callable
from dataclasses import dataclass

from synitree.shared.json import JSONValue
from synitree.shared.mapping import PARAMETRIC_TRANSFORMS

Fn = Callable[[JSONValue], JSONValue]


class TransformError(ValueError):
    """A value can't be mapped. Permanent: retrying the same value fails the same way."""


@dataclass(frozen=True, slots=True)
class Transform:
    forward: Fn
    backward: Fn
    reversible: bool


def _identity(value: JSONValue) -> JSONValue:
    return value


def _string(value: JSONValue) -> JSONValue:
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return str(value)
    raise TransformError(f"can't turn {type(value).__name__} into a string")


def _int(value: JSONValue) -> JSONValue:
    if value is None or (isinstance(value, int) and not isinstance(value, bool)):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value)
    raise TransformError(f"{value!r} is not an integer")


def _float(value: JSONValue) -> JSONValue:
    if value is None or isinstance(value, float):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            pass
    raise TransformError(f"{value!r} is not a number")


def _bool(value: JSONValue) -> JSONValue:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in {"true", "false"}:
        return value.strip().lower() == "true"
    raise TransformError(f"{value!r} is not a boolean")


def _date(value: JSONValue) -> JSONValue:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TransformError(f"{value!r} is not an ISO-8601 date")
    try:
        return dt.date.fromisoformat(value[:10]).isoformat()
    except ValueError as exc:
        raise TransformError(f"{value!r} is not an ISO-8601 date") from exc


def _datetime_utc(value: JSONValue) -> JSONValue:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TransformError(f"{value!r} is not an ISO-8601 datetime")
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError as exc:
        raise TransformError(f"{value!r} is not an ISO-8601 datetime") from exc
    if parsed.tzinfo is None:
        raise TransformError(f"{value!r} has no timezone")
    return parsed.astimezone(dt.UTC).isoformat().replace("+00:00", "Z")


def _names_out(value: JSONValue) -> JSONValue:
    if value is None:
        return None
    if not isinstance(value, list):
        raise TransformError("expected a list of objects with a name")
    names: list[JSONValue] = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            raise TransformError("expected a list of objects with a name")
        names.append(item["name"])
    return names


def _names_in(value: JSONValue) -> JSONValue:
    if value is None:
        return None
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise TransformError("expected a list of names")
    return [{"name": v} for v in value]


def _trim(value: JSONValue) -> JSONValue:
    return value.strip() if isinstance(value, str) else _string(value)


def _lower(value: JSONValue) -> JSONValue:
    return value.lower() if isinstance(value, str) else _string(value)


_MARKDOWN = [
    (re.compile(r"!\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"\[([^\]]*)\]\([^)]*\)"), r"\1"),
    (re.compile(r"`{1,3}([^`]*)`{1,3}"), r"\1"),
    (re.compile(r"(\*\*|__|\*|_|~~)(.+?)\1"), r"\2"),
    (re.compile(r"^\s{0,3}(#{1,6}\s+|>\s?|[-*+]\s+|\d+\.\s+)", re.MULTILINE), ""),
]


def _markdown_to_text(value: JSONValue) -> JSONValue:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TransformError("expected markdown text")
    for pattern, replacement in _MARKDOWN:
        value = pattern.sub(replacement, value)
    return value.strip()


def _joiner(sep: str) -> Fn:
    def join(value: JSONValue) -> JSONValue:
        if value is None:
            return None
        if not isinstance(value, list):
            raise TransformError("expected a list of strings")
        items = [v for v in value if isinstance(v, str)]
        if len(items) != len(value):
            raise TransformError("expected a list of strings")
        # Empty items would make [] and [""] both join to "", which can't be split back apart.
        if any(sep in v or not v for v in items):
            raise TransformError(f"list items must be non-empty and free of {sep!r}")
        return sep.join(items)

    return join


def _splitter(sep: str) -> Fn:
    def split(value: JSONValue) -> JSONValue:
        if value is None:
            return None
        if not isinstance(value, str):
            raise TransformError("expected a delimited string")
        return list(value.split(sep)) if value else []

    return split


_BUILT_IN: dict[str, Transform] = {
    "identity": Transform(_identity, _identity, reversible=True),
    "string": Transform(_string, _string, reversible=True),
    "int": Transform(_int, _int, reversible=True),
    "float": Transform(_float, _float, reversible=True),
    "bool": Transform(_bool, _bool, reversible=True),
    "date": Transform(_date, _date, reversible=True),
    "datetime_utc": Transform(_datetime_utc, _datetime_utc, reversible=True),
    "list_of_names": Transform(_names_out, _names_in, reversible=True),
    "trim": Transform(_trim, _trim, reversible=False),
    "lower": Transform(_lower, _lower, reversible=False),
    "markdown_to_text": Transform(_markdown_to_text, _identity, reversible=False),
}


def resolve(name: str) -> Transform:
    """The transform for a name the mapping validator accepted."""
    if name.startswith(PARAMETRIC_TRANSFORMS[0]):
        sep = name.removeprefix(PARAMETRIC_TRANSFORMS[0])
        return Transform(_joiner(sep), _splitter(sep), reversible=True)
    if name.startswith(PARAMETRIC_TRANSFORMS[1]):
        sep = name.removeprefix(PARAMETRIC_TRANSFORMS[1])
        return Transform(_splitter(sep), _joiner(sep), reversible=True)
    try:
        return _BUILT_IN[name]
    except KeyError:
        raise TransformError(f"unknown transform {name!r}") from None


def names() -> frozenset[str]:
    return frozenset(_BUILT_IN)
