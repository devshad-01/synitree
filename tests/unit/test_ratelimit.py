import datetime as dt
import uuid

import pytest

from synitree.platform.http.ratelimit import Quota, RateLimiter, TokenBuckets
from synitree.shared.auth import Principal
from synitree.shared.clock import FakeClock
from synitree.shared.errors import RateLimitedError
from synitree.shared.ids import TenantId

TENANT = TenantId(uuid.uuid4())


def principal(tenant: TenantId = TENANT) -> Principal:
    return Principal(tenant_id=tenant, api_key_id=uuid.uuid4())


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.mark.parametrize(("raw", "quota"), [("600/60", Quota(600, 60)), (" 5 / 1s ", Quota(5, 1))])
def test_quota_parsing(raw: str, quota: Quota) -> None:
    assert Quota.parse(raw) == quota


@pytest.mark.parametrize("raw", ["600", "0/60", "10/0", "ten/60", "-1/60"])
def test_bad_quotas_are_rejected(raw: str) -> None:
    with pytest.raises(ValueError, match=r"<requests>/<seconds>|positive"):
        Quota.parse(raw)


def test_a_full_bucket_allows_a_burst_then_refuses(clock: FakeClock) -> None:
    buckets = TokenBuckets("key", Quota(3, 3), clock)
    assert [buckets.take("k").allowed for _ in range(4)] == [True, True, True, False]


def test_tokens_refill_continuously(clock: FakeClock) -> None:
    buckets = TokenBuckets("key", Quota(2, 2), clock)
    buckets.take("k")
    buckets.take("k")
    assert not buckets.take("k").allowed
    clock.advance(dt.timedelta(seconds=1))
    assert buckets.take("k").allowed
    assert not buckets.take("k").allowed


def test_refill_never_exceeds_the_burst(clock: FakeClock) -> None:
    buckets = TokenBuckets("key", Quota(2, 2), clock)
    clock.advance(dt.timedelta(hours=1))
    assert [buckets.take("k").allowed for _ in range(3)] == [True, True, False]


def test_keys_are_independent(clock: FakeClock) -> None:
    buckets = TokenBuckets("key", Quota(1, 60), clock)
    assert buckets.take("a").allowed
    assert buckets.take("b").allowed
    assert not buckets.take("a").allowed


def test_least_recently_used_buckets_are_evicted(clock: FakeClock) -> None:
    buckets = TokenBuckets("key", Quota(1, 60), clock, max_buckets=2)
    buckets.take("a")
    buckets.take("b")
    buckets.take("c")
    assert buckets.take("a").allowed, "a was evicted and starts full again"


def test_headers_follow_the_ietf_draft(clock: FakeClock) -> None:
    decision = TokenBuckets("key", Quota(10, 60), clock).take("k")
    assert decision.headers() == {
        "RateLimit-Policy": '"key";q=10;w=60',
        "RateLimit": '"key";r=9;t=6',
    }


def test_limiter_reports_the_tighter_policy(clock: FakeClock) -> None:
    limiter = RateLimiter(
        TokenBuckets("key", Quota(100, 60), clock), TokenBuckets("tenant", Quota(5, 60), clock)
    )
    decision = limiter.check(principal())
    assert decision is not None
    assert decision.policy == "tenant"
    assert decision.remaining == 4


def test_a_tenant_limit_spans_all_its_keys(clock: FakeClock) -> None:
    limiter = RateLimiter(None, TokenBuckets("tenant", Quota(2, 60), clock))
    limiter.check(principal())
    limiter.check(principal())
    with pytest.raises(RateLimitedError) as exc:
        limiter.check(principal())
    assert exc.value.retry_after == 30
    assert "tenant" in exc.value.detail


def test_no_policies_means_no_limit(clock: FakeClock) -> None:
    assert RateLimiter(None, None).check(principal()) is None
