"""HOTP (RFC 4226) and TOTP (RFC 6238), written by hand: HMAC-SHA-1, 6 digits."""

import base64
import hashlib
import hmac
from urllib.parse import quote

TIME_STEP = 30  # seconds
DIGITS = 6
ISSUER = "ft_otp"


def _truncate(digest: bytes) -> int:
    """Dynamic truncation: a 31-bit number taken from the HMAC digest."""
    offset = digest[-1] & 0x0F
    return int.from_bytes(digest[offset:offset + 4], "big") & 0x7FFFFFFF


def hotp(key: bytes, counter: int) -> str:
    """The 6-digit one-time password for counter, zero-padded."""
    digest = hmac.new(key, counter.to_bytes(8, "big"), hashlib.sha1).digest()
    return f"{_truncate(digest) % 10 ** DIGITS:0{DIGITS}d}"


def totp(key: bytes, unix_time: float) -> str:
    """The one-time password for the 30-second step containing unix_time."""
    return hotp(key, int(unix_time // TIME_STEP))


def seconds_left(unix_time: float) -> int:
    """Whole seconds until the next 30-second step, from 30 down to 1."""
    return TIME_STEP - int(unix_time % TIME_STEP)


def provisioning_uri(seed: bytes, account: str) -> str:
    """The otpauth:// link that authenticator apps read from a QR code.

    Key Uri Format (Google Authenticator, also read by FreeOTP, Aegis,
    Authy...): the secret in Base32 without padding, and the parameters this
    module uses (SHA1, 6 digits, 30 s), so the app shows the same codes.
    """
    secret = base64.b32encode(seed).decode("ascii").rstrip("=")
    label = f"{quote(ISSUER)}:{quote(account)}"
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(ISSUER)}"
        f"&algorithm=SHA1&digits={DIGITS}&period={TIME_STEP}"
    )
