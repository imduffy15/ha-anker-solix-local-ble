"""X1 secure session negotiation and authentication."""

from datetime import datetime
from dataclasses import dataclass, field
import struct
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from .errors import AuthenticationError, ProtocolError
from .protocol import parse_tlvs, timestamp, tlv
from .transport import Transport


@dataclass(frozen=True)
class SessionInfo:
    capabilities: dict[int, bytes] = field(repr=False)
    basic_info: dict[int, bytes] = field(repr=False)
    authentication_type: int


class Session:
    def __init__(self, transport: Transport, user_id: str):
        encoded = user_id.encode("utf-8")
        if not 1 <= len(encoded) <= 255:
            raise ValueError("Owner account user ID must be 1..255 UTF-8 bytes")
        self.transport = transport
        self._user_id = encoded
        self.authenticated = False
        self.info: SessionInfo | None = None

    def identity(self, *, empty: bool = False) -> bytes:
        return timestamp() + tlv(0xA2, b"" if empty else self._user_id)

    async def common(self, opcode: int, payload: bytes) -> dict[int, bytes]:
        data = await self.transport.request(1, opcode, payload)
        if not data or data[0] != 0:
            raise ProtocolError(f"Session command {opcode:04x} rejected")
        return parse_tlvs(data[1:])

    async def handshake(self) -> SessionInfo:
        if self.info is not None:
            raise ProtocolError("Handshake already completed")
        await self.common(1, self.identity(empty=True))
        caps = await self.common(
            3, self.identity(empty=True) + tlv(0xA3, b"\x20") + tlv(0xA4, b"\x00\xf0")
        )
        auth_types, secure_types = caps.get(0xA5, b""), caps.get(0xA6, b"")
        if len(auth_types) != 1 or len(secure_types) != 1 or not secure_types[0] & 0x40:
            raise ProtocolError("Unsupported secure capabilities (legacy CBC is not implemented)")
        basic = await self.common(0x29, self.identity())
        await self.common(
            5,
            self.identity(empty=True)
            + tlv(0xA3, b"\x20")
            + tlv(0xA4, b"\x00\xf0")
            + tlv(0xA5, b"\x40")
            + tlv(0xA6, auth_types),
        )
        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        peer_fields = await self.common(0x21, tlv(0xA1, public[1:]))
        peer_bytes = peer_fields.get(0xA1, b"")
        if len(peer_bytes) != 64:
            raise ProtocolError("Invalid ECDH point length")
        try:
            peer = ec.EllipticCurvePublicKey.from_encoded_point(
                ec.SECP256R1(), b"\x04" + peer_bytes
            )
        except ValueError as exc:
            raise ProtocolError("Invalid P-256 point") from exc
        shared = private.exchange(ec.ECDH(), peer)
        self.transport.set_keys(shared[:16], shared[16:28])
        offset = datetime.now().astimezone().utcoffset()
        seconds = -int(offset.total_seconds()) if offset is not None else 0
        await self.common(0x22, self.identity(empty=True) + tlv(0xA3, struct.pack("<i", seconds)))
        self.info = SessionInfo(caps, basic, auth_types[0])
        return self.info

    async def authenticate(self, *, method: str = "account", password: str | None = None) -> None:
        if self.info is None:
            raise ProtocolError("Handshake required before authentication")
        self.authenticated = False
        if method == "account":
            payload = timestamp() + tlv(0xA2, self._user_id)
        elif method == "password" and password:
            compact = password.replace(" ", "")
            if compact.isascii() and compact.isdigit():
                password = compact
            payload = timestamp() + tlv(0xA3, password.encode("utf-8"))
        else:
            raise ValueError("Choose account or supply a nonempty password")
        data = await self.transport.request(1, 0x27, payload)
        if not data or data[0] != 0:
            raise AuthenticationError("Device rejected authentication")
        self.authenticated = True
