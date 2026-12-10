"""rstatus: query Minecraft Java and Bedrock servers for their status."""

import logging

from .async_client import AsyncRStatusClient
from .client import RStatusClient
from .exceptions import ConnectionClosedError, ProtocolError, ResolutionError, RStatusError
from .models.bedrock_server_data import BedrockServerResponse
from .models.java_server_data import JavaServerResponse
from .protocol.version import ProtocolVersion

__version__ = '1.0.0'
__all__ = [
    'RStatusClient',
    'AsyncRStatusClient',
    'ProtocolVersion',
    'JavaServerResponse',
    'BedrockServerResponse',
    'RStatusError',
    'ResolutionError',
    'ConnectionClosedError',
    'ProtocolError',
    '__version__',
]

logging.getLogger('rstatus').addHandler(logging.NullHandler())
