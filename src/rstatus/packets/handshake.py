import struct

from .base import MinecraftPacket


class HandshakePacket(MinecraftPacket):
    """The handshake packet that opens a connection and says which state comes next."""

    def __init__(self, protocol_version: int, server_address: str, server_port: int, next_state: int) -> None:
        """
        :param int protocol_version: the protocol version to announce.
        :param str server_address: the address the client is connecting to.
        :param int server_port: the port the client is connecting to.
        :param int next_state: the state to move to (1 for status, 2 for login).
        """
        super().__init__()
        self.data += self.encode_varint(protocol_version)
        self.data += self.encode_string_varint(server_address)
        self.data += struct.pack('>H', server_port)
        self.data += self.encode_varint(next_state)
