"""Tests for key loading (spec 002)."""

import dataclasses
import errno
import os
import stat
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from ft_otp import errors
from ft_otp.errors import (
    DecryptionError,
    InvalidKeyError,
    KeyFileNotFoundError,
    KeyManagerError,
    SecretError,
    UnsafePermissionsError,
    UnsupportedFileError,
)
from ft_otp.key_manager import (
    MAX_SEED_BYTES,
    MAX_STORED_KEY_BYTES,
    MIN_SEED_BYTES,
    KeyManager,
    LoadedKey,
)
from ft_otp.secret import ENV_VAR, read_env_file

SPEC_001_ERRORS = [
    errors.InvalidKeyError,
    errors.KeyFileNotFoundError,
    errors.UnsupportedFileError,
    errors.KeyExistsError,
    errors.SecretError,
    errors.WriteError,
    errors.EraseError,
]


# ---- T1: exceptions, constants, LoadedKey (NFR-2, NFR-3, FR-13, FR-15) ----


@pytest.mark.parametrize("cls", [UnsafePermissionsError, DecryptionError])
def test_new_errors_are_key_manager_errors(cls: type) -> None:
    assert issubclass(cls, KeyManagerError)
    assert cls is not KeyManagerError


@pytest.mark.parametrize("cls", [UnsafePermissionsError, DecryptionError])
@pytest.mark.parametrize("old", SPEC_001_ERRORS)
def test_new_errors_are_distinct_from_spec_001(cls: type, old: type) -> None:
    assert not issubclass(cls, old)
    assert not issubclass(old, cls)


def test_new_errors_are_distinct_from_each_other() -> None:
    assert not issubclass(UnsafePermissionsError, DecryptionError)
    assert not issubclass(DecryptionError, UnsafePermissionsError)


def test_new_errors_docstrings() -> None:
    assert "unsafe permissions" in (UnsafePermissionsError.__doc__ or "")
    assert "cannot be decrypted" in (DecryptionError.__doc__ or "")


def test_loading_constants() -> None:
    assert MAX_STORED_KEY_BYTES == 781
    assert MIN_SEED_BYTES == 32
    assert MAX_SEED_BYTES == 512


@pytest.mark.parametrize(
    "seed", [bytes(range(32)), b"\xde\xad\xbe\xef" * 8, b"A" * 512]
)
def test_loaded_key_repr_and_str_hide_seed(seed: bytes) -> None:
    key = LoadedKey(seed)
    assert key.seed == seed
    for text in (repr(key), str(key)):
        assert repr(seed) not in text
        assert str(seed) not in text
        assert seed.hex() not in text
        assert seed.hex().upper() not in text


def test_loaded_key_is_frozen() -> None:
    key = LoadedKey(bytes(32))
    with pytest.raises(dataclasses.FrozenInstanceError):
        key.seed = bytes(64)  # type: ignore[misc]


# ---- T4: loading round trip and shared helpers (FR-1, FR-7, FR-10, FR-11,
# FR-15, FR-16, NFR-1, NFR-4) ------------------------------------------------
# The helpers below are reused by every later loading test.


def make_seed(size: int) -> bytes:
    """A deterministic seed of the given size (not plain ASCII text)."""
    return bytes((i * 7 + 3) % 256 for i in range(size))


def store(key_path: Path, secret_path: Path, seed: bytes) -> KeyManager:
    """Store seed with spec 001's KeyManager.save and return the manager."""
    manager = KeyManager(key_path, secret_path)
    manager.save(seed)
    return manager


def secret_of(secret_path: Path) -> str:
    """The secret held in .env (for leak checks only)."""
    return read_env_file(secret_path)[ENV_VAR]


