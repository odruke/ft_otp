"""Tests for the key manager core: reading the hex key, storing it, reset."""

import os
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from conftest import VALID_HEX, fed_fifo, needs_non_root, write_hex
from ft_otp import key_manager, secret
from ft_otp.errors import (
    EraseError,
    InvalidFile,
    InvalidKeyError,
    KeyExistsError,
    KeyFileNotFoundError,
    KeyManagerError,
    SecretError,
    UnsupportedFileError,
    WriteError,
)
from ft_otp.key_manager import PathKind, ResetOutcome

HEX_MESSAGE = "only hexadecimal characters"
EVEN_MESSAGE = "even number of characters"
LENGTH_MESSAGE = "between 64 and 1024"


def decrypt_stored(seed_path: Path, env_path: Path) -> bytes:
    value = env_path.read_text().strip().partition("=")[2]
    return Fernet(value).decrypt(seed_path.read_bytes())


# --- _parse_hex: the hex rules -------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        VALID_HEX,
        "ab" * 512,  # 1024 characters, the maximum
        VALID_HEX.upper(),
        f"  {VALID_HEX}\n",  # surrounding whitespace is ignored
        f"\t{VALID_HEX}\r\n",
    ],
)
def test_parse_hex_accepts_valid_keys(text: str) -> None:
    assert key_manager._parse_hex(text) == bytes.fromhex(text.strip())


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("g" + VALID_HEX[1:], HEX_MESSAGE),
        (VALID_HEX[:32] + " " + VALID_HEX[32:], HEX_MESSAGE),  # inner space
        (VALID_HEX[:32] + "\n" + VALID_HEX[32:], HEX_MESSAGE),
        ("0x" + VALID_HEX[2:], HEX_MESSAGE),
        (VALID_HEX + "a", EVEN_MESSAGE),
        ("ab" * 31, LENGTH_MESSAGE),  # 62 characters
        ("ab" * 513, LENGTH_MESSAGE),  # 1026 characters
        ("", LENGTH_MESSAGE),
        ("   \n", LENGTH_MESSAGE),
    ],
)
def test_parse_hex_rejects_invalid_keys(text: str, message: str) -> None:
    with pytest.raises(InvalidKeyError, match=message):
        key_manager._parse_hex(text)


def test_parse_hex_reports_the_first_broken_rule() -> None:
    # Odd and not hex: the hex rule comes first.
    with pytest.raises(InvalidKeyError, match=HEX_MESSAGE):
        key_manager._parse_hex("zzz")
    # Odd and too short: the even rule comes before the length rule.
    with pytest.raises(InvalidKeyError, match=EVEN_MESSAGE):
        key_manager._parse_hex("abc")


# --- read_seed: reading the input file -----------------------------------


def test_read_seed_returns_the_seed(tmp_path: Path) -> None:
    path = write_hex(tmp_path / "key.hex", VALID_HEX + "\n")
    assert key_manager.read_seed(path) == bytes.fromhex(VALID_HEX)


def test_read_seed_accepts_the_largest_file(tmp_path: Path) -> None:
    path = write_hex(tmp_path / "key.hex", "ab" * 512 + "\n")  # 1025 bytes
    assert len(key_manager.read_seed(path)) == 512


def test_read_seed_missing_file(tmp_path: Path) -> None:
    with pytest.raises(KeyFileNotFoundError, match="key.hex: file not found"):
        key_manager.read_seed(tmp_path / "key.hex")


def test_read_seed_invalid_key_names_the_file(tmp_path: Path) -> None:
    path = write_hex(tmp_path / "key.hex", "zz")
    with pytest.raises(InvalidKeyError, match=f"^{path}: .*{HEX_MESSAGE}"):
        key_manager.read_seed(path)


def test_read_seed_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "key.hex"
    path.write_bytes(b"\xff\xfe" + VALID_HEX.encode())
    with pytest.raises(UnsupportedFileError, match="not valid UTF-8"):
        key_manager.read_seed(path)


def test_read_seed_refuses_a_symbolic_link(tmp_path: Path) -> None:
    target = write_hex(tmp_path / "real.hex", VALID_HEX)
    link = tmp_path / "key.hex"
    link.symlink_to(target)
    with pytest.raises(
        UnsupportedFileError, match="key file is a symbolic link"
    ):
        key_manager.read_seed(link)


