"""One-time Anker cloud login to retrieve the owner account user_id for local BLE.

Credentials and auth tokens are never stored or logged; only the returned user_id
is passed to the config flow for local Bluetooth authentication.
"""

from base64 import b64encode
from datetime import datetime
import time

import aiohttp
from cryptography.hazmat.primitives import padding, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_SERVER_PUBLIC_KEY_HEX = (
    "04c5c00c4f8d1197cc7c3167c52bf7acb054d722f0ef08dcd7e0883236e0d72a"
    "3868d9750cb47fa4619248f3d83f0f662671dadc6e2d31c2f41db0161651c7c076"
)
_COM_COUNTRIES = frozenset(
    {
        "AR",
        "AU",
        "BR",
        "CA",
        "DZ",
        "EG",
        "HK",
        "IN",
        "JO",
        "KR",
        "LB",
        "LY",
        "MA",
        "MX",
        "NG",
        "NZ",
        "PS",
        "RU",
        "SY",
        "TN",
        "TW",
        "US",
        "ZA",
    }
)
_API_EU = "https://ankerpower-api-eu.anker.com"
_API_COM = "https://ankerpower-api.anker.com"
_CAPTCHA_CODES = frozenset({100032, 100033})
_AUTH_ERROR_CODES = frozenset({100003, 100004, 100026, 26006, 26015})


class CloudAuthError(Exception):
    """Base error for one-time Anker account lookup."""


class InvalidAuthError(CloudAuthError):
    """Rejected email or password."""


class CaptchaRequiredError(CloudAuthError):
    """Anker API requested interactive captcha verification."""


class CannotConnectError(CloudAuthError):
    """Network, timeout, or unexpected response error."""


def api_base_for_country(country: str) -> str:
    """Return the Anker API base URL for an ISO-3166 alpha-2 country code."""
    return _API_COM if country.strip().upper() in _COM_COUNTRIES else _API_EU


def _encrypt_password(password: str, shared_key: bytes) -> str:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(password.encode("utf-8")) + padder.finalize()
    cipher = Cipher(algorithms.AES(shared_key), modes.CBC(shared_key[:16]))
    encryptor = cipher.encryptor()
    return b64encode(encryptor.update(padded) + encryptor.finalize()).decode("ascii")


def _timezone_gmt(now: datetime) -> str:
    offset = now.utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset is not None else 0
    sign = "+" if minutes >= 0 else "-"
    hours, rem = divmod(abs(minutes), 60)
    return f"GMT{sign}{hours:02d}:{rem:02d}"


async def async_fetch_user_id(
    session: aiohttp.ClientSession,
    email: str,
    password: str,
    country: str,
    *,
    timeout: float = 20,
) -> str:
    """Perform a single Anker passport/login call and return only user_id."""
    cleaned_email = email.strip()
    if not cleaned_email or not password:
        raise InvalidAuthError("Email and password are required")
    country_code = country.strip().upper()
    if len(country_code) != 2 or not country_code.isalpha():
        raise InvalidAuthError("Country must be a two-letter ISO code")

    private_key = ec.generate_private_key(ec.SECP256R1())
    public_hex = (
        private_key.public_key()
        .public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        .hex()
    )
    server_key = ec.EllipticCurvePublicKey.from_encoded_point(
        ec.SECP256R1(), bytes.fromhex(_SERVER_PUBLIC_KEY_HEX)
    )
    shared_key = private_key.exchange(ec.ECDH(), server_key)

    now = datetime.now().astimezone()
    offset = now.utcoffset()
    tz_ms = round(offset.total_seconds() * 1000) if offset is not None else 0
    headers = {
        "content-type": "application/json",
        "model-type": "DESKTOP",
        "app-name": "anker_power",
        "os-type": "android",
        "country": country_code,
        "timezone": _timezone_gmt(now),
    }
    payload = {
        "ab": country_code,
        "client_secret_info": {"public_key": public_hex},
        "enc": 0,
        "email": cleaned_email,
        "password": _encrypt_password(password, shared_key),
        "time_zone": tz_ms,
        "transaction": str(int(time.time() * 1000)),
    }

    url = f"{api_base_for_country(country_code)}/passport/login"
    try:
        async with session.post(
            url, headers=headers, json=payload, timeout=aiohttp.ClientTimeout(total=timeout)
        ) as resp:
            if resp.status >= 500:
                raise CannotConnectError(f"Anker API returned HTTP {resp.status}")
            body = await resp.json(content_type=None)
    except CloudAuthError:
        raise
    except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
        raise CannotConnectError("Could not reach Anker login API") from exc

    if not isinstance(body, dict):
        raise CannotConnectError("Unexpected Anker login response")

    code = body.get("code")
    data = body.get("data")
    if code in _CAPTCHA_CODES or (isinstance(data, dict) and data.get("captcha_id")):
        raise CaptchaRequiredError("Anker requested captcha verification")
    if code in _AUTH_ERROR_CODES:
        raise InvalidAuthError("Invalid Anker email or password")
    if code != 0:
        raise CannotConnectError(f"Anker login failed (code {code})")

    user_id = data.get("user_id") if isinstance(data, dict) else None
    if not isinstance(user_id, str) or not user_id.strip():
        raise CannotConnectError("Anker login response did not include user_id")
    return user_id.strip()
