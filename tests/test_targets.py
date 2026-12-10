import pytest

from rstatus._targets import resolve_target, split_target
from rstatus.exceptions import ResolutionError
from rstatus.utils.resolver import Resolver


def test_split_bare_host_has_no_port() -> None:
    """A bare host splits to itself with no port."""
    assert split_target('example.com') == ('example.com', None)


def test_split_host_and_port() -> None:
    """A host:port splits to the host and the integer port."""
    assert split_target('example.com:25570') == ('example.com', 25570)


def test_split_bracketed_ipv6() -> None:
    """A bracketed IPv6 literal splits to the address and the port."""
    assert split_target('[::1]:25565') == ('::1', 25565)


def test_split_bad_port_is_refused() -> None:
    """A non-numeric port is refused."""
    with pytest.raises(ResolutionError):
        split_target('example.com:abc')


def test_split_port_out_of_range_is_refused() -> None:
    """A port above 65535 is refused."""
    with pytest.raises(ResolutionError):
        split_target('example.com:70000')


def test_resolve_ip_target_needs_no_dns() -> None:
    """An IP target resolves to itself with the default port, without any DNS."""
    assert resolve_target('127.0.0.1') == ('127.0.0.1', 25565)
    assert resolve_target('127.0.0.1:25570') == ('127.0.0.1', 25570)


def test_is_ip_knows_v4_and_v6() -> None:
    """is_ip is true for IPv4 and IPv6 literals and false for a name."""
    assert Resolver.is_ip('127.0.0.1')
    assert Resolver.is_ip('::1')
    assert not Resolver.is_ip('example.com')


def test_is_domain_rejects_ip_literals() -> None:
    """is_domain is true for a hostname and false for an IP literal."""
    assert Resolver.is_domain('mc.example.com')
    assert not Resolver.is_domain('127.0.0.1')
