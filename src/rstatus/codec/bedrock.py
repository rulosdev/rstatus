import struct
import time

from ..exceptions import ProtocolError
from ..models.bedrock_server_data import BedrockServerResponse, MOTD, Players, Version
from ..utils.clear import ClearResponse

UNCONNECTED_PING: int = 0x01
UNCONNECTED_PONG: int = 0x1C
MAGIC: bytes = b'\x00\xff\xff\x00\xfe\xfe\xfe\xfe\xfd\xfd\xfd\xfd\x12\x34\x56\x78'
CLIENT_GUID: int = 0


def build_unconnected_ping() -> bytes:
    """
    Build a RakNet Unconnected Ping datagram, timestamped now.

    :return bytes: the ping datagram.
    """
    timestamp: int = int(time.time() * 1000)
    return struct.pack('B', UNCONNECTED_PING) + struct.pack('>Q', timestamp) + MAGIC + struct.pack('>Q', CLIENT_GUID)


def parse_pong(data: bytes, address: str, port: int) -> BedrockServerResponse:
    """
    Turn a RakNet Unconnected Pong into a server response, with ping left for the caller.

    :param bytes data: the datagram received from the server.
    :param str address: the address the datagram came from.
    :param int port: the port the datagram came from.
    :return BedrockServerResponse: the parsed status, its ping 0 for the caller to fill.
    """
    if len(data) < 35:
        raise ProtocolError(f'unconnected pong is too short: {len(data)} bytes')

    if data[0] != UNCONNECTED_PONG:
        raise ProtocolError(f'not an unconnected pong (first byte {data[0]:#04x})')

    offset: int = 1
    time_sent, = struct.unpack_from('>Q', data, offset)
    offset += 8
    server_guid, = struct.unpack_from('>Q', data, offset)
    offset += 8

    if data[offset:offset + 16] != MAGIC:
        raise ProtocolError('unconnected pong carries the wrong magic bytes')

    offset += 16
    server_id_length, = struct.unpack_from('>H', data, offset)
    offset += 2

    if offset + server_id_length > len(data):
        raise ProtocolError('unconnected pong names more server-id bytes than it carries')

    server_id: str = data[offset:offset + server_id_length].decode('utf-8', errors='replace')
    fields: list[str] = server_id.split(';')

    if len(fields) < 6:
        raise ProtocolError(f'unconnected pong has only {len(fields)} server-id fields, needs at least 6')

    motd: MOTD = MOTD(text=fields[1], original=fields[1], plain=ClearResponse.strip_codes(fields[1]))
    version: Version = Version(text=fields[3], original=fields[3], protocol=_as_int(fields[2]))
    players: Players = Players(online=_as_int(fields[4]), max=_as_int(fields[5]))
    return BedrockServerResponse(
        ip_address=address,
        port=port,
        motd=motd,
        version=version,
        players=players,
        guid=server_guid,
        gamemode=fields[8] if len(fields) > 8 else '',
        brand=fields[0],
        map=fields[7] if len(fields) > 7 else '',
        ping=0,
        raw_response=fields,
    )


def _as_int(value: str) -> int:
    """
    Read a server-id field as an integer, giving 0 when it is not a number.

    :param str value: a server-id field.
    :return int: its integer value, or 0 when it does not parse.
    """
    try:
        return int(value)

    except ValueError:
        return 0
