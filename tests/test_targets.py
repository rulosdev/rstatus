import logging
import socket
from types import SimpleNamespace
from typing import Optional

import dns.name
import dns.resolver
import pytest

from rstatus._targets import (
    _has_visible_handler,
    enable_debug_logging,
    resolve_bedrock_target,
    resolve_java_target,
    split_target,
    Target,
    validate_proxy,
    validate_timeout,
)
from rstatus.exceptions import ResolutionError
from rstatus.utils.resolver import Resolver


@pytest.fixture
def fake_dns(monkeypatch: pytest.MonkeyPatch) -> dict:
    """
    Stand in for DNS: an address table for names and an SRV table for domains, both empty until a test fills them.

    :param pytest.MonkeyPatch monkeypatch: pytest's patcher.
    :return dict: the 'addresses' and 'srv' tables the fake reads.
    """
    tables: dict = {'addresses': {}, 'srv': {}}

    def domain_resolver(domain: str) -> Optional[str]:
        """
        Look a name up in the address table.

        :param str domain: the name.
        :return Optional[str]: its address, or None.
        """
        return tables['addresses'].get(domain)

    def minecraft_srv(domain: str) -> Optional[tuple[str, int]]:
        """
        Look a domain up in the SRV table.

        :param str domain: the domain.
        :return Optional[tuple[str, int]]: its host and port, or None.
        """
        return tables['srv'].get(domain)

    monkeypatch.setattr(Resolver, 'domain_resolver', staticmethod(domain_resolver))
    monkeypatch.setattr(Resolver, 'minecraft_srv', staticmethod(minecraft_srv))
    return tables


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


def test_ip_target_needs_no_dns() -> None:
    """An IP target resolves to itself, announced as itself, with the default port, without any DNS."""
    assert resolve_java_target('127.0.0.1') == Target('127.0.0.1', '127.0.0.1', 25565)
    assert resolve_java_target('127.0.0.1:25570') == Target('127.0.0.1', '127.0.0.1', 25570)


def test_domain_is_announced_by_name(fake_dns: dict) -> None:
    """A domain is connected to by address but announced by its name, as proxies route by that name."""
    fake_dns['addresses']['mc.example.com'] = '1.2.3.4'

    assert resolve_java_target('mc.example.com') == Target('mc.example.com', '1.2.3.4', 25565)


def test_srv_record_moves_the_host_and_the_port(fake_dns: dict) -> None:
    """An SRV record sends the query to the host and port it names, and that host is the one announced."""
    fake_dns['addresses'].update({'example.com': '9.9.9.9', 'node.host.net': '5.6.7.8'})
    fake_dns['srv']['example.com'] = ('node.host.net', 25577)

    assert resolve_java_target('example.com') == Target('node.host.net', '5.6.7.8', 25577)


def test_srv_works_for_a_domain_with_no_address(fake_dns: dict) -> None:
    """A domain that only has an SRV record still resolves, through the record's host."""
    fake_dns['addresses']['node.host.net'] = '5.6.7.8'
    fake_dns['srv']['example.com'] = ('node.host.net', 25565)

    assert resolve_java_target('example.com').address == '5.6.7.8'


def test_explicit_port_skips_srv(fake_dns: dict) -> None:
    """A port given in the target wins over any SRV record."""
    fake_dns['addresses'].update({'example.com': '9.9.9.9', 'node.host.net': '5.6.7.8'})
    fake_dns['srv']['example.com'] = ('node.host.net', 25577)

    assert resolve_java_target('example.com:25570') == Target('example.com', '9.9.9.9', 25570)


def test_unresolvable_domain_is_refused(fake_dns: dict) -> None:
    """A domain with no address and no SRV record is refused."""
    with pytest.raises(ResolutionError):
        resolve_java_target('nowhere.example.com')


def test_bedrock_ignores_srv_and_uses_its_own_port(fake_dns: dict) -> None:
    """Bedrock uses the domain's own address, never the Java SRV record, and 19132 unless another port is given."""
    fake_dns['addresses'].update({'example.com': '9.9.9.9', 'node.host.net': '5.6.7.8'})
    fake_dns['srv']['example.com'] = ('node.host.net', 25577)

    assert resolve_bedrock_target('example.com') == Target('example.com', '9.9.9.9', 19132)
    assert resolve_bedrock_target('example.com:25565').port == 19132
    assert resolve_bedrock_target('example.com:19133').port == 19133


def test_domain_resolver_prefers_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    """When a name has both, the IPv4 address is picked, as the Java client does."""
    rows: list = [
        (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('::1', 0, 0, 0)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', 0)),
    ]
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *args, **kwargs: list(rows))

    assert Resolver.domain_resolver('dual.example.com') == '127.0.0.1'


def test_srv_lookup_takes_the_best_record(monkeypatch: pytest.MonkeyPatch) -> None:
    """The record with the lowest priority, then the highest weight, wins, and its trailing dot is dropped."""
    records: list = [
        SimpleNamespace(priority=10, weight=100, port=1, target=dns.name.from_text('backup.example.net.')),
        SimpleNamespace(priority=5, weight=1, port=2, target=dns.name.from_text('light.example.net.')),
        SimpleNamespace(priority=5, weight=50, port=3, target=dns.name.from_text('main.example.net.')),
    ]
    monkeypatch.setattr(dns.resolver, 'resolve', lambda *args, **kwargs: records)

    assert Resolver.minecraft_srv('example.com') == ('main.example.net', 3)


