*This project has been created as part of the 42 curriculum by odruke-s.*

# ft_otp

## Description

`ft_otp` is a time-based one-time password (TOTP, [RFC 6238](https://datatracker.ietf.org/doc/html/rfc6238)) generator built on HOTP ([RFC 4226](https://datatracker.ietf.org/doc/html/rfc4226)), written in Python.

It stores a hexadecimal seed encrypted on disk and turns it into a 6-digit code that changes every 30 seconds. Its codes match `oathtool --totp` (HMAC-SHA-1, 30 s, 6 digits). The HOTP/TOTP logic (counter, HMAC call, dynamic truncation) is written by hand, because the subject forbids TOTP/HOTP libraries. Only crypto primitives come from libraries (`hmac`/`hashlib`, and `cryptography`'s Fernet for the key file).

- `-g FILE`: reads a hex key (64–1024 characters, even length) and stores it encrypted in `ft_otp.key`.
- `-k FILE`: decrypts the key file and prints the current 6-digit code.
- Bonus `-i`: a graphical interface (PySide6). It stores and loads keys, shows the code with a countdown, and shows a QR code that authenticator apps can scan.

### Overview

```mermaid
flowchart TD
    CLI([CLI]) -- "-g FILE" --> PARSE[parse hex input file]
    GUI([GUI -i]) -- "Generate seed / Browse…" --> PARSE
    PARSE --> ENC[Fernet encryption]
    ENC --> STORE[(ft_otp.key, 0400)]
    CLI -- "-k FILE" --> LOAD{key file valid?<br/>.env secret valid?}
    GUI -- "Key file (on startup)" --> LOAD
    STORE -. read .-> LOAD
    LOAD -- yes --> HOTP["TOTP = HOTP(seed, time // 30)"]
    LOAD -- no --> ERR_CLI[CLI: stderr error, exit 1]
    LOAD -- no --> ERR_GUI[GUI: status text / dialog]
    HOTP --> OUT_CLI[CLI: 6 digits on stdout]
    HOTP --> OUT_GUI[GUI: code + countdown + QR code]
```

## Requirements

- Linux, with Python **3.12 or newer** (with the `venv` module: `apt install python3-venv` on Debian/Ubuntu) and `make`.
- Python packages, installed by `make` from `requirements.txt`: `cryptography` (key file encryption), `PySide6_Essentials` and `segno` (GUI and QR code), `pytest` (tests).
- For the GUI: a graphical session (X11 or Wayland).
- Optional, to compare codes with the reference tool: GNU `oathtool` (`apt install oathtool`). This is not the PyPI package with the same name, which has no `--totp`.

## Installation

```bash
git clone <repository-url> ft_otp
cd ft_otp
make                         # create .venv and install requirements.txt
source .venv/bin/activate    # or `make shell` (leave it with `exit`)
```

`make` only reinstalls when `requirements.txt` changes. Other targets: `make clean` removes caches, `make fclean` also removes `.venv`, `make re` rebuilds everything, `make desktop` installs the application icon (see [Graphical interface](#graphical-interface-bonus)).

`./ft_otp` runs without installing the package. It is a launcher that adds `src/` to the import path.

## Usage

```
usage: ft_otp [-h] (-g FILE | -k FILE | -i | -t | --reset) [--debug]
```

Exactly one action is required. Without arguments, only the usage line is printed (exit code 2). Add `--debug` to any action for verbose logging.

### Command line

**Store a key (`-g`).** The file must hold 64–1024 hexadecimal characters, even length. Surrounding whitespace is ignored.

```console
$ openssl rand -hex 32 > key.hex
$ ./ft_otp -g key.hex
Key stored in /path/to/ft_otp/ft_otp.key.
```

The first time, this also creates the encryption secret in `.env`. Both `ft_otp.key` and `.env` are written in the project folder, whatever directory you run from, with mode `0400` (read-only for the owner). If a key is already stored, a menu asks whether to **keep** it or **replace** it. Invalid input is refused with a one-line error and exit code 1:

```console
$ ./ft_otp -g bad.hex
ft_otp: error: bad.hex: The key must have an even number of characters.
```

**Generate a password (`-k`).** Only the 6 digits are printed, and they match `oathtool`:

```console
$ ./ft_otp -k ft_otp.key
791158
$ oathtool --totp $(cat key.hex)
791158
```

Any problem with the key file (missing, a link, wrong permissions, corrupted, encrypted with another secret) is reported as "not a valid key file":

```console
$ ./ft_otp -k key.hex
ft_otp: error: key.hex: not a valid key file (has mode 0664, it must be read-only for its owner (0400)).
```

**Reset (`--reset`).** Erases `ft_otp.key` and `.env` after two confirmations in a terminal menu. Losing `.env` makes every stored key unreadable, so this is the clean way to start over.

### Graphical interface (bonus)

```bash
./ft_otp -i
```

The window loads `ft_otp.key` on startup.

- **Generate seed:** type the path of a hex file and press Enter, or use **Browse…**. This works like `-g`: if a key is already stored, you are asked before it is replaced.
- **Key file:** load another key file, like `-k`.

When a key is loaded, the code and a countdown to the next one are shown and updated every second.

![Key stored and loaded](docs/screenshots/gui-generated.png)

**Show QR code** displays an `otpauth://` link (SHA-1, 6 digits, 30 s) as a QR code. Scan it with an authenticator app (FreeOTP, Aegis, Google Authenticator…) and the app shows the same codes. The QR code contains the seed: only show it when nobody else can see the screen.

![QR code](docs/screenshots/gui-qr.png)

Errors are shown next to the row that caused them, and no code is displayed:

![Invalid key file](docs/screenshots/gui-error.png)

**Reset** works like `--reset`: two confirmations, then the result in a dialog.

Without a graphical session, `-i` prints an error and exits with code 1.

**Application icon (optional).** On GNOME with Wayland (Ubuntu's default), the dock and Alt+Tab take the icon from a desktop entry, which a clone does not have:

```bash
make desktop      # writes ~/.local/share/applications/ft_otp.desktop (absolute paths to this clone)
make undesktop    # removes it
```

The entry also lets you start ft_otp from the Activities overview. Run `make desktop` again if you move the project folder. On X11 the icon shows without it.

### Testing

```bash
./ft_otp -t          # or: make test
python -m pytest tests/test_totp.py            # one file
python -m pytest tests/test_totp.py::test_truncate_rfc4226_example   # one test
```

The suite (pytest, about 300 tests) covers:
- HOTP/TOTP against the RFC 4226 and RFC 6238 test vectors, and against GNU `oathtool` when it is installed.
- Key input validation and the encrypted key file: sizes, permissions, links, pipes, corrupted tokens.
- The CLI actions, menus and exit codes.
- The GUI, run offscreen.

Every test works in a temporary folder. The run fails if the real `ft_otp.key` or `.env` is modified.

Manual check against the reference:

```bash
./ft_otp -g key.hex && ./ft_otp -k ft_otp.key && oathtool --totp $(cat key.hex)
```

## Resources

- [RFC 4226 – HOTP](https://datatracker.ietf.org/doc/html/rfc4226), [RFC 6238 – TOTP](https://datatracker.ietf.org/doc/html/rfc6238), [RFC 2104 – HMAC](https://datatracker.ietf.org/doc/html/rfc2104)
- [Key Uri Format](https://github.com/google/google-authenticator/wiki/Key-Uri-Format) (the `otpauth://` link in the QR code)
- [cryptography – Fernet](https://cryptography.io/en/latest/fernet/), [segno](https://segno.readthedocs.io/), [Qt for Python](https://doc.qt.io/qtforpython-6/)
- [oathtool(1)](https://www.nongnu.org/oath-toolkit/oathtool.1.html)

**Use of AI:** Claude (Claude Code) was used as an assistant to write specifications, propose and review code and tests, explain concepts, and write this README. Every design decision was made and checked by the author, and part of the core was rewritten by hand. The algorithm diagrams in `docs/` were drawn by the author.
