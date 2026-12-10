import json

import pytest

from rstatus.codec.java import parse_status
from rstatus.exceptions import ProtocolError
from rstatus.packets.base import MinecraftPacket

SAMPLE: dict = {
    'description': {'text': 'Hello ', 'extra': [{'text': 'World'}]},
    'version': {'name': '1.21.4', 'protocol': 769},
    'players': {'online': 3, 'max': 20, 'sample': [{'name': 'Tarima', 'id': 'x'}, {'name': 'Rulos', 'id': 'y'}]},
    'modinfo': {'type': 'FML', 'modList': [{'modid': 'forge'}]},
    'favicon': 'data:image/png;base64,AAAA',
}


def _status_payload(status: dict) -> bytes:
    """
    Build a Status Response packet body from a status dict.

    :param dict status: the status JSON to wrap.
    :return bytes: the packet body, as parse_status expects it.
    """
    return MinecraftPacket.encode_varint(0x00) + MinecraftPacket.encode_string_varint(json.dumps(status))


def test_parse_status_reads_every_field() -> None:
    """A status response parses into its MOTD, version, players and mod info."""
    data = parse_status(_status_payload(SAMPLE), '1.2.3.4', 25565)

    assert data.ip_address == '1.2.3.4'
    assert data.port == 25565
    assert data.motd.text == 'Hello World'
    assert data.version.protocol == 769
    assert data.version.version_name == '1.21.4'
    assert data.players.online == 3
    assert data.players.max == 20
    assert data.players.players == 'Tarima, Rulos'
    assert data.mod_info.type == 'FML'
    assert data.ping == 0
    assert data.bot_response == ''


def test_parse_status_without_a_sample_has_no_names() -> None:
    """A status with no player sample leaves the joined name list as None."""
    status: dict = {'description': 'hi', 'version': {'name': '1.8', 'protocol': 47}, 'players': {'online': 0, 'max': 1}}
    data = parse_status(_status_payload(status), '1.2.3.4', 25565)

    assert data.players.players is None
    assert data.players.online == 0


def test_parse_status_rejects_a_wrong_packet_id() -> None:
    """A payload whose packet id is not 0x00 is refused."""
    payload: bytes = MinecraftPacket.encode_varint(0x05) + MinecraftPacket.encode_string_varint('{}')

    with pytest.raises(ProtocolError):
        parse_status(payload, '1.2.3.4', 25565)
