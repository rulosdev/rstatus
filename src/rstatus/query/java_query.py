import json
import logging
import struct
import time
import uuid
from typing import Optional, Union

from ..codec.java import build_ping_request, build_status_request, is_pong, parse_status, pong_wait
from ..exceptions import ProtocolError, RStatusError
from ..models.java_server_data import JavaServerResponse
from ..packets.base import MinecraftPacket
from ..packets.handshake import HandshakePacket
from ..packets.login_start import LoginStartPacket
from ..protocol.version import DEFAULT_PROTOCOL, ProtocolVersion
from ..transport.sync_connection import SyncConnection
from ..utils.clear import ClearResponse
from ..utils.response import BotResponse

_log = logging.getLogger('rstatus')

LOGIN_STATE: int = 2
COOKIE_REQUEST_PROTOCOL: int = 766
BOT_USERNAME: str = 'Tarima'
MAX_BOT_ATTEMPTS: int = 10
MAX_LOGIN_PACKETS: int = 32
THROTTLE_WAIT_SECONDS: float = 5.5
TCPSHIELD_PROTOCOL: int = 120
FALLBACK_LOGIN_MODES: tuple[int, ...] = (
    LoginStartPacket.NAME_UUID,
    LoginStartPacket.NAME_ONE_FLAG,
    LoginStartPacket.NAME_TWO_FLAGS,
    LoginStartPacket.NAME_ONLY,
)