def file_state(path: Path) -> tuple[bytes | None, int, int] | None:
    """Bytes (regular files only), S_IMODE and st_mtime_ns, or None."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    data = path.read_bytes() if stat.S_ISREG(info.st_mode) else None
    return data, stat.S_IMODE(info.st_mode), info.st_mtime_ns


def snapshot(root: Path, *paths: Path) -> tuple[object, ...]:
    """State of the given files plus the set of paths under root."""
    tree = {p.relative_to(root) for p in root.rglob("*")}
    return (tree, *(file_state(p) for p in paths))


def assert_no_leak(
    text: str, seed: bytes, secret_value: str | None = None
) -> None:
    """Assert text shows neither the seed (bytes, hex) nor the secret."""
    assert repr(seed) not in text
    assert str(seed) not in text
    assert seed.hex() not in text
    assert seed.hex().upper() not in text
    if secret_value is not None:
        assert secret_value not in text


def assert_no_clear_seed_on_disk(root: Path, seed: bytes) -> None:
    """No regular file under root contains the seed in clear."""
    clear = (seed, seed.hex().encode(), seed.hex().upper().encode())
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            data = path.read_bytes()
            assert not any(c in data for c in clear), path


SEED_SIZES = [MIN_SEED_BYTES, 100, MAX_SEED_BYTES]


@pytest.mark.parametrize("size", SEED_SIZES)
def test_load_round_trip_from_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    monkeypatch.chdir(tmp_path)
    seed = make_seed(size)
    key_path = Path("ft_otp.key")  # relative to the current directory
    secret_path = tmp_path / ".env"
    store(key_path, secret_path, seed)
    loaded = KeyManager(key_path, secret_path).load()
    assert isinstance(loaded, LoadedKey)
    assert loaded.seed == seed
    assert_no_leak(repr(loaded), seed, secret_of(secret_path))


@pytest.mark.parametrize("size", SEED_SIZES)
def test_load_round_trip_from_another_directory_and_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    seed = make_seed(size)
    key_path = elsewhere / "backup.stored"
    secret_path = tmp_path / "project" / ".env"
    secret_path.parent.mkdir()
    store(key_path, secret_path, seed)
    loaded = KeyManager(key_path, secret_path).load()
    assert loaded.seed == seed


@pytest.mark.parametrize("size", SEED_SIZES)
def test_load_changes_nothing_on_disk(tmp_path: Path, size: int) -> None:
    seed = make_seed(size)
    key_path = tmp_path / "ft_otp.key"
    secret_path = tmp_path / ".env"
    store(key_path, secret_path, seed)
    before = snapshot(tmp_path, key_path, secret_path)
    assert KeyManager(key_path, secret_path).load().seed == seed
    assert snapshot(tmp_path, key_path, secret_path) == before
    assert_no_clear_seed_on_disk(tmp_path, seed)


def test_load_missing_key_and_secret_reports_secret_first(
    tmp_path: Path,
) -> None:
    seed = make_seed(MIN_SEED_BYTES)
    key_path = tmp_path / "ft_otp.key"
    secret_path = tmp_path / ".env"
    store(key_path, secret_path, seed)
    secret_value = secret_of(secret_path)
    key_path.unlink()
    secret_path.unlink()
    before = snapshot(tmp_path, key_path, secret_path)
    with pytest.raises(SecretError) as info:
        KeyManager(key_path, secret_path).load()
    assert not os.path.lexists(secret_path)  # never created (FR-10)
    assert snapshot(tmp_path, key_path, secret_path) == before
    assert_no_leak(str(info.value), seed, secret_value)


# ---- T5: stored key file exists, is regular, has mode 0600 (FR-2, FR-3,
# FR-5, FR-7, FR-16 steps 5-7, NFR-2, NFR-3) ---------------------------------

KEY_DANGER_PHRASE = "other users can read or change"


def stored(tmp_path: Path) -> tuple[Path, Path, bytes, str]:
    """A valid stored key and .env under tmp_path: paths, seed, secret."""
    seed = make_seed(MIN_SEED_BYTES)
    key_path = tmp_path / "ft_otp.key"
    secret_path = tmp_path / ".env"
    store(key_path, secret_path, seed)
    return key_path, secret_path, seed, secret_of(secret_path)


def meta(path: Path) -> tuple[int, int, int] | None:
    """st_mode, st_mtime_ns and st_size from lstat (never reads), or None."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return None
    return info.st_mode, info.st_mtime_ns, info.st_size


