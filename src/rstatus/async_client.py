import asyncio
import logging
import time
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
from .codec.bedrock import build_unconnected_ping, parse_pong
from .codec.java import build_ping_request, build_status_request, is_pong, parse_status, pong_wait
from .exceptions import ResolutionError, RStatusError
from .models.bedrock_server_data import BedrockServerResponse
from .models.java_server_data import JavaServerResponse
from .query.java_query import SyncJavaQuery
from .transport.async_connection import AsyncConnection, bedrock_ping
from .utils.clear import ClearResponse
from .utils.response import BotResponse

_log = logging.getLogger('rstatus')


class AsyncRStatusClient:
    """The asyncio client: queries status without blocking the loop, so many servers can be queried at once.

    The status queries (Java Server List Ping and Bedrock ping) run on the event loop. The Java login probe
    behind get_bot_response, and any Java query through a SOCKS proxy, reuse the blocking implementation in a
    worker thread, so the probe's retry logic and the proxy support each live in one place.
    """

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
        self.server_host: Optional[str] = None
        self.server_address: Optional[str] = None
        self.server_port: Optional[int] = None
        self._java_target: Optional[Target] = None
        self._bedrock_target: Optional[Target] = None

        if debug:
            enable_debug_logging()

    async def get_server_data(self, bot: bool = False) -> Union[JavaServerResponse, BedrockServerResponse, None]:
        """
        Query the server, trying Java first and falling back to Bedrock.

        :param bool bot: whether the Java query also runs the login probe, which logs in as a player.
        :return Union[JavaServerResponse, BedrockServerResponse, None]: the status, or None when both queries failed.
        """
        java_data: Optional[JavaServerResponse] = await self.get_java_server_data(bot=bot)

        if java_data is not None:
            return java_data

        return await self.get_bedrock_server_data()

    async def get_java_server_data(self, bot: bool = False) -> Optional[JavaServerResponse]:
        """
        Query the server as a Java server, without blocking the event loop.

        :param bool bot: whether to also run the login probe, which logs in as a player, for bot_response.
        :return Optional[JavaServerResponse]: the status, or None when the query failed.
        """
        target: Target = await self._resolved()

        # A proxied query goes through the blocking SOCKS code in a thread, never straight to the server
        if self.proxy_type is not None:
            return await asyncio.to_thread(self._java_query(target).status, bot)

        try:
            async with AsyncConnection(target.address, target.port, self.timeout) as conn:
                start_time: float = time.perf_counter()
                await conn.connect_tcp()
                await conn.send(build_status_request(target.host, target.port))
                payload: bytes = await conn.read_packet()
                ping: int = await self._measure_ping(conn, time.perf_counter() - start_time)

            server_data: JavaServerResponse = parse_status(payload, target.address, target.port)
            server_data.ping = ping

            if bot:
                probe: str = await self.get_bot_response(version=server_data.version.protocol)
                server_data.bot_response = BotResponse.custom_response(ClearResponse.clear_response(probe))

            return server_data

        except (RStatusError, OSError, asyncio.TimeoutError) as ex:
            _log.debug('async java status for %s:%s failed: %s', target.host, target.port, ex)
            return None

    async def get_bedrock_server_data(self) -> Optional[BedrockServerResponse]:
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
                self._bedrock_target = await asyncio.to_thread(resolve_bedrock_target, self.target)

        except ResolutionError as ex:
            _log.debug('bedrock query for %s skipped: %s', self.target, ex)
            return None

        target: Target = self._bedrock_target

        try:
            start_time: float = time.perf_counter()
            data: bytes = await bedrock_ping(target.address, target.port, self.timeout, build_unconnected_ping())
            ping: int = round((time.perf_counter() - start_time) * 1000)
            server_data: BedrockServerResponse = parse_pong(data, target.address, target.port)
            server_data.ping = ping
            return server_data

        except (RStatusError, OSError, asyncio.TimeoutError) as ex:
            _log.debug('async bedrock status for %s:%s failed: %s', target.address, target.port, ex)
            return None

    async def get_bot_response(self, version: Union[str, int, None] = None) -> str:
        """
        Run the Java login probe in a worker thread and report what the server's login step says.

        :param Union[str, int, None] version: the protocol to log in with, as a number or a version name, or None
            to read it from the server's status first.
        :return str: a short description of the login outcome.
        """
        target: Target = await self._resolved()
        return await asyncio.to_thread(self._java_query(target).bot_response, version)

    async def _measure_ping(self, conn: AsyncConnection, status_seconds: float) -> int:
        """
        Measure the round trip with a Ping Request, as the game's server list does, or fall back to the status time.

        :param AsyncConnection conn: the open connection, past its status response.
        :param float status_seconds: how long the connection and the status took, in seconds.
        :return int: the ping in milliseconds.
        """
        token: int = int(time.time() * 1000)

        try:
            conn.set_read_timeout(pong_wait(self.timeout, status_seconds))
            sent_at: float = time.perf_counter()
            await conn.send(build_ping_request(token))

            if is_pong(await conn.read_packet(), token):
                return round((time.perf_counter() - sent_at) * 1000)

        except (RStatusError, OSError, asyncio.TimeoutError) as ex:
            _log.debug('no pong from %s:%s, using the status time: %s', conn.address, conn.port, ex)

        return round(status_seconds * 1000)

    def _java_query(self, target: Target) -> SyncJavaQuery:
        """
        Make a fresh blocking Java query with this client's settings, for work that runs in a thread.

        :param Target target: the resolved Java target.
        :return SyncJavaQuery: a new query.
        """
        return SyncJavaQuery(target.address, target.port, self.timeout, self.bungeehack, self.proxy_type,
                             self.proxy_address, self.proxy_port, host=target.host)

    async def _resolved(self) -> Target:
        """
        Resolve the Java target once, off the event loop, and remember the result; through a proxy nothing is looked
        up here, since the proxy resolves the name.

        :return Target: the host to announce, the address and the port.
        """
        if self._java_target is None:
            if self.proxy_type is not None:
                self._java_target = proxied_java_target(self.target)

            else:
                self._java_target = await asyncio.to_thread(resolve_java_target, self.target)

            self.server_host = self._java_target.host
            self.server_address = self._java_target.address
            self.server_port = self._java_target.port

        return self._java_target