def test_srv_pointing_at_the_root_means_no_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """An SRV record whose target is '.' says there is no server, so it is not followed."""
    records: list = [SimpleNamespace(priority=0, weight=0, port=25565, target=dns.name.root)]
    monkeypatch.setattr(dns.resolver, 'resolve', lambda *args, **kwargs: records)

    assert Resolver.minecraft_srv('example.com') is None


def test_validate_proxy_accepts_no_proxy_and_a_full_one() -> None:
    """No proxy at all, or a full SOCKS setting, is accepted."""
    validate_proxy(None, None, None)
    validate_proxy('SOCKS5', '127.0.0.1', 1080)


@pytest.mark.parametrize(('proxy_type', 'proxy_address', 'proxy_port'), [
    ('http', '127.0.0.1', 8080),
    ('socks5', None, 1080),
    ('socks5', '127.0.0.1', None),
    ('socks4', '127.0.0.1', 0),
    (None, '127.0.0.1', 1080),
])
def test_validate_proxy_refuses_a_partial_or_unknown_one(proxy_type: Optional[str], proxy_address: Optional[str],
                                                        proxy_port: Optional[int]) -> None:
    """
    A proxy setting that is incomplete or unknown is refused, rather than quietly connecting direct.

    :param Optional[str] proxy_type: the proxy type to try.
    :param Optional[str] proxy_address: the proxy address to try.
    :param Optional[int] proxy_port: the proxy port to try.
    """
    with pytest.raises(ValueError):
        validate_proxy(proxy_type, proxy_address, proxy_port)


def test_is_ip_knows_v4_and_v6() -> None:
    """is_ip is true for IPv4 and IPv6 literals and false for a name."""
    assert Resolver.is_ip('127.0.0.1')
    assert Resolver.is_ip('::1')
    assert not Resolver.is_ip('example.com')


def test_is_domain_rejects_ip_literals() -> None:
    """is_domain is true for a hostname and false for an IP literal."""
    assert Resolver.is_domain('mc.example.com')
    assert not Resolver.is_domain('127.0.0.1')


@pytest.mark.parametrize('target', ['[::1]x:30000', '[::1', '[::1]25565'])
def test_a_broken_bracketed_address_is_refused(target: str) -> None:
    """
    Anything after a closing bracket but a port is refused, rather than the port being dropped.

    :param str target: the target to try.
    """
    with pytest.raises(ResolutionError):
        split_target(target)


@pytest.mark.parametrize('target', ['', 'not a host', 'bad_ host:25565', '.'])
def test_a_string_that_is_no_host_is_refused(target: str) -> None:
    """
    A target that is neither an address nor a host name is refused before any lookup.

    :param str target: the target to try.
    """
    with pytest.raises(ResolutionError):
        resolve_java_target(target)

    with pytest.raises(ResolutionError):
        resolve_bedrock_target(target)


def test_a_trailing_dot_is_dropped(fake_dns: dict) -> None:
    """A fully qualified name with its trailing dot resolves and is announced without the dot."""
    fake_dns['addresses']['play.example.com'] = '1.2.3.4'

    assert resolve_java_target('play.example.com.') == Target('play.example.com', '1.2.3.4', 25565)


def test_a_unicode_name_becomes_punycode(fake_dns: dict) -> None:
    """A non-ASCII name is looked up and announced in punycode, as the vanilla client does."""
    fake_dns['addresses']['xn--bcher-kva.de'] = '1.2.3.4'

    assert resolve_java_target('bücher.de') == Target('xn--bcher-kva.de', '1.2.3.4', 25565)


def test_validate_timeout_accepts_positive_seconds() -> None:
    """Whole and fractional positive timeouts are accepted."""
    validate_timeout(5)
    validate_timeout(0.5)


@pytest.mark.parametrize('timeout', [0, -1, float('nan'), float('inf'), True, '5'])
def test_validate_timeout_refuses_what_cannot_work(timeout: object) -> None:
    """
    Zero, negative, NaN, infinite and non-number timeouts are refused.

    :param object timeout: the timeout to try.
    """
    with pytest.raises(ValueError):
        validate_timeout(timeout)  # type: ignore[arg-type]


def test_visible_handler_follows_propagation() -> None:
    """A logger's records count as shown when it, or a parent it propagates to, has a real handler."""
    parent: logging.Logger = logging.getLogger('rstatus_test_parent')
    child: logging.Logger = logging.getLogger('rstatus_test_parent.child')
    parent.propagate = False
    child.addHandler(logging.NullHandler())

    try:
        assert not _has_visible_handler(child)

        parent.addHandler(logging.StreamHandler())

        assert _has_visible_handler(child)

        child.propagate = False

        assert not _has_visible_handler(child)

    finally:
        parent.handlers.clear()
        child.handlers.clear()


def test_debug_logging_adds_no_second_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the application already shows log records, debug mode adds no handler of its own, so nothing doubles."""
    logger: logging.Logger = logging.getLogger('rstatus')
    root_handler: logging.Handler = logging.StreamHandler()
    monkeypatch.setattr(logger, 'handlers', list(logger.handlers))
    monkeypatch.setattr(logger, 'level', logger.level)
    logging.getLogger().addHandler(root_handler)

    try:
        before: int = len(logger.handlers)
        enable_debug_logging()

        assert len(logger.handlers) == before

    finally:
        logging.getLogger().removeHandler(root_handler)