def check_rejected(
    tmp_path: Path,
    key_path: Path,
    secret_path: Path,
    error: type,
    seed: bytes,
    secret_value: str,
) -> str:
    """Load must raise error and change nothing; return the message."""
    before = snapshot(tmp_path, secret_path)
    before_key = meta(key_path)
    with pytest.raises(error) as info:
        KeyManager(key_path, secret_path).load()
    message = str(info.value)
    assert_no_leak(message, seed, secret_value)
    assert meta(key_path) == before_key
    assert snapshot(tmp_path, secret_path) == before
    return message


def test_load_missing_stored_key(tmp_path: Path) -> None:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    key_path.unlink()
    message = check_rejected(
        tmp_path, key_path, secret_path, KeyFileNotFoundError, seed,
        secret_value,
    )
    assert "not found" in message
    assert not os.path.lexists(key_path)


def check_not_regular(tmp_path: Path, make: object) -> None:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    target = make(tmp_path, key_path)  # type: ignore[operator]
    message = check_rejected(
        tmp_path, target, secret_path, UnsupportedFileError, seed,
        secret_value,
    )
    assert "not a regular file" in message


def make_directory(tmp_path: Path, key_path: Path) -> Path:
    path = tmp_path / "dir.key"
    path.mkdir()
    return path


def make_dev_null(tmp_path: Path, key_path: Path) -> Path:
    return Path(os.devnull)


def make_fifo(tmp_path: Path, key_path: Path) -> Path:
    path = tmp_path / "pipe.key"
    os.mkfifo(path, 0o600)
    return path


def make_link_to_valid(tmp_path: Path, key_path: Path) -> Path:
    path = tmp_path / "link.key"
    path.symlink_to(key_path)
    return path


def make_broken_link(tmp_path: Path, key_path: Path) -> Path:
    path = tmp_path / "broken.key"
    path.symlink_to(tmp_path / "does-not-exist.key")
    return path


@pytest.mark.parametrize(
    "make",
    [make_directory, make_dev_null, make_link_to_valid, make_broken_link],
    ids=["directory", "dev-null", "link-to-valid", "broken-link"],
)
def test_load_rejects_non_regular_stored_key(
    tmp_path: Path, make: object
) -> None:
    check_not_regular(tmp_path, make)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes")
def test_load_rejects_fifo_stored_key(tmp_path: Path) -> None:
    check_not_regular(tmp_path, make_fifo)


def test_load_through_symlinked_folder(tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    seed = make_seed(MIN_SEED_BYTES)
    secret_path = tmp_path / ".env"
    store(real / "ft_otp.key", secret_path, seed)
    linked = tmp_path / "linked"
    linked.symlink_to(real, target_is_directory=True)
    key_path = linked / "ft_otp.key"
    assert KeyManager(key_path, secret_path).load().seed == seed


def check_wrong_key_mode(
    tmp_path: Path, mode: int, *, danger: bool, garbage: bool = False
) -> None:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    if garbage:
        key_path.write_bytes(b"this is not a stored key at all")
    before_content = snapshot(tmp_path, key_path, secret_path)
    os.chmod(key_path, mode)
    actual = stat.S_IMODE(os.lstat(key_path).st_mode)
    if actual != mode:
        pytest.skip(f"mode {mode:04o} not applied (got {actual:04o})")
    message = check_rejected(
        tmp_path, key_path, secret_path, UnsafePermissionsError, seed,
        secret_value,
    )
    assert "chmod 600" in message
    assert (KEY_DANGER_PHRASE in message) is danger
    assert stat.S_IMODE(os.lstat(key_path).st_mode) == mode  # FR-7
    os.chmod(key_path, 0o600)  # content and mtime unchanged by the load
    assert snapshot(tmp_path, key_path, secret_path) == before_content


@pytest.mark.parametrize(
    "mode", [0o644, 0o660, 0o602, 0o601], ids=["0644", "0660", "0602", "0601"]
)
def test_load_rejects_loose_key_mode_with_danger(
    tmp_path: Path, mode: int
) -> None:
    check_wrong_key_mode(tmp_path, mode, danger=True)


@pytest.mark.parametrize(
    "mode",
    [0o400, 0o700, 0o200, 0o000, 0o4600, 0o1600],
    ids=["0400", "0700", "0200", "0000", "4600-setuid", "1600-sticky"],
)
def test_load_rejects_owner_only_wrong_key_mode(
    tmp_path: Path, mode: int
) -> None:
    check_wrong_key_mode(tmp_path, mode, danger=False)


def test_load_checks_key_mode_before_content(tmp_path: Path) -> None:
    check_wrong_key_mode(tmp_path, 0o644, danger=True, garbage=True)


def test_load_write_only_key_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    os.chmod(key_path, 0o200)
    opened: list[str] = []
    real_open = os.open

    def spy(path, *args, **kwargs):  # type: ignore[no-untyped-def]
        opened.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy)
    with pytest.raises(UnsafePermissionsError) as info:
        KeyManager(key_path, secret_path).load()
    monkeypatch.undo()
    assert os.fspath(key_path) not in opened
    assert_no_leak(str(info.value), seed, secret_value)
    os.chmod(key_path, 0o600)


