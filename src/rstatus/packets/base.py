import struct
import uuid
from typing import Optional, Union

from ..exceptions import ProtocolError
from ..utils.compression import CompressionHandler

MAX_VARINT_BYTES: int = 5
MAX_STRING_BYTES: int = 4 * 1024 * 1024


class MinecraftPacket:
    """Base class for Minecraft packets: builds a packet body and reads the primitive types off raw bytes."""

    def __init__(self) -> None:
        self.data: bytes = b''

    @staticmethod
    def encode_varint(value: int) -> bytes:
        """
        Encode an integer as a VarInt.

        :param int value: the integer to encode.
        :return bytes: the encoded VarInt.
        """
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
    def read_varint_from_data(data: bytes) -> tuple[int, int]:
        """
        Read a VarInt off the front of some data.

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

        string: str = data[index:index + string_length].decode('utf-8')
        return string, index + string_length

    @staticmethod
    def parse_chat(chat_data: Union[dict, str]) -> str:
        """
        Flatten a chat component (text, extra parts and translate keys) into plain text.

        :param Union[dict, str] chat_data: a chat component, as a string or a component dict.
        :return str: the plain text it carries.
        """
        if isinstance(chat_data, str):
            return chat_data

        if isinstance(chat_data, dict):
            text: str = ''

            if 'text' in chat_data:
                text += str(chat_data['text'])

            if isinstance(chat_data.get('extra'), list):
                for item in chat_data['extra']:
                    text += MinecraftPacket.parse_chat(item)

            if 'translate' in chat_data:
                with_list: list = chat_data.get('with', [])
                text += f"{chat_data['translate']}: {' '.join(map(str, with_list))}"

            return text

        return str(chat_data)
