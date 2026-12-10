import json
import logging
from typing import Optional

from ..exceptions import ProtocolError
from ..models.java_server_data import JavaServerResponse, ModInfo, MOTD, Players, Version
from ..packets.base import MAX_CHAT_DEPTH, MinecraftPacket
from ..packets.handshake import HandshakePacket
from ..protocol.version import ProtocolVersion
from ..utils.clear import ClearResponse

_log = logging.getLogger('rstatus')

STATUS_STATE: int = 1
MAX_JSON_DEPTH: int = 64
STATUS_PACKET_ID: int = 0x00
PING_PACKET_ID: int = 0x01
LEGACY_COLORS: dict[str, str] = {
    'black': '0',
    'dark_blue': '1',
    'dark_green': '2',
    'dark_aqua': '3',
    'dark_red': '4',
    'dark_purple': '5',
    'gold': '6',
    'gray': '7',
    'dark_gray': '8',
    'blue': '9',
    'green': 'a',
    'aqua': 'b',
    'red': 'c',
    'light_purple': 'd',
    'yellow': 'e',
    'white': 'f',
}
LEGACY_RGB: dict[str, tuple[int, int, int]] = {
    '0': (0, 0, 0),
    '1': (0, 0, 170),
    '2': (0, 170, 0),
    '3': (0, 170, 170),
    '4': (170, 0, 0),
    '5': (170, 0, 170),
    '6': (255, 170, 0),
    '7': (170, 170, 170),
    '8': (85, 85, 85),
    '9': (85, 85, 255),
    'a': (85, 255, 85),
    'b': (85, 255, 255),
    'c': (255, 85, 85),
    'd': (255, 85, 255),
    'e': (255, 255, 85),
    'f': (255, 255, 255),
}
LEGACY_STYLES: tuple[tuple[str, str], ...] = (
    ('obfuscated', 'k'),
    ('bold', 'l'),
    ('strikethrough', 'm'),
    ('underlined', 'n'),
    ('italic', 'o'),
)

# A style is the colour code (None for the default colour) and the formatting codes that are on
_Style = tuple[Optional[str], frozenset]
_PLAIN: _Style = (None, frozenset())


def build_status_request(host: str, port: int) -> bytes:
    """
    Build the handshake and the status request that open a Server List Ping, announcing the newest protocol as an
    up-to-date vanilla client does, so a proxy reports the newest version it supports.

    :param str host: the host name to announce, which proxies use to pick the server that answers.
    :param int port: the port to announce.
    :return bytes: both packets, ready to send.
    """
    handshake: HandshakePacket = HandshakePacket(ProtocolVersion.get_latest_protocol(), host, port, STATUS_STATE)
    return handshake.build_packet(0x00) + MinecraftPacket().build_packet(STATUS_PACKET_ID)


def build_ping_request(token: int) -> bytes:
    """
    Build the Ping Request the server answers with a Pong carrying the same token.

    :param int token: the number the server must echo back.
    :return bytes: the packet, ready to send.
    """
    packet: MinecraftPacket = MinecraftPacket()
    packet.data += MinecraftPacket.encode_long(token)
    return packet.build_packet(PING_PACKET_ID)


def pong_wait(timeout: float, status_seconds: float) -> float:
    """
    Work out how long to wait for a Pong: long enough for a slow server, short enough that a server which never
    answers costs little.

    :param float timeout: the query timeout, in seconds.
    :param float status_seconds: how long the connection and the status took, in seconds.
    :return float: the wait, in seconds.
    """
    return min(float(timeout), max(1.0, 2 * status_seconds))


def is_pong(payload: bytes, token: int) -> bool:
    """
    Say whether a packet is the Pong that answers a Ping Request.

    :param bytes payload: the packet body, already unframed.
    :param int token: the number the Ping Request carried.
    :return bool: True when it is a Pong echoing that token.
    """
    packet_id, index = MinecraftPacket.read_varint_from_data(payload)
    return packet_id == PING_PACKET_ID and payload[index:] == MinecraftPacket.encode_long(token)


