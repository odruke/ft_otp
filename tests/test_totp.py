"""Tests for the hand-written HOTP/TOTP: RFC vectors and the oathtool reference."""

import base64
import shutil
import subprocess
import time

import pytest

from conftest import VALID_HEX
from ft_otp import totp

RFC_KEY = b"12345678901234567890"  # the 20-byte key of both RFCs


def test_truncate_rfc4226_example() -> None:
    # RFC 4226 section 5.4: offset 0xa = 10, bytes 50 ef 7f 19.
    digest = bytes.fromhex("1f8698690e02ca16618550ef7f19da8e945b555a")
    assert totp._truncate(digest) == 0x50EF7F19 == 1357872921


def test_truncate_clears_the_top_bit() -> None:
    digest = bytes([0xFF] * 19 + [0x00])  # offset 0, bytes ff ff ff ff
    assert totp._truncate(digest) == 0x7FFFFFFF


@pytest.mark.parametrize(
    ("counter", "expected"),
    list(
        enumerate(
            [
                "755224", "287082", "359152", "969429", "338314",
                "254676", "287922", "162583", "399871", "520489",
            ]
        )
    ),
)
def test_hotp_rfc4226_appendix_d(counter: int, expected: str) -> None:
    assert totp.hotp(RFC_KEY, counter) == expected


@pytest.mark.parametrize(
    ("unix_time", "rfc_8_digits"),
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_totp_rfc6238_appendix_b_sha1(unix_time: int, rfc_8_digits: str) -> None:
    # S mod 10^6 is the last 6 digits of S mod 10^8.
    assert totp.totp(RFC_KEY, unix_time) == rfc_8_digits[-6:]


def test_totp_keeps_leading_zeros() -> None:
    assert totp.totp(RFC_KEY, 1234567890) == "005924"


def test_totp_changes_every_30_seconds() -> None:
    assert totp.totp(RFC_KEY, 0) == totp.totp(RFC_KEY, 29.999)
    assert totp.totp(RFC_KEY, 30) != totp.totp(RFC_KEY, 29)
    assert totp.totp(RFC_KEY, 30) == totp.hotp(RFC_KEY, 1)



@pytest.mark.parametrize(
    ("unix_time", "left"),
    [
        (0, 30),  # a new code has just started
        (0.999, 30),
        (1, 29),
        (29, 1),
        (29.999, 1),
        (30, 30),
        (1234567890, 30 - 1234567890 % 30),
    ],
)
def test_seconds_left(unix_time: float, left: int) -> None:
    assert totp.seconds_left(unix_time) == left


def test_seconds_left_restarts_when_the_code_changes() -> None:
    # One second before the end, 1 s is left; then the next code starts at 30.
    assert totp.seconds_left(59) == 1
    assert totp.seconds_left(60) == 30
    assert totp.totp(RFC_KEY, 59) != totp.totp(RFC_KEY, 60)

def gnu_oathtool() -> str | None:
    """Path of GNU oathtool, or None (a Python package of the same name
    installed in the venv shadows it and does not support --totp)."""
    path = shutil.which("oathtool")
    if path is None:
        return None
    version = subprocess.run(
        [path, "--version"], capture_output=True, text=True, check=False
    )
    return path if "OATH Toolkit" in version.stdout else None


@pytest.mark.skipif(gnu_oathtool() is None, reason="GNU oathtool not installed")
@pytest.mark.parametrize("hex_key", [VALID_HEX, "f9" * 64, "0a" * 512])
def test_totp_matches_oathtool(hex_key: str) -> None:
    # The evaluation command: oathtool --totp $(cat key.hex)
    result = subprocess.run(
        [gnu_oathtool(), "--totp", hex_key],
        capture_output=True, text=True, check=True,
    )
    now = time.time()
    seed = bytes.fromhex(hex_key)
    # oathtool ran a moment before: accept the neighbouring 30-second steps.
    expected = {totp.totp(seed, now + delta) for delta in (-30, 0, 30)}
    assert result.stdout.strip() in expected


# --- the otpauth:// link for authenticator apps (QR code) ---


def test_provisioning_uri_rfc_key() -> None:
    assert totp.provisioning_uri(RFC_KEY, "alice") == (
        "otpauth://totp/ft_otp:alice?secret=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
        "&issuer=ft_otp&algorithm=SHA1&digits=6&period=30"
    )


@pytest.mark.parametrize("seed", [bytes.fromhex(VALID_HEX), b"\xf9" * 512])
def test_provisioning_uri_secret_is_base32_without_padding(seed: bytes) -> None:
    query = totp.provisioning_uri(seed, "alice").split("?", 1)[1]
    secret = dict(p.split("=", 1) for p in query.split("&"))["secret"]
    assert "=" not in secret
    padded = secret + "=" * (-len(secret) % 8)
    assert base64.b32decode(padded) == seed


def test_provisioning_uri_encodes_the_account() -> None:
    uri = totp.provisioning_uri(RFC_KEY, "jo doe:x&y")
    assert uri.startswith("otpauth://totp/ft_otp:jo%20doe%3Ax%26y?")


@pytest.mark.skipif(gnu_oathtool() is None, reason="GNU oathtool not installed")
def test_provisioning_uri_secret_gives_the_same_codes_in_oathtool() -> None:
    # What an authenticator app does with the QR code: Base32 secret -> TOTP.
    seed = bytes.fromhex(VALID_HEX)
    query = totp.provisioning_uri(seed, "alice").split("?", 1)[1]
    secret = dict(p.split("=", 1) for p in query.split("&"))["secret"]
    result = subprocess.run(
        [gnu_oathtool(), "--totp", "-b", secret],
        capture_output=True, text=True, check=True,
    )
    now = time.time()
    assert result.stdout.strip() in {
        totp.totp(seed, now + delta) for delta in (-30, 0, 30)
    }
