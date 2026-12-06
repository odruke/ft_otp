"""Tests for the CLI layer: -g (store_key), --reset and main's dispatch.

Menus are replaced by fakes; the real curses menu is checked manually.
"""

import curses
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from conftest import VALID_HEX, write_hex
from ft_otp import app, totp
from ft_otp.file_validation import NOT_REGULAR
from ft_otp.constants import CANCEL, ERASE, KEEP, NO, REPLACE, YES
from ft_otp.errors import NotInteractive
from ft_otp.key_manager import PathKind

pytestmark = pytest.mark.usefixtures("cli_logging")


def answer(*choices: str) -> Callable[..., str]:
    """A fake run_menu that returns the given choices in order."""
    queue = list(choices)
    asked: list[str] = []

    def fake(name: str, details: str = "") -> str:
        asked.append(name)
        return queue.pop(0)

    fake.asked = asked  # type: ignore[attr-defined]
    return fake


def menu_must_not_run(name: str, details: str = "") -> str:
    raise AssertionError(f"menu {name!r} shown")


def raises(error: BaseException) -> Callable[..., str]:
    def fake(name: str, details: str = "") -> str:
        raise error

    return fake


@pytest.fixture
def hex_file(tmp_path: Path) -> Path:
    return write_hex(tmp_path / "key.hex", VALID_HEX + "\n")


def stored_seed(seed_path: Path, env_path: Path) -> bytes:
    value = env_path.read_text().strip().partition("=")[2]
    return Fernet(value).decrypt(seed_path.read_bytes())


# --- -g: store_key --------------------------------------------------------


def test_store_key_success(
    hex_file: Path, seed_path: Path, env_path: Path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(app, "run_menu", menu_must_not_run)
    assert app.store_key(hex_file) == 0
    out, err = capsys.readouterr()
    assert out == f"Key stored in {seed_path}.\n"
    assert err == ""
    assert stored_seed(seed_path, env_path) == bytes.fromhex(VALID_HEX)


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("zz", "only hexadecimal characters"),
        ("abc", "even number of characters"),
        ("ab" * 10, "between 64 and 1024"),
    ],
)
def test_store_key_invalid_key_creates_nothing(
    tmp_path: Path, seed_path: Path, env_path: Path, capsys, content, message
) -> None:
    path = write_hex(tmp_path / "key.hex", content)
    assert app.store_key(path) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"ft_otp: error: {path}: ")
    assert message in err
    assert not seed_path.exists() and not env_path.exists()


def test_store_key_missing_file(tmp_path: Path, env_path: Path, capsys) -> None:
    assert app.store_key(tmp_path / "nope.hex") == 1
    assert capsys.readouterr().err == (
        f"ft_otp: error: {tmp_path / 'nope.hex'}: file not found.\n"
    )
    assert not env_path.exists()


def test_store_key_input_too_large_creates_nothing(
    tmp_path: Path, seed_path: Path, env_path: Path, capsys
) -> None:
    path = write_hex(tmp_path / "key.hex", "ab" * 600)
    assert app.store_key(path) == 1
    assert "too large" in capsys.readouterr().err
    assert not seed_path.exists() and not env_path.exists()


def test_store_key_existing_key_kept(
    hex_file: Path, seed_path: Path, env_path: Path, capsys, monkeypatch
) -> None:
    seed_path.write_bytes(b"old token")
    fake = answer(KEEP)
    monkeypatch.setattr(app, "run_menu", fake)
    assert app.store_key(hex_file) == 0
    assert fake.asked == ["key_exists"]
    assert capsys.readouterr().out == f"{seed_path}: already exists and was kept.\n"
    assert seed_path.read_bytes() == b"old token"
    assert not env_path.exists()


def test_store_key_existing_key_replaced(
    hex_file: Path, seed_path: Path, env_path: Path, capsys, monkeypatch
) -> None:
    seed_path.write_bytes(b"old token")
    monkeypatch.setattr(app, "run_menu", answer(REPLACE))
    assert app.store_key(hex_file) == 0
    assert capsys.readouterr().out == f"Key stored in {seed_path}.\n"
    assert stored_seed(seed_path, env_path) == bytes.fromhex(VALID_HEX)


