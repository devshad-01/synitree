"""Which network addresses Synitree may contact on a tenant's behalf.

A URL is allowed only if **every** address its host resolves to is allowed, so a DNS name that
returns one public and one private address is refused. The pinned-IP transport that applies the same
check at request time, defeating DNS rebinding, builds on `check_address`.
"""

import asyncio
import ipaddress
import socket
from collections.abc import Awaitable, Callable, Sequence
from urllib.parse import urlsplit

from synitree.shared.errors import ValidationFailedError

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
Resolver = Callable[[str, int], Awaitable[list[IPAddress]]]

_DENIED: tuple[tuple[str, IPNetwork], ...] = tuple(
    (reason, ipaddress.ip_network(cidr))
    for reason, cidr in (
        ("unspecified", "0.0.0.0/8"),
        ("private", "10.0.0.0/8"),
        ("cgnat", "100.64.0.0/10"),
        ("loopback", "127.0.0.0/8"),
        ("link_local", "169.254.0.0/16"),
        ("private", "172.16.0.0/12"),
        ("reserved", "192.0.0.0/24"),
        ("documentation", "192.0.2.0/24"),
        ("private", "192.168.0.0/16"),
        ("benchmarking", "198.18.0.0/15"),
        ("documentation", "198.51.100.0/24"),
        ("documentation", "203.0.113.0/24"),
        ("multicast", "224.0.0.0/4"),
        ("reserved", "240.0.0.0/4"),
        ("unspecified", "::/128"),
        ("loopback", "::1/128"),
        ("nat64", "64:ff9b::/96"),
        ("teredo", "2001::/32"),
        ("6to4", "2002::/16"),
        ("documentation", "2001:db8::/32"),
        ("unique_local", "fc00::/7"),
        ("link_local", "fe80::/10"),
        ("multicast", "ff00::/8"),
    )
)

DEFAULT_PORTS = {"https": 443, "http": 80}


class EgressPolicy:
    def __init__(
        self, allowed_networks: Sequence[IPNetwork] = (), resolver: Resolver | None = None
    ) -> None:
        self._allowed = tuple(allowed_networks)
        self._resolve = resolver or resolve

    def denial_reason(self, address: IPAddress) -> str | None:
        """Why this address is off-limits, or None. The operator allow list beats the deny list."""
        address = _unmapped(address)
        if self._is_allowed(address):
            return None
        for reason, network in _DENIED:
            if address.version == network.version and address in network:
                return reason
        return None

    async def check_url(self, url: str) -> None:
        """Raises `ValidationFailedError` unless the URL is safe to call."""
        parts = urlsplit(url)
        if parts.scheme not in DEFAULT_PORTS or not parts.hostname:
            raise ValidationFailedError("base_url must be an absolute http or https URL")
        if parts.username or parts.password:
            raise ValidationFailedError("base_url must not contain credentials")
        try:
            port = parts.port or DEFAULT_PORTS[parts.scheme]
        except ValueError as exc:
            raise ValidationFailedError("base_url has an invalid port") from exc

        addresses = await self._resolve(parts.hostname, port)
        if not addresses:
            raise ValidationFailedError(f"base_url host {parts.hostname!r} does not resolve")
        for address in addresses:
            if reason := self.denial_reason(address):
                raise ValidationFailedError(f"base_url resolves to a blocked address ({reason})")
        # Plain http is only for operator-allowed private deployments, never the open internet.
        if parts.scheme == "http" and not all(self._is_allowed(a) for a in addresses):
            raise ValidationFailedError("base_url must use https")

    def _is_allowed(self, address: IPAddress) -> bool:
        address = _unmapped(address)
        return any(address in network for network in self._allowed)


def _unmapped(address: IPAddress) -> IPAddress:
    """`::ffff:10.0.0.1` is 10.0.0.1 on the wire; judge it as such."""
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


async def resolve(host: str, port: int) -> list[IPAddress]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror:
        return []
    return list(dict.fromkeys(ipaddress.ip_address(info[4][0]) for info in infos))
