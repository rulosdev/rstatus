import asyncio
from typing import Optional

import pytest

import rstatus.client as client_module
from rstatus import AsyncRStatusClient, RStatusClient


def test_ip_target_sets_address_and_default_port() -> None:
    """An IP target needs no DNS, takes the default Java port and is announced as itself."""
    client: RStatusClient = RStatusClient('127.0.0.1')

    assert client.server_address == '127.0.0.1'
    assert client.server_port == 25565
    assert client.server_host == '127.0.0.1'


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
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def status(self, bot: bool = False) -> Optional[object]:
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


@pytest.mark.parametrize('proxy', [
    {'proxy_type': 'http', 'proxy_address': '127.0.0.1', 'proxy_port': 8080},
    {'proxy_type': 'socks5', 'proxy_address': '127.0.0.1'},
    {'proxy_address': '127.0.0.1', 'proxy_port': 1080},
])
def test_both_clients_refuse_a_broken_proxy_up_front(proxy: dict) -> None:
    """
    A proxy setting that is unknown or incomplete is refused when the client is made, not at the first query.

    :param dict proxy: the proxy options to try.
    """
    with pytest.raises(ValueError):
        RStatusClient('127.0.0.1', **proxy)

    with pytest.raises(ValueError):
        AsyncRStatusClient('127.0.0.1', **proxy)


def test_bedrock_is_skipped_behind_a_proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a proxy set, no Bedrock ping is sent, since it would leave without the proxy."""
    sent: list[str] = []

    class _StubBedrockQuery:
        def __init__(self, *args: object) -> None:
            sent.append('bedrock')

        def status(self) -> None:
            """Return no data."""
            return None

    monkeypatch.setattr(client_module, 'SyncBedrockQuery', _StubBedrockQuery)
    client: RStatusClient = RStatusClient('127.0.0.1', proxy_type='socks5', proxy_address='127.0.0.1',
                                          proxy_port=1080)
    async_client: AsyncRStatusClient = AsyncRStatusClient('127.0.0.1', proxy_type='socks5',
                                                          proxy_address='127.0.0.1', proxy_port=1080)

    assert client.get_bedrock_server_data() is None
    assert asyncio.run(async_client.get_bedrock_server_data()) is None
    assert sent == []
