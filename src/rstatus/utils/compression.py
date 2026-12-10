import zlib

from ..exceptions import ProtocolError

MAX_DECOMPRESSED_BYTES: int = 8 * 1024 * 1024


class CompressionHandler:
    """Holds whether packet compression is on and does the zlib work when it is."""

    def __init__(self) -> None:
        self.compression_enabled: bool = False
        self.compression_threshold: int = -1

    def enable_compression(self, threshold: int) -> None:
        """
        Turn compression on at a threshold the server has set, or off when the threshold is negative, as vanilla does.

        :param int threshold: the smallest packet, in bytes, that is sent compressed; negative turns compression off.
        """
        self.compression_enabled = threshold >= 0
        self.compression_threshold = threshold

    @staticmethod
    def decompress(data: bytes, max_size: int = MAX_DECOMPRESSED_BYTES) -> bytes:
        """
        Decompress zlib data, refusing to grow past a cap so a malicious packet cannot exhaust memory.

        :param bytes data: the compressed data.
        :param int max_size: the most bytes the result may hold.
        :return bytes: the decompressed data.
        """
        decompressor = zlib.decompressobj()

        try:
            result: bytes = decompressor.decompress(data, max_size)

        except zlib.error as ex:
            raise ProtocolError(f'compressed data does not decompress: {ex}') from None

        if decompressor.unconsumed_tail:
            raise ProtocolError(f'decompressed data is larger than the {max_size} byte cap')

        return result

    @staticmethod
    def compress(data: bytes) -> bytes:
        """
        Compress data with zlib.

        :param bytes data: the data to compress.
        :return bytes: the compressed data.
        """
        return zlib.compress(data)
