"""Executes a mapping spec: pure functions, no I/O, so the planner stays deterministic.

The canonical record holds each field's **A-side** value under its canonical name. Reading A
copies; reading B runs transforms and value tables backwards. Writing B runs them forwards, and
writing A copies. Only fields that flow *from* a side are read from it.
"""

from collections.abc import Mapping
from enum import StrEnum

from synitree.dataplane.mapping.transforms import TransformError, resolve
from synitree.shared.json import JSONObject, JSONValue
from synitree.shared.mapping import Direction, FieldMapping, MappingSpec, effective

type Lookups = Mapping[str, Mapping[str, JSONValue]]


class Side(StrEnum):
    A = "a"
    B = "b"


def to_canonical(
    side: Side,
    fields: Mapping[str, JSONValue],
    spec: MappingSpec,
    pair_direction: Direction,
    lookups: Lookups | None = None,
) -> JSONObject:
    canonical: JSONObject = {}
    for f in _flowing_from(side, spec, pair_direction):
        found, value = _get(fields, f.a if side is Side.A else f.b)
        if not found:
            continue
        try:
            canonical[f.canonical_name] = (
                value if side is Side.A else _to_a(f, value, lookups or {})
            )
        except TransformError as exc:
            raise TransformError(f"{side}.{f.b}: {exc}") from exc
    return canonical


def from_canonical(
    side: Side,
    canonical: Mapping[str, JSONValue],
    spec: MappingSpec,
    pair_direction: Direction,
    *,
    creating: bool,
    lookups: Lookups | None = None,
) -> JSONObject:
    """The fields to write on `side`. Defaults apply on create; required fields are checked."""
    written: JSONObject = (
        dict(spec.defaults_a if side is Side.A else spec.defaults_b) if creating else {}
    )
    for f in _flowing_from(Side.B if side is Side.A else Side.A, spec, pair_direction):
        if f.canonical_name not in canonical:
            continue
        value = canonical[f.canonical_name]
        try:
            out = value if side is Side.A else _to_b(f, value, lookups or {})
        except TransformError as exc:
            raise TransformError(f"{side}.{f.b}: {exc}") from exc
        _set(written, f.a if side is Side.A else f.b, out)
    if creating:
        required = spec.required_a if side is Side.A else spec.required_b
        missing = [path for path in required if _get(written, path)[1] is None]
        if missing:
            raise TransformError(f"required {side} fields are missing: {', '.join(missing)}")
    return written


def _flowing_from(side: Side, spec: MappingSpec, pair_direction: Direction) -> list[FieldMapping]:
    flows: list[FieldMapping] = []
    for f in spec.fields:
        flow = effective(f.direction, pair_direction)
        if flow is not None and (flow.writes_b() if side is Side.A else flow.writes_a()):
            flows.append(f)
    return flows


def _to_b(f: FieldMapping, value: JSONValue, lookups: Lookups) -> JSONValue:
    if f.lookup is not None:
        value = _lookup(f.lookup, value, lookups, reverse=False)
    if f.values is not None:
        value = _translate(f.values, f.fallback, value)
    return resolve(f.transform).forward(value)


def _to_a(f: FieldMapping, value: JSONValue, lookups: Lookups) -> JSONValue:
    value = resolve(f.transform).backward(value)
    if f.values is not None:
        inverse = {b: a for a, b in f.values.items()}
        value = _translate(inverse, None, value)
    if f.lookup is not None:
        value = _lookup(f.lookup, value, lookups, reverse=True)
    return value


def _translate(table: Mapping[str, str], fallback: str | None, value: JSONValue) -> JSONValue:
    if value is None:
        return None
    key = value if isinstance(value, str) else str(value)
    if key in table:
        return table[key]
    if fallback is not None:
        return fallback
    raise TransformError(f"{value!r} has no entry in the value table")


def _lookup(name: str, value: JSONValue, lookups: Lookups, *, reverse: bool) -> JSONValue:
    if value is None:
        return None
    table = lookups.get(name)
    if table is None:
        raise TransformError(f"lookup {name!r} wasn't resolved")
    if reverse:
        table = {str(v): k for k, v in table.items()}
    key = value if isinstance(value, str) else str(value)
    if key not in table:
        raise TransformError(f"{value!r} isn't in lookup {name!r}")
    return table[key]


def _get(fields: Mapping[str, JSONValue], path: str) -> tuple[bool, JSONValue]:
    """`(found, value)`: an absent field and a field set to null are different things."""
    *parents, leaf = path.split(".")
    node: Mapping[str, JSONValue] = fields
    for part in parents:
        child = node.get(part)
        if not isinstance(child, dict):
            return False, None
        node = child
    if leaf not in node:
        return False, None
    return True, node[leaf]


def _set(target: JSONObject, path: str, value: JSONValue) -> None:
    *parents, leaf = path.split(".")
    node = target
    for part in parents:
        child = node.get(part)
        if not isinstance(child, dict):
            child = {}
            node[part] = child
        node = child
    node[leaf] = value
