import pytest
from hypothesis import given
from hypothesis import strategies as st

from synitree.dataplane.mapping.engine import Side, from_canonical, to_canonical
from synitree.dataplane.mapping.transforms import TransformError
from synitree.shared.json import JSONObject
from synitree.shared.mapping import Direction, MappingSpec, parse_mapping

ISSUE_TO_STORY: JSONObject = {
    "fields": [
        {"a": "title", "b": "subject"},
        {"a": "body", "b": "description", "transform": "markdown_to_text", "direction": "a_to_b"},
        {"a": "state", "b": "status", "values": {"open": "New", "closed": "Done"}},
        {"a": "labels", "b": "tags", "transform": "list_of_names"},
        {"a": "assignee", "b": "assigned_to", "lookup": "users"},
        {"a": "milestone.title", "b": "sprint"},
    ],
    "lookups": {"users": {"by": "email"}},
    "defaults": {"b": {"project": 42}},
    "required": {"b": ["subject", "project"]},
}
USERS = {"users": {"ann@acme.test": 7, "bo@acme.test": 9}}
GITEA_ISSUE: JSONObject = {
    "title": "Crash on save",
    "body": "Steps:\n**click** save",
    "state": "open",
    "labels": [{"name": "bug"}],
    "assignee": "ann@acme.test",
    "milestone": {"title": "Sprint 3"},
    "html_url": "https://gitea.example.com/acme/app/issues/1",
}


def spec(direction: Direction = Direction.BOTH) -> MappingSpec:
    return parse_mapping(ISSUE_TO_STORY, direction)


def test_a_record_becomes_the_destination_shape() -> None:
    canonical = to_canonical(Side.A, GITEA_ISSUE, spec(), Direction.BOTH, USERS)
    written = from_canonical(
        Side.B, canonical, spec(), Direction.BOTH, creating=True, lookups=USERS
    )
    assert written == {
        "project": 42,
        "subject": "Crash on save",
        "description": "Steps:\nclick save",
        "status": "New",
        "tags": ["bug"],
        "assigned_to": 7,
        "sprint": "Sprint 3",
    }


def test_reading_b_back_restores_every_two_way_field() -> None:
    canonical = to_canonical(Side.A, GITEA_ISSUE, spec(), Direction.BOTH, USERS)
    story = from_canonical(Side.B, canonical, spec(), Direction.BOTH, creating=True, lookups=USERS)
    back = to_canonical(Side.B, story, spec(), Direction.BOTH, USERS)
    one_way = {"body"}
    assert back == {k: v for k, v in canonical.items() if k not in one_way}


def test_writing_a_reconstructs_nested_paths() -> None:
    canonical = {"title": "t", "milestone.title": "Sprint 4"}
    written = from_canonical(Side.A, canonical, spec(), Direction.BOTH, creating=False)
    assert written == {"title": "t", "milestone": {"title": "Sprint 4"}}


def test_unmapped_source_fields_are_ignored() -> None:
    canonical = to_canonical(Side.A, GITEA_ISSUE, spec(), Direction.BOTH, USERS)
    assert "html_url" not in canonical


def test_absent_and_null_are_different() -> None:
    canonical = to_canonical(Side.A, {"title": None}, spec(), Direction.BOTH)
    assert canonical == {"title": None}


def test_one_way_pairs_read_nothing_from_the_destination() -> None:
    one_way = spec(Direction.A_TO_B)
    assert to_canonical(Side.B, {"subject": "x"}, one_way, Direction.A_TO_B) == {}


def test_defaults_apply_only_on_create() -> None:
    canonical = {"title": "t"}
    created = from_canonical(Side.B, canonical, spec(), Direction.BOTH, creating=True)
    updated = from_canonical(Side.B, canonical, spec(), Direction.BOTH, creating=False)
    assert created["project"] == 42
    assert "project" not in updated


def test_required_fields_are_enforced_on_create() -> None:
    with pytest.raises(TransformError, match="required b fields are missing: subject"):
        from_canonical(Side.B, {"state": "open"}, spec(), Direction.BOTH, creating=True)


@pytest.mark.parametrize(
    ("record", "message"),
    [
        ({"state": "archived"}, "value table"),
        ({"assignee": "stranger@acme.test"}, "isn't in lookup"),
        ({"labels": "bug"}, "list of objects"),
    ],
)
def test_unmappable_values_name_the_field(record: JSONObject, message: str) -> None:
    canonical = to_canonical(Side.A, record, spec(), Direction.BOTH, USERS)
    with pytest.raises(TransformError, match=message):
        from_canonical(Side.B, canonical, spec(), Direction.BOTH, creating=False, lookups=USERS)


def test_value_table_fallback_on_one_way_fields() -> None:
    mapping = parse_mapping(
        {"fields": [{"a": "state", "b": "status", "values": {"open": "New"}, "else": "Other"}]},
        Direction.A_TO_B,
    )
    written = from_canonical(Side.B, {"state": "weird"}, mapping, Direction.A_TO_B, creating=False)
    assert written == {"status": "Other"}


def test_unresolved_lookups_fail_loudly() -> None:
    canonical = {"assignee": "ann@acme.test"}
    with pytest.raises(TransformError, match="wasn't resolved"):
        from_canonical(Side.B, canonical, spec(), Direction.BOTH, creating=False)


_name = st.from_regex(r"\A[a-z][a-z0-9_]{0,6}\Z")
_scalar = st.none() | st.booleans() | st.integers() | st.text(max_size=10)


@given(
    st.dictionaries(_name, st.tuples(_name, _scalar), min_size=1, max_size=8).filter(
        lambda d: len({b for b, _ in d.values()}) == len(d)
    )
)
def test_any_identity_mapping_round_trips(fields: dict[str, tuple[str, object]]) -> None:
    raw: JSONObject = {"fields": [{"a": a, "b": b} for a, (b, _) in fields.items()]}
    mapping = parse_mapping(raw, Direction.BOTH)
    record: JSONObject = {a: value for a, (_, value) in fields.items()}  # type: ignore[misc]
    canonical = to_canonical(Side.A, record, mapping, Direction.BOTH)
    written = from_canonical(Side.B, canonical, mapping, Direction.BOTH, creating=False)
    assert to_canonical(Side.B, written, mapping, Direction.BOTH) == canonical
