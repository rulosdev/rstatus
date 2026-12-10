from rstatus.protocol.version import DEFAULT_PROTOCOL, ProtocolVersion


def test_known_versions_map_both_ways() -> None:
    """A base version maps to its protocol, and that protocol maps back to the base version."""
    assert ProtocolVersion.get_protocol_by_version('1.8') == 47
    assert ProtocolVersion.get_protocol_by_version('1.21.4') == 769
    assert ProtocolVersion.get_version_by_protocol(47) == '1.8'
    assert ProtocolVersion.get_version_by_protocol(769) == '1.21.4'


def test_latest_release_is_registered() -> None:
    """The newest release the library knows (26.4 / 778) is in the table."""
    assert ProtocolVersion.get_protocol_by_version('26.4') == 778
    assert ProtocolVersion.get_version_by_protocol(778) == '26.4'


def test_subversions_share_the_base_protocol() -> None:
    """A subversion resolves to the same protocol as its base version."""
    assert ProtocolVersion.get_protocol_by_version('1.8.9') == 47
    assert ProtocolVersion.get_protocol_by_version('1.21.8') == 772
    assert ProtocolVersion.get_protocol_by_version('26.1.2') == 775


def test_unknown_version_falls_back_to_1_8() -> None:
    """An unknown version name falls back to the 1.8 protocol."""
    assert ProtocolVersion.get_protocol_by_version('does-not-exist') == DEFAULT_PROTOCOL


def test_unknown_protocol_returns_none() -> None:
    """An unknown protocol number has no version name."""
    assert ProtocolVersion.get_version_by_protocol(999999) is None


def test_every_registered_version_resolves() -> None:
    """Every registered version name resolves to a protocol number."""
    for version in ProtocolVersion.get_all_versions():
        assert isinstance(ProtocolVersion.get_protocol_by_version(version), int)