# ---- T6: size limit, bounded read, read failures (FR-4, FR-6, FR-19,
# FR-16 steps 8-9, NFR-2) ----------------------------------------------------

TOO_LARGE_PHRASE = "too large to be a stored key"
CANNOT_READ_PHRASE = "cannot be read"


def stored_of_size(
    tmp_path: Path, size: int
) -> tuple[Path, Path, bytes, str]:
    """A stored key file of exactly size bytes (mode 0600) and its .env."""
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    key_path.write_bytes(b"A" * size)  # an existing file keeps mode 0600
    assert stat.S_IMODE(os.lstat(key_path).st_mode) == 0o600
    assert os.lstat(key_path).st_size == size
    return key_path, secret_path, seed, secret_value


class KeyIO:
    """Spies on os.open and os.read for the stored key file only.

    The .env file is opened and read normally. on_open runs before the
    stored key is opened; read_error is raised by os.read on its fd.
    """

    def __init__(
        self,
        monkeypatch: pytest.MonkeyPatch,
        key_path: Path,
        on_open: object = None,
        read_error: OSError | None = None,
    ) -> None:
        self.key = os.fspath(key_path)
        self.opened = 0
        self.fds: set[int] = set()
        self.reads: list[int] = []
        self.on_open = on_open
        self.read_error = read_error
        self.real_open = os.open
        self.real_read = os.read
        monkeypatch.setattr(os, "open", self.open)
        monkeypatch.setattr(os, "read", self.read)

    def open(self, path, *args, **kwargs):  # type: ignore[no-untyped-def]
        if os.fspath(path) != self.key:
            return self.real_open(path, *args, **kwargs)
        self.opened += 1
        if self.on_open is not None:
            self.on_open()  # type: ignore[operator]
        fd = self.real_open(path, *args, **kwargs)
        self.fds.add(fd)
        return fd

    def read(self, fd: int, size: int) -> bytes:
        if fd not in self.fds:
            return self.real_read(fd, size)
        self.reads.append(size)
        if self.read_error is not None:
            raise self.read_error
        return self.real_read(fd, size)


def test_load_782_bytes_too_large_never_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path, secret_path, seed, secret_value = stored_of_size(
        tmp_path, MAX_STORED_KEY_BYTES + 1
    )
    before = snapshot(tmp_path, key_path, secret_path)
    io = KeyIO(monkeypatch, key_path)
    with pytest.raises(UnsupportedFileError) as info:
        KeyManager(key_path, secret_path).load()
    monkeypatch.undo()
    assert io.opened == 0  # rejected without reading (FR-4)
    assert TOO_LARGE_PHRASE in str(info.value)
    assert_no_leak(str(info.value), seed, secret_value)
    assert snapshot(tmp_path, key_path, secret_path) == before


