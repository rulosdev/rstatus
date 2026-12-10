from typing import Optional

DEFAULT_PROTOCOL: int = 47


class ProtocolVersion:
    """The registry that maps Minecraft version names to their network protocol numbers."""

    _versions: dict[str, 'ProtocolVersion'] = {}

    def __init__(self, version: str, protocol: int) -> None:
        """
        :param str version: the version name, such as '1.21.4'.
        :param int protocol: its network protocol number.
        """
        self.version: str = version
        self.protocol: int = protocol

    @classmethod
    def register(cls, version: str, protocol: int, subversions: Optional[list[str]] = None) -> None:
        """
        Register a version and any subversions that share its protocol number.

        :param str version: the version name.
        :param int protocol: its protocol number.
        :param Optional[list[str]] subversions: other names on the same protocol, such as the patch releases.
        """
        cls._versions[version] = ProtocolVersion(version, protocol)

        if subversions:
            for subversion in subversions:
                cls._versions[subversion] = ProtocolVersion(subversion, protocol)

    @classmethod
    def get_version_by_protocol(cls, protocol: int) -> Optional[str]:
        """
        Find the base version name registered for a protocol number.

        :param int protocol: a protocol number.
        :return Optional[str]: the first version registered on that protocol, or None when none is.
        """
        for version, entry in cls._versions.items():
            if entry.protocol == protocol:
                return version

        return None

    @classmethod
    def get_protocol_by_version(cls, version: str) -> int:
        """
        Find the protocol number for a version name, falling back to 1.8 when it is unknown.

        :param str version: a version name.
        :return int: its protocol number, or the 1.8 protocol (47) when the name is not registered.
        """
        entry: Optional[ProtocolVersion] = cls._versions.get(version)

        if entry is not None:
            return entry.protocol

        return DEFAULT_PROTOCOL

    @classmethod
    def get_all_versions(cls) -> list[str]:
        """
        List every registered version name.

        :return list[str]: all registered names, in the order they were registered.
        """
        return list(cls._versions.keys())

    @classmethod
    def get_latest_protocol(cls) -> int:
        """
        Find the newest protocol registered, the one an up-to-date vanilla client announces.

        :return int: the highest registered protocol number.
        """
        return max(entry.protocol for entry in cls._versions.values())

    @classmethod
    def initialize_versions(cls) -> None:
        """Register every Minecraft Java Edition release known to this library."""
        cls.register('1.8', 47, ['1.8.1', '1.8.2', '1.8.3', '1.8.4', '1.8.5', '1.8.6', '1.8.7', '1.8.8', '1.8.9'])
        cls.register('1.9', 107)
        cls.register('1.9.1', 108)
        cls.register('1.9.2', 109)
        cls.register('1.9.3', 110, ['1.9.4'])
        cls.register('1.10', 210, ['1.10.1', '1.10.2'])
        cls.register('1.11', 315)
        cls.register('1.11.1', 316, ['1.11.2'])
        cls.register('1.12', 335)
        cls.register('1.12.1', 338)
        cls.register('1.12.2', 340)
        cls.register('1.13', 393)
        cls.register('1.13.1', 401)
        cls.register('1.13.2', 404)
        cls.register('1.14', 477)
        cls.register('1.14.1', 480)
        cls.register('1.14.2', 485)
        cls.register('1.14.3', 490)
        cls.register('1.14.4', 498)
        cls.register('1.15', 573)
        cls.register('1.15.1', 575)
        cls.register('1.15.2', 578)
        cls.register('1.16', 735)
        cls.register('1.16.1', 736)
        cls.register('1.16.2', 751)
        cls.register('1.16.3', 753)
        cls.register('1.16.4', 754, ['1.16.5'])
        cls.register('1.17', 755)
        cls.register('1.17.1', 756)
        cls.register('1.18', 757, ['1.18.1'])
        cls.register('1.18.2', 758)
        cls.register('1.19', 759)
        cls.register('1.19.1', 760, ['1.19.2'])
        cls.register('1.19.3', 761)
        cls.register('1.19.4', 762)
        cls.register('1.20', 763, ['1.20.1'])
        cls.register('1.20.2', 764)
        cls.register('1.20.3', 765, ['1.20.4'])
        cls.register('1.20.5', 766, ['1.20.6'])
        cls.register('1.21', 767, ['1.21.1'])
        cls.register('1.21.2', 768, ['1.21.3'])
        cls.register('1.21.4', 769)
        cls.register('1.21.5', 770)
        cls.register('1.21.6', 771)
        cls.register('1.21.7', 772, ['1.21.8'])
        cls.register('1.21.9', 773, ['1.21.10'])
        cls.register('1.21.11', 774)
        cls.register('26.1', 775, ['26.1.1', '26.1.2'])
        cls.register('26.2', 776)
        cls.register('26.3', 777)
        cls.register('26.4', 778)


ProtocolVersion.initialize_versions()
