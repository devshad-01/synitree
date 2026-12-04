from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from synitree.shared.errors import ValidationFailedError
from synitree.shared.json import JSONObject
from synitree.shared.mapping import Direction, effective, parse_mapping

DOC_EXAMPLE: JSONObject = {
    "version": 1,
    "fields": [
        {"a": "title", "b": "subject"},
        {"a": "body", "b": "description", "transform": "markdown_to_text", "direction": "a_to_b"},
        {"a": "state", "b": "status", "values": {"open": "New", "closed": "Done"}},
        {"a": "labels", "b": "tags", "transform": "list_of_names"},
        {"a": "assignee", "b": "assigned_to", "lookup": "users"},
        {"a": "due_date", "b": "due_date", "transform": "date"},
    ],
    "lookups": {"users": {"by": "email"}},
    "defaults": {"b": {"project": 42}},
    "required": {"b": ["subject", "project"]},
}


def issues(
    raw: dict[str, Any], direction: Direction = Direction.BOTH
) -> dict[tuple[Any, ...], str]:
    with pytest.raises(ValidationFailedError) as exc:
        parse_mapping(raw, direction)
    return {i.location: i.message for i in exc.value.issues}


def test_the_documented_example_is_valid() -> None:
    spec = parse_mapping(DOC_EXAMPLE, Direction.BOTH)
    assert [f.b for f in spec.fields][:2] == ["subject", "description"]
    assert spec.defaults_b == {"project": 42}
    assert spec.required_b == ("subject", "project")


@pytest.mark.parametrize(
    ("field", "key", "message"),
    [
        ({"a": "x", "b": "y", "transform": "rot13"}, "transform", "unknown transform"),
        ({"a": "x", "b": "y", "transform": "lower"}, "transform", "isn't reversible"),
        ({"a": "x", "b": "y", "values": {"a": "Z", "b": "Z"}}, "values", "one-to-one"),
        ({"a": "x", "b": "y", "values": {"a": "Z"}, "else": "Q"}, "else", "can't round-trip"),
        ({"a": "x", "b": "y", "lookup": "users"}, "lookup", "`lookups`"),
        ({"a": "1bad", "b": "y"}, "a", "field path"),
        ({"a": "x", "b": "y", "direction": "sideways"}, "direction", "a_to_b, b_to_a or both"),
        ({"a": "x", "b": "y", "colour": "red"}, "colour", "unknown key"),
    ],
)
def test_field_rules(field: dict[str, Any], key: str, message: str) -> None:
    found = issues({"fields": [field]})
    assert message in found[("mapping", "fields", 0, key)]


def test_one_way_fields_may_use_lossy_transforms() -> None:
    parse_mapping(
        {"fields": [{"a": "x", "b": "y", "transform": "lower", "direction": "a_to_b"}]},
        Direction.BOTH,
    )
    parse_mapping({"fields": [{"a": "x", "b": "y", "transform": "lower"}]}, Direction.A_TO_B)


def test_field_direction_must_agree_with_the_pair() -> None:
    found = issues({"fields": [{"a": "x", "b": "y", "direction": "b_to_a"}]}, Direction.A_TO_B)
    assert "contradicts" in found[("mapping", "fields", 0, "direction")]


def test_two_fields_cannot_write_the_same_destination() -> None:
    found = issues({"fields": [{"a": "x", "b": "y"}, {"a": "z", "b": "y"}]})
    assert "also written by field 0" in found[("mapping", "fields", 1, "b")]


def test_required_fields_must_be_mapped_or_defaulted() -> None:
    found = issues({"fields": [{"a": "x", "b": "y"}], "required": {"b": ["project"]}})
    assert "never mapped or defaulted" in found[("mapping", "required", "b")]


def test_every_issue_is_reported_at_once() -> None:
    found = issues(
        {
            "version": 2,
            "fields": [{"a": "x", "b": "y", "transform": "nope"}, {"a": "!", "b": "y"}],
            "extra": True,
        }
    )
    assert set(found) >= {
        ("mapping", "version"),
        ("mapping", "extra"),
        ("mapping", "fields", 0, "transform"),
        ("mapping", "fields", 1, "a"),
    }


@pytest.mark.parametrize("fields", [None, [], "title"])
def test_fields_must_be_a_non_empty_list(fields: Any) -> None:
    assert ("mapping", "fields") in issues({"fields": fields})


@pytest.mark.parametrize(
    ("field", "pair", "flow"),
    [
        (Direction.BOTH, Direction.BOTH, Direction.BOTH),
        (Direction.A_TO_B, Direction.BOTH, Direction.A_TO_B),
        (Direction.BOTH, Direction.B_TO_A, Direction.B_TO_A),
        (Direction.A_TO_B, Direction.B_TO_A, None),
    ],
)
def test_effective_direction(field: Direction, pair: Direction, flow: Direction | None) -> None:
    assert effective(field, pair) is flow


_paths = st.from_regex(r"\A[a-z][a-z0-9_]{0,8}\Z")


@given(
    st.lists(
        st.tuples(_paths, _paths),
        min_size=1,
        max_size=20,
        unique_by=(lambda t: t[0], lambda t: t[1]),
    )
)
def test_any_set_of_distinct_identity_fields_is_valid(pairs: list[tuple[str, str]]) -> None:
    raw: JSONObject = {"fields": [{"a": a, "b": b} for a, b in pairs]}
    spec = parse_mapping(raw, Direction.BOTH)
    assert len(spec.fields) == len(pairs)