class SyncJavaQuery:
    """Runs one Java query: the Server List Ping, and the optional login probe that reads a server's login posture."""

    def __init__(self, address: str, port: int, timeout: float, bungeehack: bool = False,
                 proxy_type: Optional[str] = None, proxy_address: Optional[str] = None,
                 proxy_port: Optional[int] = None, host: Optional[str] = None) -> None:
        """
        :param str address: the resolved server address.
        :param int port: the server port.
        :param float timeout: how long to wait for the server at each step, in seconds.
        :param bool bungeehack: whether to send BungeeCord IP-forwarding data in the handshake.
        :param Optional[str] proxy_type: 'socks4' or 'socks5', or None for a direct connection.
        :param Optional[str] proxy_address: the proxy address, when a proxy is used.
        :param Optional[int] proxy_port: the proxy port, when a proxy is used.
        :param Optional[str] host: the host name to announce in the handshake, or None to announce the address.
        """
        self.address: str = address
        self.port: int = port
        self.timeout: float = timeout
        self.bungeehack: bool = bungeehack
        self.proxy_type: Optional[str] = proxy_type
        self.proxy_address: Optional[str] = proxy_address
        self.proxy_port: Optional[int] = proxy_port
        self.host: str = host or address
        self.bot_attempts: int = 0
        self.last_bot_response: str = ''
        self.login_packet_mode: Optional[int] = None
        self.tried_login_modes: list[int] = []
        self.throttle_retried: bool = False

    def status(self, bot: bool = False) -> Optional[JavaServerResponse]:
        """
        Query the server's status and, when asked, add the login probe result.

        :param bool bot: whether to also run the login probe, which logs in as a player, for bot_response.
        :return Optional[JavaServerResponse]: the status, or None when the server could not be queried.
        """
        try:
            with self._connection() as conn:
                start_time: float = time.perf_counter()
                conn.connect_tcp()
                conn.send(build_status_request(self.host, self.port))
                payload: bytes = conn.read_packet()
                ping: int = self._measure_ping(conn, time.perf_counter() - start_time)

            server_data: JavaServerResponse = parse_status(payload, self.address, self.port)
            server_data.ping = ping

            if bot:
                raw: str = ClearResponse.clear_response(self.bot_response(version=server_data.version.protocol))
                server_data.bot_response = BotResponse.custom_response(raw)

            return server_data

        except (RStatusError, OSError) as ex:
            _log.debug('java status for %s:%s failed: %s', self.host, self.port, ex)
            return None

    def bot_response(self, version: Union[str, int, None] = None) -> str:
        """
        Connect to the server as a player and report what its login step says about its security posture.

        :param Union[str, int, None] version: the protocol to log in with, as a number or a version name, or None
            to read it from the server's status first.
        :return str: a short description of the login outcome.
        """
        if self.bot_attempts >= MAX_BOT_ATTEMPTS:
            return f'Connection failed (Max attempts reached) - {self.last_bot_response}'

        protocol: Optional[int] = self._resolve_protocol(version)

        if protocol is None:
            return 'Could not get server status.'

        if protocol == TCPSHIELD_PROTOCOL:
            return 'Connection failed (TCPShield Detected)'

        if ProtocolVersion.get_version_by_protocol(protocol) is None:
            _log.debug('unknown protocol %s, logging in as 1.8 (47)', protocol)
            protocol = DEFAULT_PROTOCOL

        mode: Optional[int] = self.login_packet_mode

        if mode is None:
            mode = LoginStartPacket.mode_for_protocol(protocol)

        self.tried_login_modes.append(mode)

        try:
            with self._connection() as conn:
                conn.connect_tcp()
                self._send_handshake(conn, protocol, LOGIN_STATE)
                conn.send(LoginStartPacket(BOT_USERNAME, mode).build_packet(0x00, compression_handler=conn.compression))
                result: str = self._handle_login_response(conn, protocol)

            self.last_bot_response = result
            return self._retry_if_needed(result, protocol)

        except (RStatusError, OSError) as ex:
            _log.debug('bot login for %s:%s failed: %s', self.host, self.port, ex)
            return 'Connection failed'

    def _measure_ping(self, conn: SyncConnection, status_seconds: float) -> int:
        """
        Measure the round trip with a Ping Request, as the game's server list does, or fall back to the status time.

        :param SyncConnection conn: the open connection, past its status response.
        :param float status_seconds: how long the connection and the status took, in seconds.
        :return int: the ping in milliseconds.
        """
        token: int = int(time.time() * 1000)

        try:
            conn.set_read_timeout(pong_wait(self.timeout, status_seconds))
            sent_at: float = time.perf_counter()
            conn.send(build_ping_request(token))

            if is_pong(conn.read_packet(), token):
                return round((time.perf_counter() - sent_at) * 1000)

        except (RStatusError, OSError) as ex:
            _log.debug('no pong from %s:%s, using the status time: %s', self.host, self.port, ex)

        return round(status_seconds * 1000)

    def _resolve_protocol(self, version: Union[str, int, None]) -> Optional[int]:
        """
        Work out which protocol to log in with.

        :param Union[str, int, None] version: a protocol number, a version name, or None to read it from status.
        :return Optional[int]: the protocol number, or None when the status could not be read.
        """
        if version is None:
            status: Optional[JavaServerResponse] = self.status(bot=False)

            if status is None:
                return None

            return status.version.protocol

        if str(version) == '-1':
            return DEFAULT_PROTOCOL

        if isinstance(version, str):
            return ProtocolVersion.get_protocol_by_version(version)

        return version

    def _retry_if_needed(self, result: str, protocol: int) -> str:
        """
        Retry the login probe when the outcome tells us a different approach is needed.

        :param str result: the login outcome so far.
        :param int protocol: the protocol that produced it.
        :return str: the final outcome, after any retry.
        """
        lowered: str = result.lower()

        if 'ip forwarding' in lowered and not self.bungeehack:
            _log.debug('ip forwarding detected, retrying with BungeeHack')
            self.bungeehack = True
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        if 'io.netty.handler.codec' in lowered:
            # The server could not decode the Login Start, so its real protocol differs: try a shape not tried yet
            untried: list[int] = [mode for mode in FALLBACK_LOGIN_MODES if mode not in self.tried_login_modes]

            if not untried:
                return result

            self.login_packet_mode = untried[0]
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        if 'connection throttled! please wait before reconnecting' in lowered and not self.throttle_retried:
            _log.debug('connection throttled, retrying once in %.1f seconds', THROTTLE_WAIT_SECONDS)
            time.sleep(THROTTLE_WAIT_SECONDS)
            self.throttle_retried = True
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        return result

    def _handle_login_response(self, conn: SyncConnection, protocol: int) -> str:
        """
        Read packets until the server's login step gives an outcome, within the timeout and a few dozen packets, so a
        server that keeps the login going forever cannot hold the probe.

        :param SyncConnection conn: the open connection.
        :param int protocol: the protocol the login uses.
        :return str: the login outcome.
        """
        deadline: float = time.monotonic() + self.timeout

        for _ in range(MAX_LOGIN_PACKETS):
            remaining: float = deadline - time.monotonic()

            if remaining <= 0:
                raise TimeoutError(f'the login did not finish within {self.timeout} seconds')

            conn.set_read_timeout(remaining)
            packet: bytes = conn.read_packet()
            packet_id, index = MinecraftPacket.read_varint_from_data(packet)

            if packet_id == 0x00:
                return self._read_disconnect(packet[index:])

            if packet_id == 0x01:
                return 'The server is in online mode'

            if packet_id == 0x02:
                return 'Connected with BungeeHack' if self.bungeehack else 'Connected'

            if packet_id == 0x03:
                threshold, _ = MinecraftPacket.read_varint_from_data(packet[index:])
                conn.compression.enable_compression(threshold)
                _log.debug('compression threshold set to %s', threshold)

            elif packet_id == 0x04:
                self._answer_login_plugin_request(conn, packet[index:])

            elif packet_id == 0x05 and protocol >= COOKIE_REQUEST_PROTOCOL:
                self._answer_cookie_request(conn, packet[index:])

            else:
                return 'Connection failed - Unknown packet id'

        raise ProtocolError(f'the login sent more than {MAX_LOGIN_PACKETS} packets without an outcome')

    def _read_disconnect(self, data: bytes) -> str:
        """
        Read a disconnect reason, as a chat component or as plain text.

        :param bytes data: the disconnect packet body after its id.
        :return str: the reason text.
        """
        reason_json, _ = MinecraftPacket.read_string_from_data(data)

        try:
            return MinecraftPacket.parse_chat(json.loads(reason_json))

        except (ValueError, RecursionError):
            return reason_json

    def _answer_login_plugin_request(self, conn: SyncConnection, data: bytes) -> None:
        """
        Answer a Login Plugin Request with an empty, negative response.

        :param SyncConnection conn: the open connection.
        :param bytes data: the request body after its id.
        """
        message_id, index = MinecraftPacket.read_varint_from_data(data)
        channel, _ = MinecraftPacket.read_string_from_data(data[index:])
        _log.debug('login plugin request %s on channel %s', message_id, channel)
        response: MinecraftPacket = MinecraftPacket()
        response.data += response.encode_varint(message_id)
        response.data += struct.pack('>?', False)
        conn.send(response.build_packet(0x02, compression_handler=conn.compression))

    def _answer_cookie_request(self, conn: SyncConnection, data: bytes) -> None:
        """
        Answer a Cookie Request the way a client holding no cookie does.

        :param SyncConnection conn: the open connection.
        :param bytes data: the request body after its id.
        """
        identifier, _ = MinecraftPacket.read_string_from_data(data)
        _log.debug('cookie request for %s', identifier)
        response: MinecraftPacket = MinecraftPacket()
        response.data += response.encode_string_varint(identifier)
        response.data += struct.pack('>?', False)
        conn.send(response.build_packet(0x04, compression_handler=conn.compression))

    def _send_handshake(self, conn: SyncConnection, protocol: int, next_state: int) -> None:
        """
        Send the handshake, adding BungeeCord IP-forwarding data when it is enabled.

        :param SyncConnection conn: the open connection.
        :param int protocol: the protocol version to announce.
        :param int next_state: the state to move to (1 for status, 2 for login).
        """
        if self.bungeehack:
            player_uuid: uuid.UUID = uuid.uuid3(uuid.NAMESPACE_DNS, 'MCPTool')
            host: str = f'{self.host}\x00127.0.0.1\x00{player_uuid}'

        else:
            host = self.host

        handshake: HandshakePacket = HandshakePacket(protocol, host, self.port, next_state)
        conn.send(handshake.build_packet(0x00, compression_handler=conn.compression))

    def _connection(self) -> SyncConnection:
        """
        Make a fresh connection with this query's settings.

        :return SyncConnection: an unopened connection.
        """
        return SyncConnection(self.address, self.port, self.timeout, self.proxy_type, self.proxy_address,
                              self.proxy_port)
