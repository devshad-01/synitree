"""Bearer authentication. Contexts get these dependencies from the composition root."""

import hashlib
import hmac
from collections.abc import Awaitable, Callable
from typing import Annotated

import structlog
from fastapi import Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from synitree.platform.http.ratelimit import RateLimiter
from synitree.shared.auth import Principal
from synitree.shared.errors import ForbiddenError, UnauthenticatedError

Authenticate = Callable[[str], Awaitable[Principal]]
PrincipalDependency = Callable[..., Awaitable[Principal]]
OperatorDependency = Callable[..., Awaitable[None]]

_api_key = HTTPBearer(scheme_name="ApiKey", description="`stk_<prefix>_<secret>`", auto_error=False)
_operator = HTTPBearer(
    scheme_name="OperatorToken", description="`SYNITREE_OPERATOR_TOKEN`", auto_error=False
)

Credentials = HTTPAuthorizationCredentials | None


def principal_dependency(
    authenticate: Authenticate, limiter: RateLimiter | None = None
) -> PrincipalDependency:
    async def principal(
        credentials: Annotated[Credentials, Depends(_api_key)], response: Response
    ) -> Principal:
        if credentials is None:
            raise UnauthenticatedError("missing credentials")
        found = await authenticate(credentials.credentials)
        structlog.contextvars.bind_contextvars(tenant_id=str(found.tenant_id))
        decision = limiter.check(found) if limiter else None
        if decision is not None:
            response.headers.update(decision.headers())
        return found

    return principal


def operator_dependency(token: str | None) -> OperatorDependency:
    expected = hashlib.sha256(token.encode()).digest() if token else None

    async def operator(credentials: Annotated[Credentials, Depends(_operator)]) -> None:
        if expected is None:
            raise ForbiddenError("operator access is disabled")
        if credentials is None:
            raise UnauthenticatedError("missing credentials")
        given = hashlib.sha256(credentials.credentials.encode()).digest()
        if not hmac.compare_digest(given, expected):
            raise UnauthenticatedError("invalid credentials")

    return operator
