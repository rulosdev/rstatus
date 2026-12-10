import json
import logging
from typing import Optional

from ..exceptions import ProtocolError
from ..models.java_server_data import JavaServerResponse, ModInfo, MOTD, Players, Version
from ..packets.base import MinecraftPacket
from ..protocol.version import ProtocolVersion
from ..utils.clear import ClearResponse

_log = logging.getLogger('rstatus')


def parse_status(payload: bytes, address: str, port: int) -> JavaServerResponse:
    """
    Turn a Status Response packet body into a server response, with ping and bot response left for the caller.

    :param bytes payload: the packet body, already unframed and decompressed.
    :param str address: the address the data came from.
    :param int port: the port the data came from.
    :return JavaServerResponse: the parsed status, its ping 0 and its bot_response empty for the caller to fill.
    """
    packet_id, index = MinecraftPacket.read_varint_from_data(payload)

    if packet_id != 0x00:
        raise ProtocolError(f'unexpected packet id for a status response: {packet_id}')

    response_json, _ = MinecraftPacket.read_string_from_data(payload[index:])
    raw: dict = json.loads(response_json)

    if not isinstance(raw, dict):
        raise ProtocolError('status response is not a JSON object')

    _log.debug('status response from %s:%s parsed', address, port)
    motd: MOTD = _read_motd(raw)
    version: Version = _read_version(raw)
    players: Players = _read_players(raw)
    mod_info: ModInfo = _read_mod_info(raw)
    return JavaServerResponse(
        ip_address=address,
        port=port,
        motd=motd,
        version=version,
        players=players,
        mod_info=mod_info,
        favicon=raw.get('favicon', ''),
        ping=0,
        bot_response='',
        brand='',
        plugin_channels='',
        raw_response=raw,
    )


def _read_motd(raw: dict) -> MOTD:
    """
    Read the MOTD out of a status response.

    :param dict raw: the decoded status JSON.
    :return MOTD: the cleaned MOTD and the original text.
    """
    text: str = MinecraftPacket.parse_chat(raw.get('description', ''))
    return MOTD(text=ClearResponse.clear_response(text), original=text)


def _read_version(raw: dict) -> Version:
    """
    Read the version out of a status response.

    :param dict raw: the decoded status JSON.
    :return Version: the cleaned name, the original, the protocol and the matching version name.
    """
    version_block: dict = raw.get('version', {})
    name: str = MinecraftPacket.parse_chat(version_block.get('name', ''))
    protocol: int = version_block.get('protocol', 0)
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
    :return Players: the online and max counts, a joined name list and the raw sample.
    """
    block: dict = raw.get('players', {})
    sample: list = block.get('sample', [])
    names: Optional[str] = None

    if sample:
        joined: list[str] = [entry['name'] for entry in sample if 'name' in entry]

        if joined:
            names = ', '.join(joined)

    return Players(online=block.get('online', 0), max=block.get('max', 0), players=names, sample=sample)


def _read_mod_info(raw: dict) -> ModInfo:
    """
    Read the Forge mod info out of a status response.

    :param dict raw: the decoded status JSON.
    :return ModInfo: the mod loader type and its mod list.
    """
    block: dict = raw.get('modinfo', {})
    return ModInfo(type=block.get('type', ''), mod_list=block.get('modList', []))