def test_read_seed_refuses_a_broken_symbolic_link(tmp_path: Path) -> None:
    link = tmp_path / "key.hex"
    link.symlink_to(tmp_path / "missing")
    with pytest.raises(
        UnsupportedFileError, match="key file is a symbolic link"
    ):
        key_manager.read_seed(link)


def test_read_seed_refuses_a_directory(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFileError, match="key file is a directory"):
        key_manager.read_seed(tmp_path)


@pytest.mark.parametrize("mode", [0o644, 0o666, 0o444])
def test_read_seed_accepts_a_file_others_can_read(
    tmp_path: Path, mode: int
) -> None:
    path = write_hex(tmp_path / "key.hex", VALID_HEX)
    path.chmod(mode)
    assert key_manager.read_seed(path) == bytes.fromhex(VALID_HEX)


@needs_non_root
def test_read_seed_unreadable_file(tmp_path: Path) -> None:
    path = write_hex(tmp_path / "key.hex", VALID_HEX)
    path.chmod(0)
    with pytest.raises(UnsupportedFileError, match="Permission denied"):
        key_manager.read_seed(path)


@pytest.mark.parametrize(
    "content",
    [
        "ab" * 600,  # 1200 bytes
        "ab" * 512 + "\n\n",  # 1026 bytes: one over the limit
        "ab" * 512 + " " * 5000,  # valid key, padded beyond the limit
    ],
)
def test_read_seed_refuses_a_file_too_large(
    tmp_path: Path, content: str
) -> None:
    path = write_hex(tmp_path / "key.hex", content)
    with pytest.raises(
        UnsupportedFileError, match="too large \\(more than 1025 bytes\\)"
    ):
        key_manager.read_seed(path)


def test_read_seed_refuses_a_named_pipe(tmp_path: Path) -> None:
    with fed_fifo(tmp_path / "key.hex", VALID_HEX) as fifo:
        with pytest.raises(UnsupportedFileError, match="not a regular file"):
            key_manager.read_seed(fifo)


# --- stored_key_exists ----------------------------------------------------


def test_stored_key_exists_false_when_absent() -> None:
    assert key_manager.stored_key_exists() is False


def test_stored_key_exists_true_for_a_regular_file(seed_path: Path) -> None:
    seed_path.write_bytes(b"token")
    assert key_manager.stored_key_exists() is True


def test_stored_key_exists_refuses_a_directory(seed_path: Path) -> None:
    seed_path.mkdir()
    with pytest.raises(UnsupportedFileError, match="not a regular file"):
        key_manager.stored_key_exists()


def test_stored_key_exists_refuses_a_symbolic_link(
    seed_path: Path, tmp_path: Path
) -> None:
    seed_path.symlink_to(tmp_path / "missing")  # even a broken link
    with pytest.raises(UnsupportedFileError, match="not a regular file"):
        key_manager.stored_key_exists()


# --- _write_atomic --------------------------------------------------------


def test_write_atomic_creates_the_file_with_mode_0400(seed_path: Path) -> None:
    key_manager._write_atomic(b"data")
    assert seed_path.read_bytes() == b"data"
    assert stat.S_IMODE(os.stat(seed_path).st_mode) == 0o400


def test_write_atomic_replaces_and_leaves_no_temporary_file(
    seed_path: Path, tmp_path: Path
) -> None:
    key_manager._write_atomic(b"old")
    key_manager._write_atomic(b"new")
    assert seed_path.read_bytes() == b"new"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ft_otp.key"]


