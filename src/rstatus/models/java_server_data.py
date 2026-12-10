from dataclasses import dataclass, field
from typing import Optional


@dataclass
class MOTD:
    text: str
    original: str
    plain: str = ''


@dataclass
class Version:
    text: str
    original: str
    protocol: int
    version_name: Optional[str]


@dataclass
class Players:
    online: int
    max: int
    players: Optional[str]
    sample: list = field(default_factory=list)


@dataclass
class ModInfo:
    type: str
    mod_list: list = field(default_factory=list)


@dataclass
class JavaServerResponse:
    ip_address: str
    port: int
    motd: MOTD
    version: Version
    players: Players
    mod_info: ModInfo
    favicon: str
    ping: int
    bot_response: str
    brand: str
    plugin_channels: str
    raw_response: dict
