import uuid

import pytest

from rstatus.exceptions import ProtocolError
from rstatus.packets.base import MinecraftPacket
from rstatus.packets.handshake import HandshakePacket
from rstatus.packets.login_start import LoginStartPacket


def test_varint_round_trips() -> None:
    """Every VarInt encodes and reads back to the same value."""
    for value in (0, 1, 127, 128, 255, 2097151, 2147483647):
        encoded: bytes = MinecraftPacket.encode_varint(value)
        decoded, read = MinecraftPacket.read_varint_from_data(encoded)

        assert decoded == value
        assert read == len(encoded)


def test_varint_too_big_is_refused() -> None:
    """A VarInt longer than five bytes is refused."""
    with pytest.raises(ProtocolError):
        MinecraftPacket.read_varint_from_data(b'\x80\x80\x80\x80\x80\x80')


def test_varint_runs_out_is_refused() -> None:
    """A VarInt that never ends before the data does is refused."""
    with pytest.raises(ProtocolError):
        MinecraftPacket.read_varint_from_data(b'\x80\x80')


def test_string_round_trips() -> None:
    """A length-prefixed string encodes and reads back to the same value."""
    encoded: bytes = MinecraftPacket.encode_string_varint('hola €')
    value, read = MinecraftPacket.read_string_from_data(encoded)

    assert value == 'hola €'
    assert read == len(encoded)


def test_string_past_the_buffer_is_refused() -> None:
    """A string whose length runs past the data is refused instead of read."""
    truncated: bytes = MinecraftPacket.encode_varint(10) + b'abc'

    with pytest.raises(ProtocolError):
        MinecraftPacket.read_string_from_data(truncated)


def test_build_packet_prefixes_length_without_compression() -> None:
    """Without compression a packet is its body prefixed by that body's length."""
    packet: MinecraftPacket = MinecraftPacket()
    packet.data = b'hello'
    built: bytes = packet.build_packet(0x00)
    length, index = MinecraftPacket.read_varint_from_data(built)

    assert length == len(built) - index
    assert built[index] == 0x00


def test_parse_chat_flattens_text_and_extra() -> None:
    """A chat component flattens its text and its extra parts in order."""
    component: dict = {'text': 'a', 'extra': [{'text': 'b'}, 'c']}

    assert MinecraftPacket.parse_chat(component) == 'abc'


def test_handshake_carries_its_fields() -> None:
    """A handshake packet ends with the next-state VarInt it was given."""
    handshake: HandshakePacket = HandshakePacket(769, 'example.com', 25565, 1)

    assert handshake.data.endswith(MinecraftPacket.encode_varint(1))


def test_login_start_mode_three_appends_a_uuid() -> None:
    """Login-start mode 3 appends the 16 UUID bytes after the username."""
    packet: LoginStartPacket = LoginStartPacket('Tarima', 3)
    expected: bytes = uuid.uuid3(uuid.NAMESPACE_DNS, 'Tarima').bytes

    assert packet.data.endswith(expected)
