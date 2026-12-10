import json
import logging
import struct
import time
import uuid
from typing import Optional, Union

from ..codec.java import parse_status
from ..exceptions import RStatusError
from ..models.java_server_data import JavaServerResponse
from ..packets.base import MinecraftPacket
from ..packets.handshake import HandshakePacket
from ..packets.login_start import LoginStartPacket
from ..protocol.version import DEFAULT_PROTOCOL, ProtocolVersion
from ..transport.sync_connection import SyncConnection
from ..utils.clear import ClearResponse
from ..utils.response import BotResponse

_log = logging.getLogger('rstatus')

STATUS_STATE: int = 1
LOGIN_STATE: int = 2
BOT_USERNAME: str = 'Tarima'
MAX_BOT_ATTEMPTS: int = 10
THROTTLE_WAIT_SECONDS: float = 5.5
TCPSHIELD_PROTOCOL: int = 120


class SyncJavaQuery:
    """Runs one Java query: the Server List Ping, and the optional login probe that reads a server's login posture."""

    def __init__(self, address: str, port: int, timeout: int, bungeehack: bool = False,
                 proxy_type: Optional[str] = None, proxy_address: Optional[str] = None,
                 proxy_port: Optional[int] = None) -> None:
        """
        :param str address: the resolved server address.
        :param int port: the server port.
        :param int timeout: the socket timeout in seconds.
        :param bool bungeehack: whether to send BungeeCord IP-forwarding data in the handshake.
        :param Optional[str] proxy_type: 'socks4' or 'socks5', or None for a direct connection.
        :param Optional[str] proxy_address: the proxy address, when a proxy is used.
        :param Optional[int] proxy_port: the proxy port, when a proxy is used.
        """
        self.address: str = address
        self.port: int = port
        self.timeout: int = timeout
        self.bungeehack: bool = bungeehack
        self.proxy_type: Optional[str] = proxy_type
        self.proxy_address: Optional[str] = proxy_address
        self.proxy_port: Optional[int] = proxy_port
        self.bot_attempts: int = 0
        self.last_bot_response: str = ''
        self.login_packet_mode: int = 0

    def status(self, bot: bool = True) -> Optional[JavaServerResponse]:
        """
        Query the server's status and, when asked, add the login probe result.

        :param bool bot: whether to run the login probe for the bot_response field.
        :return Optional[JavaServerResponse]: the status, or None when the server could not be queried.
        """
        try:
            start_time: float = time.time()

            with self._connection() as conn:
                conn.connect_tcp()
                self._send_handshake(conn, DEFAULT_PROTOCOL, STATUS_STATE)
                conn.send(MinecraftPacket().build_packet(0x00))
                payload: bytes = conn.read_packet()
                ping: int = int((time.time() - start_time) * 1000)

            server_data: JavaServerResponse = parse_status(payload, self.address, self.port)
            server_data.ping = ping

            if bot:
                raw: str = ClearResponse.clear_response(self.bot_response(version=server_data.version.protocol))
                server_data.bot_response = BotResponse.custom_response(raw)

            return server_data

        except (RStatusError, OSError, json.JSONDecodeError) as ex:
            _log.debug('java status for %s:%s failed: %s', self.address, self.port, ex)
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

        if self.login_packet_mode == 5:
            self.login_packet_mode = -1
            protocol = DEFAULT_PROTOCOL
            time.sleep(THROTTLE_WAIT_SECONDS)

        try:
            with self._connection() as conn:
                conn.connect_tcp()
                self._send_handshake(conn, protocol, LOGIN_STATE)
                self._send_login_start(conn)
                result: str = self._handle_login_response(conn)

            self.last_bot_response = result
            return self._retry_if_needed(result, protocol)

        except (RStatusError, OSError) as ex:
            _log.debug('bot login for %s:%s failed: %s', self.address, self.port, ex)
            return 'Connection failed'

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

        if 'ip forwarding' in lowered:
            _log.debug('ip forwarding detected, retrying with BungeeHack')
            self.bungeehack = True
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        if 'io.netty.handler.codec' in lowered:
            self.login_packet_mode += 1
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        if 'connection throttled! please wait before reconnecting' in lowered:
            _log.debug('connection throttled, retrying in %.1f seconds', THROTTLE_WAIT_SECONDS)
            time.sleep(THROTTLE_WAIT_SECONDS)
            self.bot_attempts += 1
            return self.bot_response(version=protocol)

        return result

    def _handle_login_response(self, conn: SyncConnection) -> str:
        """
        Read packets until the server's login step gives an outcome.

        :param SyncConnection conn: the open connection.
        :return str: the login outcome.
        """
        while True:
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
                _log.debug('compression enabled at threshold %s', threshold)

            elif packet_id == 0x04:
                self._answer_login_plugin_request(conn, packet[index:])

            else:
                return 'Connection failed - Unknown packet id'

    def _read_disconnect(self, data: bytes) -> str:
        """
        Read a disconnect reason, as a chat component or as plain text.

        :param bytes data: the disconnect packet body after its id.
        :return str: the reason text.
        """
        reason_json, _ = MinecraftPacket.read_string_from_data(data)

        try:
            return MinecraftPacket.parse_chat(json.loads(reason_json))

        except json.JSONDecodeError:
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

    def _send_handshake(self, conn: SyncConnection, protocol: int, next_state: int) -> None:
        """
        Send the handshake, adding BungeeCord IP-forwarding data when it is enabled.

        :param SyncConnection conn: the open connection.
        :param int protocol: the protocol version to announce.
        :param int next_state: the state to move to (1 for status, 2 for login).
        """
        if self.bungeehack:
            player_uuid: uuid.UUID = uuid.uuid3(uuid.NAMESPACE_DNS, 'MCPTool')
            address: str = f'{self.address}\x00127.0.0.1\x00{player_uuid}'

        else:
            address = self.address

        handshake: HandshakePacket = HandshakePacket(protocol, address, self.port, next_state)
        conn.send(handshake.build_packet(0x00, compression_handler=conn.compression))

    def _send_login_start(self, conn: SyncConnection) -> None:
        """
        Send the Login Start packet in the current login-packet shape.

        :param SyncConnection conn: the open connection.
        """
        login_start: LoginStartPacket = LoginStartPacket(BOT_USERNAME, self.login_packet_mode)
        conn.send(login_start.build_packet(0x00, compression_handler=conn.compression))

    def _connection(self) -> SyncConnection:
        """
        Make a fresh connection with this query's settings.

        :return SyncConnection: an unopened connection.
        """
        return SyncConnection(self.address, self.port, self.timeout, self.proxy_type, self.proxy_address,
                              self.proxy_port)
