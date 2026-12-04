"""API keys: `stk_<prefix>_<secret>` bearer tokens. Only a SHA-256 of the whole token is stored."""

import datetime as dt
import hashlib
import hmac
import re
import secrets
import uuid
from dataclasses import dataclass, field

from synitree.shared.errors import UnauthenticatedError, ValidationFailedError
from synitree.shared.ids import TenantId

TOKEN_SCHEME = "stk"  # noqa: S105 - a token prefix, not a secret
PREFIX_HEX_CHARS = 12
SECRET_BYTES = 32
NAME_MAX = 100
LAST_USED_RESOLUTION = dt.timedelta(minutes=1)

_TOKEN = re.compile(rf"^{TOKEN_SCHEME}_([0-9a-f]{{{PREFIX_HEX_CHARS}}})_([A-Za-z0-9_-]{{43}})$")


@dataclass(frozen=True, slots=True)
class ApiKey:
    id: uuid.UUID
    tenant_id: TenantId
    name: str
    prefix: str
    secret_hash: bytes = field(repr=False)
    created_at: dt.datetime
    last_used_at: dt.datetime | None = None
    revoked_at: dt.datetime | None = None

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None

    def matches(self, token: str) -> bool:
        return hmac.compare_digest(self.secret_hash, hash_token(token))

    def needs_touch(self, now: dt.datetime) -> bool:
        return self.last_used_at is None or now - self.last_used_at >= LAST_USED_RESOLUTION


@dataclass(frozen=True, slots=True)
class IssuedKey:
    """A newly created key and its token. The token exists only here and in the API response."""

    key: ApiKey
    token: str = field(repr=False)


def validate_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= NAME_MAX:
        raise ValidationFailedError(f"key name must be 1-{NAME_MAX} characters")
    return name


def issue(tenant_id: TenantId, name: str, now: dt.datetime) -> IssuedKey:
    prefix = secrets.token_hex(PREFIX_HEX_CHARS // 2)
    token = f"{TOKEN_SCHEME}_{prefix}_{secrets.token_urlsafe(SECRET_BYTES)}"
    key = ApiKey(
        id=uuid.uuid7(),
        tenant_id=tenant_id,
        name=validate_name(name),
        prefix=prefix,
        secret_hash=hash_token(token),
        created_at=now,
    )
    return IssuedKey(key, token)


def prefix_of(token: str) -> str:
    """The lookup prefix, or `UnauthenticatedError` for anything that isn't shaped like a key."""
    match = _TOKEN.fullmatch(token)
    if match is None:
        raise UnauthenticatedError("invalid credentials")
    return match.group(1)


def hash_token(token: str) -> bytes:
    # Tokens carry 256 bits of entropy, so a fast hash is enough; a slow KDF would add nothing.
    return hashlib.sha256(token.encode()).digest()
