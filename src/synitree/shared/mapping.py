"""The mapping spec: how a record on side A becomes a record on side B, and back.

It is the published language between the control plane, which validates a spec when a sync pair is
saved, and the data plane, which executes it. This module parses and checks structure only; checking
paths against connector schemas needs the connectors themselves.
"""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from synitree.shared.errors import Issue, ValidationFailedError
from synitree.shared.json import JSONObject, JSONValue

SPEC_VERSION = 1
MAX_FIELDS = 200

_PATH = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_NAME = re.compile(r"^[a-z][a-z0-9_]{0,62}$")

# Built-in transforms and whether each one round-trips. The data plane implements these names.
TRANSFORMS: dict[str, bool] = {
    "identity": True,
    "string": True,
    "int": True,
    "float": True,
    "bool": True,
    "date": True,
    "datetime_utc": True,
    "list_of_names": True,
    "trim": False,
    "lower": False,
    "markdown_to_text": False,
}
PARAMETRIC_TRANSFORMS = ("join:", "split:")


class Direction(StrEnum):
    A_TO_B = "a_to_b"
    B_TO_A = "b_to_a"
    BOTH = "both"

    def writes_b(self) -> bool:
        return self in (Direction.A_TO_B, Direction.BOTH)

    def writes_a(self) -> bool:
        return self in (Direction.B_TO_A, Direction.BOTH)


@dataclass(frozen=True, slots=True)
class FieldMapping:
    a: str
    b: str
    direction: Direction = Direction.BOTH
    transform: str = "identity"
    values: dict[str, str] | None = None
    fallback: str | None = None
    lookup: str | None = None
    canonical: str | None = None

    @property
    def canonical_name(self) -> str:
        return self.canonical or self.a


@dataclass(frozen=True, slots=True)
class MappingSpec:
    fields: tuple[FieldMapping, ...]
    lookups: dict[str, JSONObject] = field(default_factory=dict)
    defaults_a: JSONObject = field(default_factory=dict)
    defaults_b: JSONObject = field(default_factory=dict)
    required_a: tuple[str, ...] = ()
    required_b: tuple[str, ...] = ()


def effective(field_direction: Direction, pair_direction: Direction) -> Direction | None:
    """The direction a field actually flows in a pair, or None if the two contradict."""
    if pair_direction is Direction.BOTH:
        return field_direction
    if field_direction in (Direction.BOTH, pair_direction):
        return pair_direction
    return None


def parse_mapping(raw: JSONObject, pair_direction: Direction) -> MappingSpec:
    """Parses and checks a mapping, collecting every issue before failing."""
    parser = _Parser(pair_direction)
    spec = parser.parse(raw)
    if parser.issues or spec is None:
        raise ValidationFailedError("the mapping is invalid", parser.issues)
    return spec


def is_reversible(transform: str) -> bool:
    if transform.startswith(PARAMETRIC_TRANSFORMS):
        return True
    return TRANSFORMS.get(transform, False)


def is_known_transform(transform: str) -> bool:
    for prefix in PARAMETRIC_TRANSFORMS:
        if transform.startswith(prefix):
            return len(transform) > len(prefix)
    return transform in TRANSFORMS


