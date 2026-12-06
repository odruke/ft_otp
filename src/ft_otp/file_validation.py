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

def validate_file(path: Path, err_msg: str, *, private: bool = True) -> None:
    """Raise InvalidFile unless path is a regular file (not a link).

    With private=True (the default) group and other users must also have
    no access at all.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError as e:
        raise InvalidFile(e)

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
    if private and stat.S_IMODE(info.st_mode) & 0o077:
        raise InvalidFile(
            err_msg.format(path=path, cause="can be accessed by other users")
            )