def parse_status(payload: bytes, address: str, port: int) -> JavaServerResponse:
    """
    Turn a Status Response packet body into a server response, with ping and bot response left for the caller.

    :param bytes payload: the packet body, already unframed and decompressed.
    :param str address: the address the data came from.
    :param int port: the port the data came from.
    :return JavaServerResponse: the parsed status, its ping 0 and its bot_response empty for the caller to fill.
    """
    packet_id, index = MinecraftPacket.read_varint_from_data(payload)

    if packet_id != STATUS_PACKET_ID:
        raise ProtocolError(f'unexpected packet id for a status response: {packet_id}')

    response_json, _ = MinecraftPacket.read_string_from_data(payload[index:])

    try:
        raw: object = json.loads(response_json)

    except (ValueError, RecursionError) as ex:
        raise ProtocolError(f'status response is not valid JSON: {ex}') from None

    if not isinstance(raw, dict):
        raise ProtocolError('status response is not a JSON object')

    if _nesting_exceeds(raw, MAX_JSON_DEPTH):
        raise ProtocolError(f'status response is nested deeper than {MAX_JSON_DEPTH} levels')

    _log.debug('status response from %s:%s parsed', address, port)
    return JavaServerResponse(
        ip_address=address,
        port=port,
        motd=_read_motd(raw),
        version=_read_version(raw),
        players=_read_players(raw),
        mod_info=_read_mod_info(raw),
        favicon=_as_str(raw.get('favicon')),
        ping=0,
        bot_response='',
        brand='',
        plugin_channels='',
        raw_response=raw,
    )


def to_legacy_text(component: object) -> str:
    """
    Turn a chat component into text with legacy '§' codes, so its colours and formatting survive as one string.

    :param object component: a chat component as decoded from JSON: a string, a component dict or a list.
    :return str: the text with a '§' code wherever the style changes.
    """
    pieces: list[str] = []
    _walk_component(component, _PLAIN, [_PLAIN], pieces, 0)
    return ''.join(pieces)


def _walk_component(component: object, inherited: _Style, last: list, pieces: list[str], depth: int) -> _Style:
    """
    Add one component's text to the pieces, with codes when its style differs from the text before it.

    :param object component: the component at this level.
    :param _Style inherited: the style it takes from its parent.
    :param list last: a one-item list holding the style the text so far ended in.
    :param list[str] pieces: the text built so far, added to in place.
    :param int depth: how deep this level is.
    :return _Style: the component's own style, which its children inherit.
    """
    if depth >= MAX_CHAT_DEPTH or component is None:
        return inherited

    if isinstance(component, list):
        # A list is its first element with the rest as that element's children
        if not component:
            return inherited

        head_style: _Style = _walk_component(component[0], inherited, last, pieces, depth + 1)

        for child in component[1:]:
            _walk_component(child, head_style, last, pieces, depth + 1)

        return head_style

    if not isinstance(component, dict):
        _emit(str(component), inherited, last, pieces)
        return inherited

    style: _Style = _own_style(component, inherited)
    _emit(MinecraftPacket.parse_chat(component.get('text', '')), style, last, pieces)

    if isinstance(component.get('translate'), str):
        _emit(MinecraftPacket.parse_chat({'translate': component['translate'], 'with': component.get('with', [])}),
              style, last, pieces)

    for child in _as_list(component.get('extra')):
        _walk_component(child, style, last, pieces, depth + 1)

    return style


def _own_style(component: dict, inherited: _Style) -> _Style:
    """
    Work out a component's style from its parent's and the fields it sets itself.

    :param dict component: the component.
    :param _Style inherited: its parent's style.
    :return _Style: the component's style.
    """
    color, formats = inherited
    named: object = component.get('color')

    if isinstance(named, str):
        color = _legacy_color(named) or color

    active: set[str] = set(formats)

    for key, code in LEGACY_STYLES:
        if component.get(key) is True:
            active.add(code)

        elif component.get(key) is False:
            active.discard(code)

    return color, frozenset(active)


def _legacy_color(named: str) -> Optional[str]:
    """
    Find the legacy colour code for a colour name or a '#rrggbb' colour, taking the nearest for a hex colour.

    :param str named: the colour as the component gives it.
    :return Optional[str]: the colour code, or None when the colour is not understood.
    """
    if named in LEGACY_COLORS:
        return LEGACY_COLORS[named]

    if len(named) != 7 or not named.startswith('#'):
        return None

    try:
        rgb: tuple[int, int, int] = (int(named[1:3], 16), int(named[3:5], 16), int(named[5:7], 16))

    except ValueError:
        return None

    # The nearest of the sixteen legacy colours, by squared distance in RGB
    return min(LEGACY_RGB, key=lambda code: sum((a - b) ** 2 for a, b in zip(LEGACY_RGB[code], rgb)))