def test_write_atomic_failure_keeps_the_old_content(
    seed_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_manager._write_atomic(b"old")

    def broken_replace(src: str, dst: str) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(key_manager.os, "replace", broken_replace)
    with pytest.raises(WriteError, match="No space left on device"):
        key_manager._write_atomic(b"new")
    assert seed_path.read_bytes() == b"old"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ft_otp.key"]


def test_write_atomic_missing_folder(tmp_path: Path) -> None:
    with pytest.raises(WriteError, match="cannot write the stored key"):
        key_manager._write_atomic(b"x", tmp_path / "missing" / "ft_otp.key")


def test_write_atomic_replaces_a_link_not_its_target(
    seed_path: Path, tmp_path: Path
) -> None:
    target = tmp_path / "target"
    target.write_bytes(b"untouched")
    seed_path.symlink_to(target)
    key_manager._write_atomic(b"new")
    assert target.read_bytes() == b"untouched"
    assert not seed_path.is_symlink()
    assert seed_path.read_bytes() == b"new"


# --- save_seed --------------------------------------------------------------


def test_save_seed_stores_the_encrypted_seed(
    seed_path: Path, env_path: Path
) -> None:
    seed = bytes.fromhex(VALID_HEX)
    key_manager.save_seed(seed)
    stored = seed_path.read_bytes()
    assert seed not in stored and VALID_HEX.encode() not in stored
    assert not stored.endswith(b"\n")
    assert decrypt_stored(seed_path, env_path) == seed
    assert stat.S_IMODE(os.stat(seed_path).st_mode) == 0o400
    assert stat.S_IMODE(os.stat(env_path).st_mode) == 0o400


def test_save_seed_creates_the_secret_on_first_write(env_path: Path) -> None:
    assert not env_path.exists()
    key_manager.save_seed(bytes.fromhex(VALID_HEX))
    assert env_path.read_text().startswith(f"{secret.ENV_VAR}=")


def test_save_seed_reuses_the_existing_secret(
    seed_path: Path, env_path: Path
) -> None:
    key_manager.save_seed(bytes.fromhex(VALID_HEX))
    first_secret = env_path.read_bytes()
    new_seed = bytes.fromhex("ff" * 32)
    key_manager.save_seed(new_seed, replace=True)
    assert env_path.read_bytes() == first_secret
    assert decrypt_stored(seed_path, env_path) == new_seed


def test_save_seed_never_replaces_without_being_asked(
    seed_path: Path, env_path: Path
) -> None:
    seed_path.write_bytes(b"old token")
    with pytest.raises(KeyExistsError, match="already exists"):
        key_manager.save_seed(bytes.fromhex(VALID_HEX))
    assert seed_path.read_bytes() == b"old token"
    assert not env_path.exists()  # nothing created either


def test_save_seed_replaces_when_asked(seed_path: Path, env_path: Path) -> None:
    seed_path.write_bytes(b"old token")
    key_manager.save_seed(bytes.fromhex(VALID_HEX), replace=True)
    assert decrypt_stored(seed_path, env_path) == bytes.fromhex(VALID_HEX)


def test_save_seed_unusable_secret_changes_nothing(
    seed_path: Path, env_path: Path
) -> None:
    env_path.write_text("garbage\n")
    env_path.chmod(0o400)
    with pytest.raises(KeyManagerError):
        key_manager.save_seed(bytes.fromhex(VALID_HEX))
    assert not seed_path.exists()


def test_each_secret_makes_a_different_token(
    seed_path: Path, env_path: Path
) -> None:
    seed = bytes.fromhex(VALID_HEX)
    key_manager.save_seed(seed)
    first = seed_path.read_bytes()
    env_path.unlink()
    key_manager.save_seed(seed, replace=True)
    assert seed_path.read_bytes() != first


# --- reset ------------------------------------------------------------------


def test_reset_status_both_absent(seed_path: Path, env_path: Path) -> None:
    assert key_manager.reset_status() == {
        seed_path: PathKind.ABSENT,
        env_path: PathKind.ABSENT,
    }


def test_reset_status_files_and_directories(
    seed_path: Path, env_path: Path
) -> None:
    seed_path.mkdir()
    env_path.write_text("x")
    assert key_manager.reset_status() == {
        seed_path: PathKind.DIRECTORY,
        env_path: PathKind.OTHER,
    }


def test_reset_erases_both_files(seed_path: Path, env_path: Path) -> None:
    seed_path.write_bytes(b"token")
    env_path.write_text("x")
    results = key_manager.reset()
    assert [(r.path, r.outcome) for r in results] == [
        (seed_path, ResetOutcome.ERASED),
        (env_path, ResetOutcome.ERASED),
    ]
    assert not seed_path.exists() and not env_path.exists()


def test_reset_reports_absent_files(seed_path: Path, env_path: Path) -> None:
    results = key_manager.reset()
    assert [r.outcome for r in results] == [ResetOutcome.ABSENT] * 2


def test_reset_never_erases_a_directory(seed_path: Path, env_path: Path) -> None:
    seed_path.mkdir()
    env_path.write_text("x")
    key_result, env_result = key_manager.reset()
    assert key_result.outcome is ResetOutcome.NOT_ERASED
    assert isinstance(key_result.error, EraseError)
    assert "is a directory" in str(key_result.error)
    assert seed_path.is_dir()
    assert env_result.outcome is ResetOutcome.ERASED  # the other still goes


def test_reset_erases_a_link_not_its_target(
    seed_path: Path, tmp_path: Path
) -> None:
    target = tmp_path / "target"
    target.write_text("keep me")
    seed_path.symlink_to(target)
    key_manager.reset()
    assert not os.path.lexists(seed_path)
    assert target.read_text() == "keep me"


def test_reset_failure_on_one_file_does_not_stop_the_other(
    seed_path: Path, env_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed_path.write_bytes(b"token")
    env_path.write_text("x")
    real_unlink = os.unlink

    def unlink(path: Path) -> None:
        if Path(path) == seed_path:
            raise PermissionError(13, "Permission denied")
        real_unlink(path)

    monkeypatch.setattr(key_manager.os, "unlink", unlink)
    key_result, env_result = key_manager.reset()
    assert key_result.outcome is ResetOutcome.NOT_ERASED
    assert "Permission denied" in str(key_result.error)
    assert env_result.outcome is ResetOutcome.ERASED
    assert seed_path.exists()


# --- get_seed: decrypting a stored key file ---------------------------------

SEED = bytes.fromhex(VALID_HEX)


def rewrite(path: Path, data: bytes, mode: int = 0o400) -> None:
    """Replace a (possibly read-only) file's content, then set its mode."""
    if path.exists():
        path.chmod(0o600)
    path.write_bytes(data)
    path.chmod(mode)


@pytest.fixture
def stored(seed_path: Path) -> Path:
    key_manager.save_seed(SEED)
    return seed_path


def test_get_seed_returns_the_stored_seed(stored: Path) -> None:
    assert key_manager.get_seed(stored) == SEED


@pytest.mark.parametrize("hex_key", ["ab" * 32, "cd" * 512])
def test_get_seed_round_trip_at_both_size_limits(
    seed_path: Path, hex_key: str
) -> None:
    key_manager.save_seed(bytes.fromhex(hex_key))
    assert key_manager.get_seed(seed_path) == bytes.fromhex(hex_key)
    assert seed_path.stat().st_size <= key_manager.MAX_STORED_KEY_BYTES


def test_the_largest_stored_key_is_exactly_the_limit(seed_path: Path) -> None:
    key_manager.save_seed(b"x" * 512)
    assert seed_path.stat().st_size == key_manager.MAX_STORED_KEY_BYTES == 780


def test_get_seed_reads_any_path_and_name(stored: Path, tmp_path: Path) -> None:
    other = tmp_path / "elsewhere" / "my.otp"
    other.parent.mkdir()
    rewrite(other, stored.read_bytes())
    assert key_manager.get_seed(other) == SEED


def test_get_seed_changes_nothing(stored: Path, env_path: Path) -> None:
    before = [(p.read_bytes(), os.stat(p).st_mode) for p in (stored, env_path)]
    key_manager.get_seed(stored)
    after = [(p.read_bytes(), os.stat(p).st_mode) for p in (stored, env_path)]
    assert after == before


def not_valid(path: Path, cause: str) -> str:
    """Regex for the single 'not a valid key file (<cause>)' message."""
    import re

    return f"^{re.escape(str(path))}: not a valid key file \\(.*{cause}.*\\)\\.$"


def test_get_seed_missing_file(stored: Path, tmp_path: Path) -> None:
    path = tmp_path / "missing.key"
    with pytest.raises(InvalidFile, match=not_valid(path, "does not exist")):
        key_manager.get_seed(path)


def test_get_seed_refuses_a_symbolic_link(stored: Path, tmp_path: Path) -> None:
    link = tmp_path / "link.key"
    link.symlink_to(stored)  # even to a valid stored key
    with pytest.raises(InvalidFile, match=not_valid(link, "symbolic link")):
        key_manager.get_seed(link)


def test_get_seed_refuses_a_directory(stored: Path, tmp_path: Path) -> None:
    folder = tmp_path / "dir.key"
    folder.mkdir()
    with pytest.raises(InvalidFile, match=not_valid(folder, "is a directory")):
        key_manager.get_seed(folder)


def test_get_seed_refuses_a_named_pipe(stored: Path, tmp_path: Path) -> None:
    with fed_fifo(tmp_path / "pipe.key", stored.read_text(), 0o400) as fifo:
        with pytest.raises(InvalidFile, match=not_valid(fifo, "not a regular")):
            key_manager.get_seed(fifo)


@pytest.mark.parametrize("mode", [0o600, 0o644, 0o440, 0o404, 0o200])
def test_get_seed_refuses_any_mode_but_0400(stored: Path, mode: int) -> None:
    stored.chmod(mode)
    with pytest.raises(InvalidFile, match=not_valid(stored, f"mode {mode:04o}")):
        key_manager.get_seed(stored)


def test_get_seed_refuses_a_file_too_large(stored: Path) -> None:
    rewrite(stored, b"A" * 781)  # one byte over the limit
    with pytest.raises(InvalidFile, match=not_valid(stored, "too large")):
        key_manager.get_seed(stored)


@pytest.mark.parametrize(
    "change",
    [
        lambda token: token + b"\n",  # whitespace Fernet would ignore
        lambda token: b" " + token,
        lambda token: token[:40] + b"*" + token[40:],  # stray character
        lambda token: token[:-5] + (b"A" if token[-5:-4] != b"A" else b"B")
        + token[-4:],  # one changed character
        lambda token: token[:-10],  # truncated
        lambda token: b"",  # empty
        lambda token: b"not a token at all",
        lambda token: VALID_HEX.encode(),  # the seed in clear text
    ],
)
def test_get_seed_refuses_a_modified_file(stored: Path, change) -> None:
    rewrite(stored, change(stored.read_bytes()))
    with pytest.raises(InvalidFile, match=not_valid(stored, "cannot be decrypted")):
        key_manager.get_seed(stored)


def test_get_seed_refuses_a_key_from_another_secret(
    stored: Path, env_path: Path
) -> None:
    rewrite(stored, Fernet(Fernet.generate_key()).encrypt(SEED))
    with pytest.raises(InvalidFile, match=not_valid(stored, "cannot be decrypted")):
        key_manager.get_seed(stored)


@pytest.mark.parametrize("size", [0, 31, 513])
def test_get_seed_refuses_a_decrypted_seed_of_the_wrong_size(
    stored: Path, env_path: Path, size: int
) -> None:
    rewrite(stored, Fernet(secret.load_secret()).encrypt(b"x" * size))
    with pytest.raises(InvalidFile, match=not_valid(stored, "valid seed")):
        key_manager.get_seed(stored)


def test_get_seed_missing_secret_is_never_created(
    stored: Path, env_path: Path
) -> None:
    env_path.unlink()
    with pytest.raises(SecretError, match="secret file is missing"):
        key_manager.get_seed(stored)
    assert not os.path.lexists(env_path)


def test_get_seed_checks_the_secret_before_the_key_file(
    env_path: Path, tmp_path: Path
) -> None:
    with pytest.raises(SecretError):  # not "does not exist" for the key file
        key_manager.get_seed(tmp_path / "missing.key")


def test_get_seed_refuses_a_secret_that_is_not_read_only(
    stored: Path, env_path: Path
) -> None:
    env_path.chmod(0o600)
    with pytest.raises(SecretError, match="the secret has mode 0600"):
        key_manager.get_seed(stored)


def test_get_seed_errors_never_contain_the_seed(stored: Path) -> None:
    stored.chmod(0o644)
    with pytest.raises(InvalidFile) as excinfo:
        key_manager.get_seed(stored)
    assert VALID_HEX not in str(excinfo.value)
