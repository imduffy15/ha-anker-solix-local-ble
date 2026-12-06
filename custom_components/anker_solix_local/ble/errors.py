"""Errors never include credentials or decrypted packet contents."""


class SolixError(Exception):
    """Base library error."""


class ProtocolError(SolixError):
    """Malformed, unexpected, or unsupported protocol data."""


class AuthenticationError(ProtocolError):
    """Device rejected authentication."""


class DisconnectedError(SolixError):
    """Connection closed or unusable; establish a new session."""


class RequestTimeout(SolixError, TimeoutError):
    """No matching response; reconnect before another request. Never retried."""


class WriteRejected(ProtocolError):
    def __init__(self, code: int, status: int):
        self.code, self.status = code, status
        super().__init__(f"Property 0x{code:04x} write rejected (status {status})")