class _Parser:
    def __init__(self, pair_direction: Direction) -> None:
        self.pair_direction = pair_direction
        self.issues: list[Issue] = []

    def fail(self, location: tuple[str | int, ...], message: str) -> None:
        self.issues.append(Issue(("mapping", *location), message))

    def parse(self, raw: JSONObject) -> MappingSpec | None:
        unknown = set(raw) - {"version", "fields", "lookups", "defaults", "required"}
        for key in sorted(unknown):
            self.fail((key,), "unknown key")
        if raw.get("version", SPEC_VERSION) != SPEC_VERSION:
            self.fail(("version",), f"only version {SPEC_VERSION} is supported")

        lookups = self._lookups(raw.get("lookups", {}))
        fields = self._fields(raw.get("fields"), lookups)
        defaults = self._sided(raw.get("defaults", {}), "defaults", dict)
        required = self._sided(raw.get("required", {}), "required", list)
        if self.issues:
            return None

        spec = MappingSpec(
            fields=tuple(fields),
            lookups=lookups,
            defaults_a=_obj(defaults.get("a")),
            defaults_b=_obj(defaults.get("b")),
            required_a=tuple(_strs(required.get("a"))),
            required_b=tuple(_strs(required.get("b"))),
        )
        self._check_destinations(spec)
        self._check_required(spec)
        return spec

    def _lookups(self, raw: JSONValue) -> dict[str, JSONObject]:
        if not isinstance(raw, dict):
            self.fail(("lookups",), "must be an object")
            return {}
        lookups: dict[str, JSONObject] = {}
        for name, config in raw.items():
            if not _NAME.fullmatch(name) or not isinstance(config, dict):
                self.fail(("lookups", name), "must be a lowercase name mapped to an object")
                continue
            lookups[name] = config
        return lookups

    def _fields(self, raw: JSONValue, lookups: dict[str, JSONObject]) -> list[FieldMapping]:
        if not isinstance(raw, list) or not raw:
            self.fail(("fields",), "must be a non-empty list")
            return []
        if len(raw) > MAX_FIELDS:
            self.fail(("fields",), f"at most {MAX_FIELDS} fields")
            return []
        parsed = [self._field(i, item, lookups) for i, item in enumerate(raw)]
        fields = [f for f in parsed if f is not None]
        canonical = [f.canonical_name for f in fields]
        for i, name in enumerate(canonical):
            if name in canonical[:i]:
                self.fail(("fields", i), f"canonical name {name!r} is used twice")
        return fields

    def _field(
        self, index: int, raw: JSONValue, lookups: dict[str, JSONObject]
    ) -> FieldMapping | None:
        at: tuple[str | int, ...] = ("fields", index)
        if not isinstance(raw, dict):
            self.fail(at, "must be an object")
            return None
        before = len(self.issues)
        allowed = {"a", "b", "direction", "transform", "values", "else", "lookup", "canonical"}
        for key in sorted(set(raw) - allowed):
            self.fail((*at, key), "unknown key")

        a, b = raw.get("a"), raw.get("b")
        for side, path in (("a", a), ("b", b)):
            if not isinstance(path, str) or not _PATH.fullmatch(path):
                self.fail((*at, side), "must be a field path such as `title` or `fields.priority`")

        direction, flow = self._direction(at, raw.get("direction", "both"))
        transform = self._transform(at, raw.get("transform", "identity"), flow)

        values = self._values(at, raw.get("values"), flow)
        fallback = raw.get("else")
        if fallback is not None:
            if not isinstance(fallback, str) or values is None:
                self.fail((*at, "else"), "must be a string, alongside `values`")
            elif flow is Direction.BOTH:
                self.fail((*at, "else"), "a fallback can't round-trip; set a one-way direction")

        lookup = raw.get("lookup")
        if lookup is not None and (not isinstance(lookup, str) or lookup not in lookups):
            self.fail((*at, "lookup"), "must name an entry in `lookups`")

        canonical = raw.get("canonical")
        if canonical is not None and (
            not isinstance(canonical, str) or not _NAME.fullmatch(canonical)
        ):
            self.fail((*at, "canonical"), "must be a lowercase name")

        if len(self.issues) > before:
            return None
        return FieldMapping(
            a=str(a),
            b=str(b),
            direction=direction,
            transform=transform,
            values=values,
            fallback=fallback if isinstance(fallback, str) else None,
            lookup=lookup if isinstance(lookup, str) else None,
            canonical=canonical if isinstance(canonical, str) else None,
        )

    def _direction(
        self, at: tuple[str | int, ...], raw: JSONValue
    ) -> tuple[Direction, Direction | None]:
        if raw not in tuple(Direction):
            self.fail((*at, "direction"), "must be a_to_b, b_to_a or both")
            return Direction.BOTH, None
        direction = Direction(str(raw))
        flow = effective(direction, self.pair_direction)
        if flow is None:
            self.fail((*at, "direction"), f"contradicts the pair's direction {self.pair_direction}")
        return direction, flow

    def _transform(self, at: tuple[str | int, ...], raw: JSONValue, flow: Direction | None) -> str:
        if not isinstance(raw, str) or not is_known_transform(raw):
            self.fail((*at, "transform"), "unknown transform")
            return "identity"
        if flow is Direction.BOTH and not is_reversible(raw):
            self.fail((*at, "transform"), f"{raw!r} isn't reversible; set a one-way direction")
        return raw

    def _values(
        self, at: tuple[str | int, ...], raw: JSONValue, flow: Direction | None
    ) -> dict[str, str] | None:
        if raw is None:
            return None
        if (
            not isinstance(raw, dict)
            or not raw
            or not all(isinstance(v, str) for v in raw.values())
        ):
            self.fail((*at, "values"), "must be a non-empty object of strings")
            return None
        values = {k: str(v) for k, v in raw.items()}
        if flow is Direction.BOTH and len(set(values.values())) != len(values):
            self.fail((*at, "values"), "two-way value tables must map one-to-one")
        return values

    def _sided(self, raw: JSONValue, key: str, kind: type) -> JSONObject:
        if not isinstance(raw, dict) or set(raw) - {"a", "b"}:
            self.fail((key,), "must be an object with optional `a` and `b`")
            return {}
        for side, value in raw.items():
            if not isinstance(value, kind):
                self.fail((key, side), f"must be a {'list' if kind is list else 'object'}")
            elif kind is list and not all(isinstance(p, str) for p in _list(value)):
                self.fail((key, side), "must list field paths")
        return raw

    def _check_destinations(self, spec: MappingSpec) -> None:
        for side in ("a", "b"):
            seen: dict[str, int] = {}
            for i, f in enumerate(spec.fields):
                flow = effective(f.direction, self.pair_direction)
                writes = flow is not None and (flow.writes_a() if side == "a" else flow.writes_b())
                if not writes:
                    continue
                path = f.a if side == "a" else f.b
                if path in seen:
                    self.fail(
                        ("fields", i, side), f"{path!r} is also written by field {seen[path]}"
                    )
                seen[path] = i

    def _check_required(self, spec: MappingSpec) -> None:
        for side, required, defaults in (
            ("a", spec.required_a, spec.defaults_a),
            ("b", spec.required_b, spec.defaults_b),
        ):
            written = set(defaults)
            for f in spec.fields:
                flow = effective(f.direction, self.pair_direction)
                if flow is not None and (flow.writes_a() if side == "a" else flow.writes_b()):
                    written.add(f.a if side == "a" else f.b)
            for path in required:
                if path not in written:
                    self.fail(
                        ("required", side), f"{path!r} is required but never mapped or defaulted"
                    )


def _obj(value: JSONValue) -> JSONObject:
    return value if isinstance(value, dict) else {}


def _list(value: JSONValue) -> list[JSONValue]:
    return value if isinstance(value, list) else []


def _strs(value: JSONValue) -> list[str]:
    return [v for v in _list(value) if isinstance(v, str)]
