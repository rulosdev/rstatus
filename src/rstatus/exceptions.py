"""The errors rstatus raises on purpose."""


class RStatusError(Exception):
    """Base class for every error rstatus raises on purpose."""


class ResolutionError(RStatusError):
    """Raised when a target cannot be resolved to an address and port."""


class ConnectionClosedError(RStatusError):
    """Raised when the connection closes before a whole packet was read."""


class ProtocolError(RStatusError):
    """Raised when bytes from a server do not read as the protocol expects."""
