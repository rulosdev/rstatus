import asyncio
import json
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from typing import Callable, Optional

import pytest

from rstatus import AsyncRStatusClient, RStatusClient
from rstatus.cli import main
from rstatus.protocol.version import ProtocolVersion
from rstatus.utils.response import BotResponse

MAGIC: bytes = b'\x00\xff\xff\x00\xfe\xfe\xfe\xfe\xfd\xfd\xfd\xfd\x12\x34\x56\x78'
STATUS: dict = {
    'description': {'text': 'Fake ', 'color': 'green', 'extra': [{'text': 'server'}]},
    'version': {'name': 'Paper 1.21.4', 'protocol': 769},
    'players': {'online': 2, 'max': 20, 'sample': [{'name': 'Tarima', 'id': '0'}]},
}
WHITELIST_KICK: dict = {'translate': 'multiplayer.disconnect.not_whitelisted'}
BEDROCK_ID: bytes = b'MCPE;Fake Bedrock;800;1.21.80;3;10;4242;Lobby;Survival;1;19132;19133;'


def _varint(value: int) -> bytes:
    """
    Encode a non-negative VarInt, written apart from the library so the fakes do not lean on the code under test.

    :param int value: the number.
    :return bytes: its VarInt.
    """
    out: bytes = b''

    while True:
        byte: int = value & 0x7F
        value >>= 7
        out += bytes([byte | (0x80 if value else 0)])

        if not value:
            return out


def _string(text: str) -> bytes:
    """
    Encode a length-prefixed UTF-8 string.

    :param str text: the text.
    :return bytes: the encoded string.
    """
    data: bytes = text.encode('utf-8')
    return _varint(len(data)) + data


def _frame(body: bytes) -> bytes:
    """
    Prefix a packet body with its length.

    :param bytes body: the packet id and data.
    :return bytes: the framed packet.
    """
    return _varint(len(body)) + body


def _take_varint(data: bytes, index: int) -> tuple[int, int]:
    """
    Read a non-negative VarInt out of some data.

    :param bytes data: the data.
    :param int index: where the VarInt starts.
    :return tuple[int, int]: the number, and where the data after it starts.
    """
    value: int = 0
    shift: int = 0

    while True:
        byte: int = data[index]
        index += 1
        value |= (byte & 0x7F) << shift
        shift += 7

        if not byte & 0x80:
            return value, index


def _take_string(data: bytes, index: int) -> tuple[str, int]:
    """
    Read a length-prefixed UTF-8 string out of some data.

    :param bytes data: the data.
    :param int index: where the string starts.
    :return tuple[str, int]: the text, and where the data after it starts.
    """
    length, index = _take_varint(data, index)
    return data[index:index + length].decode('utf-8'), index + length


def _read_frame(conn: socket.socket) -> bytes:
    """
    Read one framed packet off a socket.

    :param socket.socket conn: the connection.
    :return bytes: the packet body.
    """
    raw_length: bytes = b''

    while not raw_length or raw_length[-1] & 0x80:
        byte: bytes = conn.recv(1)

        if not byte:
            raise ConnectionError('closed')

        raw_length += byte

    length, _ = _take_varint(raw_length, 0)
    body: bytes = b''

    while len(body) < length:
        chunk: bytes = conn.recv(length - len(body))

        if not chunk:
            raise ConnectionError('closed')

        body += chunk

    return body


def _recv_exactly(conn: socket.socket, size: int) -> bytes:
    """
    Read an exact number of bytes off a socket.

    :param socket.socket conn: the connection.
    :param int size: how many bytes to read.
    :return bytes: the bytes read.
    """
    data: bytes = b''

    while len(data) < size:
        chunk: bytes = conn.recv(size - len(data))

        if not chunk:
            raise ConnectionError('closed')

        data += chunk

    return data


def _pipe(source: socket.socket, destination: socket.socket) -> None:
    """
    Copy bytes from one socket to another until the source closes or either fails.

    :param socket.socket source: where the bytes come from.
    :param socket.socket destination: where they go.
    """
    try:
        while True:
            chunk: bytes = source.recv(4096)

            if not chunk:
                return

            destination.sendall(chunk)

    except OSError:
        return


