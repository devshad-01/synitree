"""How a connector reports failure. Retry and breaker behaviour key off the exception class."""


class ConnectorError(Exception):
    """Base class. Anything a connector raises that isn't one of these is treated as retryable."""


class RetryableError(ConnectorError):
    """Timeouts, 5xx, connection resets: the same call may succeed later."""


class RateLimitedError(RetryableError):
    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PermanentError(ConnectorError):
    """Invalid data or an unsupported operation: retrying the same call can't help."""


class ConflictError(PermanentError):
    """`expected_version` no longer matches the record."""


class NotFoundError(PermanentError):
    pass


class AuthError(ConnectorError):
    """The system rejected the credentials. Needs a human, not a retry."""
