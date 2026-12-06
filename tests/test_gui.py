"""Tests for the graphical interface, run without a screen (offscreen).

The key file and .env are the temporary ones of conftest's isolation.
"""

import locale
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # before Qt starts

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from conftest import VALID_HEX, needs_non_root, write_hex  # noqa: E402
from ft_otp import gui, key_manager, totp  # noqa: E402

SEED = bytes.fromhex(VALID_HEX)
STEP_START = 1234567860.0  # a 30-second boundary


class FakeClock:
    """A clock the test moves by hand."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def application() -> Iterator[QApplication]:
    """The Qt application. Starting it sets the process locale from the
    environment, which would translate OS error messages in later tests."""
    saved = locale.setlocale(locale.LC_ALL)
    yield QApplication.instance() or QApplication([])
    locale.setlocale(locale.LC_ALL, saved)


@pytest.fixture(autouse=True)
def no_real_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real dialog waits for a click and would hang the whole run: any test
    that reaches one fails instead. Tests replace the window's methods."""

    def refuse(*args, **kwargs):
        pytest.fail("a real dialog was opened")

    for name in ("question", "information", "warning"):
        monkeypatch.setattr(gui.QMessageBox, name, refuse)
    monkeypatch.setattr(gui.QFileDialog, "getOpenFileName", refuse)


@pytest.fixture
def stored_key(seed_path: Path) -> Path:
    """A valid ft_otp.key (and .env) in the temporary project folder."""
    key_manager.save_seed(SEED)
    return seed_path


def window_at(now: float = STEP_START + 12.4, key_path=None) -> gui.MainWindow:
    return gui.MainWindow(key_path, FakeClock(now))


def shows_failure(window: gui.MainWindow, reason: str) -> bool:
    return (
        window.key_icon.text() == gui.FAILED_ICON
        and reason in window.key_status.text()
        and window.otp_label.text() == gui.NO_OTP
        and window.countdown_label.text() == ""
    )


# --- startup: the project's ft_otp.key ---


def test_title_and_size(application, stored_key) -> None:
    window = window_at()
    assert window.windowTitle() == "ft_otp"
    assert (window.width(), window.height()) == gui.WINDOW_SIZE


def test_startup_loads_the_project_key_file(application, stored_key) -> None:
    window = window_at()
    assert window.key_path_box.text() == str(stored_key)
    assert window.key_icon.text() == gui.OK_ICON
    assert window.key_status.text() == gui.LOADED
    assert window.otp_label.text() == totp.totp(SEED, STEP_START + 12.4)
    assert window.countdown_label.text() == "Next code in 18 s"


def test_startup_without_any_file(application, seed_path, env_path) -> None:
    # get_seed checks the secret first: it is reported before the key file.
    window = window_at()
    assert window.key_path_box.text() == str(seed_path)
    assert shows_failure(window, gui.NO_KEY_YET)
    assert not env_path.exists()  # loading never creates the secret


def test_startup_without_the_key_file(application, stored_key) -> None:
    stored_key.chmod(0o600)
    stored_key.unlink()
    assert shows_failure(window_at(), "does not exist")


def test_startup_reads_the_redirected_path(application, seed_path) -> None:
    # The default comes from key_manager.SEED_PATH at run time (conftest's
    # temporary folder), never from the real project file.
    assert window_at().key_path_box.text() == str(seed_path)


# --- loading a key file ---


def test_a_key_file_that_is_not_0400(application, stored_key) -> None:
    stored_key.chmod(0o644)
    assert shows_failure(window_at(), "must be read-only for its owner")


def test_a_key_file_without_the_secret(application, stored_key, env_path) -> None:
    env_path.chmod(0o600)
    env_path.unlink()
    assert shows_failure(window_at(), gui.NO_KEY_YET)


def test_a_failed_load_clears_the_previous_code(
    application, stored_key, tmp_path
) -> None:
    window = window_at()
    assert window.seed == SEED
    window.load_key(tmp_path / "other.key")
    assert window.seed is None
    assert window.key_path_box.text() == str(tmp_path / "other.key")
    assert shows_failure(window, "does not exist")


def test_a_good_load_after_a_failure(application, stored_key, tmp_path) -> None:
    window = window_at(key_path=tmp_path / "missing.key")
    assert shows_failure(window, "does not exist")
    window.load_key(stored_key)
    assert window.key_icon.text() == gui.OK_ICON
    assert window.otp_label.text() == totp.totp(SEED, STEP_START + 12.4)