def _unused_port() -> int:
    """
    Find a local TCP port nothing listens on.

    :return int: the port.
    """
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class FakeJavaServer:
    """A Java server on 127.0.0.1 that answers status pings and logins the way a test sets it up."""

    def __init__(self, status: Optional[dict] = None, answer_ping: bool = True, raw_reply: Optional[bytes] = None,
                 kick: Optional[dict] = None, trickle: bool = False, plugin_flood: Optional[float] = None) -> None:
        """
        :param Optional[dict] status: the status JSON to answer with, or None for the default one.
        :param bool answer_ping: whether to answer the Ping Request after the status.
        :param Optional[bytes] raw_reply: bytes to send instead of a status response, or None to send a real one.
        :param Optional[dict] kick: the disconnect reason a login gets, or None for the whitelist one.
        :param bool trickle: whether to send the status one byte every 0.2 seconds, never finishing in time.
        :param Optional[float] plugin_flood: seconds between Login Plugin Requests sent forever instead of a kick, or
            None to kick at once.
        """
        self.status: dict = status if status is not None else STATUS
        self.answer_ping: bool = answer_ping
        self.raw_reply: Optional[bytes] = raw_reply
        self.trickle: bool = trickle
        self.plugin_flood: Optional[float] = plugin_flood
        self.kick: dict = kick if kick is not None else WHITELIST_KICK
        self.handshakes: list[tuple[int, str, int, int]] = []
        self.login_starts: list[bytes] = []
        self.pongs: int = 0
        self.listener: socket.socket = socket.create_server(('127.0.0.1', 0))
        self.port: int = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        """Stop listening."""
        self.listener.close()

    def _accept(self) -> None:
        """Take connections until the listener closes, each on its own thread."""
        while True:
            try:
                conn, _ = self.listener.accept()

            except OSError:
                return

            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        """
        Hold one conversation, then close the connection.

        :param socket.socket conn: the connection.
        """
        with conn:
            conn.settimeout(5)

            try:
                self._converse(conn)

            except OSError:
                pass

    def _converse(self, conn: socket.socket) -> None:
        """
        Read the handshake and answer the status or the login that follows it.

        :param socket.socket conn: the connection.
        """
        handshake: bytes = _read_frame(conn)
        _, index = _take_varint(handshake, 0)
        protocol, index = _take_varint(handshake, index)
        host, index = _take_string(handshake, index)
        port: int = struct.unpack_from('>H', handshake, index)[0]
        next_state, _ = _take_varint(handshake, index + 2)
        self.handshakes.append((protocol, host, port, next_state))

        if next_state == 2:
            self.login_starts.append(_read_frame(conn))

            if self.plugin_flood is not None:
                self._flood_plugin_requests(conn, self.plugin_flood)
                return

            conn.sendall(_frame(_varint(0x00) + _string(json.dumps(self.kick))))
            return

        # The status request carries nothing but its id
        _read_frame(conn)

        if self.raw_reply is not None:
            conn.sendall(self.raw_reply)
            return

        if self.trickle:
            # Announce 100 bytes, then send them too slowly for any timeout to cover the whole packet
            conn.sendall(b'\x64')

            for _ in range(100):
                time.sleep(0.2)
                conn.sendall(b'\x00')

            return

        conn.sendall(_frame(_varint(0x00) + _string(json.dumps(self.status))))

        if self.answer_ping:
            conn.sendall(_frame(_read_frame(conn)))
            self.pongs += 1


    @staticmethod
    def _flood_plugin_requests(conn: socket.socket, interval: float) -> None:
        """
        Keep the login going with Login Plugin Requests and never give an outcome.

        :param socket.socket conn: the connection.
        :param float interval: seconds between requests.
        """
        for message_id in range(1000):
            conn.sendall(_frame(_varint(0x04) + _varint(message_id) + _string('fake:channel')))
            time.sleep(interval)


class FakeBedrockServer:
    """A Bedrock server on 127.0.0.1 that answers every Unconnected Ping with a fixed Unconnected Pong."""

    def __init__(self) -> None:
        self.sock: socket.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.port: int = self.sock.getsockname()[1]
        self.pings: list[bytes] = []
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self) -> None:
        """Stop answering."""
        self.sock.close()

    def _serve(self) -> None:
        """Answer pings until the socket closes."""
        while True:
            try:
                data, sender = self.sock.recvfrom(2048)

            except OSError:
                return

            self.pings.append(data)

            if data[:1] != b'\x01' or data[9:25] != MAGIC:
                continue

            # The pong echoes the ping's timestamp, then names the server
            pong: bytes = b'\x1c' + data[1:9] + struct.pack('>Q', 4242) + MAGIC
            pong += struct.pack('>H', len(BEDROCK_ID)) + BEDROCK_ID
            self.sock.sendto(pong, sender)