def _emit(text: str, style: _Style, last: list, pieces: list[str]) -> None:
    """
    Add text to the pieces, starting with the codes for its style when that differs from the text before it.

    :param str text: the text to add.
    :param _Style style: the style the text is in.
    :param list last: a one-item list holding the style the text so far ended in, updated in place.
    :param list[str] pieces: the text built so far, added to in place.
    """
    if not text:
        return

    if style != last[0]:
        # A colour code clears the formatting codes, so every change writes the whole style again
        color, formats = style
        codes: str = f'§{color}' if color is not None else '§r'
        codes += ''.join(f'§{code}' for _, code in LEGACY_STYLES if code in formats)
        pieces.append(codes)
        last[0] = style

    pieces.append(text)


def _read_motd(raw: dict) -> MOTD:
    """
    Read the MOTD out of a status response, keeping its colours as legacy codes.

    :param dict raw: the decoded status JSON.
    :return MOTD: the cleaned MOTD, the original text and the MOTD with no codes at all.
    """
    original: str = to_legacy_text(raw.get('description', ''))
    return MOTD(text=ClearResponse.clear_response(original), original=original, plain=ClearResponse.to_plain(original))


def _read_version(raw: dict) -> Version:
    """
    Read the version out of a status response.

    :param dict raw: the decoded status JSON.
    :return Version: the cleaned name, the original, the protocol and the matching version name.
    """
    block: dict = _as_dict(raw.get('version'))
    name: str = MinecraftPacket.parse_chat(block.get('name', ''))
    protocol: int = _as_int(block.get('protocol'))
    return Version(
        text=ClearResponse.clear_response(name),
        original=name,
        protocol=protocol,
        version_name=ProtocolVersion.get_version_by_protocol(protocol),
    )


def _read_players(raw: dict) -> Players:
    """
    Read the player counts and the sample out of a status response.

    :param dict raw: the decoded status JSON.
    :return Players: the online and max counts, a joined name list and the sample entries.
    """
    block: dict = _as_dict(raw.get('players'))
    sample: list[dict] = [entry for entry in _as_list(block.get('sample')) if isinstance(entry, dict)]
    names: list[str] = [entry['name'] for entry in sample if isinstance(entry.get('name'), str)]
    return Players(
        online=_as_int(block.get('online')),
        max=_as_int(block.get('max')),
        players=', '.join(names) if names else None,
        sample=sample,
    )


def _read_mod_info(raw: dict) -> ModInfo:
    """
    Read the Forge mod info out of a status response.

    :param dict raw: the decoded status JSON.
    :return ModInfo: the mod loader type and its mod list.
    """
    block: dict = _as_dict(raw.get('modinfo'))
    return ModInfo(type=_as_str(block.get('type')), mod_list=_as_list(block.get('modList')))


def _nesting_exceeds(value: object, limit: int) -> bool:
    """
    Say whether decoded JSON is nested deeper than a limit, walking it without recursion.

    :param object value: the decoded JSON.
    :param int limit: the most levels of objects and arrays allowed.
    :return bool: True when some part lies deeper than the limit.
    """
    pending: list[tuple[object, int]] = [(value, 1)]

    while pending:
        current, depth = pending.pop()

        if depth > limit:
            return True

        if isinstance(current, dict):
            pending.extend((child, depth + 1) for child in current.values() if isinstance(child, (dict, list)))

        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current if isinstance(child, (dict, list)))

    return False


def _as_dict(value: object) -> dict:
    """
    Take a JSON value as an object, or an empty one when it is anything else.

    :param object value: the value.
    :return dict: the value, or an empty dict.
    """
    return value if isinstance(value, dict) else {}


def _as_list(value: object) -> list:
    """
    Take a JSON value as an array, or an empty one when it is anything else.

    :param object value: the value.
    :return list: the value, or an empty list.
    """
    return value if isinstance(value, list) else []


def _as_str(value: object) -> str:
    """
    Take a JSON value as a string, or an empty one when it is anything else.

    :param object value: the value.
    :return str: the value, or an empty string.
    """
    return value if isinstance(value, str) else ''


def _as_int(value: object) -> int:
    """
    Take a JSON value as a whole number, reading a numeric string too, or 0 when it is anything else.

    :param object value: the value.
    :return int: the number, or 0.
    """
    if isinstance(value, bool):
        return 0

    if isinstance(value, int):
        return value

    if isinstance(value, float) and value.is_integer():
        return int(value)

    if isinstance(value, str):
        try:
            return int(value.strip())

        except ValueError:
            return 0

    return 0