def test_enter_in_the_box_loads_its_path(application, stored_key, tmp_path) -> None:
    window = window_at(key_path=tmp_path / "missing.key")
    window.key_path_box.setText(f"  {stored_key}  ")
    window.key_path_box.returnPressed.emit()
    assert window.key_icon.text() == gui.OK_ICON


def test_browse_loads_the_chosen_file(
    application, stored_key, tmp_path, monkeypatch
) -> None:
    window = window_at(key_path=tmp_path / "missing.key")
    monkeypatch.setattr(window, "choose_file", lambda *args: stored_key)
    window.browse()
    assert window.key_path_box.text() == str(stored_key)
    assert window.key_icon.text() == gui.OK_ICON


def test_browse_cancelled_changes_nothing(
    application, stored_key, monkeypatch
) -> None:
    window = window_at()
    monkeypatch.setattr(window, "choose_file", lambda *args: None)
    window.browse()
    assert window.key_path_box.text() == str(stored_key)
    assert window.seed == SEED


def test_the_seed_is_never_displayed(application, stored_key) -> None:
    window = window_at()
    shown = " ".join(
        label.text()
        for label in (window.key_icon, window.key_status, window.otp_label)
    )
    for form in (VALID_HEX, VALID_HEX.upper(), str(SEED)):
        assert form not in shown


def test_a_damaged_secret_does_not_name_the_secret_file(
    application, stored_key, env_path
) -> None:
    env_path.chmod(0o600)
    window = window_at()
    assert shows_failure(window, gui.SECRET_UNUSABLE)
    assert ".env" not in window.key_status.text()


# --- Generate seed: the -g flow ---

OTHER_HEX = "f9" * 32
OTHER_SEED = bytes.fromhex(OTHER_HEX)


@pytest.fixture
def hex_file(tmp_path: Path) -> Path:
    return write_hex(tmp_path / "key.hex", VALID_HEX + "\n")


def hex_shows(window: gui.MainWindow, icon: str, text: str) -> bool:
    return window.hex_icon.text() == icon and text in window.hex_status.text()


def test_generate_starts_waiting(application, seed_path) -> None:
    window = window_at()
    assert window.hex_path_box.text() == ""
    assert hex_shows(window, gui.WAITING_ICON, gui.GENERATE_HINT)


def test_generate_stores_and_loads_the_key(
    application, seed_path, env_path, hex_file
) -> None:
    window = window_at()
    window.generate(hex_file)
    assert hex_shows(window, gui.OK_ICON, f"Key stored in {seed_path}.")
    assert key_manager.get_seed(seed_path) == SEED
    assert window.key_path_box.text() == str(seed_path)
    assert window.key_icon.text() == gui.OK_ICON
    assert window.otp_label.text() == totp.totp(SEED, STEP_START + 12.4)


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("ab" * 10 + "\n", "between 64 and 1024"),  # too short
        ("abc" * 31 + "\n", "even number"),  # 93 characters
        ("zz" * 40 + "\n", "only hexadecimal"),
    ],
)
def test_generate_refuses_a_bad_hex_file(
    application, stored_key, tmp_path, content: str, reason: str
) -> None:
    window = window_at()
    before = stored_key.read_bytes()
    window.generate(write_hex(tmp_path / "bad.hex", content))
    assert window.hex_icon.text() == gui.FAILED_ICON
    assert reason in window.hex_status.text()
    assert stored_key.read_bytes() == before  # stored key untouched
    assert window.seed == SEED  # code shown untouched


def test_generate_refuses_a_missing_hex_file(application, tmp_path) -> None:
    window = window_at()
    window.generate(tmp_path / "missing.hex")
    assert window.hex_icon.text() == gui.FAILED_ICON
    assert str(tmp_path / "missing.hex") in window.hex_status.text()


def test_generate_no_keeps_the_stored_key(
    application, stored_key, tmp_path, monkeypatch
) -> None:
    window = window_at()
    monkeypatch.setattr(window, "confirm_replace", lambda: False)
    window.generate(write_hex(tmp_path / "other.hex", OTHER_HEX))
    assert hex_shows(window, gui.WAITING_ICON, gui.KEPT)
    assert key_manager.get_seed(stored_key) == SEED
    assert window.seed == SEED


def test_generate_yes_replaces_the_stored_key(
    application, stored_key, tmp_path, monkeypatch
) -> None:
    window = window_at()
    asked = []
    monkeypatch.setattr(window, "confirm_replace", lambda: asked.append(1) or True)
    window.generate(write_hex(tmp_path / "other.hex", OTHER_HEX))
    assert asked == [1]
    assert key_manager.get_seed(stored_key) == OTHER_SEED
    assert window.seed == OTHER_SEED
    assert window.otp_label.text() == totp.totp(OTHER_SEED, STEP_START + 12.4)


