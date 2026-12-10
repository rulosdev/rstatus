import logging
from typing import Optional, Union

from ._targets import (
    enable_debug_logging,
    proxied_java_target,
    resolve_bedrock_target,
    resolve_java_target,
    Target,
    validate_proxy,
    validate_timeout,
)
from .exceptions import ResolutionError
from .models.bedrock_server_data import BedrockServerResponse
from .models.java_server_data import JavaServerResponse
from .query.bedrock_query import SyncBedrockQuery
from .query.java_query import SyncJavaQuery

_log = logging.getLogger('rstatus')


class RStatusClient:
    """The main client: resolves a target once, then queries it as a Java or a Bedrock server."""

    def __init__(self, target: str, timeout: float = 5, bungeehack: bool = False, proxy_type: Optional[str] = None,
                 proxy_address: Optional[str] = None, proxy_port: Optional[int] = None, debug: bool = False) -> None:
        """
        :param str target: the server, as a domain or an IP, with an optional ':port'.
        :param float timeout: how long to wait for the server at each step, in seconds.
        :param bool bungeehack: whether the login probe sends BungeeCord IP-forwarding data.
        :param Optional[str] proxy_type: 'socks4' or 'socks5' to tunnel Java queries, or None for a direct connection.
        :param Optional[str] proxy_address: the proxy address, when a proxy is used.
        :param Optional[int] proxy_port: the proxy port, when a proxy is used.
        :param bool debug: whether to log what the client does at DEBUG level.
        """
        validate_timeout(timeout)
        validate_proxy(proxy_type, proxy_address, proxy_port)
        self.target: str = target
        self.timeout: float = timeout
        self.bungeehack: bool = bungeehack
        self.proxy_type: Optional[str] = proxy_type
        self.proxy_address: Optional[str] = proxy_address
        self.proxy_port: Optional[int] = proxy_port
        self.debug: bool = debug

        if debug:
            enable_debug_logging()

        # Through a proxy the proxy resolves the name, so nothing is looked up here
        java_target: Target = proxied_java_target(target) if proxy_type is not None else resolve_java_target(target)
        self.server_host: str = java_target.host
        self.server_address: str = java_target.address
        self.server_port: int = java_target.port
        self._bedrock_target: Optional[Target] = None

    def get_server_data(self, bot: bool = False) -> Union[JavaServerResponse, BedrockServerResponse, None]:
        """
        Query the server, trying Java first and falling back to Bedrock.

        :param bool bot: whether the Java query also runs the login probe, which logs in as a player.
        :return Union[JavaServerResponse, BedrockServerResponse, None]: the status, or None when both queries failed.
        """
        java_data: Optional[JavaServerResponse] = self.get_java_server_data(bot=bot)

        if java_data is not None:
            return java_data

        return self.get_bedrock_server_data()

    def get_java_server_data(self, bot: bool = False) -> Optional[JavaServerResponse]:
        """
        Query the server as a Java server.

        :param bool bot: whether to also run the login probe, which logs in as a player, for bot_response.
        :return Optional[JavaServerResponse]: the status, or None when the query failed.
        """
        return self._java_query().status(bot=bot)

    def get_bedrock_server_data(self) -> Optional[BedrockServerResponse]:
        """
        Query the server as a Bedrock server, using the default Bedrock port when none was given.

        :return Optional[BedrockServerResponse]: the status, or None when the query failed or a proxy is set, since a
            Bedrock ping cannot go through a SOCKS proxy and would show your own address.
        """
        if self.proxy_type is not None:
            _log.warning('skipping the Bedrock query: it cannot go through a SOCKS proxy')
            return None

        try:
            if self._bedrock_target is None:
                self._bedrock_target = resolve_bedrock_target(self.target)

        except ResolutionError as ex:
            _log.debug('bedrock query for %s skipped: %s', self.target, ex)
            return None

        return SyncBedrockQuery(self._bedrock_target.address, self._bedrock_target.port, self.timeout).status()

    def get_bot_response(self, version: Union[str, int, None] = None) -> str:
        """
        Run the Java login probe and report what the server's login step says.

        :param Union[str, int, None] version: the protocol to log in with, as a number or a version name, or None
            to read it from the server's status first.
        :return str: a short description of the login outcome.
        """
        return self._java_query().bot_response(version=version)

    def _java_query(self) -> SyncJavaQuery:
        """
        Make a fresh Java query with this client's settings, so no probe state carries between calls.

        :return SyncJavaQuery: a new query.
        """
        return SyncJavaQuery(self.server_address, self.server_port, self.timeout, self.bungeehack, self.proxy_type,
                             self.proxy_address, self.proxy_port, host=self.server_host)
