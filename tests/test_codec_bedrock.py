import struct

import pytest

from rstatus.codec.bedrock import build_unconnected_ping, MAGIC, parse_pong, UNCONNECTED_PING, UNCONNECTED_PONG
from rstatus.exceptions import ProtocolError

SERVER_ID: str = 'MCPE;§bMy Server;390;1.16.0;5;10;13253860892328930865;Bedrock level;Survival;1;19132;19133;'


def _pong(server_id: str) -> bytes:
    """
    Build an Unconnected Pong datagram around a server-id string.

    :param str server_id: the semicolon-separated server id.
    :return bytes: the datagram, as parse_pong expects it.
    """
    encoded: bytes = server_id.encode('utf-8')
    return (struct.pack('B', UNCONNECTED_PONG) + struct.pack('>Q', 0) + struct.pack('>Q', 12345) + MAGIC
            + struct.pack('>H', len(encoded)) + encoded)


def test_parse_pong_reads_every_field() -> None:
    """An unconnected pong parses into its brand, MOTD, version, players and map."""
    data = parse_pong(_pong(SERVER_ID), '1.2.3.4', 19132)

    assert data.brand == 'MCPE'
    assert data.motd.text == '§bMy Server'
    assert data.version.protocol == 390
    assert data.version.text == '1.16.0'
    assert data.players.online == 5
    assert data.players.max == 10
    assert data.map == 'Bedrock level'
    assert data.gamemode == 'Survival'
    assert data.guid == 12345
    assert data.ping == 0


def test_parse_pong_rejects_the_wrong_first_byte() -> None:
    """A datagram that is not an unconnected pong is refused."""
    datagram: bytearray = bytearray(_pong(SERVER_ID))
    datagram[0] = 0x00

    with pytest.raises(ProtocolError):
        parse_pong(bytes(datagram), '1.2.3.4', 19132)


def test_parse_pong_rejects_a_short_datagram() -> None:
    """A datagram too short to hold the header is refused."""
    with pytest.raises(ProtocolError):
        parse_pong(b'\x1c\x00\x00', '1.2.3.4', 19132)


def test_build_unconnected_ping_has_the_shape() -> None:
    """The ping starts with its id and carries the magic bytes."""
    ping: bytes = build_unconnected_ping()

    assert ping[0] == UNCONNECTED_PING
    assert MAGIC in ping
