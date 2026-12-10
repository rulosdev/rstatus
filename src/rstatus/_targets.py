import logging
from typing import Optional

from .exceptions import ResolutionError
from .utils.resolver import Resolver

DEFAULT_JAVA_PORT: int = 25565
DEFAULT_BEDROCK_PORT: int = 19132


def split_target(target: str) -> tuple[str, Optional[int]]:
    """
    Split a target into a host and an optional port, allowing a bracketed IPv6 literal.

    :param str target: the target, such as 'example.com', 'example.com:25565' or '[::1]:25565'.
    :return tuple[str, Optional[int]]: the host, and the port or None when none was given.
    """
    if target.startswith('['):
        host, closed, rest = target[1:].partition(']')

        if closed and rest.startswith(':'):
            return host, _parse_port(rest[1:], target)

        return host, None

    if target.count(':') == 1:
        host, _, port = target.partition(':')
        return host, _parse_port(port, target)

    return target, None


def resolve_target(target: str, default_port: int = DEFAULT_JAVA_PORT) -> tuple[str, int]:
    """
    Resolve a target to an address and a port: an SRV lookup fills a missing port for a domain.

    :param str target: the server, as a domain or an IP, with an optional ':port'.
    :param int default_port: the port to use when none is given and there is no SRV record.
    :return tuple[str, int]: the resolved address and the port.
    """
    host, port = split_target(target)

    if Resolver.is_domain(host):
        if port is None:
            port = Resolver.minecraft_port(host) or default_port

        address: Optional[str] = Resolver.domain_resolver(host)

        if address is None:
            raise ResolutionError(f'could not resolve domain: {host}')

        return address, port

    return host, port if port is not None else default_port


def enable_debug_logging() -> None:
    """Raise the rstatus logger to DEBUG and add a stream handler when the application has set up none."""
    logger: logging.Logger = logging.getLogger('rstatus')
    logger.setLevel(logging.DEBUG)

    if any(not isinstance(handler, logging.NullHandler) for handler in logger.handlers):
        return

    handler: logging.StreamHandler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('[rstatus] %(message)s'))
    logger.addHandler(handler)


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
