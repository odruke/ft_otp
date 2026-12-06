import pytest

from ft_otp.cli import parse_arguments


def test_no_arguments_shows_only_the_usage(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_arguments([])
    assert excinfo.value.code == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("usage: ft_otp ")
    assert "error" not in err
    assert len(err.splitlines()) == 1


def test_no_arguments_from_the_command_line(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sys.argv", ["ft_otp"])
    with pytest.raises(SystemExit):
        parse_arguments()
    assert "error" not in capsys.readouterr().err


def test_debug_without_an_action_is_still_an_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_arguments(["--debug"])
    assert excinfo.value.code == 2
    assert "error: one of the arguments" in capsys.readouterr().err


def test_two_actions_are_an_error() -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_arguments(["-g", "key.hex", "-k", "ft_otp.key"])
    assert excinfo.value.code == 2


def test_generate_alone() -> None:
    options = parse_arguments(["-g", "key.hex"])
    assert options.key_to_store == "key.hex"
    assert options.key_file is None


def test_key_alone() -> None:
    options = parse_arguments(["-k", "ft_otp.key"])
    assert options.key_file == "ft_otp.key"
    assert options.key_to_store is None


def test_interface_alone() -> None:
    options = parse_arguments(["-i"])
    assert options.interface
    assert options.key_file is None


def test_key_without_interface() -> None:
    assert not parse_arguments(["-k", "ft_otp.key"]).interface


@pytest.mark.parametrize(
    "argv", [["-k", "ft_otp.key", "-i"], ["-g", "key.hex", "-i"], ["-t", "-i"]]
)
def test_interface_is_an_action_of_its_own(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_arguments(argv)
    assert excinfo.value.code == 2


def test_run_tests_alone() -> None:
    assert parse_arguments(["-t"]).run_tests


def test_debug_with_an_action() -> None:
    options = parse_arguments(["-t", "--debug"])
    assert options.run_tests and options.debug


def test_reset_alone() -> None:
    options = parse_arguments(["--reset"])
    assert options.reset
    assert options.key_to_store is None and not options.run_tests


def test_reset_with_another_action_is_an_error() -> None:
    with pytest.raises(SystemExit) as excinfo:
        parse_arguments(["--reset", "-g", "key.hex"])
    assert excinfo.value.code == 2