def test_store_key_invalid_input_is_reported_before_the_menu(
    tmp_path: Path, seed_path: Path, monkeypatch
) -> None:
    seed_path.write_bytes(b"old token")
    monkeypatch.setattr(app, "run_menu", menu_must_not_run)
    assert app.store_key(write_hex(tmp_path / "key.hex", "zz")) == 1


def test_store_key_without_a_terminal(
    hex_file: Path, seed_path: Path, capsys, monkeypatch
) -> None:
    seed_path.write_bytes(b"old token")
    monkeypatch.setattr(
        app,
        "run_menu",
        raises(NotInteractive("Running the menu needs an interactive terminal")),
    )
    assert app.store_key(hex_file) == 1
    assert "interactive terminal" in capsys.readouterr().err
    assert seed_path.read_bytes() == b"old token"


def test_store_key_terminal_too_small(
    hex_file: Path, seed_path: Path, capsys, monkeypatch
) -> None:
    seed_path.write_bytes(b"old token")
    monkeypatch.setattr(app, "run_menu", raises(curses.error("addwstr() failed")))
    assert app.store_key(hex_file) == 1
    assert capsys.readouterr().err == f"ft_otp: error: {app.MENU_TOO_SMALL}\n"
    assert seed_path.read_bytes() == b"old token"


def test_store_key_stored_key_is_a_directory(
    hex_file: Path, seed_path: Path, capsys
) -> None:
    seed_path.mkdir()
    assert app.store_key(hex_file) == 1
    assert "not a regular file" in capsys.readouterr().err


def test_store_key_unusable_secret(
    hex_file: Path, seed_path: Path, env_path: Path, capsys
) -> None:
    env_path.write_text("garbage\n")
    env_path.chmod(0o400)
    assert app.store_key(hex_file) == 1
    assert "does not contain a usable secret" in capsys.readouterr().err
    assert not seed_path.exists()


def test_store_key_never_prints_the_key(
    hex_file: Path, env_path: Path, capsys
) -> None:
    app.store_key(hex_file)
    secret_value = env_path.read_text().partition("=")[2].strip()
    out, err = capsys.readouterr()
    for text in (out, err):
        assert VALID_HEX not in text and secret_value not in text


# --- -k: show_otp -----------------------------------------------------------


FIXED_TIME = 1234567890.0


@pytest.fixture
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app.time, "time", lambda: FIXED_TIME)


def test_show_otp_prints_only_the_otp(
    hex_file: Path, seed_path: Path, fixed_clock, capsys
) -> None:
    app.store_key(hex_file)
    capsys.readouterr()
    assert app.show_otp(seed_path) == 0
    out, err = capsys.readouterr()
    expected = totp.totp(bytes.fromhex(VALID_HEX), FIXED_TIME)
    assert out == f"{expected}\n"
    assert len(expected) == 6 and expected.isdigit()
    assert err == ""


def test_show_otp_uses_the_current_time(
    hex_file: Path, seed_path: Path, capsys, monkeypatch
) -> None:
    app.store_key(hex_file)
    capsys.readouterr()
    codes = []
    for now in (0.0, 30.0):
        monkeypatch.setattr(app.time, "time", lambda now=now: now)
        app.show_otp(seed_path)
        codes.append(capsys.readouterr().out.strip())
    seed = bytes.fromhex(VALID_HEX)
    assert codes == [totp.totp(seed, 0), totp.totp(seed, 30)]


def test_show_otp_never_prints_the_seed_or_secret(
    hex_file: Path, seed_path: Path, env_path: Path, fixed_clock, capsys
) -> None:
    app.store_key(hex_file)
    app.show_otp(seed_path)
    seed = bytes.fromhex(VALID_HEX)
    secret_value = env_path.read_text().partition("=")[2].strip()
    out, err = capsys.readouterr()
    for text in (out, err):
        for leak in (VALID_HEX, VALID_HEX.upper(), str(seed), secret_value):
            assert leak not in text


