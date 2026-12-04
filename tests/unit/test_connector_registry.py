from importlib.metadata import EntryPoint
from typing import ClassVar

import pytest

from synitree.connectors.fake import SYSTEMS, FakeConnector, FakeSystem
from synitree.platform.connectors import ConnectorLoadError, ConnectorRegistry
from synitree_sdk import ConnectorContext

GROUP = "synitree.connectors"


class WrongName(FakeConnector):
    name: ClassVar[str] = "something-else"


class Incomplete:
    name: ClassVar[str] = "incomplete"

    def capabilities(self) -> None: ...


NOT_A_CLASS = object()


def ep(name: str, target: str) -> EntryPoint:
    return EntryPoint(name=name, value=f"tests.unit.test_connector_registry:{target}", group=GROUP)


def test_the_fake_is_installed_but_hidden_by_default() -> None:
    assert "fake" not in ConnectorRegistry.discover().names()
    assert "fake" in ConnectorRegistry.discover(include_test_only=True).names()


def test_registry_builds_connectors_from_a_context() -> None:
    SYSTEMS["registry"] = FakeSystem()
    try:
        registry = ConnectorRegistry.discover(include_test_only=True)
        connector = registry.create(
            "fake", ConnectorContext("fake://r", {"system": "registry"}, {})
        )
        assert connector.capabilities().entities == {"item"}
    finally:
        SYSTEMS.pop("registry")


@pytest.mark.parametrize(
    ("entry_point", "message"),
    [
        (ep("not-a-class", "NOT_A_CLASS"), "must name a class"),
        (ep("wrong", "WrongName"), "must declare name"),
        (ep("incomplete", "Incomplete"), "missing schema, changes"),
    ],
)
def test_broken_connectors_fail_loudly_at_start_up(entry_point: EntryPoint, message: str) -> None:
    with pytest.raises(ConnectorLoadError, match=message):
        ConnectorRegistry.from_entry_points([entry_point])


def test_unknown_names_are_refused() -> None:
    registry = ConnectorRegistry({})
    assert not registry.has("gitea")
    with pytest.raises(ConnectorLoadError, match="no connector named"):
        registry.create("gitea", ConnectorContext("https://x", {}, {}))
