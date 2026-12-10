import asyncio
import logging
from typing import Optional

from ..exceptions import ConnectionClosedError, ProtocolError
from ..packets.base import MAX_VARINT_BYTES, MinecraftPacket
from ..utils.compression import CompressionHandler

_log = logging.getLogger('rstatus')


class AsyncConnection:
    """One non-blocking TCP connection to a Java server, for a status query on the event loop."""

    def __init__(self, address: str, port: int, timeout: float) -> None:
        """
        :param str address: the resolved server address.
        :param int port: the server port.
        :param float timeout: how long to wait for the connection, a send, or one whole packet, in seconds.
        """
        self.address: str = address
        self.port: int = port
        self.timeout: float = timeout
        self.read_timeout: float = timeout
        self.reader: Optional[asyncio.StreamReader] = None
        self.writer: Optional[asyncio.StreamWriter] = None
        self.compression: CompressionHandler = CompressionHandler()

    async def connect_tcp(self) -> None:
        """Open the TCP connection, giving up after the timeout."""
        self.reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(self.address, self.port), timeout=self.timeout)
        _log.debug('connected (async tcp) to %s:%s', self.address, self.port)

    def set_read_timeout(self, seconds: float) -> None:
        """
        Change how long the next whole packet may take to arrive.

        :param float seconds: the new timeout, in seconds.
        """
        self.read_timeout = seconds

    async def send(self, data: bytes) -> None:
        """
        Write bytes and wait for them to drain.

        :param bytes data: the bytes to send.
        """
        writer: asyncio.StreamWriter = self._require_writer()
        writer.write(data)
        await asyncio.wait_for(writer.drain(), timeout=self.timeout)

    async def read_packet(self) -> bytes:
        """
        Read one whole framed packet, decompressing it when compression is on.

        The whole packet must arrive within the read timeout, so a server that trickles bytes cannot hold the
        connection open for long.

        :return bytes: the packet body.
        """
        return await asyncio.wait_for(self._read_whole_packet(), timeout=self.read_timeout)

    async def close(self) -> None:
        """Close the connection, ignoring an error raised while it shuts down."""
        if self.writer is None:
            return

        self.writer.close()

        try:
            await asyncio.wait_for(self.writer.wait_closed(), timeout=self.timeout)

        except asyncio.TimeoutError:
            # A peer that never takes the last bytes must not hold the close open
            self.writer.transport.abort()

        except OSError:
            pass

        self.reader = None
        self.writer = None

    async def __aenter__(self) -> 'AsyncConnection':
        """
        Enter a context that closes the connection on exit.

        :return AsyncConnection: this connection.
        """
        return self

    async def __aexit__(self, *exc: object) -> None:
        """
        Close the connection when the context ends.

        :param object exc: the exception kind, value and traceback, ignored.
        """
        await self.close()

    async def _read_whole_packet(self) -> bytes:
        """
        Read one framed packet with no time limit of its own; read_packet puts one around it.

        :return bytes: the packet body.
        """
        packet_length: int = await self._read_varint()
        MinecraftPacket.check_packet_length(packet_length)

        try:
            packet_data: bytes = await self._require_reader().readexactly(packet_length)

        except asyncio.IncompleteReadError as ex:
            raise ConnectionClosedError(f'connection closed with {len(ex.partial)} of {packet_length} bytes read') \
                from ex

        return MinecraftPacket.read_body(packet_data, self.compression)

    async def _read_varint(self) -> int:
        """
        Read a VarInt one byte at a time off the stream.

        :return int: the VarInt value.
        """
        raw: bytes = b''

        while True:
            try:
                byte: bytes = await self._require_reader().readexactly(1)

            except asyncio.IncompleteReadError as ex:
                raise ConnectionClosedError('connection closed while reading a VarInt') from ex

            raw += byte

            if not byte[0] & 0x80:
                break

            if len(raw) >= MAX_VARINT_BYTES:
                raise ProtocolError('VarInt is too big (more than 5 bytes)')

        value, _ = MinecraftPacket.read_varint_from_data(raw)
        return value

    def _require_reader(self) -> asyncio.StreamReader:
        """
        Return the open reader, or fail when there is none.

        :return asyncio.StreamReader: the open reader.
        """
        if self.reader is None:
            raise ConnectionClosedError('the connection is not open')

        return self.reader

    def _require_writer(self) -> asyncio.StreamWriter:
        """
        Return the open writer, or fail when there is none.

        :return asyncio.StreamWriter: the open writer.
        """
        if self.writer is None:
            raise ConnectionClosedError('the connection is not open')

        return self.writer


class _PongProtocol(asyncio.DatagramProtocol):
    """Hands the first datagram it receives to a future, for a one-shot Bedrock ping."""

    def __init__(self, future: 'asyncio.Future[bytes]') -> None:
        """
        :param asyncio.Future[bytes] future: the future the datagram is given to.
        """
        self.future: asyncio.Future[bytes] = future

    def datagram_received(self, data: bytes, addr: object) -> None:
        """
        Give the datagram to the future.

        :param bytes data: the datagram received.
        :param object addr: where it came from, ignored.
        """
        if not self.future.done():
            self.future.set_result(data)

    def error_received(self, exc: Exception) -> None:
        """
        Pass a socket error on to the future.

        :param Exception exc: the error the socket reported.
        """
        if not self.future.done():
            self.future.set_exception(exc)


async def bedrock_ping(address: str, port: int, timeout: float, packet: bytes) -> bytes:
    """
    Send one Unconnected Ping and wait for the first datagram back, on the event loop.

    :param str address: the server address.
    :param int port: the Bedrock server port.
    :param float timeout: how long to wait for the pong, in seconds.
    :param bytes packet: the ping datagram to send.
    :return bytes: the datagram received.
    """
    loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    future: asyncio.Future[bytes] = loop.create_future()
    transport, _ = await loop.create_datagram_endpoint(lambda: _PongProtocol(future), remote_addr=(address, port))

    try:
        transport.sendto(packet)
        return await asyncio.wait_for(future, timeout=timeout)

    finally:
        transport.close()
