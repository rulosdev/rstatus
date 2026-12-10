import logging
import math
from dataclasses import dataclass
from typing import Optional

from .exceptions import ResolutionError
from .utils.resolver import Resolver

DEFAULT_JAVA_PORT: int = 25565
DEFAULT_BEDROCK_PORT: int = 19132
PROXY_TYPES: tuple[str, ...] = ('socks4', 'socks5')


@dataclass(frozen=True)
class Target:
    """Where a query goes: the name announced in the handshake, the address connected to, and the port."""

    host: str
    address: str
    port: int


def split_target(target: str) -> tuple[str, Optional[int]]:
    """
    Split a target into a host and an optional port, allowing a bracketed IPv6 literal.

    :param str target: the target, such as 'example.com', 'example.com:25565' or '[::1]:25565'.
    :return tuple[str, Optional[int]]: the host, and the port or None when none was given.
    """
    if target.startswith('['):
        host, closed, rest = target[1:].partition(']')

        if not closed or (rest and not rest.startswith(':')):
            raise ResolutionError(f'invalid bracketed address in target: {target!r}')

        return host, _parse_port(rest[1:], target) if rest else None

    if target.count(':') == 1:
        host, _, port = target.partition(':')
        return host, _parse_port(port, target)

    return target, None


def resolve_java_target(target: str) -> Target:
    """
    Resolve a target for a Java query the way the vanilla client does: a domain with no port follows its SRV record.

    :param str target: the server, as a domain or an IP, with an optional ':port'.
    :return Target: the host to announce, the address to connect to and the port.
    """
    written, port = split_target(target)
    host: str = _normalise_host(written)

    if Resolver.is_ip(host):
        return Target(host, host, port if port is not None else DEFAULT_JAVA_PORT)

    # With no port given, an SRV record says which host and port really serve the domain
    if port is None:
        record: Optional[tuple[str, int]] = Resolver.minecraft_srv(host)

        if record is not None:
            host, port = record

    return Target(host, _resolve_address(host), port if port is not None else DEFAULT_JAVA_PORT)


def proxied_java_target(target: str) -> Target:
    """
    Read a target for a Java query through a SOCKS proxy without looking anything up here: the proxy resolves the
    name, so the local DNS resolver never learns which server was queried. An SRV record is a DNS lookup too, so it is
    not followed; give the port when the server needs one.

    :param str target: the server, as a domain or an IP, with an optional ':port'.
    :return Target: the host to announce, which is also the name the proxy connects to, and the port.
    """
    written, port = split_target(target)
    host: str = _normalise_host(written)
    return Target(host, host, port if port is not None else DEFAULT_JAVA_PORT)


def resolve_bedrock_target(target: str) -> Target:
    """
    Resolve a target for a Bedrock query: Bedrock has no SRV records, and a missing or Java port means 19132.

    :param str target: the server, as a domain or an IP, with an optional ':port'.
    :return Target: the host, the address to send to and the port.
    """
    written, port = split_target(target)
    host: str = _normalise_host(written)
    bedrock_port: int = DEFAULT_BEDROCK_PORT if port is None or port == DEFAULT_JAVA_PORT else port

    if Resolver.is_ip(host):
        return Target(host, host, bedrock_port)

    return Target(host, _resolve_address(host), bedrock_port)


def validate_proxy(proxy_type: Optional[str], proxy_address: Optional[str], proxy_port: Optional[int]) -> None:
    """
    Refuse a proxy setting that is incomplete or unknown, so a query never falls back to a direct connection.

    :param Optional[str] proxy_type: 'socks4' or 'socks5', or None for no proxy.
    :param Optional[str] proxy_address: the proxy address.
    :param Optional[int] proxy_port: the proxy port.
    """
    if proxy_type is None:
        if proxy_address is not None or proxy_port is not None:
            raise ValueError('proxy_address and proxy_port need a proxy_type as well')

        return

    if proxy_type.lower() not in PROXY_TYPES:
        raise ValueError(f'proxy_type must be "socks4" or "socks5", not {proxy_type!r}')

    if not proxy_address or proxy_port is None:
        raise ValueError('a proxy needs both proxy_address and proxy_port')

    if not 0 < proxy_port <= 65535:
        raise ValueError(f'proxy_port out of range: {proxy_port}')


def validate_timeout(timeout: float) -> None:
    """
    Refuse a timeout that cannot work: zero, negative, not a number or infinite.

    :param float timeout: the timeout, in seconds.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        raise ValueError(f'timeout must be a number of seconds, not {timeout!r}')

    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(f'timeout must be a positive number of seconds, not {timeout!r}')


def enable_debug_logging() -> None:
    """Raise the rstatus logger to DEBUG, adding a stream handler only when nothing would show its records yet."""
    logger: logging.Logger = logging.getLogger('rstatus')
    logger.setLevel(logging.DEBUG)

    if _has_visible_handler(logger):
        return

    handler: logging.StreamHandler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('[rstatus] %(message)s'))
    logger.addHandler(handler)


def _has_visible_handler(logger: logging.Logger) -> bool:
    """
    Say whether a logger's records already reach a real handler, on it or on a parent it propagates to.

    :param logging.Logger logger: the logger.
    :return bool: True when some handler other than a NullHandler would show its records.
    """
    current: Optional[logging.Logger] = logger

    while current is not None:
        if any(not isinstance(handler, logging.NullHandler) for handler in current.handlers):
            return True

        if not current.propagate:
            return False

        current = current.parent

    return False


def _normalise_host(written: str) -> str:
    """
    Turn a host as typed into the form the vanilla client uses: no trailing dot, and punycode for a non-ASCII name.

    :param str written: the host as typed.
    :return str: the host to resolve and announce.
    """
    host: str = written[:-1] if written.endswith('.') else written

    if Resolver.is_ip(host):
        return host

    try:
        host = host.encode('idna').decode('ascii')

    except UnicodeError:
        raise ResolutionError(f'invalid host name in target: {written!r}') from None

    if not Resolver.is_domain(host):
        raise ResolutionError(f'invalid host name in target: {written!r}')

    return host


def _resolve_address(host: str) -> str:
    """
    Resolve a host name to the address to connect to.

    :param str host: the host name.
    :return str: its address.
    """
    address: Optional[str] = Resolver.domain_resolver(host)

    if address is None:
        raise ResolutionError(f'could not resolve domain: {host}')

    return address


def _parse_port(written: str, target: str) -> int:
    """
    Read a port out of a target, refusing anything that is not a valid port number.

    :param str written: the port as written.
    :param str target: the whole target, for the error message.
    :return int: the port number.
    """
    try:
        port: int = int(written)

    except ValueError:
        raise ResolutionError(f'invalid port in target: {target!r}') from None

    if not 0 < port <= 65535:
        raise ResolutionError(f'port out of range in target: {target!r}')

    return port
