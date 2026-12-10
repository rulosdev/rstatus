import ipaddress
import logging
import re
import socket
from typing import Optional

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
        Resolve a domain to an IP address, accepting both IPv4 and IPv6.

        :param str domain: the domain to resolve.
        :return Optional[str]: the first address found, or None when the domain does not resolve.
        """
        try:
            infos: list = socket.getaddrinfo(domain, None)

        except (socket.gaierror, OSError, UnicodeError):
            _log.debug('could not resolve domain %s', domain)
            return None

        if not infos:
            return None

        # Each getaddrinfo row is (family, type, proto, canonname, sockaddr); the address is sockaddr[0]
        return infos[0][4][0]

    @staticmethod
    def minecraft_port(domain: str) -> Optional[int]:
        """
        Read the Minecraft SRV record of a domain to find its server port.

        :param str domain: the domain to look up.
        :return Optional[int]: the port the SRV record names, or None when there is no such record.
        """
        try:
            answer = dns.resolver.resolve(f'_minecraft._tcp.{domain}', 'SRV')

        except (dns.resolver.NoAnswer, dns.resolver.NoNameservers, dns.resolver.NXDOMAIN,
                dns.resolver.Timeout, dns.exception.DNSException):
            return None

        return answer[0].port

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