def test_generate_asks_nothing_without_a_stored_key(
    application, seed_path, hex_file, monkeypatch
) -> None:
    window = window_at()
    monkeypatch.setattr(window, "confirm_replace", lambda: pytest.fail("asked"))
    window.generate(hex_file)
    assert window.hex_icon.text() == gui.OK_ICON


def test_confirm_replace_defaults_to_no(application, seed_path, monkeypatch) -> None:
    window = window_at()
    calls = []

    def question(parent, title, text, buttons, default):
        calls.append(default)
        return default  # the user just presses Enter

    monkeypatch.setattr(gui.QMessageBox, "question", question)
    assert window.confirm_replace() is False
    assert calls == [gui.QMessageBox.StandardButton.No]


def test_generate_with_a_damaged_secret(
    application, stored_key, env_path, hex_file, monkeypatch
) -> None:
    window = window_at()
    env_path.chmod(0o600)
    monkeypatch.setattr(window, "confirm_replace", lambda: True)
    window.generate(hex_file)
    assert hex_shows(window, gui.FAILED_ICON, gui.SECRET_UNUSABLE)
    assert ".env" not in window.hex_status.text()


def test_generate_enter_in_the_box(application, seed_path, hex_file) -> None:
    window = window_at()
    window.hex_path_box.setText(f"  {hex_file}  ")
    window.hex_path_box.returnPressed.emit()
    assert window.hex_icon.text() == gui.OK_ICON


def test_generate_browse(application, seed_path, hex_file, monkeypatch) -> None:
    window = window_at()
    monkeypatch.setattr(window, "choose_file", lambda *args: hex_file)
    window.browse_hex()
    assert window.hex_icon.text() == gui.OK_ICON


def test_generate_browse_cancelled(application, seed_path, monkeypatch) -> None:
    window = window_at()
    monkeypatch.setattr(window, "choose_file", lambda *args: None)
    window.browse_hex()
    assert hex_shows(window, gui.WAITING_ICON, gui.GENERATE_HINT)
    assert not seed_path.exists()


def test_no_window_text_names_the_secret_or_the_seed(
    application, seed_path, hex_file
) -> None:
    window = window_at()  # no files at all
    window.generate(hex_file)
    window.load_key(seed_path.parent / "missing.key")
    for label in (window.hex_status, window.key_status, window.otp_label):
        for leak in (".env", VALID_HEX, str(SEED)):
            assert leak not in label.text()


# --- Reset: the --reset flow ---


class Dialogs:
    """Replaces the window's dialogs: answers questions, records everything."""

    def __init__(self, window: gui.MainWindow, monkeypatch, answers=()) -> None:
        self.answers = list(answers)
        self.questions: list[str] = []
        self.shown: list[tuple[str, bool]] = []  # (text, failed)
        monkeypatch.setattr(window, "ask", self.ask)
        monkeypatch.setattr(window, "inform", self.inform)

    def ask(self, title: str, text: str) -> bool:
        self.questions.append(text)
        return self.answers.pop(0)

    def inform(self, title: str, text: str, failed: bool = False) -> None:
        self.shown.append((text, failed))


def test_reset_nothing_to_erase(application, seed_path, monkeypatch) -> None:
    window = window_at()
    dialogs = Dialogs(window, monkeypatch)
    window.reset_clicked()
    assert dialogs.questions == []  # nothing asked
    assert dialogs.shown == [(gui.RESET_NOTHING, False)]


@pytest.mark.parametrize("answers", [[False], [True, False]])
def test_reset_cancelled_at_either_question(
    application, stored_key, env_path, monkeypatch, answers
) -> None:
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, answers)
    window.reset_clicked()
    assert len(dialogs.questions) == len(answers)  # stops at the first No
    assert dialogs.shown == [(gui.RESET_CANCELLED, False)]
    assert stored_key.exists() and env_path.exists()
    assert window.seed == SEED


def test_reset_asks_twice_then_erases(
    application, stored_key, env_path, hex_file, monkeypatch
) -> None:
    window = window_at()
    window.hex_path_box.setText(str(hex_file))
    dialogs = Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    assert dialogs.questions == [
        gui.RESET_WARNING.format(path=stored_key),
        gui.RESET_CONFIRM,
    ]
    assert dialogs.shown == [(gui.RESET_DONE, False)]
    assert not os.path.lexists(stored_key) and not os.path.lexists(env_path)
    assert window.seed is None
    assert shows_failure(window, gui.NO_KEY_YET)
    assert window.hex_path_box.text() == ""
    assert hex_shows(window, gui.WAITING_ICON, gui.GENERATE_HINT)


