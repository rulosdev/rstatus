import ipaddress
import logging
import re
import socket
from typing import Optional

import dns.exception
import dns.resolver

_log = logging.getLogger('rstatus')
_HOSTNAME = re.compile(
    r'^(?=.{1,253}$)'
    r'([A-Za-z0-9_](?:[A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?\.)*'
    r'[A-Za-z0-9_](?:[A-Za-z0-9_-]{0,62}[A-Za-z0-9_])?$'
)


class Resolver:
    """Turns a Minecraft target into an address and a port."""

    @staticmethod
    def domain_resolver(domain: str) -> Optional[str]:
        """
        Resolve a domain to an IP address, preferring IPv4 the way the Java client does.

        :param str domain: the domain to resolve.
        :return Optional[str]: the address to connect to, or None when the domain does not resolve.
        """
        try:
            infos: list = socket.getaddrinfo(domain, None, type=socket.SOCK_STREAM)

        except (OSError, UnicodeError):
            _log.debug('could not resolve domain %s', domain)
            return None

        if not infos:
            return None

        # Java prefers IPv4 unless told otherwise; the sort is stable, so the system order holds inside each family
        infos.sort(key=lambda info: info[0] != socket.AF_INET)

        # Each getaddrinfo row is (family, type, proto, canonname, sockaddr); the address is sockaddr[0]
        return infos[0][4][0]

    @staticmethod
    def minecraft_srv(domain: str) -> Optional[tuple[str, int]]:
        """
        Read the Minecraft SRV record of a domain to find where its server really is.

        :param str domain: the domain to look up.
        :return Optional[tuple[str, int]]: the host and port the record points at, or None when there is no usable
            record.
        """
        try:
            answer = dns.resolver.resolve(f'_minecraft._tcp.{domain}', 'SRV')

        except dns.exception.DNSException:
            return None

        # The lowest priority wins, and the highest weight breaks a tie
        records: list = sorted(answer, key=lambda record: (record.priority, -record.weight))

        if not records:
            return None

        target: str = records[0].target.to_text(omit_final_dot=True)

        # A target of '.' means the domain says it offers no Minecraft server at all
        if target in ('', '.'):
            return None

        _log.debug('srv record for %s points at %s:%s', domain, target, records[0].port)
        return target, records[0].port

    @staticmethod
    def minecraft_port(domain: str) -> Optional[int]:
        """
        Read the Minecraft SRV record of a domain to find its server port.

        :param str domain: the domain to look up.
        :return Optional[int]: the port the SRV record names, or None when there is no such record.
        """
        record: Optional[tuple[str, int]] = Resolver.minecraft_srv(domain)
        return record[1] if record is not None else None

    @staticmethod
    def is_domain(value: str) -> bool:
        """
        Say whether a string looks like a domain name rather than a literal IP address.

        :param str value: the string to check.
        :return bool: True when it is a hostname and not an IP literal.
        """
        if Resolver.is_ip(value):
            return False

        return _HOSTNAME.match(value) is not None

    @staticmethod
    def is_ip(value: str) -> bool:
        """
        Say whether a string is a literal IPv4 or IPv6 address.

        :param str value: the string to check.
        :return bool: True when it parses as an IP address.
        """
        try:
            ipaddress.ip_address(value)
            return True

        except ValueError:
            return False
