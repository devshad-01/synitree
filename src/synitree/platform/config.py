"""Process configuration, read once from `SYNITREE_*` environment variables, validated at start."""

import base64
import binascii
import ipaddress
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, override

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from synitree.platform.http.ratelimit import Quota

ENCRYPTION_KEY_BYTES = 32
MAX_PORT = 65535
OPERATOR_TOKEN_MIN = 32


class ConfigError(Exception):
    pass


class LogFormat(StrEnum):
    JSON = "json"
    CONSOLE = "console"


@dataclass(frozen=True, slots=True)
class ListenAddress:
    host: str
    port: int

    @classmethod
    def parse(cls, value: str) -> ListenAddress:
        host, sep, port = value.rpartition(":")
        if not sep or not host or not port.isdigit() or not 0 < int(port) <= MAX_PORT:
            raise ValueError(f"expected host:port, got {value!r}")
        return cls(host.strip("[]"), int(port))

    @override
    def __str__(self) -> str:
        return f"{self.host}:{self.port}"


@dataclass(frozen=True, slots=True, repr=False)
class EncryptionKey:
    key_id: str
    material: bytes

    @override
    def __repr__(self) -> str:
        return f"EncryptionKey(key_id={self.key_id!r}, material=<redacted>)"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SYNITREE_", frozen=True, extra="ignore")

    database_url: SecretStr | None = None
    system_database_url: SecretStr | None = None
    migrate_database_url: SecretStr | None = None

    # Lets an operator create tenants. Unset disables POST /v1/tenants.
    operator_token: SecretStr | None = None

    http_addr: Annotated[ListenAddress, NoDecode] = ListenAddress("127.0.0.1", 8080)
    admin_addr: Annotated[ListenAddress, NoDecode] = ListenAddress("127.0.0.1", 9090)

    log_level: Literal["debug", "info", "warning", "error"] = "info"
    log_format: LogFormat = LogFormat.JSON

    # `<requests>/<seconds>`, e.g. 600/60. Empty disables that limit.
    rate_limit_per_key: Annotated[Quota | None, NoDecode] = Quota(600, 60)
    rate_limit_per_tenant: Annotated[Quota | None, NoDecode] = Quota(1200, 60)

    shutdown_timeout: float = Field(default=15.0, gt=0, le=300)
    max_body_bytes: int = Field(default=1 << 20, gt=0)
    db_pool_max_size: int = Field(default=10, ge=1, le=200)

    # Operator-only exceptions to the egress deny list, for self-hosted systems on private networks.
    egress_allowed_networks: Annotated[
        tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...], NoDecode
    ] = ()

    # First key encrypts; the rest only decrypt, which is how rotation works.
    encryption_keys: Annotated[tuple[EncryptionKey, ...], NoDecode] = ()

    @field_validator("http_addr", "admin_addr", mode="before")
    @classmethod
    def _parse_addr(cls, value: object) -> object:
        return ListenAddress.parse(value) if isinstance(value, str) else value

    @field_validator("database_url", "system_database_url", "migrate_database_url")
    @classmethod
    def _check_dsn(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None:
            PostgresDsn(value.get_secret_value())
        return value

    @field_validator("egress_allowed_networks", mode="before")
    @classmethod
    def _parse_networks(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        try:
            return tuple(
                ipaddress.ip_network(part.strip()) for part in value.split(",") if part.strip()
            )
        except ValueError as exc:
            raise ValueError(f"invalid network in egress allow list: {exc}") from exc

    @field_validator("rate_limit_per_key", "rate_limit_per_tenant", mode="before")
    @classmethod
    def _parse_quota(cls, value: object) -> object:
        if isinstance(value, str):
            return Quota.parse(value) if value.strip() else None
        return value

    @field_validator("operator_token")
    @classmethod
    def _check_operator_token(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < OPERATOR_TOKEN_MIN:
            raise ValueError(f"operator token must be at least {OPERATOR_TOKEN_MIN} characters")
        return value

    @field_validator("encryption_keys", mode="before")
    @classmethod
    def _parse_keys(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        keys: list[EncryptionKey] = []
        for entry in filter(None, (part.strip() for part in value.split(","))):
            key_id, sep, encoded = entry.partition(":")
            if not sep or not key_id:
                raise ValueError("each encryption key must be <id>:<base64 key>")
            try:
                material = base64.b64decode(encoded, validate=True)
            except binascii.Error as exc:
                raise ValueError(f"encryption key {key_id!r} is not valid base64") from exc
            if len(material) != ENCRYPTION_KEY_BYTES:
                raise ValueError(f"encryption key {key_id!r} must be {ENCRYPTION_KEY_BYTES} bytes")
            keys.append(EncryptionKey(key_id, material))
        if len({k.key_id for k in keys}) != len(keys):
            raise ValueError("encryption key ids must be unique")
        return tuple(keys)

    def require(self, *names: str) -> None:
        """Fail fast when a role starts without settings it needs."""
        missing = [name for name in names if getattr(self, name) in (None, ())]
        if missing:
            env = ", ".join(f"SYNITREE_{name.upper()}" for name in missing)
            raise ConfigError(f"missing required configuration: {env}")


def secret(value: SecretStr | None) -> str:
    if value is None:
        raise ConfigError("required secret is not configured")
    return value.get_secret_value()
