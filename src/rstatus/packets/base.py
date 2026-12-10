import struct
import uuid
from typing import Optional

from ..exceptions import ProtocolError
from ..utils.compression import CompressionHandler, MAX_DECOMPRESSED_BYTES

MAX_VARINT_BYTES: int = 5
MAX_STRING_BYTES: int = 4 * 1024 * 1024
MAX_PACKET_BYTES: int = 2097151
MAX_CHAT_DEPTH: int = 64
_INT_MIN: int = -2 ** 31
_INT_MAX: int = 2 ** 31 - 1


class MinecraftPacket:
    """Base class for Minecraft packets: builds a packet body and reads the primitive types off raw bytes."""

    def __init__(self) -> None:
        self.data: bytes = b''

    @staticmethod
    def encode_varint(value: int) -> bytes:
        """
        Encode a signed 32-bit integer as a VarInt, a negative one in two's complement as the protocol does.

        :param int value: the integer to encode.
        :return bytes: the encoded VarInt.
        """
        if not _INT_MIN <= value <= _INT_MAX:
            raise ValueError(f'{value} does not fit in a VarInt')

        # Work on the unsigned 32-bit form, so a negative number ends after five bytes
        value &= 0xFFFFFFFF
        result: bytes = b''

        while True:
            byte: int = value & 0x7F
            value >>= 7

            if value != 0:
                byte |= 0x80

            result += struct.pack('B', byte)

            if value == 0:
                break

        return result

    @staticmethod
    def pack_data(data: bytes) -> bytes:
        """
        Prefix the data with its length as a VarInt.

        :param bytes data: the data to prefix.
        :return bytes: the length-prefixed data.
        """
        return MinecraftPacket.encode_varint(len(data)) + data

    @staticmethod
    def encode_string_varint(value: str) -> bytes:
        """
        Encode a string as a VarInt-length-prefixed UTF-8 string.

        :param str value: the string to encode.
        :return bytes: the encoded string.
        """
        encoded: bytes = value.encode('utf-8')
        return MinecraftPacket.encode_varint(len(encoded)) + encoded

    @staticmethod
    def encode_int(value: int) -> bytes:
        """
        Encode an integer as a 4-byte big-endian value.

        :param int value: the integer to encode.
        :return bytes: the encoded integer.
        """
        return struct.pack('>i', value)

    @staticmethod
    def encode_long(value: int) -> bytes:
        """
        Encode an integer as an 8-byte big-endian value.

        :param int value: the integer to encode.
        :return bytes: the encoded long.
        """
        return struct.pack('>q', value)

    @staticmethod
    def write_uuid(uuid_value: uuid.UUID) -> bytes:
        """
        Write a UUID as 16 big-endian bytes.

        :param uuid.UUID uuid_value: the UUID to write.
        :return bytes: the UUID bytes.
        """
        return uuid_value.bytes

    def build_packet(self, packet_id: int, compression_handler: Optional[CompressionHandler] = None) -> bytes:
        """
        Build the whole packet from its id and data, compressing it when compression is on and the threshold is met.

        :param int packet_id: the packet id.
        :param Optional[CompressionHandler] compression_handler: the compression state, or None when it is off.
        :return bytes: the full packet, ready to send.
        """
        packet_data: bytes = self.encode_varint(packet_id) + self.data

        if compression_handler is not None and compression_handler.compression_enabled:
            uncompressed_length: int = len(packet_data)

            if uncompressed_length >= compression_handler.compression_threshold:
                # Compress the body and prefix it with its real length
                compressed_data: bytes = compression_handler.compress(packet_data)
                data: bytes = self.encode_varint(uncompressed_length) + compressed_data

            else:
                # Below the threshold: a length of 0 means the body is not compressed
                data = self.encode_varint(0) + packet_data

            return self.encode_varint(len(data)) + data

        return self.pack_data(packet_data)

    @staticmethod
    def check_packet_length(length: int) -> None:
        """
        Refuse a packet length the protocol never sends, before anything is read for it.

        :param int length: the length a packet frame announced.
        """
        if not 0 < length <= MAX_PACKET_BYTES:
            raise ProtocolError(f'packet length out of range: {length}')

    @staticmethod
    def read_body(packet_data: bytes, compression: CompressionHandler) -> bytes:
        """
        Take a packet's body out of its compression wrapper, when compression is on.

        :param bytes packet_data: the packet as framed, without its length prefix.
        :param CompressionHandler compression: the connection's compression state.
        :return bytes: the packet body, starting with its id.
        """
        if not compression.compression_enabled:
            return packet_data

        data_length, index = MinecraftPacket.read_varint_from_data(packet_data)

        # A data length of 0 means the body was sent uncompressed
        if data_length == 0:
            return packet_data[index:]

        if not 0 < data_length <= MAX_DECOMPRESSED_BYTES:
            raise ProtocolError(f'compressed packet announces an impossible size: {data_length}')

        body: bytes = compression.decompress(packet_data[index:])

        if len(body) != data_length:
            raise ProtocolError(f'compressed packet announced {data_length} bytes but held {len(body)}')

        return body

    @staticmethod
    def read_varint_from_data(data: bytes) -> tuple[int, int]:
        """
        Read a signed 32-bit VarInt off the front of some data.

        :param bytes data: the data to read from.
        :return tuple[int, int]: the value, and how many bytes it took.
        """
        num_read: int = 0
        result: int = 0
        index: int = 0

        while True:
            if index >= len(data):
                raise ProtocolError('could not read a VarInt: the data ended early')

            byte: int = data[index]
            index += 1
            result |= (byte & 0x7F) << (7 * num_read)
            num_read += 1

            if num_read > MAX_VARINT_BYTES:
                raise ProtocolError('VarInt is too big (more than 5 bytes)')

            if not byte & 0x80:
                break

        # Keep the low 32 bits and read them as two's complement
        result &= 0xFFFFFFFF

        if result > _INT_MAX:
            result -= 2 ** 32

        return result, index

    @staticmethod
    def read_string_from_data(data: bytes) -> tuple[str, int]:
        """
        Read a VarInt-length-prefixed UTF-8 string off the front of some data.

        :param bytes data: the data to read from.
        :return tuple[str, int]: the string, and how many bytes it took in total.
        """
        string_length, index = MinecraftPacket.read_varint_from_data(data)

        if string_length < 0 or string_length > MAX_STRING_BYTES:
            raise ProtocolError(f'string length out of range: {string_length}')

        if index + string_length > len(data):
            raise ProtocolError(f'string of {string_length} bytes runs past the {len(data) - index} bytes left')

        try:
            string: str = data[index:index + string_length].decode('utf-8')

        except UnicodeDecodeError as ex:
            raise ProtocolError(f'string is not valid UTF-8: {ex.reason}') from None

        return string, index + string_length

    @staticmethod
    def parse_chat(chat_data: object) -> str:
        """
        Flatten a chat component (text, extra parts, lists and translate keys) into plain text.

        :param object chat_data: a chat component as decoded from JSON: a string, a component dict or a list.
        :return str: the plain text it carries.
        """
        return MinecraftPacket._flatten_chat(chat_data, 0)

    @staticmethod
    def _flatten_chat(chat_data: object, depth: int) -> str:
        """
        Flatten one level of a chat component, giving up on nesting deeper than any real server sends.

        :param object chat_data: the component at this level.
        :param int depth: how deep this level is.
        :return str: the plain text from this level down.
        """
        if isinstance(chat_data, str):
            return chat_data

        if chat_data is None or depth >= MAX_CHAT_DEPTH:
            return ''

        if isinstance(chat_data, list):
            return ''.join(MinecraftPacket._flatten_chat(part, depth + 1) for part in chat_data)

        if not isinstance(chat_data, dict):
            return str(chat_data)

        text: str = ''

        if 'text' in chat_data:
            text += MinecraftPacket._flatten_chat(chat_data['text'], depth + 1)

        if isinstance(chat_data.get('extra'), list):
            for item in chat_data['extra']:
                text += MinecraftPacket._flatten_chat(item, depth + 1)

        if isinstance(chat_data.get('translate'), str):
            arguments: object = chat_data.get('with', [])
            parts: list[str] = []

            if isinstance(arguments, list):
                parts = [MinecraftPacket._flatten_chat(argument, depth + 1) for argument in arguments]

            text += f"{chat_data['translate']}: {' '.join(parts)}"

        return text
