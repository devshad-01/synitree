import datetime as dt
import math

import pytest
from hypothesis import given
from hypothesis import strategies as st

from synitree.dataplane.mapping.canonical import canonical_json, content_hash
from synitree.dataplane.mapping.transforms import TransformError, names, resolve
from synitree.shared.json import JSONValue
from synitree.shared.mapping import TRANSFORMS, is_reversible

_text = st.text(max_size=30)
_item = st.text(alphabet=st.characters(blacklist_characters=","), min_size=1, max_size=10)
_json = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=10),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=5), inner, max_size=3)
    ),
    max_leaves=10,
)


def test_executor_implements_exactly_what_the_validator_accepts() -> None:
    assert names() == set(TRANSFORMS)
    for name in TRANSFORMS:
        assert resolve(name).reversible is is_reversible(name), name


def round_trips(name: str, value: JSONValue) -> None:
    transform = resolve(name)
    assert transform.backward(transform.forward(value)) == value


@given(_json)
def test_identity(value: JSONValue) -> None:
    round_trips("identity", value)


@given(_text)
def test_string(value: str) -> None:
    round_trips("string", value)


@given(st.integers())
def test_int(value: int) -> None:
    round_trips("int", value)


@given(st.floats(allow_nan=False, allow_infinity=False))
def test_float(value: float) -> None:
    round_trips("float", value)


@given(st.booleans())
def test_bool(value: bool) -> None:
    round_trips("bool", value)


@given(st.dates())
def test_date(value: dt.date) -> None:
    round_trips("date", value.isoformat())


@given(st.datetimes(timezones=st.timezones()))
def test_datetime_utc_round_trips_once_normalised(value: dt.datetime) -> None:
    canonical = resolve("datetime_utc").forward(value.isoformat())
    assert isinstance(canonical, str)
    assert canonical.endswith("Z")
    round_trips("datetime_utc", canonical)


@given(st.lists(_text, max_size=5))
def test_list_of_names(names_: list[str]) -> None:
    objects: list[JSONValue] = [{"name": n} for n in names_]
    round_trips("list_of_names", objects)


@given(st.lists(_item, max_size=5))
def test_join(items: list[str]) -> None:
    round_trips("join:,", list(items))


@given(st.lists(_item, max_size=5))
def test_split(items: list[str]) -> None:
    round_trips("split:,", ",".join(items))


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("string", 3, "3"),
        ("string", True, "true"),
        ("int", "42", 42),
        ("int", 7.0, 7),
        ("float", "2.5", 2.5),
        ("bool", " TRUE ", True),
        ("date", "2026-12-04T10:00:00Z", "2026-12-04"),
        ("datetime_utc", "2026-12-04T12:00:00+02:00", "2026-12-04T10:00:00Z"),
        ("trim", "  hi  ", "hi"),
        ("lower", "HeLLo", "hello"),
        ("markdown_to_text", "# Title\n**bold** and [link](http://x)", "Title\nbold and link"),
        ("list_of_names", [{"name": "bug"}, {"name": "ui"}], ["bug", "ui"]),
        ("join:|", ["a", "b"], "a|b"),
        ("split:|", "a|b", ["a", "b"]),
        ("int", None, None),
    ],
)
def test_forward_examples(name: str, value: JSONValue, expected: JSONValue) -> None:
    assert resolve(name).forward(value) == expected


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("int", "4.2"),
        ("int", True),
        ("float", "abc"),
        ("bool", "yes"),
        ("date", "not a date"),
        ("datetime_utc", "2026-12-04T10:00:00"),
        ("list_of_names", ["no-object"]),
        ("join:,", ["a,b"]),
        ("join:,", [""]),
        ("string", {"nested": 1}),
    ],
)
def test_bad_values_raise_transform_errors(name: str, value: JSONValue) -> None:
    with pytest.raises(TransformError):
        resolve(name).forward(value)


def test_unknown_transform() -> None:
    with pytest.raises(TransformError, match="unknown transform"):
        resolve("rot13")


@given(st.dictionaries(st.text(max_size=8), _json, max_size=6))
def test_canonical_json_ignores_key_order(value: dict[str, JSONValue]) -> None:
    reordered = dict(reversed(list(value.items())))
    assert canonical_json(value) == canonical_json(reordered)
    assert content_hash(value) == content_hash(reordered)


def test_equal_numbers_hash_equally() -> None:
    assert content_hash({"n": 1.0, "xs": [2.0]}) == content_hash({"n": 1, "xs": [2]})
    assert content_hash({"n": 1.5}) != content_hash({"n": 1})


def test_canonical_json_is_compact_utf8() -> None:
    assert canonical_json({"b": "é", "a": [1, None]}) == '{"a":[1,null],"b":"é"}'.encode()


@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_non_finite_numbers_have_no_canonical_form(bad: float) -> None:
    with pytest.raises(ValueError, match="canonical"):
        canonical_json({"x": bad})