class FakeSocks5Proxy:
    """A SOCKS5 proxy on the loopback that notes each CONNECT request and relays it to that port on 127.0.0.1."""

    def __init__(self, host: str) -> None:
        """
        :param str host: the loopback address to listen on, '127.0.0.1' or '::1'.
        """
        family: socket.AddressFamily = socket.AF_INET6 if ':' in host else socket.AF_INET
        self.requests: list[tuple[int, str, int]] = []
        self.listener: socket.socket = socket.create_server((host, 0), family=family)
        self.port: int = self.listener.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self) -> None:
        """Stop listening."""
        self.listener.close()

    def _accept(self) -> None:
        """Take connections until the listener closes, each on its own thread."""
        while True:
            try:
                conn, _ = self.listener.accept()

            except OSError:
                return

            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        """
        Read one CONNECT request, note it, and relay the connection.

        :param socket.socket conn: the client's connection.
        """
        with conn:
            conn.settimeout(5)

            try:
                # Greeting: accept no authentication
                methods: int = _recv_exactly(conn, 2)[1]
                _recv_exactly(conn, methods)
                conn.sendall(b'\x05\x00')

                # Request: the address type says whether a name or an IP follows
                kind: int = _recv_exactly(conn, 4)[3]

                if kind == 3:
                    host: str = _recv_exactly(conn, _recv_exactly(conn, 1)[0]).decode('ascii')

                else:
                    family: socket.AddressFamily = socket.AF_INET if kind == 1 else socket.AF_INET6
                    host = socket.inet_ntop(family, _recv_exactly(conn, 4 if kind == 1 else 16))

                port: int = struct.unpack('>H', _recv_exactly(conn, 2))[0]
                self.requests.append((kind, host, port))

                with socket.create_connection(('127.0.0.1', port), timeout=5) as upstream:
                    conn.sendall(b'\x05\x00\x00\x01' + bytes(6))
                    threading.Thread(target=_pipe, args=(upstream, conn), daemon=True).start()
                    _pipe(conn, upstream)

            except OSError:
                return


@pytest.fixture
def java_server() -> Iterator[Callable[..., FakeJavaServer]]:
    """
    Start fake Java servers on demand, and stop them when the test ends.

    :return Iterator[Callable[..., FakeJavaServer]]: a function that starts one with the options given.
    """
    servers: list[FakeJavaServer] = []

    def start(**options: object) -> FakeJavaServer:
        """
        Start one fake Java server.

        :param object options: the FakeJavaServer options.
        :return FakeJavaServer: the running server.
        """
        server: FakeJavaServer = FakeJavaServer(**options)  # type: ignore[arg-type]
        servers.append(server)
        return server

    yield start

    for server in servers:
        server.close()


@pytest.fixture
def bedrock_server() -> Iterator[FakeBedrockServer]:
    """
    Start a fake Bedrock server, and stop it when the test ends.

    :return Iterator[FakeBedrockServer]: the running server.
    """
    server: FakeBedrockServer = FakeBedrockServer()
    yield server
    server.close()


def test_sync_status_reads_the_fake_server(java_server: Callable[..., FakeJavaServer]) -> None:
    """The sync client reads the MOTD with its colours, the version, the players and a ping from a Pong."""
    server: FakeJavaServer = java_server()
    data = RStatusClient(f'localhost:{server.port}').get_java_server_data(bot=False)

    assert data is not None
    assert data.motd.original == '§aFake server'
    assert data.motd.plain == 'Fake server'
    assert data.version.version_name == '1.21.4'
    assert data.players.players == 'Tarima'
    assert data.ping >= 0
    assert server.pongs == 1


def test_handshake_announces_the_name_and_the_newest_protocol(java_server: Callable[..., FakeJavaServer]) -> None:
    """The status handshake names the host as typed, not its address, and the newest known protocol."""
    server: FakeJavaServer = java_server()
    RStatusClient(f'localhost:{server.port}').get_java_server_data(bot=False)

    assert server.handshakes == [(ProtocolVersion.get_latest_protocol(), 'localhost', server.port, 1)]


