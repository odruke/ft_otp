"""Tests for the secret file (.env) that holds the Fernet key."""

import os
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from conftest import fed_fifo, needs_non_root
from ft_otp import secret
from ft_otp.errors import KeyManagerError, SecretError


def write_env(path: Path, text: str, mode: int = 0o400) -> None:
    path.write_text(text)
    path.chmod(mode)


def test_creates_the_secret_the_first_time(env_path: Path) -> None:
    value = secret.load_secret()
    Fernet(value)  # a usable Fernet key
    assert env_path.read_text() == f"{secret.ENV_VAR}={value.decode()}\n"
    assert stat.S_IMODE(os.stat(env_path).st_mode) == 0o400


def test_reuses_an_existing_secret(env_path: Path) -> None:
    first = secret.load_secret()
    content = env_path.read_bytes()
    assert secret.load_secret() == first
    assert env_path.read_bytes() == content  # never overwritten


def test_reads_a_secret_among_other_lines(env_path: Path) -> None:
    key = Fernet.generate_key().decode()
    write_env(env_path, f"# comment\n\nOTHER=1\n {secret.ENV_VAR} = {key} \n")
    assert secret.load_secret() == key.encode()


@pytest.mark.parametrize(
    "content",
    [
        "garbage\n",
        "",
        f"{secret.ENV_VAR}=\n",
        f"{secret.ENV_VAR}=not-a-fernet-key\n",
        f"WRONG_NAME={Fernet.generate_key().decode()}\n",
    ],
)
def test_refuses_an_unusable_secret(env_path: Path, content: str) -> None:
    write_env(env_path, content)
    with pytest.raises(SecretError, match="does not contain a usable secret"):
        secret.load_secret()
    assert env_path.read_text() == content  # never replaced


def test_refuses_a_secret_that_is_not_utf8(env_path: Path) -> None:
    env_path.write_bytes(b"\xff\xfe")
    env_path.chmod(0o400)
    with pytest.raises(SecretError, match="does not contain a usable secret"):
        secret.load_secret()


@pytest.mark.parametrize("mode", [0o600, 0o644, 0o640, 0o604, 0o444, 0o200])
def test_refuses_a_secret_that_is_not_read_only_for_its_owner(
    env_path: Path, mode: int
) -> None:
    write_env(env_path, f"{secret.ENV_VAR}={Fernet.generate_key().decode()}\n")
    env_path.chmod(mode)
    with pytest.raises(SecretError, match="must be read-only for its owner"):
        secret.load_secret()


def test_without_create_a_missing_secret_is_an_error(env_path: Path) -> None:
    with pytest.raises(SecretError, match="secret file is missing"):
        secret.load_secret(create=False)
    assert not os.path.lexists(env_path)  # never created when reading


def test_without_create_an_existing_secret_is_returned(env_path: Path) -> None:
    key = Fernet.generate_key().decode()
    write_env(env_path, f"{secret.ENV_VAR}={key}\n")
    assert secret.load_secret(create=False) == key.encode()


def test_refuses_a_symbolic_link(env_path: Path, tmp_path: Path) -> None:
    target = tmp_path / "real.env"
    write_env(target, f"{secret.ENV_VAR}={Fernet.generate_key().decode()}\n")
    env_path.symlink_to(target)
    with pytest.raises(SecretError, match="symbolic link"):
        secret.load_secret()


def test_refuses_a_broken_symbolic_link(env_path: Path, tmp_path: Path) -> None:
    env_path.symlink_to(tmp_path / "missing")
    with pytest.raises(SecretError, match="symbolic link"):
        secret.load_secret()
    assert not (tmp_path / "missing").exists()  # nothing created through it


def test_refuses_a_directory(env_path: Path) -> None:
    env_path.mkdir()
    with pytest.raises(SecretError, match="is a directory"):
        secret.load_secret()


def test_refuses_a_named_pipe(env_path: Path) -> None:
    key = Fernet.generate_key().decode()
    with fed_fifo(env_path, f"{secret.ENV_VAR}={key}\n"):
        with pytest.raises(SecretError, match="not a regular file"):
            secret.load_secret()


@needs_non_root
def test_reports_why_the_secret_cannot_be_created(
    env_path: Path, tmp_path: Path
) -> None:
    tmp_path.chmod(0o500)
    try:
        with pytest.raises(
            SecretError, match="cannot create the secret file: Permission denied"
        ):
            secret.load_secret()
    finally:
        tmp_path.chmod(0o700)


@needs_non_root
def test_reports_why_the_secret_cannot_be_accessed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "locked"
    folder.mkdir()
    monkeypatch.setattr(secret, "ENV_PATH", folder / ".env")
    folder.chmod(0o000)
    try:
        with pytest.raises(
            SecretError, match="cannot access the secret file: Permission denied"
        ):
            secret.load_secret()
    finally:
        folder.chmod(0o700)


def test_errors_never_contain_the_secret(env_path: Path) -> None:
    key = Fernet.generate_key().decode()
    write_env(env_path, f"{secret.ENV_VAR}={key}\n", 0o644)
    with pytest.raises(KeyManagerError) as excinfo:
        secret.load_secret()
    assert key not in str(excinfo.value)
