"""Tests for validate_file: only private regular files are accepted."""

import os
import stat
from pathlib import Path

import pytest

from ft_otp.errors import InvalidFile
from ft_otp.file_validation import NOT_REGULAR, validate_file

MESSAGE = "{path}: the file {cause}."


def private_file(path: Path, mode: int = 0o400) -> Path:
    path.write_text("x")
    path.chmod(mode)
    return path


def test_accepts_a_regular_file_read_only_for_its_owner(tmp_path: Path) -> None:
    validate_file(private_file(tmp_path / "f", 0o400), MESSAGE)


@pytest.mark.parametrize(
    "mode",
    [
        0o600,  # owner may also write
        0o200,
        0o700,
        0o500,
        0o000,
        0o440,  # group may read
        0o404,  # others may read
        0o444,
        0o640,
        0o604,
        0o4400,  # setuid
        0o1400,  # sticky
    ],
)
def test_refuses_any_mode_but_0400(tmp_path: Path, mode: int) -> None:
    path = private_file(tmp_path / "f", mode)
    if stat.S_IMODE(os.stat(path).st_mode) != mode:
        pytest.skip(f"the system refused mode {mode:04o}")
    with pytest.raises(
        InvalidFile,
        match=f"has mode {mode:04o}, it must be read-only for its owner \\(0400\\)",
    ):
        validate_file(path, MESSAGE)


@pytest.mark.parametrize("mode", [0o644, 0o666, 0o604])
def test_private_false_allows_access_by_others(
    tmp_path: Path, mode: int
) -> None:
    validate_file(private_file(tmp_path / "f", mode), MESSAGE, private=False)


@pytest.mark.parametrize(
    ("make", "cause"),
    [
        (lambda p: p.symlink_to(p.parent / "missing"), "is a symbolic link"),
        (lambda p: p.mkdir(), "is a directory"),
        (lambda p: os.mkfifo(p, 0o644), "is not a regular file"),
    ],
)
def test_private_false_still_refuses_non_regular_files(
    tmp_path: Path, make, cause: str
) -> None:
    path = tmp_path / "f"
    make(path)
    with pytest.raises(InvalidFile, match=cause):
        validate_file(path, MESSAGE, private=False)


def test_refuses_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(InvalidFile) as excinfo:
        validate_file(tmp_path / "missing", MESSAGE)
    assert str(excinfo.value) == f"{tmp_path / 'missing'}: the file does not exist."


def test_refuses_a_symbolic_link_to_a_good_file(tmp_path: Path) -> None:
    link = tmp_path / "link"
    link.symlink_to(private_file(tmp_path / "f"))
    with pytest.raises(InvalidFile, match="is a symbolic link"):
        validate_file(link, MESSAGE)


def test_refuses_a_directory(tmp_path: Path) -> None:
    with pytest.raises(InvalidFile, match="is a directory"):
        validate_file(tmp_path, MESSAGE)


def test_refuses_a_named_pipe(tmp_path: Path) -> None:
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo, 0o600)
    with pytest.raises(InvalidFile, match="is not a regular file"):
        validate_file(fifo, MESSAGE)


def test_message_uses_the_template(tmp_path: Path) -> None:
    with pytest.raises(InvalidFile) as excinfo:
        validate_file(tmp_path, NOT_REGULAR)
    assert str(excinfo.value).startswith(f"{tmp_path}: the secret is a directory")
