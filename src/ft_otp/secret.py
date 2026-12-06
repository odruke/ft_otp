"""Secret file (.env) holding the Fernet key that encrypts ft_otp.key.

UI-agnostic: returns values or raises SecretError.
Messages never contain the secret.
"""

import os
from pathlib import Path

from cryptography.fernet import Fernet

from ft_otp.errors import SecretError
from ft_otp.constants import PROJECT_ROOT
from ft_otp.file_validation import validate_file, NOT_REGULAR

ENV_VAR = "FT_OTP_SECRET"
ENV = ".env"
ENV_PATH = PROJECT_ROOT / ENV


def _create_secret(path: Path) -> bytes:
    """Create .env with a new random key. Fails if the file already exists."""
    secret = Fernet.generate_key()
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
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

def load_secret() -> bytes:
    """Return the Fernet key stored in .env, creating .env the first time."""
    try:
        os.lstat(ENV_PATH)
    except FileNotFoundError:
        _create_secret(ENV_PATH)  # raises SecretError with the real cause
    except OSError as e:
        raise SecretError(
            f"{ENV_PATH}: cannot access the secret file: {e.strerror}."
        ) from None
    validate_file(ENV_PATH, NOT_REGULAR)
    value = _get_secret_value(ENV_PATH)
    if value is None:
        raise SecretError(
            NOT_REGULAR.format(
                path=ENV_PATH, cause="does not contain a usable secret"
            )
        )
    return value
