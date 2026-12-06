"""Secret file (.env) holding the Fernet key that encrypts ft_otp.key.

UI-agnostic: returns values or raises SecretError.
Messages never contain the secret.
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet

from ft_otp.errors import InvalidFile, SecretError
from ft_otp.constants import PROJECT_ROOT
from ft_otp.file_validation import PRIVATE_MODE, validate_file, NOT_REGULAR

ENV_VAR = "FT_OTP_SECRET"
ENV = ".env"
ENV_PATH = PROJECT_ROOT / ENV


def _create_secret(path: Path) -> bytes:
    """Create .env with a new random key. Fails if the file already exists."""
    secret = Fernet.generate_key()
    try:
        # Created read-only for the owner; the new descriptor can still write.
        fd = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, PRIVATE_MODE
        )
        with os.fdopen(fd, "w") as f:
            f.write(f"{ENV_VAR}={secret.decode()}\n")
    except OSError as e:
        raise SecretError(
            f"{path}: cannot create the secret file: {e.strerror}."
        ) from None
    return secret

def _read_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines, ignoring blanks and comments."""
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            name, _, value = line.partition('=')
            values[name.strip()] = value.strip()
    return values

def _get_secret_value(path: Path) -> bytes | None:
    """Return the valid Fernet key in .env, or None if it is unusable."""
    try:
        value = _read_env_file(path).get(ENV_VAR)
        if value is None:
            return None
        Fernet(str(value))
    except (OSError, UnicodeDecodeError, ValueError, TypeError):
        return None
    return value.encode()

SECRET_MISSING = (
    "{path}: the secret file is missing, so no stored key can be "
    "decrypted. Store the key again with ft_otp -g."
)


def load_secret(create: bool = True) -> bytes:
    """Return the Fernet key stored in .env.

    With create=True (storing a key) a missing .env is created; with
    create=False (reading a stored key) it is an error: a new secret could
    not decrypt anything.
    """
    try:
        os.lstat(ENV_PATH)
    except FileNotFoundError:
        if not create:
            raise SecretError(SECRET_MISSING.format(path=ENV_PATH)) from None
        _create_secret(ENV_PATH)  # raises SecretError with the real cause
    except OSError as e:
        raise SecretError(
            f"{ENV_PATH}: cannot access the secret file: {e.strerror}."
        ) from None
    try:
        validate_file(ENV_PATH, NOT_REGULAR)
    except InvalidFile as e:
        # Same message; the type says that the secret, not a key file, failed.
        raise SecretError(str(e)) from None
    value = _get_secret_value(ENV_PATH)
    if value is None:
        raise SecretError(
            NOT_REGULAR.format(
                path=ENV_PATH, cause="does not contain a usable secret"
            )
        )
    return value
