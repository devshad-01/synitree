"""Connector discovery through the `synitree.connectors` entry-point group (ADR-0013)."""

from collections.abc import Iterable, Mapping
from importlib.metadata import EntryPoint, entry_points

from synitree_sdk import ENTRY_POINT_GROUP, Connector, ConnectorContext

TEST_ONLY = frozenset({"fake"})
_METHODS = ("capabilities", "schema", "changes", "get", "find_by_sync_key", "upsert", "delete")


class ConnectorLoadError(Exception):
    pass


class ConnectorRegistry:
    def __init__(self, connectors: Mapping[str, type[Connector]]) -> None:
        self._connectors = dict(connectors)

    @classmethod
    def discover(cls, *, include_test_only: bool = False) -> ConnectorRegistry:
        found = entry_points(group=ENTRY_POINT_GROUP)
        return cls.from_entry_points(found, include_test_only=include_test_only)

    @classmethod
    def from_entry_points(
        cls, found: Iterable[EntryPoint], *, include_test_only: bool = False
    ) -> ConnectorRegistry:
        connectors: dict[str, type[Connector]] = {}
        for entry_point in found:
            if entry_point.name in TEST_ONLY and not include_test_only:
                continue
            connectors[entry_point.name] = _validated(entry_point.name, entry_point.load())
        return cls(connectors)

    def names(self) -> frozenset[str]:
        return frozenset(self._connectors)

    def has(self, name: str) -> bool:
        return name in self._connectors

    def create(self, name: str, context: ConnectorContext) -> Connector:
        try:
            factory = self._connectors[name]
        except KeyError:
            raise ConnectorLoadError(f"no connector named {name!r}") from None
        return factory(context)  # type: ignore[call-arg]


def _validated(name: str, loaded: object) -> type[Connector]:
    if not isinstance(loaded, type):
        raise ConnectorLoadError(f"entry point {name!r} must name a class")
    if getattr(loaded, "name", None) != name:
        raise ConnectorLoadError(f"connector class for {name!r} must declare name = {name!r}")
    missing = [m for m in _METHODS if not callable(getattr(loaded, m, None))]
    if missing:
        raise ConnectorLoadError(f"connector {name!r} is missing {', '.join(missing)}")
    return loaded
