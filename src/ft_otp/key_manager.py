import os
import stat
import string
import tempfile
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from cryptography.fernet import Fernet

from ft_otp import secret
from ft_otp.constants import PROJECT_ROOT
from ft_otp.file_validation import validate_file
from ft_otp.errors import (
    EraseError,
    InvalidFile,
    InvalidKeyError,
    KeyExistsError,
    KeyFileNotFoundError,
    UnsupportedFileError,
    WriteError,
)


MIN_HEX_LEN = 64
MAX_HEX_LEN = 1024
MAX_FILE_BYTES = MAX_HEX_LEN + 1  # 1024 hex digits plus one line break
SEED_FILE_NAME = "ft_otp.key"
SEED_PATH = PROJECT_ROOT / SEED_FILE_NAME
KEY_FILE_INVALID = "{path}: the key file {cause}."
KEY_FILE_TOO_LARGE = (
    "{path}: the key file is too large (more than {limit} bytes)."
)

def _stored_key_exists(key_path: Path) -> bool:
    """True if the stored key file exists. Its content is never read."""
    try:
        info = os.lstat(key_path)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise UnsupportedFileError(
            f"{key_path}: not a regular file. Remove it, or run "
            "ft_otp --reset (if it is a directory, you must remove it "
            "manually)."
        )
    return True

def _get_hex(path: Path) -> str:
    """Read the key file as text; it must hold at most MAX_FILE_BYTES."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        hex_bytes = os.read(fd, MAX_FILE_BYTES + 1)  # one more: detect excess
    finally:
        os.close(fd)
    if len(hex_bytes) > MAX_FILE_BYTES:
        raise UnsupportedFileError(
            KEY_FILE_TOO_LARGE.format(path=path, limit=MAX_FILE_BYTES)
        )
    return hex_bytes.decode("utf-8")

def _parse_hex(text: str) -> bytes:
    """Return the seed bytes of a hex key, ignoring surrounding whitespace.

    Rules are checked in this order, and only the first broken one is
    reported: hexadecimal characters, even count, length range.
    """
    text = text.strip()
    if any(c not in string.hexdigits for c in text):
        raise InvalidKeyError(
            "The key must contain only hexadecimal characters."
        )
    if len(text) % 2 != 0:
        raise InvalidKeyError(
            "The key must have an even number of characters."
        )
    if not MIN_HEX_LEN <= len(text) <= MAX_HEX_LEN:
        raise InvalidKeyError(
            f"The key must have between {MIN_HEX_LEN} and {MAX_HEX_LEN} "
            "hexadecimal characters."
        )
    return bytes.fromhex(text)

def _write_atomic(data: bytes, path: Path = SEED_PATH) -> None:
    """Write a temporary file (mode 0600) next to path, then swap it.

    At any moment path holds the complete old or the complete new
    content; on any failure the temporary file is removed.
    """
    path = Path(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}."
        )
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException as e:
        if tmp is not None and os.path.lexists(tmp):
            os.unlink(tmp)
        if isinstance(e, OSError):
            raise WriteError(
                f"{path}: cannot write the stored key: {e.strerror}."
            ) from None
        raise

def read_seed(path: Path) -> bytes:
    """Return the seed from a hex key file. Raises KeyManagerError subclasses."""
    if not os.path.lexists(path):  # a broken link exists: refused below
        raise KeyFileNotFoundError(f"{path}: file not found.")
    try:
        # Checked before any open: opening a named pipe would block forever.
        validate_file(path, KEY_FILE_INVALID, private=False)
    except InvalidFile as e:
        raise UnsupportedFileError(str(e)) from None
    try:
        text = _get_hex(path)
    except FileNotFoundError:
        raise KeyFileNotFoundError(f"{path}: file not found.") from None
    except UnicodeDecodeError:
        raise UnsupportedFileError(f"{path}: not valid UTF-8 text.") from None
    except OSError as e:
        raise UnsupportedFileError(
            f"{path}: cannot be read: {e.strerror}."
        ) from None
    try:
        return _parse_hex(text)
    except InvalidKeyError as e:
        raise InvalidKeyError(f"{path}: {e}") from None


def stored_key_exists() -> bool:
    return _stored_key_exists(SEED_PATH)


def save_seed(seed: bytes, replace: bool = False) -> None:
    """Encrypt the seed into ft_otp.key. Never replaces it unless asked."""
    if stored_key_exists() and not replace:
        raise KeyExistsError(f"{SEED_PATH}: a stored key already exists.")
    secret_key = secret.load_secret()      # creates .env the first time
    _write_atomic(Fernet(secret_key).encrypt(seed))


class PathKind(Enum):
    """What a reset finds at a path."""

    ABSENT = "absent"
    DIRECTORY = "directory"
    OTHER = "other"  # regular file, symbolic link or special file: erasable


class ResetOutcome(Enum):
    """What a reset did with one file."""

    ERASED = "erased"
    ABSENT = "absent"
    NOT_ERASED = "not erased"


@dataclass(frozen=True)
class ResetResult:
    """Outcome of the reset for one file; error is set when NOT_ERASED."""

    path: Path
    outcome: ResetOutcome
    error: EraseError | None = None


def reset_status() -> dict[Path, PathKind]:
    """Describe the stored key file and the secret file (read-only)."""
    status = {}
    for path in (SEED_PATH, secret.ENV_PATH):
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            status[path] = PathKind.ABSENT
            continue
        if stat.S_ISDIR(info.st_mode):
            status[path] = PathKind.DIRECTORY
        else:
            status[path] = PathKind.OTHER
    return status


def reset() -> list[ResetResult]:
    """Erase the stored key file, then the secret file.

    Each file is handled on its own, so a failure never stops the other.
    Directories are never erased; a symbolic link is erased, not its
    target.
    """
    return [_erase(path) for path in (SEED_PATH, secret.ENV_PATH)]


def _erase(path: Path) -> ResetResult:
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return ResetResult(path, ResetOutcome.ABSENT)
    if stat.S_ISDIR(info.st_mode):
        return ResetResult(
            path,
            ResetOutcome.NOT_ERASED,
            EraseError(
                f"{path}: is a directory and was not erased; "
                "you must fix it manually."
            ),
        )
    try:
        os.unlink(path)
    except OSError as e:
        return ResetResult(
            path,
            ResetOutcome.NOT_ERASED,
            EraseError(f"{path}: cannot be erased: {e.strerror}."),
        )
    return ResetResult(path, ResetOutcome.ERASED)