def test_ping_falls_back_when_no_pong_comes(java_server: Callable[..., FakeJavaServer]) -> None:
    """A server that closes after the status still gives a result, timed by the status itself."""
    server: FakeJavaServer = java_server(answer_ping=False)
    data = RStatusClient(f'localhost:{server.port}').get_java_server_data(bot=False)

    assert data is not None
    assert data.ping >= 0


@pytest.mark.parametrize('reply', [
    _frame(_varint(0x00) + _string('not json')),
    _frame(_varint(0x00) + _string('[1, 2]')),
    _frame(_varint(0x00) + _varint(2) + b'\xff\xfe'),
    _frame(_varint(0x05) + _string('{}')),
    _varint(2097152) + b'x',
    b'\xff\xff\xff\xff\xff\x01',
], ids=['not-json', 'json-array', 'not-utf8', 'wrong-id', 'oversized', 'endless-varint'])
def test_a_broken_reply_gives_none_not_an_error(java_server: Callable[..., FakeJavaServer], reply: bytes) -> None:
    """
    Both clients turn a broken status reply into None instead of raising.

    :param Callable[..., FakeJavaServer] java_server: starts a fake server.
    :param bytes reply: what the server sends instead of a status response.
    """
    server: FakeJavaServer = java_server(raw_reply=reply)
    target: str = f'localhost:{server.port}'

    assert RStatusClient(target).get_java_server_data(bot=False) is None
    assert asyncio.run(AsyncRStatusClient(target).get_java_server_data(bot=False)) is None


def test_a_trickling_server_cannot_hold_a_query(java_server: Callable[..., FakeJavaServer]) -> None:
    """A server that sends its packet a byte at a time is dropped once the timeout passes, not after every byte."""
    server: FakeJavaServer = java_server(trickle=True)
    target: str = f'localhost:{server.port}'
    started: float = time.perf_counter()

    assert RStatusClient(target, timeout=0.5).get_java_server_data() is None
    assert asyncio.run(AsyncRStatusClient(target, timeout=0.5).get_java_server_data()) is None
    assert time.perf_counter() - started < 3


def test_async_status_reads_the_fake_server(java_server: Callable[..., FakeJavaServer]) -> None:
    """The async client reads the status, announces the host name and measures the ping with a Pong."""
    server: FakeJavaServer = java_server()
    client: AsyncRStatusClient = AsyncRStatusClient(f'localhost:{server.port}')
    data = asyncio.run(client.get_java_server_data(bot=False))

    assert data is not None
    assert data.version.version_name == '1.21.4'
    assert client.server_host == 'localhost'
    assert server.handshakes[0][1] == 'localhost'
    assert server.pongs == 1


def test_async_queries_many_servers_at_once(java_server: Callable[..., FakeJavaServer]) -> None:
    """Several servers queried together with gather all answer."""
    servers: list[FakeJavaServer] = [java_server() for _ in range(5)]

    async def query_all() -> list:
        """
        Query every fake server at once.

        :return list: their answers, in order.
        """
        clients: list[AsyncRStatusClient] = [AsyncRStatusClient(f'localhost:{server.port}') for server in servers]
        return list(await asyncio.gather(*(client.get_java_server_data(bot=False) for client in clients)))

    assert all(data is not None for data in asyncio.run(query_all()))


@pytest.mark.parametrize(('protocol', 'tail'), [
    (47, b''),
    (761, b'\x00'),
    (778, uuid.uuid3(uuid.NAMESPACE_DNS, 'Tarima').bytes),
])
def test_login_probe_sends_the_login_start_its_protocol_expects(java_server: Callable[..., FakeJavaServer],
                                                                protocol: int, tail: bytes) -> None:
    """
    The login probe logs in with the server's protocol, sends the Login Start shape for it once, and labels the kick.

    :param Callable[..., FakeJavaServer] java_server: starts a fake server.
    :param int protocol: the protocol the fake server reports.
    :param bytes tail: what the Login Start must carry after the name.
    """
    server: FakeJavaServer = java_server(status={**STATUS, 'version': {'name': 'Fake', 'protocol': protocol}})
    data = RStatusClient(f'localhost:{server.port}').get_java_server_data(bot=True)

    assert data is not None
    assert data.bot_response == BotResponse.WHITELIST
    assert server.handshakes[1] == (protocol, 'localhost', server.port, 2)
    assert server.login_starts == [_varint(0x00) + _string('Tarima') + tail]