def test_reset_with_only_the_secret(
    application, stored_key, env_path, monkeypatch
) -> None:
    stored_key.chmod(0o600)
    stored_key.unlink()
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    assert dialogs.shown == [(gui.RESET_DONE, False)]
    assert not os.path.lexists(env_path)


def test_reset_key_file_is_a_directory(
    application, seed_path, env_path, monkeypatch
) -> None:
    key_manager.save_seed(SEED)
    seed_path.chmod(0o600)
    seed_path.unlink()
    seed_path.mkdir()
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    assert gui.RESET_KEY_IS_DIRECTORY.format(path=seed_path) in dialogs.questions[0]
    [(text, failed)] = dialogs.shown
    assert failed
    assert text.startswith(gui.RESET_FAILED)
    assert "is a directory and was not erased" in text
    assert seed_path.is_dir()
    assert not os.path.lexists(env_path)  # the other file is still erased


def test_reset_secret_is_a_directory(
    application, seed_path, env_path, monkeypatch
) -> None:
    env_path.mkdir()
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    assert gui.RESET_SECRET_IS_DIRECTORY in dialogs.questions[0]
    [(text, failed)] = dialogs.shown
    assert failed and gui.SECRET_NOT_ERASED in text
    assert ".env" not in dialogs.questions[0] + text


@needs_non_root
def test_reset_secret_cannot_be_erased(
    application, stored_key, env_path, tmp_path, monkeypatch
) -> None:
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, [True, True])
    stored_key.chmod(0o600)
    stored_key.unlink()
    tmp_path.chmod(0o500)  # files in the folder cannot be removed
    try:
        window.reset_clicked()
    finally:
        tmp_path.chmod(0o700)
    [(text, failed)] = dialogs.shown
    assert failed
    assert text == f"{gui.RESET_FAILED}\n- {gui.SECRET_NOT_ERASED}"
    assert env_path.exists()


def test_a_key_can_be_generated_after_a_reset(
    application, stored_key, hex_file, monkeypatch
) -> None:
    window = window_at()
    Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    window.generate(hex_file)  # no replace question: nothing is stored
    assert window.key_icon.text() == gui.OK_ICON
    assert window.otp_label.text() == totp.totp(SEED, STEP_START + 12.4)


def test_reset_dialogs_name_neither_the_secret_nor_the_seed(
    application, stored_key, monkeypatch
) -> None:
    window = window_at()
    dialogs = Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    texts = " ".join(dialogs.questions + [t for t, _ in dialogs.shown])
    for leak in (".env", VALID_HEX, str(SEED)):
        assert leak not in texts


def test_ask_defaults_to_no(application, seed_path, monkeypatch) -> None:
    window = window_at()
    monkeypatch.setattr(
        gui.QMessageBox, "question", lambda p, t, x, buttons, default: default
    )
    assert window.ask("t", "x") is False


@pytest.mark.parametrize(("failed", "kind"), [(False, "information"), (True, "warning")])
def test_inform_uses_the_right_dialog(
    application, seed_path, monkeypatch, failed: bool, kind: str
) -> None:
    window = window_at()
    used = []
    monkeypatch.setattr(gui.QMessageBox, kind, lambda *args: used.append(args[1:]))
    window.inform("Reset", "text", failed=failed)
    assert used == [("Reset", "text")]


# --- QR code ---


def test_qr_button_disabled_without_a_key(application, seed_path) -> None:
    window = window_at()
    assert not window.qr_button.isEnabled()
    window.show_qr()  # even if called: nothing to show
    assert window.qr_label.pixmap().isNull()


def test_qr_button_shows_and_hides(application, stored_key) -> None:
    window = window_at()
    assert window.qr_button.isEnabled()
    assert window.qr_button.text() == gui.SHOW_QR
    assert window.qr_label.pixmap().isNull()  # hidden until asked
    window.qr_button.click()
    assert not window.qr_label.pixmap().isNull()
    assert window.qr_button.text() == gui.HIDE_QR
    window.qr_button.click()
    assert window.qr_label.pixmap().isNull()
    assert window.qr_button.text() == gui.SHOW_QR


def test_qr_holds_the_standard_link(application, stored_key, monkeypatch) -> None:
    made = []
    real_make = gui.segno.make
    monkeypatch.setattr(
        gui.segno, "make", lambda uri, **kw: made.append((uri, kw)) or real_make(uri, **kw)
    )
    monkeypatch.setattr(gui.getpass, "getuser", lambda: "alice")
    window = window_at()
    window.show_qr()
    assert made == [
        (totp.provisioning_uri(SEED, "alice"), {"error": gui.QR_ERROR})
    ]


