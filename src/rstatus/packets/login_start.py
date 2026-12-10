import uuid

from .base import MinecraftPacket


class LoginStartPacket(MinecraftPacket):
    """The Login Start packet, in one of the shapes different protocol versions expect."""

    NAME_ONLY: int = 0
    EMPTY: int = 1
    NAME_TWO_FLAGS: int = 2
    NAME_UUID: int = 3
    NAME_UUID_FLAG: int = 4
    NAME_ONE_FLAG: int = 5

    def __init__(self, username: str, login_packet_mode: int) -> None:
        """
        :param str username: the username to log in with.
        :param int login_packet_mode: which shape of the packet to build, one of the class's shape constants.
        """
        super().__init__()
        player_uuid: uuid.UUID = uuid.uuid3(uuid.NAMESPACE_DNS, username)

        if login_packet_mode == self.NAME_ONLY:
            self.data += self.encode_string_varint(username)

        elif login_packet_mode == self.EMPTY:
            self.data += b'\x00'

        elif login_packet_mode == self.NAME_TWO_FLAGS:
            self.data += self.encode_string_varint(username)
            self.data += b'\x00\x00'

        elif login_packet_mode == self.NAME_UUID:
            self.data += self.encode_string_varint(username)
            self.data += self.write_uuid(player_uuid)

        elif login_packet_mode == self.NAME_UUID_FLAG:
            self.data += self.encode_string_varint(username)
            self.data += self.write_uuid(player_uuid)
            self.data += b'\x00'

        elif login_packet_mode == self.NAME_ONE_FLAG:
            self.data += self.encode_string_varint(username)
            self.data += b'\x00'

    @staticmethod
    def mode_for_protocol(protocol: int) -> int:
        """
        Pick the Login Start shape a protocol version expects.

        :param int protocol: the protocol the login uses.
        :return int: the shape constant: the name alone up to 1.18.2, a 'no signature' flag on 1.19, that flag and a
            'no UUID' flag on 1.19.1 and 1.19.2, a 'no UUID' flag from 1.19.3 to 1.20.1, and the UUID from 1.20.2 on.
        """
        if protocol >= 764:
            return LoginStartPacket.NAME_UUID

        if protocol >= 761:
            return LoginStartPacket.NAME_ONE_FLAG

        if protocol == 760:
            return LoginStartPacket.NAME_TWO_FLAGS

        if protocol == 759:
            return LoginStartPacket.NAME_ONE_FLAG

        return LoginStartPacket.NAME_ONLY