def test_no_query_logs_in_unless_asked(java_server: Callable[..., FakeJavaServer]) -> None:
    """With no bot argument, neither client logs in: the server sees only status handshakes."""
    server: FakeJavaServer = java_server()
    target: str = f'localhost:{server.port}'
    answers: list = [
        RStatusClient(target).get_server_data(),
        RStatusClient(target).get_java_server_data(),
        asyncio.run(AsyncRStatusClient(target).get_server_data()),
        asyncio.run(AsyncRStatusClient(target).get_java_server_data()),
    ]

    assert all(data is not None and data.bot_response == '' for data in answers)
    assert server.login_starts == []
    assert all(handshake[3] == 1 for handshake in server.handshakes)


def test_async_login_probe_labels_the_kick(java_server: Callable[..., FakeJavaServer]) -> None:
    """The async client's login probe, run in a thread, gives the same label."""
    server: FakeJavaServer = java_server()
    data = asyncio.run(AsyncRStatusClient(f'localhost:{server.port}').get_java_server_data(bot=True))

    assert data is not None
    assert data.bot_response == BotResponse.WHITELIST


@pytest.mark.parametrize('interval', [0.2, 0.0])
def test_a_login_that_never_ends_cannot_hold_the_probe(java_server: Callable[..., FakeJavaServer],
                                                       interval: float) -> None:
    """
    A server that keeps sending Login Plugin Requests, slowly or as fast as it can, is dropped within the timeout.

    :param Callable[..., FakeJavaServer] java_server: starts a fake server.
    :param float interval: seconds between the server's requests.
    """
    server: FakeJavaServer = java_server(plugin_flood=interval)
    started: float = time.perf_counter()
    data = RStatusClient(f'localhost:{server.port}', timeout=1).get_java_server_data(bot=True)

    assert data is not None
    assert data.bot_response.startswith('Connection failed')
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize('proxy_host', ['127.0.0.1', '::1'])
def test_a_query_reaches_the_server_through_the_proxy_by_name(java_server: Callable[..., FakeJavaServer],
                                                              proxy_host: str) -> None:
    """
    Both clients query through a SOCKS5 proxy on IPv4 or IPv6, and hand it the name, not an address, to resolve.

    :param Callable[..., FakeJavaServer] java_server: starts a fake server.
    :param str proxy_host: the proxy's loopback address.
    """
    try:
        proxy: FakeSocks5Proxy = FakeSocks5Proxy(proxy_host)

    except OSError:
        pytest.skip(f'cannot listen on {proxy_host}')

    server: FakeJavaServer = java_server()
    settings: dict = {'proxy_type': 'socks5', 'proxy_address': proxy_host, 'proxy_port': proxy.port}
    target: str = f'localhost:{server.port}'

    try:
        answers: list = [
            RStatusClient(target, **settings).get_java_server_data(),
            asyncio.run(AsyncRStatusClient(target, **settings).get_java_server_data()),
        ]

    finally:
        proxy.close()

    for data in answers:
        assert data is not None
        assert data.players.online == 2

    assert proxy.requests
    assert all(request == (3, 'localhost', server.port) for request in proxy.requests)
    assert all(handshake[1] == 'localhost' for handshake in server.handshakes)


def test_a_proxied_query_never_goes_direct(java_server: Callable[..., FakeJavaServer]) -> None:
    """When the proxy cannot be reached, both clients give None and nothing reaches the server directly."""
    server: FakeJavaServer = java_server()
    target: str = f'localhost:{server.port}'
    proxy: dict = {'proxy_type': 'socks5', 'proxy_address': '127.0.0.1', 'proxy_port': _unused_port()}

    assert RStatusClient(target, **proxy).get_java_server_data(bot=False) is None
    assert asyncio.run(AsyncRStatusClient(target, **proxy).get_java_server_data(bot=False)) is None
    assert server.handshakes == []


def test_bedrock_status_reads_the_fake_server(bedrock_server: FakeBedrockServer) -> None:
    """Both clients read the Bedrock MOTD, players and game mode from the pong."""
    target: str = f'localhost:{bedrock_server.port}'
    answers: list = [
        RStatusClient(target).get_bedrock_server_data(),
        asyncio.run(AsyncRStatusClient(target).get_bedrock_server_data()),
    ]

    for data in answers:
        assert data is not None
        assert data.motd.plain == 'Fake Bedrock'
        assert (data.players.online, data.players.max) == (3, 10)
        assert data.gamemode == 'Survival'


