"""Tests for the secret file helpers (spec 001, task T3)."""

import os
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from ft_otp.errors import KeyManagerError, SecretError
from ft_otp.secret import ENV_VAR, check_secret, create_secret

IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


def write_env(path: Path, content: bytes | str, mode: int = 0o600) -> Path:
    if isinstance(content, str):
        content = content.encode()
    path.write_bytes(content)
    path.chmod(mode)
    return path


def valid_env(path: Path, mode: int = 0o600) -> bytes:
    secret = Fernet.generate_key()
    write_env(path, f"{ENV_VAR}={secret.decode()}\n", mode)
    return secret


# ---- check_secret (FR-18, FR-19, FR-46, FR-47) -------------------------------


def test_check_secret_absent_returns_none(tmp_path: Path) -> None:
    assert check_secret(tmp_path / ".env") is None


def test_check_secret_valid_returns_secret(tmp_path: Path) -> None:
    secret = valid_env(tmp_path / ".env")
    assert check_secret(tmp_path / ".env") == secret


def test_check_secret_rejects_directory(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.mkdir()
    with pytest.raises(SecretError, match="regular"):
        check_secret(env)


def test_check_secret_rejects_symlink_before_permissions(tmp_path: Path) -> None:
    target = tmp_path / "real_env"
    valid_env(target, mode=0o644)  # loose permissions too: regular-file check wins
    env = tmp_path / ".env"
    env.symlink_to(target)
    with pytest.raises(SecretError, match="regular"):
        check_secret(env)


def test_check_secret_rejects_loose_permissions(tmp_path: Path) -> None:
    valid_env(tmp_path / ".env", mode=0o644)
    with pytest.raises(SecretError, match="chmod 600"):
        check_secret(tmp_path / ".env")


@pytest.mark.parametrize(
    "content",
    [
        b"",
        f"{ENV_VAR}=not-a-fernet-key\n".encode(),
        b"OTHER_VAR=abc\n",
        b"\xff\xfe\xfd",
    ],
    ids=["empty", "garbage-value", "missing-variable", "invalid-utf8"],
)
def test_check_secret_rejects_unusable_content(tmp_path: Path, content: bytes) -> None:
    write_env(tmp_path / ".env", content)
    with pytest.raises(SecretError, match="reset"):
        check_secret(tmp_path / ".env")


def test_check_secret_messages_never_contain_the_secret(tmp_path: Path) -> None:
    secret = valid_env(tmp_path / ".env", mode=0o640)
    with pytest.raises(SecretError) as excinfo:
        check_secret(tmp_path / ".env")
    assert secret.decode() not in str(excinfo.value)


# ---- create_secret (FR-16, FR-17, FR-34) ---------------------------------------


def test_create_secret_makes_owner_only_file_with_valid_key(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    secret = create_secret(env)
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    Fernet(secret)  # valid Fernet key
    assert check_secret(env) == secret


def test_create_secret_never_overwrites(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    original = valid_env(env)
    with pytest.raises(SecretError):
        create_secret(env)
    assert check_secret(env) == original


@pytest.mark.skipif(IS_ROOT, reason="root ignores folder permissions")
def test_create_secret_unwritable_folder(tmp_path: Path) -> None:
    folder = tmp_path / "locked"
    folder.mkdir(mode=0o500)
    try:
        with pytest.raises(SecretError):
            create_secret(folder / ".env")
    finally:
        folder.chmod(0o700)


def test_secret_error_is_a_key_manager_error() -> None:
    assert issubclass(SecretError, KeyManagerError)


# ---- load_secret (spec 002, task T2: FR-8 step 4, FR-9, FR-10, FR-18) ------

from ft_otp.secret import load_secret  # noqa: E402

LOST_KEYS_PHRASE = "permanently unusable"


def snapshot(path: Path) -> tuple[bytes, int, int]:
    info = os.lstat(path)
    return path.read_bytes(), stat.S_IMODE(info.st_mode), info.st_mtime_ns


def test_load_secret_valid_returns_secret(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    secret = valid_env(env)
    before = snapshot(env)
    assert load_secret(env) == secret
    assert snapshot(env) == before


def test_load_secret_missing(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert "missing" in message
    assert "-g" in message
    assert LOST_KEYS_PHRASE in message
    assert not os.path.lexists(env)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "content",
    [
        b"",
        f"{ENV_VAR}=not-a-fernet-key\n".encode(),
        b"OTHER_VAR=abc\n",
        b"\xff\xfe\xfd",
    ],
    ids=["empty", "garbage-value", "missing-variable", "invalid-utf8"],
)
def test_load_secret_rejects_unusable_content(
    tmp_path: Path, content: bytes
) -> None:
    env = write_env(tmp_path / ".env", content)
    before = snapshot(env)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert "--reset" in message
    assert LOST_KEYS_PHRASE in message
    assert snapshot(env) == before
    assert list(tmp_path.iterdir()) == [env]


def test_load_secret_messages_never_contain_the_secret(tmp_path: Path) -> None:
    secret = Fernet.generate_key().decode()
    # A real secret under the wrong variable name: present, but unusable.
    env = write_env(tmp_path / ".env", f"OTHER_VAR={secret}\n")
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    assert secret not in str(excinfo.value)
    missing = tmp_path / "missing.env"
    with pytest.raises(SecretError) as excinfo:
        load_secret(missing)
    assert secret not in str(excinfo.value)


# ---- check_secret regression (guards the _usable_secret extraction) --------


@pytest.mark.parametrize("mode", [0o400, 0o700], ids=["0400", "0700"])
def test_check_secret_still_accepts_owner_only_modes(
    tmp_path: Path, mode: int
) -> None:
    env = tmp_path / ".env"
    secret = valid_env(env, mode=mode)
    assert check_secret(env) == secret


# ---- load_secret (spec 002, task T3: FR-8, FR-9, FR-10, FR-16, FR-18) ------

FALLBACK_PHRASE = "if the original secret no longer exists"
DANGER_PHRASE = "other users could read"


def tree(root: Path) -> set[Path]:
    return set(root.rglob("*"))


def link_snapshot(path: Path) -> tuple[str, int]:
    return os.readlink(path), os.lstat(path).st_mtime_ns


def assert_not_regular_link_message(message: str) -> None:
    assert "symbolic link" in message
    assert FALLBACK_PHRASE in message
    assert LOST_KEYS_PHRASE in message
    assert message.index(FALLBACK_PHRASE) < message.index(LOST_KEYS_PHRASE)
    assert "--reset" not in message
    assert "missing" not in message


def test_load_secret_rejects_working_symlink(tmp_path: Path) -> None:
    real = tmp_path / "real.env"
    secret = valid_env(real)
    env = tmp_path / ".env"
    env.symlink_to(real)
    before_paths = tree(tmp_path)
    before_real = snapshot(real)
    before_link = link_snapshot(env)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert_not_regular_link_message(message)
    assert secret.decode() not in message
    assert snapshot(real) == before_real
    assert link_snapshot(env) == before_link
    assert tree(tmp_path) == before_paths


def test_load_secret_rejects_broken_symlink(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.symlink_to(tmp_path / "gone.env")
    before_paths = tree(tmp_path)
    before_link = link_snapshot(env)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    assert_not_regular_link_message(str(excinfo.value))
    assert link_snapshot(env) == before_link
    assert tree(tmp_path) == before_paths


def test_load_secret_rejects_directory(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.mkdir()
    mode = stat.S_IMODE(os.lstat(env).st_mode)
    before_paths = tree(tmp_path)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert "manually" in message
    assert FALLBACK_PHRASE in message
    assert LOST_KEYS_PHRASE in message
    assert message.index(FALLBACK_PHRASE) < message.index(LOST_KEYS_PHRASE)
    assert "--reset" not in message
    assert stat.S_IMODE(os.lstat(env).st_mode) == mode
    assert tree(tmp_path) == before_paths


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes")
def test_load_secret_rejects_named_pipe(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    os.mkfifo(env, 0o600)
    before = os.lstat(env)
    before_paths = tree(tmp_path)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert "remove" in message
    assert "-g" in message
    assert LOST_KEYS_PHRASE in message
    assert FALLBACK_PHRASE not in message
    assert "--reset" not in message
    after = os.lstat(env)
    assert stat.S_ISFIFO(after.st_mode)
    assert after.st_mode == before.st_mode
    assert after.st_mtime_ns == before.st_mtime_ns
    assert tree(tmp_path) == before_paths


def check_wrong_mode(
    tmp_path: Path, mode: int, *, danger: bool, garbage: bool = False
) -> None:
    env = tmp_path / ".env"
    if garbage:
        write_env(env, b"not a secret file at all", mode)
        secret = None
    else:
        secret = valid_env(env, mode)
    actual = stat.S_IMODE(os.lstat(env).st_mode)
    if actual != mode:
        pytest.skip(f"mode {mode:04o} not applied (got {actual:04o})")
    before = snapshot(env)
    before_paths = tree(tmp_path)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert "chmod 600" in message
    assert (DANGER_PHRASE in message) is danger
    assert "reset" not in message
    assert LOST_KEYS_PHRASE not in message
    if secret is not None:
        assert secret.decode() not in message
    assert snapshot(env) == before
    assert tree(tmp_path) == before_paths


@pytest.mark.parametrize("mode", [0o644, 0o602], ids=["0644", "0602"])
def test_load_secret_rejects_loose_mode_with_danger(
    tmp_path: Path, mode: int
) -> None:
    check_wrong_mode(tmp_path, mode, danger=True)


@pytest.mark.parametrize(
    "mode",
    [0o400, 0o700, 0o4600, 0o1600],
    ids=["0400", "0700", "4600-setuid", "1600-sticky"],
)
def test_load_secret_rejects_owner_only_wrong_mode(
    tmp_path: Path, mode: int
) -> None:
    check_wrong_mode(tmp_path, mode, danger=False)


def test_load_secret_symlink_checked_before_mode(tmp_path: Path) -> None:
    real = tmp_path / "real.env"
    valid_env(real, 0o644)
    env = tmp_path / ".env"
    env.symlink_to(real)
    before_real = snapshot(real)
    with pytest.raises(SecretError) as excinfo:
        load_secret(env)
    message = str(excinfo.value)
    assert_not_regular_link_message(message)
    assert "chmod 600" not in message
    assert snapshot(real) == before_real


def test_load_secret_mode_checked_before_content(tmp_path: Path) -> None:
    check_wrong_mode(tmp_path, 0o644, danger=True, garbage=True)
