import ipaddress

import pytest

from synitree.platform.egress.policy import EgressPolicy, IPAddress, Resolver
from synitree.shared.errors import ValidationFailedError

PUBLIC_V4 = "93.184.216.34"
PUBLIC_V6 = "2606:4700:4700::1111"


def fixed(*addresses: str) -> Resolver:
    async def resolver(host: str, port: int) -> list[IPAddress]:
        return [ipaddress.ip_address(a) for a in addresses]

    return resolver


@pytest.mark.parametrize(
    ("address", "reason"),
    [
        ("127.0.0.1", "loopback"),
        ("10.1.2.3", "private"),
        ("172.16.0.1", "private"),
        ("192.168.1.1", "private"),
        ("169.254.169.254", "link_local"),
        ("100.64.0.1", "cgnat"),
        ("0.0.0.0", "unspecified"),  # noqa: S104 - a test vector
        ("224.0.0.1", "multicast"),
        ("::1", "loopback"),
        ("::ffff:127.0.0.1", "loopback"),
        ("::ffff:169.254.169.254", "link_local"),
        ("fd00:ec2::254", "unique_local"),
        ("fe80::1", "link_local"),
        ("2002:7f00:1::", "6to4"),
        ("2001:0:4136:e378::1", "teredo"),
        (PUBLIC_V4, None),
        (PUBLIC_V6, None),
    ],
)
def test_denial_reasons(address: str, reason: str | None) -> None:
    assert EgressPolicy().denial_reason(ipaddress.ip_address(address)) == reason


def test_operator_allow_list_overrides_the_deny_list() -> None:
    policy = EgressPolicy([ipaddress.ip_network("10.0.0.0/24")])
    assert policy.denial_reason(ipaddress.ip_address("10.0.0.5")) is None
    assert policy.denial_reason(ipaddress.ip_address("10.0.1.5")) == "private"


async def test_public_https_url_passes() -> None:
    await EgressPolicy(resolver=fixed(PUBLIC_V4, PUBLIC_V6)).check_url("https://git.example.com")


@pytest.mark.parametrize(
    ("url", "addresses", "message"),
    [
        ("https://internal.example.com", ("10.0.0.7",), "blocked address"),
        ("https://mixed.example.com", (PUBLIC_V4, "127.0.0.1"), "blocked address"),
        ("https://nowhere.example.com", (), "does not resolve"),
        ("http://plain.example.com", (PUBLIC_V4,), "must use https"),
        ("ftp://files.example.com", (PUBLIC_V4,), "http or https"),
        ("https://user:pw@example.com", (PUBLIC_V4,), "credentials"),
        ("https://example.com:99999", (PUBLIC_V4,), "invalid port"),
        ("not a url", (PUBLIC_V4,), "http or https"),
    ],
)
async def test_unsafe_urls_are_refused(url: str, addresses: tuple[str, ...], message: str) -> None:
    with pytest.raises(ValidationFailedError, match=message):
        await EgressPolicy(resolver=fixed(*addresses)).check_url(url)


async def test_plain_http_is_allowed_only_inside_the_allow_list() -> None:
    policy = EgressPolicy([ipaddress.ip_network("10.0.0.0/8")], resolver=fixed("10.0.0.7"))
    await policy.check_url("http://gitea.internal:3000")


@pytest.mark.parametrize(
    "url",
    ["https://2130706433/", "https://0x7f.1/", "https://[::ffff:127.0.0.1]/", "https://127.1/"],
)
async def test_numeric_encodings_resolve_to_what_they_really_are(url: str) -> None:
    with pytest.raises(ValidationFailedError, match="blocked address"):
        await EgressPolicy().check_url(url)
