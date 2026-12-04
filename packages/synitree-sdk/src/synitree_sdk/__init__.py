"""Synitree connector SDK: the contract external-system adapters implement."""

from synitree_sdk.connector import Capabilities, Connector, ConnectorContext, ConnectorFactory
from synitree_sdk.errors import (
    AuthError,
    ConflictError,
    ConnectorError,
    NotFoundError,
    PermanentError,
    RateLimitedError,
    RetryableError,
)
from synitree_sdk.records import (
    ChangeQuery,
    EntitySchema,
    FieldSpec,
    FieldType,
    JSONValue,
    Record,
    WriteResult,
)

ENTRY_POINT_GROUP = "synitree.connectors"

__all__ = [
    "ENTRY_POINT_GROUP",
    "AuthError",
    "Capabilities",
    "ChangeQuery",
    "ConflictError",
    "Connector",
    "ConnectorContext",
    "ConnectorError",
    "ConnectorFactory",
    "EntitySchema",
    "FieldSpec",
    "FieldType",
    "JSONValue",
    "NotFoundError",
    "PermanentError",
    "RateLimitedError",
    "Record",
    "RetryableError",
    "WriteResult",
]
