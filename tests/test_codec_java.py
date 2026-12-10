import json
import struct

import pytest

from rstatus.codec.java import (
    build_ping_request,
    build_status_request,
    is_pong,
    parse_status,
    pong_wait,
    to_legacy_text,
)
from rstatus.exceptions import ProtocolError
from rstatus.packets.base import MinecraftPacket
from rstatus.protocol.version import ProtocolVersion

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


@pytest.mark.parametrize('status', [
    {'version': 'x', 'players': 'y', 'modinfo': [], 'description': None},
    {'players': {'online': True, 'max': 2.0, 'sample': ['text', 5, None, {'name': 3}, {'id': 'x'}]}},
    {'version': {'name': {'text': 'Paper'}, 'protocol': '769'}, 'favicon': 12},
    {'description': [{'text': 'a'}, 'b', 5]},
])
def test_parse_status_survives_odd_shapes(status: dict) -> None:
    """
    A status with fields of the wrong JSON type still parses, with those fields left empty.

    :param dict status: an oddly shaped status.
    """
    data = parse_status(_status_payload(status), '1.2.3.4', 25565)

    assert isinstance(data.players.online, int)
    assert isinstance(data.favicon, str)
    assert all(isinstance(entry, dict) for entry in data.players.sample)


def test_parse_status_reads_a_numeric_string_protocol() -> None:
    """A protocol sent as a numeric string is read as its number."""
    status: dict = {'version': {'name': 'Paper', 'protocol': '769'}}

    assert parse_status(_status_payload(status), '1.2.3.4', 25565).version.version_name == '1.21.4'


@pytest.mark.parametrize('body', ['not json', '[' * 100000])
def test_parse_status_refuses_text_that_is_not_json(body: str) -> None:
    """
    Text that is not JSON, or JSON nested deep enough to overflow, is a protocol error.

    :param str body: the response text.
    """
    payload: bytes = MinecraftPacket.encode_varint(0x00) + MinecraftPacket.encode_string_varint(body)

    with pytest.raises(ProtocolError):
        parse_status(payload, '1.2.3.4', 25565)


def test_motd_keeps_component_colours_as_legacy_codes() -> None:
    """A MOTD's colours and formatting come out as legacy codes, and plain drops them."""
    status: dict = {'description': {'text': 'Hi ', 'color': 'gold', 'bold': True, 'extra': [{'text': 'there'}]}}
    data = parse_status(_status_payload(status), '1.2.3.4', 25565)

    assert data.motd.original == '§6§lHi there'
    assert data.motd.plain == 'Hi there'


def test_legacy_text_writes_a_code_at_each_style_change() -> None:
    """A child switches its own style on and off, and a sibling goes back to the parent's style."""
    component: dict = {
        'text': 'a',
        'color': 'gold',
        'bold': True,
        'extra': [{'text': 'b', 'bold': False}, {'text': 'c', 'color': 'red'}],
    }

    assert to_legacy_text(component) == '§6§la§6b§c§lc'


def test_legacy_text_resets_after_a_coloured_sibling() -> None:
    """Text with no colour after a coloured sibling is reset to the default colour."""
    assert to_legacy_text({'text': '', 'extra': [{'text': 'A', 'color': 'gold'}, {'text': 'B'}]}) == '§6A§rB'


def test_legacy_text_maps_hex_colours_to_the_nearest_code() -> None:
    """A hex colour becomes the nearest of the sixteen legacy colours."""
    assert to_legacy_text({'text': 'x', 'color': '#ff5555'}) == '§cx'
    assert to_legacy_text({'text': 'x', 'color': '#fe0101'}) == '§4x'


def test_legacy_text_reads_a_list_as_a_parent_and_its_children() -> None:
    """In a list, the elements after the first take the first one's style."""
    assert to_legacy_text([{'text': 'a', 'color': 'red'}, 'b']) == '§cab'


def test_legacy_text_leaves_legacy_strings_alone() -> None:
    """A plain string, codes and all, comes back as it was."""
    assert to_legacy_text('§aHello') == '§aHello'


def test_status_request_announces_the_newest_protocol_and_the_host() -> None:
    """The status handshake carries the newest known protocol, the host name and the port, then the request."""
    sent: bytes = build_status_request('mc.example.com', 25570)
    length, index = MinecraftPacket.read_varint_from_data(sent)
    handshake: bytes = sent[index:index + length]
    packet_id, offset = MinecraftPacket.read_varint_from_data(handshake)
    protocol, read = MinecraftPacket.read_varint_from_data(handshake[offset:])
    host, host_read = MinecraftPacket.read_string_from_data(handshake[offset + read:])

    assert packet_id == 0x00
    assert protocol == ProtocolVersion.get_latest_protocol()
    assert host == 'mc.example.com'
    assert handshake.endswith(struct.pack('>H', 25570) + b'\x01')
    assert sent[index + length:] == b'\x01\x00'


def test_pong_is_recognised_only_with_its_token() -> None:
    """A Pong counts only when it echoes the token of the Ping Request."""
    ping: bytes = build_ping_request(123456789)
    _, index = MinecraftPacket.read_varint_from_data(ping)
    echoed: bytes = ping[index:]

    assert is_pong(echoed, 123456789)
    assert not is_pong(echoed, 987654321)


def test_pong_wait_stays_between_a_second_and_the_timeout() -> None:
    """The Pong wait is at least a second, twice the status time when that is longer, and never past the timeout."""
    assert pong_wait(5, 0.1) == 1.0
    assert pong_wait(5, 1.5) == 3.0
    assert pong_wait(2, 1.5) == 2.0


def test_parse_status_refuses_absurd_nesting() -> None:
    """A status nested far deeper than any real one is refused, so nothing downstream recurses that deep."""
    nested: object = 'x'

    for _ in range(100):
        nested = [nested]

    with pytest.raises(ProtocolError):
        parse_status(_status_payload({'description': {'text': '', 'extra': nested}}), '1.2.3.4', 25565)


def test_motd_plain_keeps_ampersands_in_the_text() -> None:
    """An ampersand the server wrote as text stays in plain; only section-sign codes go."""
    data = parse_status(_status_payload({'description': '§6Q&A §lServer\n  Rock&Roll'}), '1.2.3.4', 25565)

    assert data.motd.plain == 'Q&A Server Rock&Roll'
