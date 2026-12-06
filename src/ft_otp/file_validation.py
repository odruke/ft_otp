import os
import stat
from pathlib import Path
from ft_otp.errors import InvalidFile

NOT_REGULAR = (
    "{path}: the secret {cause}. It has been modified "
    "and can not be trusted. You must fix it manually or call ft_otp --reset "
    "to delete it and create a new secret file by storing a new key. WARNING "
    "deleting secret file will make any stored key permanently unusable, "
    "so it will be also erased."
)

PRIVATE_MODE = 0o400  # read-only for the owner, no access for anyone else


def validate_file(path: Path, err_msg: str, *, private: bool = True) -> None:
    """Raise InvalidFile unless path is a regular file (not a link).

    With private=True (the default) its mode must also be exactly 0400:
    read-only for the owner, no access at all for group and others.
    err_msg is a template with {path} and {cause}.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise InvalidFile(err_msg.format(path=path, cause="does not exist"))

    if stat.S_ISLNK(info.st_mode):
        raise InvalidFile(
            err_msg.format(path=path, cause="is a symbolic link, not a regular file")
        )
    if stat.S_ISDIR(info.st_mode):
        raise InvalidFile(
            err_msg.format(path=path, cause="is a directory, not a regular file")
        )
    if not stat.S_ISREG(info.st_mode):
        raise InvalidFile(
            err_msg.format(path=path, cause="is not a regular file")
        )
    mode = stat.S_IMODE(info.st_mode)
    if private and mode != PRIVATE_MODE:
        raise InvalidFile(
            err_msg.format(
                path=path,
                cause=f"has mode {mode:04o}, it must be read-only for its "
                f"owner ({PRIVATE_MODE:04o})",
            )
        )