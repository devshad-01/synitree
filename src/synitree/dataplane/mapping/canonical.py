"""Canonical JSON: equal content always produces equal bytes, so hashes compare across processes."""

import hashlib
import json
import math

from synitree.shared.json import JSONValue


def _normalise(value: JSONValue) -> JSONValue:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("NaN and infinity have no canonical JSON form")
        # 1.0 and 1 are the same number; serialise them the same way.
        return int(value) if value.is_integer() else value
    if isinstance(value, list):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        return {k: _normalise(v) for k, v in value.items()}
    return value


def canonical_json(value: JSONValue) -> bytes:
    return json.dumps(
        _normalise(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode()


def content_hash(value: JSONValue) -> bytes:
    return hashlib.sha256(canonical_json(value)).digest()