def test_load_781_bytes_is_read_and_not_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path, secret_path, seed, secret_value = stored_of_size(
        tmp_path, MAX_STORED_KEY_BYTES
    )
    before = snapshot(tmp_path, key_path, secret_path)
    io = KeyIO(monkeypatch, key_path)
    with pytest.raises(DecryptionError) as info:  # FR-4, FR-12
        KeyManager(key_path, secret_path).load()
    monkeypatch.undo()
    assert io.opened == 1
    assert io.reads == [MAX_STORED_KEY_BYTES + 1]
    assert not isinstance(info.value, UnsupportedFileError)
    assert TOO_LARGE_PHRASE not in str(info.value)
    assert_no_leak(str(info.value), seed, secret_value)
    assert snapshot(tmp_path, key_path, secret_path) == before


def test_load_file_growing_after_size_check_is_too_large(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key_path, secret_path, seed, secret_value = stored_of_size(
        tmp_path, MAX_STORED_KEY_BYTES
    )
    before = snapshot(tmp_path, secret_path)

    def grow() -> None:
        with open(key_path, "ab") as f:
            f.write(b"B" * 100)

    io = KeyIO(monkeypatch, key_path, on_open=grow)
    with pytest.raises(UnsupportedFileError) as info:
        KeyManager(key_path, secret_path).load()
    monkeypatch.undo()
    assert io.reads == [MAX_STORED_KEY_BYTES + 1]  # exactly 782 (FR-19)
    assert TOO_LARGE_PHRASE in str(info.value)
    assert_no_leak(str(info.value), seed, secret_value)
    # only the test's own growth changed the key file
    assert key_path.read_bytes() == b"A" * MAX_STORED_KEY_BYTES + b"B" * 100
    assert stat.S_IMODE(os.lstat(key_path).st_mode) == 0o600
    assert snapshot(tmp_path, secret_path) == before


def check_read_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    open_error: OSError | None = None,
    read_error: OSError | None = None,
) -> None:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    before = snapshot(tmp_path, key_path, secret_path)

    def fail_open() -> None:
        if open_error is not None:
            raise open_error

    io = KeyIO(
        monkeypatch, key_path, on_open=fail_open, read_error=read_error
    )
    with pytest.raises(UnsupportedFileError) as info:
        KeyManager(key_path, secret_path).load()
    monkeypatch.undo()
    assert io.opened == 1
    if read_error is not None:
        assert io.reads == [MAX_STORED_KEY_BYTES + 1]
    error = info.value
    assert CANNOT_READ_PHRASE in str(error)
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    assert_no_leak(str(error), seed, secret_value)
    assert snapshot(tmp_path, key_path, secret_path) == before


def test_load_access_denied_on_open_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_read_failure(
        tmp_path,
        monkeypatch,
        open_error=PermissionError(errno.EACCES, "Permission denied"),
    )


def test_load_io_error_on_read_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    check_read_failure(
        tmp_path,
        monkeypatch,
        read_error=OSError(errno.EIO, "Input/output error"),
    )


# ---- T7: decryption exactly as read, and the seed check (FR-11, FR-12,
# FR-13, FR-14, FR-17, FR-16 steps 10-11, NFR-2, NFR-3) -----------------------