def test_show_otp_invalid_key_file(
    hex_file: Path, seed_path: Path, capsys
) -> None:
    app.store_key(hex_file)
    seed_path.chmod(0o644)
    capsys.readouterr()
    assert app.show_otp(seed_path) == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith(f"ft_otp: error: {seed_path}: not a valid key file (")


@pytest.fixture
def no_display(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"):
        monkeypatch.delenv(name, raising=False)


def test_show_gui_runs_the_window(capsys, monkeypatch) -> None:
    from ft_otp import gui

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(gui, "run", lambda: 0)
    assert app.show_gui() == 0
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("name", ["DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM"])
def test_show_gui_accepts_any_display(no_display, monkeypatch, name: str) -> None:
    from ft_otp import gui

    monkeypatch.setenv(name, "x")
    monkeypatch.setattr(gui, "run", lambda: 0)
    assert app.show_gui() == 0


def test_show_gui_without_a_display_opens_no_window(
    no_display, cli_logging, capsys, monkeypatch
) -> None:
    from ft_otp import gui

    monkeypatch.setattr(gui, "run", lambda: pytest.fail("window opened"))
    assert app.show_gui() == 1
    out, err = capsys.readouterr()
    assert out == ""
    assert err == f"ft_otp: error: {app.NO_DISPLAY}\n"


def test_show_otp_missing_key_file(
    hex_file: Path, tmp_path: Path, capsys
) -> None:
    app.store_key(hex_file)
    capsys.readouterr()
    assert app.show_otp(tmp_path / "nope.key") == 1
    assert capsys.readouterr().err == (
        f"ft_otp: error: {tmp_path / 'nope.key'}: not a valid key file "
        "(does not exist).\n"
    )


def test_show_otp_secret_with_a_bad_mode_same_message(
    hex_file: Path, seed_path: Path, env_path: Path, cli_logging, capsys
) -> None:
    # The secret's file errors are SecretError now; the CLI text is unchanged.
    app.store_key(hex_file)
    env_path.chmod(0o600)
    capsys.readouterr()
    assert app.show_otp(seed_path) == 1
    cause = "has mode 0600, it must be read-only for its owner (0400)"
    message = NOT_REGULAR.format(path=env_path, cause=cause)
    assert capsys.readouterr().err == f"ft_otp: error: {message}\n"


def test_show_otp_without_a_secret(
    tmp_path: Path, env_path: Path, capsys
) -> None:
    assert app.show_otp(tmp_path / "ft_otp.key") == 1
    assert "secret file is missing" in capsys.readouterr().err
    assert not env_path.exists()


def test_main_dispatches_k(monkeypatch) -> None:
    called = []
    monkeypatch.setattr(app, "show_otp", lambda path: called.append(path) or 4)
    assert app.main(["-k", "ft_otp.key"]) == 4
    assert called == [Path("ft_otp.key")]


def test_main_dispatches_i(monkeypatch) -> None:
    monkeypatch.setattr(app, "show_gui", lambda: 5)
    assert app.main(["-i"]) == 5


def test_main_g_then_k_end_to_end(
    hex_file: Path, seed_path: Path, fixed_clock, capsys
) -> None:
    assert app.main(["-g", str(hex_file)]) == 0
    assert app.main(["-k", str(seed_path)]) == 0
    expected = totp.totp(bytes.fromhex(VALID_HEX), FIXED_TIME)
    assert capsys.readouterr().out.endswith(f"\n{expected}\n")


# --- --reset ----------------------------------------------------------------


@pytest.fixture
def interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "is_interactive", lambda: True)


@pytest.fixture
def both_files(seed_path: Path, env_path: Path) -> None:
    seed_path.write_bytes(b"token")
    env_path.write_text("secret")


def test_reset_needs_a_terminal(both_files, seed_path, capsys, monkeypatch) -> None:
    monkeypatch.setattr(app, "is_interactive", lambda: False)
    monkeypatch.setattr(app, "run_menu", menu_must_not_run)
    assert app.reset() == 1
    assert "needs an interactive terminal" in capsys.readouterr().err
    assert seed_path.exists()


