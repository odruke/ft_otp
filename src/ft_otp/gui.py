"""Graphical interface (bonus), built with PySide6.

The window runs the -g, -k and --reset flows by itself: it stores a key from
a hex file (key_manager.read_seed/save_seed), loads a key file (get_seed),
shows the codes from totp and erases everything (key_manager.reset). On
request it shows the key as a QR code for authenticator apps. It never displays or logs the seed, and never names the
secret file: the user only deals with the hex file and the key file.
"""

import getpass
import io
import os
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
import segno
from PySide6.QtGui import QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ft_otp import key_manager, secret, totp
from ft_otp.constants import PROJECT_ROOT
from ft_otp.errors import KeyManagerError, SecretError
from ft_otp.key_manager import PathKind, ResetOutcome, ResetResult

WINDOW_TITLE = "ft_otp"
# Application name and Wayland app_id: GNOME shows the icon of the desktop
# file with this name (make desktop installs ft_otp.desktop).
APP_ID = "ft_otp"
ICON_PATH = Path(__file__).resolve().parent / "assets" / "ft_otp.svg"
WINDOW_SIZE = (600, 760)  # width, height in pixels
OTP_FONT_SIZE = 48  # points
NO_OTP = "––––––"  # shown while no key is loaded
COUNTDOWN = "Next code in {seconds} s"
REFRESH_MS = 1000  # the code changes on the 30-second boundary, at most 1 s late

OK_ICON, FAILED_ICON, WAITING_ICON = "✓", "✗", "·"
OK_STYLE, FAILED_STYLE, WAITING_STYLE = (
    "color: green;",
    "color: red;",
    "color: gray;",
)
LOADED = "Key loaded."
STORED = "Key stored in {path}."
KEPT = "The stored key was kept."
GENERATE_HINT = (
    "Choose a hex file (64-1024 hexadecimal characters) to store a new key."
)
NO_KEY_YET = "No key has been generated yet: choose a hex file in Generate seed."
SECRET_UNUSABLE = (
    "The program's internal secret is unusable. Run ft_otp --reset, then "
    "generate the key again."
)
REPLACE_TITLE = "Replace the stored key?"
REPLACE_TEXT = (
    "A key is already stored. Replacing it makes the old key unusable."
)
RESET_TITLE = "Reset"
RESET_WARNING = (
    "This erases the stored key file ({path}) and the program's internal "
    "secret. Every key file stored before becomes permanently unusable."
)
RESET_KEY_IS_DIRECTORY = (
    "{path} is a directory: it will not be erased, fix it manually."
)
RESET_SECRET_IS_DIRECTORY = (
    "The program's internal secret is damaged (a directory): it will not be "
    "erased, fix it manually."
)
RESET_CONFIRM = "Are you sure? This cannot be undone."
RESET_NOTHING = "Nothing to reset: no key is stored."
RESET_CANCELLED = "Reset cancelled; nothing was erased."
RESET_DONE = "Reset done: the stored key and the internal secret were erased."
RESET_FAILED = "The reset could not erase everything:"
SECRET_NOT_ERASED = "The program's internal secret could not be erased."
SHOW_QR, HIDE_QR = "Show QR code", "Hide QR code"
QR_SIZE = 340  # pixels reserved for the QR code, quiet zone included
QR_BORDER = 4  # modules of quiet zone: the QR code standard minimum
QR_ERROR = "m"  # error correction level M, as authenticator setups use
QR_ACCOUNT_FALLBACK = "user"  # account name if the login cannot be found
KEY_FILTER = "Key files (*.key);;All files (*)"
HEX_FILTER = "Hex files (*.hex);;All files (*)"


