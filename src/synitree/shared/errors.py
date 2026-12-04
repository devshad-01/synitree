"""Domain errors. Contexts raise these; the HTTP edge maps them to RFC 9457 in one place."""


class SynitreeError(Exception):
    """Base class. `code` is a stable machine-readable identifier clients can switch on."""

    code = "internal"

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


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


class UnavailableError(SynitreeError):
    code = "unavailable"


class PreconditionFailedError(SynitreeError):
    code = "precondition_failed"


class PreconditionRequiredError(SynitreeError):
    code = "precondition_required"
