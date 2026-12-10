import ipaddress
import logging
import socket
import time
from typing import Optional

import socks

from ..exceptions import ConnectionClosedError, ProtocolError
from ..packets.base import MAX_VARINT_BYTES, MinecraftPacket
from ..utils.compression import CompressionHandler

_log = logging.getLogger('rstatus')


class SyncConnection:
    """One blocking connection to a server: TCP for a Java query, UDP for a Bedrock ping."""

    def __init__(self, address: str, port: int, timeout: float, proxy_type: Optional[str] = None,
                 proxy_address: Optional[str] = None, proxy_port: Optional[int] = None) -> None:
        """
        :param str address: the server address to reach.
        :param int port: the server port to reach.
        :param float timeout: how long to wait for the connection, a send, or one whole packet, in seconds.
        :param Optional[str] proxy_type: 'socks4' or 'socks5' to tunnel a TCP query, or None for a direct connection.
        :param Optional[str] proxy_address: the proxy address, when a proxy is used.
        :param Optional[int] proxy_port: the proxy port, when a proxy is used.
        """
        self.address: str = address
        self.port: int = port
        self.timeout: float = timeout
        self.read_timeout: float = timeout
        self.proxy_type: Optional[str] = proxy_type
        self.proxy_address: Optional[str] = proxy_address
        self.proxy_port: Optional[int] = proxy_port
        self.sock: Optional[socket.socket] = None
        self.compression: CompressionHandler = CompressionHandler()

    def connect_tcp(self) -> None:
        """Open a TCP connection to the server, through the SOCKS proxy whenever one is set."""
        if self.proxy_type is not None:
            self.sock = self._open_proxy_socket()

        else:
            self.sock = socket.create_connection((self.address, self.port), timeout=self.timeout)

        self.sock.settimeout(self.timeout)
        _log.debug('connected (tcp) to %s:%s', self.address, self.port)

    def open_udp(self) -> None:
        """
        Open a UDP socket connected to the target, so only its datagrams come back and a closed port fails at once.
        """
        family: int = socket.AF_INET6 if self._is_ipv6() else socket.AF_INET
        self.sock = socket.socket(family, socket.SOCK_DGRAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect((self.address, self.port))
        _log.debug('opened (udp) socket for %s:%s', self.address, self.port)

    def set_read_timeout(self, seconds: float) -> None:
        """
        Change how long the next whole packet may take to arrive.

        :param float seconds: the new timeout, in seconds.
        """
        self.read_timeout = seconds

    def send(self, data: bytes) -> None:
        """
        Send bytes on the connected TCP socket.

        :param bytes data: the bytes to send.
        """
        sock: socket.socket = self._require_socket()
        sock.settimeout(self.timeout)
        sock.sendall(data)

    def send_datagram(self, data: bytes) -> None:
        """
        Send one datagram to the target on the UDP socket.

        :param bytes data: the datagram to send.
        """
        self._require_socket().send(data)

    def receive_datagram(self, bufsize: int = 4096) -> bytes:
        """
        Receive one datagram from the target on the UDP socket.

        :param int bufsize: the most bytes to read.
        :return bytes: the datagram received.
        """
        return self._require_socket().recv(bufsize)

    def read_packet(self) -> bytes:
        """
        Read one whole framed packet off the TCP socket, decompressing it when compression is on.

        The whole packet must arrive within the read timeout, so a server that trickles bytes cannot hold the
        connection open for long.

        :return bytes: the packet body.
        """
        deadline: float = time.monotonic() + self.read_timeout
        packet_length: int = self._read_varint(deadline)
        MinecraftPacket.check_packet_length(packet_length)
        return MinecraftPacket.read_body(self._read_exactly(packet_length, deadline), self.compression)

    def close(self) -> None:
        """Close the socket and forget it."""
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def __enter__(self) -> 'SyncConnection':
        """
        Enter a context that closes the connection on exit.

        :return SyncConnection: this connection.
        """
        return self

    def __exit__(self, *exc: object) -> None:
        """
        Close the connection when the context ends.

        :param object exc: the exception kind, value and traceback, ignored.
        """
        self.close()

    def _open_proxy_socket(self) -> socks.socksocket:
        """
        Connect to the server through the SOCKS proxy, over IPv4 or IPv6 as the proxy's address needs.

        :return socks.socksocket: the connected proxy socket.
        """
        kind: str = (self.proxy_type or '').lower()

        if not self.proxy_address or self.proxy_port is None:
            raise ValueError('a proxy needs both proxy_address and proxy_port')

        if kind == 'socks4':
            proxy_kind: int = socks.SOCKS4

        elif kind == 'socks5':
            proxy_kind = socks.SOCKS5

        else:
            raise ValueError('proxy type must be either "socks4" or "socks5"')

        sock: socks.socksocket = socks.create_connection((self.address, self.port), timeout=self.timeout,
                                                         proxy_type=proxy_kind, proxy_addr=self.proxy_address,
                                                         proxy_port=self.proxy_port, proxy_rdns=True)
        _log.debug('connected through %s proxy %s:%s', kind, self.proxy_address, self.proxy_port)
        return sock

    def _receive(self, size: int, deadline: float) -> bytes:
        """
        Receive up to some bytes, waiting no later than the deadline.

        :param int size: the most bytes to read.
        :param float deadline: the monotonic time by which the read must finish.
        :return bytes: the bytes read, empty when the server closed the connection.
        """
        remaining: float = deadline - time.monotonic()

        if remaining <= 0:
            raise TimeoutError(f'no whole packet within {self.read_timeout} seconds')

        sock: socket.socket = self._require_socket()
        sock.settimeout(remaining)
        return sock.recv(size)

    def _read_exactly(self, length: int, deadline: float) -> bytes:
        """
        Read exactly as many bytes as asked, or fail when the connection closes early or the deadline passes.

        :param int length: how many bytes to read.
        :param float deadline: the monotonic time by which the read must finish.
        :return bytes: the bytes read.
        """
        chunks: list[bytes] = []
        read: int = 0

        while read < length:
            chunk: bytes = self._receive(length - read, deadline)

            if not chunk:
                raise ConnectionClosedError(f'connection closed with {read} of {length} bytes read')

            chunks.append(chunk)
            read += len(chunk)

        return b''.join(chunks)

    def _read_varint(self, deadline: float) -> int:
        """
        Read a VarInt one byte at a time off the TCP socket.

        :param float deadline: the monotonic time by which the read must finish.
        :return int: the VarInt value.
        """
        raw: bytes = b''

        while True:
            byte: bytes = self._receive(1, deadline)

            if not byte:
                raise ConnectionClosedError('connection closed while reading a VarInt')

            raw += byte

            if not byte[0] & 0x80:
                break

            if len(raw) >= MAX_VARINT_BYTES:
                raise ProtocolError('VarInt is too big (more than 5 bytes)')

        value, _ = MinecraftPacket.read_varint_from_data(raw)
        return value

    def _require_socket(self) -> socket.socket:
        """
        Return the open socket, or fail when there is none.

        :return socket.socket: the open socket.
        """
        if self.sock is None:
            raise ConnectionClosedError('the connection is not open')

        return self.sock

    def _is_ipv6(self) -> bool:
        """
        Say whether the target address is an IPv6 literal.

        :return bool: True when the address parses as IPv6.
        """
        try:
            return ipaddress.ip_address(self.address).version == 6

        except ValueError:
            return False
