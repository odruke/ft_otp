"""Shared fixtures: every test works in its own temporary folder.

The real ft_otp.key and .env live in the project folder. They are redirected
for every test (autouse), and the session fails if a test still touches them.
"""

import logging
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from ft_otp import app, key_manager, secret
from ft_otp.constants import PROJECT_ROOT

REAL_FILES = (PROJECT_ROOT / "ft_otp.key", PROJECT_ROOT / ".env")


def _snapshot(paths: tuple[Path, ...]) -> dict[Path, tuple | None]:
    result = {}
    for path in paths:
        try:
            info = os.lstat(path)
            result[path] = (info.st_ino, info.st_mtime_ns, info.st_size)
        except FileNotFoundError:
            result[path] = None
    return result


@pytest.fixture(scope="session", autouse=True)
def real_files_untouched() -> Iterator[None]:
    """Fail the run if any test created, changed or removed the real files."""
    before = _snapshot(REAL_FILES)
    yield
    assert _snapshot(REAL_FILES) == before, "a test touched the real files"


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point ft_otp.key and .env at tmp_path for this test."""
    seed_path = tmp_path / "ft_otp.key"
    env_path = tmp_path / ".env"
    monkeypatch.setattr(key_manager, "SEED_PATH", seed_path)
    monkeypatch.setattr(app, "SEED_PATH", seed_path)
    # The default value is bound when the function is defined, so patching
    # SEED_PATH alone would still write the real file.
    monkeypatch.setattr(key_manager._write_atomic, "__defaults__", (seed_path,))
    monkeypatch.setattr(secret, "ENV_PATH", env_path)
    return tmp_path


@pytest.fixture
def seed_path(isolated: Path) -> Path:
    return isolated / "ft_otp.key"


@pytest.fixture
def env_path(isolated: Path) -> Path:
    return isolated / ".env"


class CurrentStream:
    """Writes to whatever sys.stdout or sys.stderr is at the time of writing.

    pytest swaps these streams between fixture setup and the test itself, so
    a handler must not keep the object it saw during setup.
    """

    def __init__(self, name: str) -> None:
        self.name = name

    def write(self, text: str) -> int:
        return getattr(sys, self.name).write(text)

    def flush(self) -> None:
        getattr(sys, self.name).flush()


@pytest.fixture
def cli_logging(capsys: pytest.CaptureFixture[str]) -> Iterator[None]:
    """Install the real logging setup and restore the root logger afterwards.

    Read the output with capsys (caplog would not work: setup_logging
    replaces the root handlers).
    """
    root = logging.getLogger()
    saved = (root.handlers[:], root.level)
    # Detach pytest's handlers first: basicConfig(force=True) would close them.
    root.handlers.clear()
    app.setup_logging(debug=False)
    for handler in root.handlers:
        if isinstance(handler, logging.StreamHandler):
            name = "stderr" if handler.level >= logging.WARNING else "stdout"
            handler.setStream(CurrentStream(name))
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])


def write_hex(path: Path, text: str) -> Path:
    path.write_text(text)
    return path


VALID_HEX = "0123456789abcdef" * 4  # 64 characters, the minimum
needs_non_root = pytest.mark.skipif(
    os.geteuid() == 0, reason="root ignores file permissions"
)


@contextmanager
def fed_fifo(path: Path, data: str, mode: int = 0o600) -> Iterator[Path]:
    """Create a named pipe at path that delivers data if anything reads it.

    Code that wrongly opens a pipe would otherwise block forever and hang the
    whole test run; with a writer on the other end the test fails instead.
    """
    os.mkfifo(path, mode)

    def feed() -> None:
        try:
            with open(path, "w") as f:
                f.write(data)
        except OSError:
            pass

    writer = threading.Thread(target=feed, daemon=True)
    writer.start()
    try:
        yield path
    finally:
        if writer.is_alive():  # nothing read the pipe: release the writer
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
            writer.join(timeout=2)
            os.close(fd)