def test_reset_nothing_to_erase(interactive, capsys, monkeypatch) -> None:
    monkeypatch.setattr(app, "run_menu", menu_must_not_run)
    assert app.reset() == 0
    assert capsys.readouterr().out == "Nothing to reset: neither file exists.\n"


@pytest.mark.parametrize("choices", [(CANCEL,), (ERASE, NO)])
def test_reset_cancelled(
    interactive, both_files, seed_path, env_path, capsys, monkeypatch, choices
) -> None:
    monkeypatch.setattr(app, "run_menu", answer(*choices))
    assert app.reset() == 0
    assert "nothing was erased" in capsys.readouterr().out
    assert seed_path.exists() and env_path.exists()


def test_reset_erases_after_confirmation(
    interactive, both_files, seed_path, env_path, capsys, monkeypatch
) -> None:
    fake = answer(ERASE, YES)
    monkeypatch.setattr(app, "run_menu", fake)
    assert app.reset() == 0
    assert fake.asked == ["reset", "confirm"]
    assert capsys.readouterr().out == (
        f"{seed_path}: erased.\n{env_path}: erased.\n"
    )
    assert not seed_path.exists() and not env_path.exists()


def test_reset_one_file_already_absent(
    interactive, env_path, seed_path, capsys, monkeypatch
) -> None:
    env_path.write_text("secret")
    monkeypatch.setattr(app, "run_menu", answer(ERASE, YES))
    assert app.reset() == 0
    assert capsys.readouterr().out == (
        f"{seed_path}: already absent.\n{env_path}: erased.\n"
    )


def test_reset_directory_is_reported_and_fails(
    interactive, seed_path, env_path, capsys, monkeypatch
) -> None:
    seed_path.mkdir()
    env_path.write_text("secret")
    monkeypatch.setattr(app, "run_menu", answer(ERASE, YES))
    assert app.reset() == 1
    out, err = capsys.readouterr()
    assert "is a directory and was not erased" in err
    assert f"{env_path}: erased." in out
    assert seed_path.is_dir()


def test_reset_terminal_too_small(
    interactive, both_files, seed_path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(app, "run_menu", raises(curses.error("too small")))
    assert app.reset() == 1
    assert app.MENU_TOO_SMALL in capsys.readouterr().err
    assert seed_path.exists()


def test_reset_details_lists_files_and_directories(
    seed_path: Path, env_path: Path
) -> None:
    text = app.reset_details(
        {seed_path: PathKind.DIRECTORY, env_path: PathKind.ABSENT}
    )
    assert text.startswith(f"Existing files:\n- {seed_path}\n\n")
    assert f"- {env_path}" not in text  # absent files are not listed
    assert "permanently unusable" in text
    assert f"{seed_path} is a directory: it will not be erased" in text
    assert text.endswith("\n\n")


def test_reset_details_lists_one_file_per_line(
    seed_path: Path, env_path: Path
) -> None:
    text = app.reset_details(
        {seed_path: PathKind.OTHER, env_path: PathKind.OTHER}
    )
    assert text.startswith(
        f"Existing files:\n- {seed_path}\n- {env_path}\n\nThe reset erases"
    )
    assert "is a directory" not in text


# --- main -------------------------------------------------------------------


def test_main_dispatches_g(monkeypatch) -> None:
    called = []
    monkeypatch.setattr(app, "store_key", lambda path: called.append(path) or 7)
    assert app.main(["-g", "key.hex"]) == 7
    assert called == [Path("key.hex")]


def test_main_dispatches_reset(monkeypatch) -> None:
    monkeypatch.setattr(app, "reset", lambda: 5)
    assert app.main(["--reset"]) == 5


def test_main_dispatches_tests(monkeypatch) -> None:
    monkeypatch.setattr(app, "run_tests", lambda: 3)
    assert app.main(["-t"]) == 3


def test_main_g_end_to_end(
    hex_file: Path, seed_path: Path, env_path: Path, capsys
) -> None:
    assert app.main(["-g", str(hex_file)]) == 0
    assert stored_seed(seed_path, env_path) == bytes.fromhex(VALID_HEX)
