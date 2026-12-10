import uuid

import pytest

from rstatus.exceptions import ProtocolError
from rstatus.packets.base import MAX_PACKET_BYTES, MinecraftPacket
from rstatus.packets.handshake import HandshakePacket
from rstatus.packets.login_start import LoginStartPacket
from rstatus.utils.compression import CompressionHandler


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


def test_negative_varint_is_five_bytes_and_reads_back() -> None:
    """A negative VarInt is written in two's complement, in five bytes, and reads back negative."""
    assert MinecraftPacket.encode_varint(-1) == b'\xff\xff\xff\xff\x0f'

    for value in (-1, -2147483648):
        decoded, read = MinecraftPacket.read_varint_from_data(MinecraftPacket.encode_varint(value))

        assert decoded == value
        assert read == 5


def test_varint_out_of_range_is_refused() -> None:
    """A number that does not fit in 32 bits is refused instead of written."""
    with pytest.raises(ValueError):
        MinecraftPacket.encode_varint(2 ** 31)


def test_string_that_is_not_utf8_is_a_protocol_error() -> None:
    """Bytes that are not UTF-8 are a protocol error, not a UnicodeDecodeError."""
    with pytest.raises(ProtocolError):
        MinecraftPacket.read_string_from_data(MinecraftPacket.encode_varint(2) + b'\xff\xfe')


def test_packet_length_outside_the_protocol_is_refused() -> None:
    """An empty or oversized packet length is refused before anything is read for it."""
    MinecraftPacket.check_packet_length(1)
    MinecraftPacket.check_packet_length(MAX_PACKET_BYTES)

    for length in (0, -1, MAX_PACKET_BYTES + 1):
        with pytest.raises(ProtocolError):
            MinecraftPacket.check_packet_length(length)


def test_read_body_undoes_compression() -> None:
    """A body sent compressed, or below the threshold, comes back as it was built."""
    compression: CompressionHandler = CompressionHandler()
    compression.enable_compression(64)

    for size in (8, 500):
        packet: MinecraftPacket = MinecraftPacket()
        packet.data = b'x' * size
        built: bytes = packet.build_packet(0x07, compression_handler=compression)
        length, index = MinecraftPacket.read_varint_from_data(built)

        assert MinecraftPacket.read_body(built[index:index + length], compression) == b'\x07' + b'x' * size


def test_read_body_refuses_a_wrong_size() -> None:
    """A compressed body that does not match the size it announced is refused."""
    compression: CompressionHandler = CompressionHandler()
    compression.enable_compression(64)
    lying: bytes = MinecraftPacket.encode_varint(999) + CompressionHandler.compress(b'short')

    with pytest.raises(ProtocolError):
        MinecraftPacket.read_body(lying, compression)


def test_parse_chat_reads_lists_and_translate_arguments() -> None:
    """A list of components and the components inside a translate's arguments all become text."""
    assert MinecraftPacket.parse_chat(['a', {'text': 'b'}]) == 'ab'
    assert MinecraftPacket.parse_chat({'translate': 'key', 'with': [{'text': 'x'}, 'y']}) == 'key: x y'


def test_parse_chat_survives_absurd_nesting() -> None:
    """A component nested far deeper than any server sends is cut off instead of overflowing the stack."""
    component: dict = {'text': 'top'}

    for _ in range(5000):
        component = {'text': '', 'extra': [component]}

    assert MinecraftPacket.parse_chat(component) == ''


@pytest.mark.parametrize(('protocol', 'mode'), [
    (47, LoginStartPacket.NAME_ONLY),
    (758, LoginStartPacket.NAME_ONLY),
    (759, LoginStartPacket.NAME_ONE_FLAG),
    (760, LoginStartPacket.NAME_TWO_FLAGS),
    (761, LoginStartPacket.NAME_ONE_FLAG),
    (763, LoginStartPacket.NAME_ONE_FLAG),
    (764, LoginStartPacket.NAME_UUID),
    (778, LoginStartPacket.NAME_UUID),
])
def test_login_start_shape_follows_the_protocol(protocol: int, mode: int) -> None:
    """
    Each protocol range gets the Login Start shape it expects.

    :param int protocol: the protocol to log in with.
    :param int mode: the shape it should get.
    """
    assert LoginStartPacket.mode_for_protocol(protocol) == mode


def test_login_start_one_flag_is_the_name_and_a_false_flag() -> None:
    """The one-flag shape is the name followed by a single false flag."""
    packet: LoginStartPacket = LoginStartPacket('Tarima', LoginStartPacket.NAME_ONE_FLAG)

    assert packet.data == MinecraftPacket.encode_string_varint('Tarima') + b'\x00'


def test_parse_chat_ignores_a_translate_that_is_not_text() -> None:
    """A translate key that is not a string is left out instead of being turned into text."""
    assert MinecraftPacket.parse_chat({'text': 'a', 'translate': [[1]]}) == 'a'
