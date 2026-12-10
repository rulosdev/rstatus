import uuid

from .base import MinecraftPacket


class LoginStartPacket(MinecraftPacket):
    """The Login Start packet, in one of several shapes different protocol versions expect."""

    def __init__(self, username: str, login_packet_mode: int) -> None:
        """
        :param str username: the username to log in with.
        :param int login_packet_mode: which shape of the packet to build (0 through 4).
        """
        super().__init__()

        if login_packet_mode == 0:
            self.data += self.encode_string_varint(username)

        if login_packet_mode == 1:
            self.data += b'\x00'

        if login_packet_mode == 2:
            self.data += self.encode_string_varint(username)
            self.data += b'\x00'
            self.data += b'\x00'

        if login_packet_mode == 3:
            self.data += self.encode_string_varint(username)
            player_uuid: uuid.UUID = uuid.uuid3(uuid.NAMESPACE_DNS, username)
            self.data += MinecraftPacket.write_uuid(player_uuid)

        if login_packet_mode == 4:
            self.data += self.encode_string_varint(username)
            player_uuid = uuid.uuid3(uuid.NAMESPACE_DNS, username)
            self.data += MinecraftPacket.write_uuid(player_uuid)
            self.data += b'\x00'