def test_bedrock_sends_nothing_behind_a_proxy(bedrock_server: FakeBedrockServer) -> None:
    """With a proxy set, not a single datagram reaches the Bedrock server."""
    client: RStatusClient = RStatusClient(f'localhost:{bedrock_server.port}', proxy_type='socks5',
                                          proxy_address='127.0.0.1', proxy_port=1080)

    assert client.get_bedrock_server_data() is None

    time.sleep(0.2)

    assert bedrock_server.pings == []


def test_bedrock_to_a_closed_port_fails_at_once() -> None:
    """A Bedrock ping to a port nothing listens on fails at once on both clients, instead of waiting out the timeout."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(('127.0.0.1', 0))
        closed_port: int = probe.getsockname()[1]

    target: str = f'127.0.0.1:{closed_port}'
    started: float = time.perf_counter()

    assert RStatusClient(target, timeout=3).get_bedrock_server_data() is None
    assert asyncio.run(AsyncRStatusClient(target, timeout=3).get_bedrock_server_data()) is None
    assert time.perf_counter() - started < 1


def test_cli_prints_json_and_exits_zero(java_server: Callable[..., FakeJavaServer],
                                        capsys: pytest.CaptureFixture) -> None:
    """--json prints the whole answer with its edition, and the exit code is 0."""
    server: FakeJavaServer = java_server()

    assert main([f'localhost:{server.port}', '--edition', 'java', '--json']) == 0

    document: dict = json.loads(capsys.readouterr().out)

    assert document['edition'] == 'java'
    assert document['players']['online'] == 2


def test_cli_prints_a_summary(java_server: Callable[..., FakeJavaServer], capsys: pytest.CaptureFixture) -> None:
    """Without --json the CLI prints the MOTD with no codes, the players and the version."""
    server: FakeJavaServer = java_server()

    assert main([f'localhost:{server.port}', '-e', 'java']) == 0

    out: str = capsys.readouterr().out

    assert 'Fake server' in out
    assert '2 / 20' in out
    assert '1.21.4' in out


def test_cli_prints_no_control_characters_from_the_server(java_server: Callable[..., FakeJavaServer],
                                                         capsys: pytest.CaptureFixture) -> None:
    """Escape sequences in a MOTD, which could retitle or clear the terminal, never reach it."""
    server: FakeJavaServer = java_server(status={**STATUS, 'description': '\x1b]0;pwned\x07\x1b[2JHello\x9b31m'})

    assert main([f'localhost:{server.port}', '-e', 'java']) == 0

    out: str = capsys.readouterr().out

    assert 'Hello' in out
    assert not any(ord(char) < 32 and char != '\n' or 127 <= ord(char) < 160 for char in out)


@pytest.mark.parametrize('json_flag', [[], ['--json']])
def test_cli_survives_an_output_that_is_not_utf8(java_server: Callable[..., FakeJavaServer],
                                                 json_flag: list[str]) -> None:
    """
    A terminal that cannot show a character, such as a cp1252 console on Windows, gets a stand-in, not a crash.

    :param Callable[..., FakeJavaServer] java_server: starts a fake server.
    :param list[str] json_flag: the flag that picks JSON output, or none for the summary.
    """
    server: FakeJavaServer = java_server(status={**STATUS, 'description': '✦ Stars ✦'})
    environment: dict = {**os.environ, 'PYTHONIOENCODING': 'cp1252'}
    done: subprocess.CompletedProcess = subprocess.run(
        [sys.executable, '-m', 'rstatus', f'localhost:{server.port}', '-e', 'java', *json_flag],
        capture_output=True, env=environment, timeout=30,
    )

    assert done.returncode == 0, done.stderr
    assert b'Stars' in done.stdout


def test_cli_exit_codes_for_silence_and_bad_input() -> None:
    """A server that does not answer exits 1, and a target that cannot be read exits 2."""
    assert main([f'127.0.0.1:{_unused_port()}', '-e', 'java', '-t', '0.5']) == 1
    assert main(['example.com:notaport']) == 2
    assert main(['not a host']) == 2

    for timeout in ('-1', '0', 'nan', 'inf'):
        assert main(['127.0.0.1', '-t', timeout]) == 2