def test_qr_account_fallback(application, stored_key, monkeypatch) -> None:
    def no_login():
        raise OSError("no login name")

    monkeypatch.setattr(gui.getpass, "getuser", no_login)
    assert gui._account() == gui.QR_ACCOUNT_FALLBACK


@pytest.mark.parametrize("seed", [SEED, b"\xf9" * 512])  # shortest, longest
def test_qr_fits_its_area_and_stays_sharp(application, seed_path, seed) -> None:
    key_manager.save_seed(seed)
    window = window_at()
    window.show_qr()
    pixmap = window.qr_label.pixmap()
    assert pixmap.width() == pixmap.height() <= gui.QR_SIZE
    # Whole pixels per module: the image is an exact multiple of the symbol.
    qr = gui.segno.make(totp.provisioning_uri(seed, gui._account()), error="m")
    width, _ = qr.symbol_size(scale=1, border=gui.QR_BORDER)
    assert pixmap.width() % width == 0 and pixmap.width() // width >= 2


def test_loading_another_key_hides_the_qr(application, stored_key, tmp_path) -> None:
    window = window_at()
    window.show_qr()
    window.load_key(stored_key)
    assert window.qr_label.pixmap().isNull()
    window.show_qr()
    window.load_key(tmp_path / "missing.key")
    assert window.qr_label.pixmap().isNull()
    assert not window.qr_button.isEnabled()


def test_generating_a_new_key_hides_the_qr(
    application, stored_key, tmp_path, monkeypatch
) -> None:
    window = window_at()
    window.show_qr()
    monkeypatch.setattr(window, "confirm_replace", lambda: True)
    window.generate(write_hex(tmp_path / "other.hex", OTHER_HEX))
    assert window.qr_label.pixmap().isNull()
    assert window.qr_button.isEnabled()


def test_reset_hides_the_qr(application, stored_key, monkeypatch) -> None:
    window = window_at()
    window.show_qr()
    Dialogs(window, monkeypatch, [True, True])
    window.reset_clicked()
    assert window.qr_label.pixmap().isNull()
    assert not window.qr_button.isEnabled()


def test_the_qr_area_keeps_its_room(application, stored_key) -> None:
    window = window_at()
    assert window.qr_label.size().toTuple() == (gui.QR_SIZE, gui.QR_SIZE)
    window.show_qr()
    assert window.qr_label.size().toTuple() == (gui.QR_SIZE, gui.QR_SIZE)
    assert (window.width(), window.height()) == gui.WINDOW_SIZE


# --- code and countdown ---


def test_countdown_and_code_follow_the_clock(application, stored_key) -> None:
    clock = FakeClock(STEP_START + 28)
    window = gui.MainWindow(None, clock)
    code = window.otp_label.text()
    assert window.countdown_label.text() == "Next code in 2 s"
    clock.now += 1
    window.timer.timeout.emit()  # what Qt does each second
    assert window.countdown_label.text() == "Next code in 1 s"
    assert window.otp_label.text() == code
    clock.now += 1  # the step ends: new code, full countdown
    window.timer.timeout.emit()
    assert window.countdown_label.text() == "Next code in 30 s"
    assert window.otp_label.text() == totp.totp(SEED, clock.now) != code


def test_the_timer_refreshes_every_second(application, stored_key) -> None:
    window = window_at()
    assert window.timer.isActive()
    assert window.timer.interval() == gui.REFRESH_MS == 1000


def test_without_a_key_the_timer_shows_no_code(application, seed_path) -> None:
    window = window_at()
    window.timer.timeout.emit()
    assert window.otp_label.text() == gui.NO_OTP


def test_run_returns_when_the_window_is_closed(application, stored_key) -> None:
    QTimer.singleShot(0, application.closeAllWindows)
    assert gui.run() == 0


# --- application identity: name, desktop file and icon ---


def test_identify_sets_the_desktop_file_name_and_icon(application) -> None:
    saved = (
        application.applicationName(),
        application.desktopFileName(),
        application.windowIcon(),
    )
    try:
        gui.identify(application)
        assert application.applicationName() == gui.APP_ID
        # Wayland app_id: GNOME matches it to ft_otp.desktop for the dock icon.
        assert application.desktopFileName() == gui.APP_ID
        assert not application.windowIcon().isNull()
    finally:
        application.setApplicationName(saved[0])
        application.setDesktopFileName(saved[1])
        application.setWindowIcon(saved[2])


def test_the_icon_file_exists() -> None:
    assert gui.ICON_PATH.is_file()