def tamper(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    """One character changed in the middle, still in the base64 alphabet."""
    i = len(token) // 2
    new = b"B" if token[i:i + 1] != b"B" else b"C"
    return token[:i] + new + token[i + 1:]


def foreign_secret(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return Fernet(Fernet.generate_key()).encrypt(seed)


def empty(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return b""


def hex_file(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return seed.hex().encode() + b"\n"


def hex_no_newline(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return seed.hex().encode()


def trailing_lf(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return token + b"\n"


def trailing_crlf(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return token + b"\r\n"


def leading_space(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    return b" " + token


def inner_space(token: bytes, secret_path: Path, seed: bytes) -> bytes:
    i = len(token) // 2
    return token[:i] + b" " + token[i:]


UNDECRYPTABLE = [
    tamper,
    foreign_secret,
    empty,
    hex_file,
    hex_no_newline,
    trailing_lf,
    trailing_crlf,
    leading_space,
    inner_space,
]
UNDECRYPTABLE_IDS = [f.__name__ for f in UNDECRYPTABLE]
DECRYPT_PHRASE = "cannot be decrypted"


def write_stored(key_path: Path, data: bytes) -> None:
    """Replace the stored key file's content and keep mode 0600."""
    key_path.write_bytes(data)
    os.chmod(key_path, 0o600)


def check_load_error(
    tmp_path: Path,
    key_path: Path,
    secret_path: Path,
    error: type,
    seed: bytes,
    secret_value: str,
) -> KeyManagerError:
    """Load must raise error, leak nothing and change nothing on disk."""
    before = snapshot(tmp_path, key_path, secret_path)
    with pytest.raises(error) as info:
        KeyManager(key_path, secret_path).load()
    assert_no_leak(str(info.value), seed, secret_value)
    assert snapshot(tmp_path, key_path, secret_path) == before
    return info.value


def undecryptable_message(tmp_path: Path, mutate: object) -> str:
    key_path, secret_path, seed, secret_value = stored(tmp_path)
    data = mutate(  # type: ignore[operator]
        key_path.read_bytes(), secret_path, seed
    )
    write_stored(key_path, data)
    error = check_load_error(
        tmp_path, key_path, secret_path, DecryptionError, seed, secret_value
    )
    assert error.__cause__ is None
    assert error.__suppress_context__ is True
    assert key_path.read_bytes() == data  # never stripped or changed
    return str(error)


@pytest.mark.parametrize("mutate", UNDECRYPTABLE, ids=UNDECRYPTABLE_IDS)
def test_load_rejects_undecryptable_content(
    tmp_path: Path, mutate: object
) -> None:
    assert DECRYPT_PHRASE in undecryptable_message(tmp_path, mutate)


def test_load_decryption_errors_share_one_message(tmp_path: Path) -> None:
    messages = set()
    for i, mutate in enumerate(UNDECRYPTABLE):
        folder = tmp_path / str(i)
        folder.mkdir()
        message = undecryptable_message(folder, mutate)
        messages.add(message.replace(str(folder), "<dir>"))
    assert len(messages) == 1  # FR-12: causes are not told apart


def stored_encrypting(
    tmp_path: Path, size: int
) -> tuple[Path, Path, bytes, str]:
    """A stored key file holding Fernet(secret).encrypt of size bytes."""
    key_path, secret_path, _, secret_value = stored(tmp_path)
    seed = make_seed(size)
    write_stored(key_path, Fernet(secret_value).encrypt(seed))
    return key_path, secret_path, seed, secret_value


@pytest.mark.parametrize(
    "size", [MIN_SEED_BYTES - 1, MAX_SEED_BYTES + 1], ids=["31", "513"]
)
def test_load_rejects_decrypted_seed_out_of_bounds(
    tmp_path: Path, size: int
) -> None:
    key_path, secret_path, seed, secret_value = stored_encrypting(
        tmp_path, size
    )
    check_load_error(
        tmp_path, key_path, secret_path, InvalidKeyError, seed, secret_value
    )


@pytest.mark.parametrize(
    "size", [MIN_SEED_BYTES, MAX_SEED_BYTES], ids=["32", "512"]
)
def test_load_accepts_decrypted_seed_at_bounds(
    tmp_path: Path, size: int
) -> None:
    key_path, secret_path, seed, secret_value = stored_encrypting(
        tmp_path, size
    )
    before = snapshot(tmp_path, key_path, secret_path)
    loaded = KeyManager(key_path, secret_path).load()
    assert loaded.seed == seed
    assert_no_leak(repr(loaded), seed, secret_value)
    assert snapshot(tmp_path, key_path, secret_path) == before
