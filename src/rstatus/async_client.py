import asyncio
import json
import logging
import time
from typing import Optional, Union

from ._targets import DEFAULT_BEDROCK_PORT, DEFAULT_JAVA_PORT, enable_debug_logging, resolve_target
from .codec.bedrock import build_unconnected_ping, parse_pong
from .codec.java import parse_status
from .exceptions import RStatusError
from .models.bedrock_server_data import BedrockServerResponse
from .models.java_server_data import JavaServerResponse
from .packets.base import MinecraftPacket
from .packets.handshake import HandshakePacket
from .protocol.version import DEFAULT_PROTOCOL
from .query.java_query import SyncJavaQuery
from .transport.async_connection import AsyncConnection, bedrock_ping
from .utils.clear import ClearResponse
from .utils.response import BotResponse

_log = logging.getLogger('rstatus')

STATUS_STATE: int = 1


class AsyncRStatusClient:
    """The asyncio client: queries status without blocking the loop, so many servers can be queried at once.

    The status queries (Java Server List Ping and Bedrock ping) run on the event loop. The Java login probe
    behind get_bot_response reuses the blocking implementation in a worker thread, so its intricate retry logic
    lives in one place.
    """

    def __init__(self, target: str, timeout: int = 5, bungeehack: bool = False, proxy_type: Optional[str] = None,
                 proxy_address: Optional[str] = None, proxy_port: Optional[int] = None, debug: bool = False) -> None:
        """
        :param str target: the server, as a domain or an IP, with an optional ':port'.
        :param int timeout: the socket timeout in seconds.
        :param bool bungeehack: whether the login probe sends BungeeCord IP-forwarding data.
        :param Optional[str] proxy_type: 'socks4' or 'socks5' for the login probe, or None for a direct connection.
        :param Optional[str] proxy_address: the proxy address, when a proxy is used.
        :param Optional[int] proxy_port: the proxy port, when a proxy is used.
        :param bool debug: whether to log what the client does at DEBUG level.
        """
        self.target: str = target
        self.timeout: int = timeout
        self.bungeehack: bool = bungeehack
        self.proxy_type: Optional[str] = proxy_type
        self.proxy_address: Optional[str] = proxy_address
        self.proxy_port: Optional[int] = proxy_port
        self.debug: bool = debug
        self.server_address: Optional[str] = None
        self.server_port: Optional[int] = None

        if debug:
            enable_debug_logging()

    async def get_server_data(self, bot: bool = True) -> Union[JavaServerResponse, BedrockServerResponse, None]:
        """
        Query the server, trying Java first and falling back to Bedrock.

        :param bool bot: whether the Java query runs the login probe.
        :return Union[JavaServerResponse, BedrockServerResponse, None]: the status, or None when both queries failed.
        """
        java_data: Optional[JavaServerResponse] = await self.get_java_server_data(bot=bot)

        if java_data is not None:
            return java_data

        return await self.get_bedrock_server_data()

    async def get_java_server_data(self, bot: bool = True) -> Optional[JavaServerResponse]:
        """
        Query the server as a Java server, without blocking the event loop.

        :param bool bot: whether to run the login probe for the bot_response field.
        :return Optional[JavaServerResponse]: the status, or None when the query failed.
        """
        address, port = await self._resolved()

        try:
            start_time: float = time.time()

            async with AsyncConnection(address, port, self.timeout) as conn:
                handshake: HandshakePacket = HandshakePacket(DEFAULT_PROTOCOL, address, port, STATUS_STATE)
                await conn.send(handshake.build_packet(0x00, compression_handler=conn.compression))
                await conn.send(MinecraftPacket().build_packet(0x00))
                payload: bytes = await conn.read_packet()
                ping: int = int((time.time() - start_time) * 1000)

            server_data: JavaServerResponse = parse_status(payload, address, port)
            server_data.ping = ping

            if bot:
                probe: str = await self.get_bot_response(version=server_data.version.protocol)
                server_data.bot_response = BotResponse.custom_response(ClearResponse.clear_response(probe))

            return server_data

        except (RStatusError, OSError, asyncio.TimeoutError, json.JSONDecodeError) as ex:
            _log.debug('async java status for %s:%s failed: %s', address, port, ex)
            return None

    async def get_bedrock_server_data(self) -> Optional[BedrockServerResponse]:
        """
        Query the server as a Bedrock server, using the default Bedrock port when none was given.

        :return Optional[BedrockServerResponse]: the status, or None when the query failed.
        """
        address, port = await self._resolved()
        bedrock_port: int = DEFAULT_BEDROCK_PORT if port == DEFAULT_JAVA_PORT else port

        try:
            start_time: float = time.time()
            data: bytes = await bedrock_ping(address, bedrock_port, self.timeout, build_unconnected_ping())
            ping: int = int((time.time() - start_time) * 1000)
            server_data: BedrockServerResponse = parse_pong(data, address, bedrock_port)
            server_data.ping = ping
            return server_data

        except (RStatusError, OSError, asyncio.TimeoutError) as ex:
            _log.debug('async bedrock status for %s:%s failed: %s', address, bedrock_port, ex)
            return None

    async def get_bot_response(self, version: Union[str, int, None] = None) -> str:
        """
        Run the Java login probe in a worker thread and report what the server's login step says.

        :param Union[str, int, None] version: the protocol to log in with, as a number or a version name, or None
            to read it from the server's status first.
        :return str: a short description of the login outcome.
        """
        address, port = await self._resolved()
        query: SyncJavaQuery = SyncJavaQuery(address, port, self.timeout, self.bungeehack, self.proxy_type,
                                             self.proxy_address, self.proxy_port)
        return await asyncio.to_thread(query.bot_response, version)

    async def _resolved(self) -> tuple[str, int]:
        """
        Resolve the target once, off the event loop, and remember the result.

        :return tuple[str, int]: the resolved address and port.
        """
        if self.server_address is None or self.server_port is None:
            address, port = await asyncio.to_thread(resolve_target, self.target)
            self.server_address = address
            self.server_port = port

        return self.server_address, self.server_port
