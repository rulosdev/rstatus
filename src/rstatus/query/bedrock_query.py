import logging
import time
from typing import Optional

from ..codec.bedrock import build_unconnected_ping, parse_pong
from ..exceptions import RStatusError
from ..models.bedrock_server_data import BedrockServerResponse
from ..transport.sync_connection import SyncConnection

_log = logging.getLogger('rstatus')


class SyncBedrockQuery:
    """Runs one Bedrock query: a RakNet Unconnected Ping, and the parse of the Unconnected Pong that answers it."""

    def __init__(self, address: str, port: int, timeout: float) -> None:
        """
        :param str address: the resolved server address.
        :param int port: the Bedrock server port.
        :param float timeout: how long to wait for the server at each step, in seconds.
        """
        self.address: str = address
        self.port: int = port
        self.timeout: float = timeout

    def status(self) -> Optional[BedrockServerResponse]:
        """
        Ping the Bedrock server and parse its pong.

        :return Optional[BedrockServerResponse]: the status, or None when the server could not be queried.
        """
        try:
            start_time: float = time.perf_counter()

            with SyncConnection(self.address, self.port, self.timeout) as conn:
                conn.open_udp()
                conn.send_datagram(build_unconnected_ping())
                data: bytes = conn.receive_datagram()
                ping: int = round((time.perf_counter() - start_time) * 1000)

            server_data: BedrockServerResponse = parse_pong(data, self.address, self.port)
            server_data.ping = ping
            return server_data

        except (RStatusError, OSError) as ex:
            _log.debug('bedrock status for %s:%s failed: %s', self.address, self.port, ex)
            return None
