"""Domain errors. Contexts raise these; the HTTP edge maps them to RFC 9457 in one place."""

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Issue:
    """One problem inside a request, located by a path such as `("mapping", "fields", 2, "b")`."""

    location: tuple[str | int, ...]
    message: str


class SynitreeError(Exception):
    """Base class. `code` is a stable machine-readable identifier clients can switch on."""

    code = "internal"

    def __init__(self, detail: str, issues: Sequence[Issue] = ()) -> None:
        super().__init__(detail)
        self.detail = detail
        self.issues = tuple(issues)


class ValidationFailedError(SynitreeError):
    code = "validation_failed"


class NotFoundError(SynitreeError):
    code = "not_found"


class ConflictError(SynitreeError):
    code = "conflict"


class UnauthenticatedError(SynitreeError):
    code = "unauthenticated"


class ForbiddenError(SynitreeError):
    code = "forbidden"


class RateLimitedError(SynitreeError):
    code = "rate_limited"

    def __init__(self, detail: str, retry_after: int) -> None:
        super().__init__(detail)
        self.retry_after = retry_after


class UnavailableError(SynitreeError):
    code = "unavailable"


class PreconditionFailedError(SynitreeError):
    code = "precondition_failed"


class PreconditionRequiredError(SynitreeError):
    code = "precondition_required"
