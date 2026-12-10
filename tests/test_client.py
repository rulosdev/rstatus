from typing import Optional

import pytest

import rstatus.client as client_module
from rstatus import RStatusClient


def test_ip_target_sets_address_and_default_port() -> None:
    """An IP target needs no DNS and takes the default Java port."""
    client: RStatusClient = RStatusClient('127.0.0.1')

    assert client.server_address == '127.0.0.1'
    assert client.server_port == 25565


def test_bedrock_switches_port_without_mutating_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Querying Bedrock on a 25565 target uses 19132 but leaves the client's port alone."""
    seen: dict = {}

    class _StubBedrockQuery:
        def __init__(self, address: str, port: int, timeout: int) -> None:
            seen['port'] = port

        def status(self) -> None:
            """Record nothing and return no data."""
            return None

    monkeypatch.setattr(client_module, 'SyncBedrockQuery', _StubBedrockQuery)
    client: RStatusClient = RStatusClient('127.0.0.1')
    client.get_bedrock_server_data()

    assert seen['port'] == 19132
    assert client.server_port == 25565


def test_get_server_data_falls_back_to_bedrock(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the Java query finds nothing, get_server_data asks Bedrock."""
    calls: list[str] = []

    class _StubJavaQuery:
        def __init__(self, *args: object) -> None:
            pass

        def status(self, bot: bool = True) -> Optional[object]:
            """Record the Java call and find nothing."""
            calls.append('java')
            return None

    class _StubBedrockQuery:
        def __init__(self, *args: object) -> None:
            pass

        def status(self) -> str:
            """Record the Bedrock call and return a marker."""
            calls.append('bedrock')
            return 'bedrock-data'

    monkeypatch.setattr(client_module, 'SyncJavaQuery', _StubJavaQuery)
    monkeypatch.setattr(client_module, 'SyncBedrockQuery', _StubBedrockQuery)
    client: RStatusClient = RStatusClient('127.0.0.1')
    result = client.get_server_data(bot=False)

    assert result == 'bedrock-data'
    assert calls == ['java', 'bedrock']