class MainWindow(QMainWindow):
    """The ft_otp main window: a key-file check and the current code."""

    def __init__(
        self,
        key_path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.setFixedSize(*WINDOW_SIZE)
        self.seed: bytes | None = None
        self.clock = clock  # tests pass a fake clock

        self.hex_icon = QLabel()
        self.hex_path_box = QLineEdit()
        self.hex_path_box.returnPressed.connect(self.generate_from_box)
        browse_hex = QPushButton("Browse…")
        browse_hex.clicked.connect(self.browse_hex)
        self.hex_status = QLabel()
        self.hex_status.setWordWrap(True)

        self.key_icon = QLabel()
        self.key_path_box = QLineEdit()
        self.key_path_box.returnPressed.connect(self.load_from_box)
        browse_key = QPushButton("Browse…")
        browse_key.clicked.connect(self.browse)
        self.key_status = QLabel()
        self.key_status.setWordWrap(True)

        self.otp_label = QLabel()
        self.otp_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        font = QFont()
        font.setPointSize(OTP_FONT_SIZE)
        self.otp_label.setFont(font)
        self.countdown_label = QLabel()
        self.countdown_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        rows = QGridLayout()
        rows.addWidget(self.hex_icon, 0, 0)
        rows.addWidget(QLabel("Generate seed"), 0, 1)
        rows.addWidget(self.hex_path_box, 0, 2)
        rows.addWidget(browse_hex, 0, 3)
        rows.addWidget(self.hex_status, 1, 2, 1, 2)
        rows.addWidget(self.key_icon, 2, 0)
        rows.addWidget(QLabel("Key file"), 2, 1)
        rows.addWidget(self.key_path_box, 2, 2)
        rows.addWidget(browse_key, 2, 3)
        rows.addWidget(self.key_status, 3, 2, 1, 2)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(rows)
        layout.addStretch()
        layout.addWidget(self.otp_label)
        layout.addWidget(self.countdown_label)
        layout.addStretch()
        # The QR area keeps its room when empty: the window never jumps.
        self.qr_label = QLabel()
        self.qr_label.setFixedSize(QR_SIZE, QR_SIZE)
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.qr_label, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        self.qr_button = QPushButton(SHOW_QR)
        self.qr_button.clicked.connect(self.qr_clicked)
        reset_button = QPushButton("Reset")
        reset_button.clicked.connect(self.reset_clicked)
        bottom_row = QHBoxLayout()
        bottom_row.addWidget(self.qr_button)
        bottom_row.addStretch()
        bottom_row.addWidget(reset_button)
        layout.addLayout(bottom_row)
        self.setCentralWidget(central)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        _show_status(self.hex_icon, self.hex_status, WAITING_ICON,
                     WAITING_STYLE, GENERATE_HINT)
        # Read SEED_PATH now, not as a default argument: tests redirect it.
        self.load_key(key_path or key_manager.SEED_PATH)

    def generate(self, hex_path: Path) -> None:
        """Store the key from the hex file at hex_path, then load it.

        Like -g: a stored key is only replaced after confirmation. A failure
        leaves the stored key and the code shown untouched.
        """
        self.hex_path_box.setText(str(hex_path))
        try:
            seed = key_manager.read_seed(hex_path)
            replace = False
            if key_manager.stored_key_exists():
                if not self.confirm_replace():
                    _show_status(self.hex_icon, self.hex_status, WAITING_ICON,
                                 WAITING_STYLE, KEPT)
                    return
                replace = True
            key_manager.save_seed(seed, replace=replace)
        except KeyManagerError as e:
            _show_status(self.hex_icon, self.hex_status, FAILED_ICON,
                         FAILED_STYLE, _user_message(e))
            return
        _show_status(self.hex_icon, self.hex_status, OK_ICON, OK_STYLE,
                     STORED.format(path=key_manager.SEED_PATH))
        self.load_key(key_manager.SEED_PATH)

    def generate_from_box(self) -> None:
        """Enter in the hex path box: store the key from the file it names."""
        self.generate(Path(self.hex_path_box.text().strip()))

    def browse_hex(self) -> None:
        """The Generate seed Browse button: store the key from a hex file."""
        path = self.choose_file("Open a hex file", HEX_FILTER)
        if path is not None:
            self.generate(path)

    def confirm_replace(self) -> bool:
        """Ask before replacing the stored key; No is the default."""
        return self.ask(REPLACE_TITLE, REPLACE_TEXT)

    def reset_clicked(self) -> None:
        """The Reset button: like --reset, erase the stored key file and the
        secret after two confirmations; every outcome is shown in a dialog."""
        status = key_manager.reset_status()
        if all(kind is PathKind.ABSENT for kind in status.values()):
            self.inform(RESET_TITLE, RESET_NOTHING)
            return
        if not (
            self.ask(RESET_TITLE, _reset_warning(status))
            and self.ask(RESET_TITLE, RESET_CONFIRM)
        ):
            self.inform(RESET_TITLE, RESET_CANCELLED)
            return
        failures = [
            _erase_failure(result)
            for result in key_manager.reset()
            if result.outcome is ResetOutcome.NOT_ERASED
        ]
        # The window shows what is on disk now: no key, nothing generated.
        _show_status(self.hex_icon, self.hex_status, WAITING_ICON,
                     WAITING_STYLE, GENERATE_HINT)
        self.hex_path_box.clear()
        self.load_key(key_manager.SEED_PATH)
        if failures:
            text = "\n".join([RESET_FAILED, *(f"- {f}" for f in failures)])
            self.inform(RESET_TITLE, text, failed=True)
        else:
            self.inform(RESET_TITLE, RESET_DONE)

    def ask(self, title: str, text: str) -> bool:
        """A Yes/No question; No is the default (Enter does not confirm)."""
        answer = QMessageBox.question(
            self,
            title,
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def inform(self, title: str, text: str, failed: bool = False) -> None:
        """Show an outcome in a dialog: a warning if something failed."""
        if failed:
            QMessageBox.warning(self, title, text)
        else:
            QMessageBox.information(self, title, text)

    def load_key(self, path: Path) -> None:
        """Load the seed from the key file at path and show the result.

        A file that cannot be used clears the previous seed: the code shown
        always belongs to the file named in the box.
        """
        self.key_path_box.setText(str(path))
        try:
            self.seed = key_manager.get_seed(path)
        except KeyManagerError as e:
            self.seed = None
            _show_status(self.key_icon, self.key_status, FAILED_ICON,
                         FAILED_STYLE, _user_message(e))
        else:
            _show_status(self.key_icon, self.key_status, OK_ICON, OK_STYLE,
                         LOADED)
        # A QR code on screen always belongs to the key loaded now.
        self.hide_qr()
        self.qr_button.setEnabled(self.seed is not None)
        self.refresh()

    def qr_clicked(self) -> None:
        """The Show/Hide QR code button."""
        if self.qr_label.pixmap().isNull():
            self.show_qr()
        else:
            self.hide_qr()

    def show_qr(self) -> None:
        """Show the loaded key as a QR code an authenticator app can scan."""
        if self.seed is None:
            return
        uri = totp.provisioning_uri(self.seed, _account())
        qr = segno.make(uri, error=QR_ERROR)
        # A whole number of pixels per module keeps the code sharp.
        width, _ = qr.symbol_size(scale=1, border=QR_BORDER)
        buffer = io.BytesIO()  # in memory only: the key never goes to disk
        qr.save(buffer, kind="png", scale=max(1, QR_SIZE // width),
                border=QR_BORDER)
        pixmap = QPixmap()
        pixmap.loadFromData(buffer.getvalue(), "PNG")
        self.qr_label.setPixmap(pixmap)
        self.qr_button.setText(HIDE_QR)

    def hide_qr(self) -> None:
        self.qr_label.clear()
        self.qr_button.setText(SHOW_QR)

    def load_from_box(self) -> None:
        """Enter in the path box: load the file it names."""
        self.load_key(Path(self.key_path_box.text().strip()))

    def browse(self) -> None:
        """The Key file Browse button: load the chosen key file."""
        path = self.choose_file("Open a key file", KEY_FILTER)
        if path is not None:
            self.load_key(path)

    def choose_file(self, title: str, file_filter: str) -> Path | None:
        """Ask for a file; None if the dialog is cancelled."""
        name, _ = QFileDialog.getOpenFileName(
            self, title, str(PROJECT_ROOT), file_filter
        )
        return Path(name) if name else None

    def refresh(self) -> None:
        """Show the one-time password and the seconds it has left."""
        if self.seed is None:
            self.otp_label.setText(NO_OTP)
            self.countdown_label.setText("")
            return
        now = self.clock()  # one reading: code and countdown always agree
        self.otp_label.setText(totp.totp(self.seed, now))
        self.countdown_label.setText(
            COUNTDOWN.format(seconds=totp.seconds_left(now))
        )



def _show_status(
    icon_label: QLabel, text_label: QLabel, icon: str, style: str, text: str
) -> None:
    icon_label.setText(icon)
    icon_label.setStyleSheet(style)
    text_label.setText(text)
    text_label.setStyleSheet(style)


def _user_message(error: KeyManagerError) -> str:
    """The error as the user should read it: secret problems never name the
    secret file, which the user does not manage."""
    if not isinstance(error, SecretError):
        return str(error)
    if not os.path.lexists(secret.ENV_PATH):
        return NO_KEY_YET
    return SECRET_UNUSABLE


def identify(application: QApplication) -> None:
    """Name the application and give it its icon. The icon is used directly
    on X11 and in dialogs; on Wayland the dock takes it from the desktop file
    named after the app_id (APP_ID.desktop), so the dock shows a generic
    icon until `make desktop` installs that file."""
    application.setApplicationName(APP_ID)
    application.setDesktopFileName(APP_ID)
    application.setWindowIcon(QIcon(str(ICON_PATH)))


def run() -> int:
    """Show the main window until it is closed; return Qt's exit code."""
    application = QApplication.instance() or QApplication([])
    identify(application)
    window = MainWindow()
    window.show()
    return application.exec()


def _reset_warning(status: dict[Path, PathKind]) -> str:
    """The first reset question: what will be lost; never names the secret
    file."""
    lines = [RESET_WARNING.format(path=key_manager.SEED_PATH)]
    if status[key_manager.SEED_PATH] is PathKind.DIRECTORY:
        lines.append(RESET_KEY_IS_DIRECTORY.format(path=key_manager.SEED_PATH))
    if status[secret.ENV_PATH] is PathKind.DIRECTORY:
        lines.append(RESET_SECRET_IS_DIRECTORY)
    return "\n\n".join(lines)


def _erase_failure(result: ResetResult) -> str:
    """Why a file was not erased; the secret file is never named."""
    if result.path == secret.ENV_PATH:
        return SECRET_NOT_ERASED
    return str(result.error)


def _account() -> str:
    """The account name shown by the authenticator app: the login name."""
    try:
        return getpass.getuser()
    except OSError:
        return QR_ACCOUNT_FALLBACK
