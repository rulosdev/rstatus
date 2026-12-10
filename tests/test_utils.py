import zlib

import pytest

from rstatus.exceptions import ProtocolError
from rstatus.utils.clear import ClearResponse
from rstatus.utils.compression import CompressionHandler
from rstatus.utils.response import BotResponse


def test_clear_collapses_spaces_and_newlines() -> None:
    """A response folds onto one line with single spaces."""
    assert ClearResponse.clear_response('a\n  b   c') == 'a b c'


def test_clear_turns_mini_message_into_colour_codes() -> None:
    """MiniMessage tags become Minecraft colour codes."""
    assert ClearResponse.clear_response('<bold><reset><red>hi') == '&l&chi'


def test_bot_response_labels_a_known_message() -> None:
    """A known login message maps to its short label."""
    assert BotResponse.custom_response('multiplayer.disconnect.not_whitelisted') == BotResponse.WHITELIST
    assert BotResponse.custom_response('Connected') == BotResponse.CONNECTED


def test_bot_response_keeps_an_unknown_message() -> None:
    """An unknown message is returned unchanged."""
    assert BotResponse.custom_response('something else') == 'something else'


def test_compression_round_trips() -> None:
    """Data compresses and decompresses back to itself."""
    payload: bytes = b'rstatus' * 100

    assert CompressionHandler.decompress(CompressionHandler.compress(payload)) == payload


def test_decompression_cap_is_enforced() -> None:
    """Decompression refuses to grow past its cap."""
    compressed: bytes = zlib.compress(b'a' * 100000)

    with pytest.raises(ProtocolError):
        CompressionHandler.decompress(compressed, max_size=1000)


def test_enable_compression_sets_the_threshold() -> None:
    """Enabling compression records the threshold the server set."""
    handler: CompressionHandler = CompressionHandler()
    handler.enable_compression(256)

    assert handler.compression_enabled
    assert handler.compression_threshold == 256


def test_strip_codes_removes_section_codes_and_keeps_ampersand_text() -> None:
    """Section-sign codes, hex ones included, are removed; ampersands stay unless asked for."""
    assert ClearResponse.strip_codes('§a§lQ&A &cthere') == 'Q&A &cthere'
    assert ClearResponse.strip_codes('§x§f§f§0§0§0§0Red') == 'Red'
    assert ClearResponse.strip_codes('&cIPWhitelist', ampersand=True) == 'IPWhitelist'


def test_to_plain_folds_lines_and_drops_tags_and_codes() -> None:
    """Plain text is one line, with no MiniMessage tags, no section codes and single spaces."""
    assert ClearResponse.to_plain('  §6Fish&Chips<newline><bold>Line   two\n') == 'Fish&Chips Line two'


def test_negative_threshold_turns_compression_off() -> None:
    """A negative threshold turns compression off, as the vanilla client reads it."""
    handler: CompressionHandler = CompressionHandler()
    handler.enable_compression(256)
    handler.enable_compression(-1)

    assert not handler.compression_enabled


def test_corrupt_compressed_data_is_a_protocol_error() -> None:
    """Data that is not valid zlib is a protocol error, not a zlib.error the client would let escape."""
    with pytest.raises(ProtocolError):
        CompressionHandler.decompress(b'\x78\x9cnot deflate at all')
