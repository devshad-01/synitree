"""Token-bucket rate limits per API key and per tenant.

Buckets live in this process's memory, so with N replicas a client can get up to N times the quota.
That's deliberate: a shared limiter would cost a database or cache round trip on every request.
"""

import math
import re
from collections import OrderedDict
from dataclasses import dataclass

from synitree.shared.auth import Principal
from synitree.shared.clock import Clock
from synitree.shared.errors import RateLimitedError

MAX_BUCKETS = 100_000

_QUOTA = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*s?\s*$")


@dataclass(frozen=True, slots=True)
class Quota:
    """`limit` requests per `window` seconds, refilled continuously; a full bucket is a burst."""

    limit: int
    window: int

    def __post_init__(self) -> None:
        if self.limit < 1 or self.window < 1:
            raise ValueError("a quota needs a positive limit and window")

    @classmethod
    def parse(cls, value: str) -> Quota:
        match = _QUOTA.fullmatch(value)
        if match is None:
            raise ValueError(f"expected <requests>/<seconds>, e.g. 600/60, got {value!r}")
        return cls(int(match.group(1)), int(match.group(2)))

    @property
    def per_second(self) -> float:
        return self.limit / self.window


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated: float


@dataclass(frozen=True, slots=True)
class Decision:
    policy: str
    quota: Quota
    allowed: bool
    remaining: int
    reset: int

    def headers(self) -> dict[str, str]:
        """IETF draft-ietf-httpapi-ratelimit-headers structured fields."""
        return {
            "RateLimit-Policy": f'"{self.policy}";q={self.quota.limit};w={self.quota.window}',
            "RateLimit": f'"{self.policy}";r={self.remaining};t={self.reset}',
        }


class TokenBuckets:
    """One quota applied per key. Least recently used buckets are dropped beyond `max_buckets`."""

    def __init__(
        self, policy: str, quota: Quota, clock: Clock, max_buckets: int = MAX_BUCKETS
    ) -> None:
        self.policy = policy
        self.quota = quota
        self._clock = clock
        self._max = max_buckets
        self._buckets: OrderedDict[str, _Bucket] = OrderedDict()

    def take(self, key: str) -> Decision:
        now = self._clock.monotonic()
        bucket = self._buckets.pop(key, None) or _Bucket(float(self.quota.limit), now)
        elapsed = max(0.0, now - bucket.updated)
        bucket.tokens = min(
            float(self.quota.limit), bucket.tokens + elapsed * self.quota.per_second
        )
        bucket.updated = now
        allowed = bucket.tokens >= 1
        if allowed:
            bucket.tokens -= 1
        self._buckets[key] = bucket
        if len(self._buckets) > self._max:
            self._buckets.popitem(last=False)
        missing = self.quota.limit - bucket.tokens
        return Decision(
            policy=self.policy,
            quota=self.quota,
            allowed=allowed,
            remaining=math.floor(bucket.tokens),
            # Seconds until the bucket is full again, or until one token exists if it's empty.
            reset=math.ceil(
                (1 - bucket.tokens if not allowed else missing) / self.quota.per_second
            ),
        )


class RateLimiter:
    """Charges each request to its API key and its tenant, and reports the tighter of the two."""

    def __init__(self, per_key: TokenBuckets | None, per_tenant: TokenBuckets | None) -> None:
        self._per_key = per_key
        self._per_tenant = per_tenant

    def check(self, principal: Principal) -> Decision | None:
        decisions = []
        if self._per_key is not None:
            decisions.append(self._per_key.take(str(principal.api_key_id)))
        if self._per_tenant is not None:
            decisions.append(self._per_tenant.take(str(principal.tenant_id)))
        if not decisions:
            return None
        denied = [d for d in decisions if not d.allowed]
        if denied:
            worst = max(denied, key=lambda d: d.reset)
            raise RateLimitedError(
                f"rate limit {worst.policy!r} exceeded", retry_after=max(1, worst.reset)
            )
        return min(decisions, key=lambda d: d.remaining)
