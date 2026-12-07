import io
import json
import sys

import pytest

from keyexec import cli, store
from keyexec.errors import StoreError, UsageError

# Bound at import, before the autouse fixture replaces store.backend.
from keyexec.store import backend as platform_backend


@pytest.mark.usefixtures("no_tty")
def test_set_refuses_non_tty(capsys, monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": pytest.fail("must not prompt"))
    assert cli.main(["set", "acme"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert json.loads(err)["error"]["code"] == "not_a_tty"


@pytest.mark.usefixtures("tty")
def test_set_stores_value(capsys, monkeypatch, memory_store):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "s3cr3t-value")
    assert cli.main(["set", "acme"]) == 0
    assert memory_store.data == {"acme": "s3cr3t-value"}
    out, err = capsys.readouterr()
    assert "s3cr3t-value" not in out + err


@pytest.mark.usefixtures("tty")
def test_set_rejects_empty(monkeypatch):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "")
    assert cli.main(["set", "acme"]) == 2


@pytest.mark.usefixtures("tty")
def test_set_rejects_mismatched_confirmation(monkeypatch):
    answers = iter(["one", "two"])
    monkeypatch.setattr("getpass.getpass", lambda prompt="": next(answers))
    assert cli.main(["set", "acme"]) == 2
    assert store.get_secret("acme") is None


@pytest.mark.usefixtures("tty")
def test_set_overwrite_needs_force(monkeypatch):
    store.set_secret("acme", "old")
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "new")
    assert cli.main(["set", "acme"]) == 2
    assert store.get_secret("acme") == "old"
    assert cli.main(["set", "acme", "--force"]) == 0
    assert store.get_secret("acme") == "new"


@pytest.mark.parametrize(
    ("piped", "stored"),
    [
        (b"tok\n", "tok"),
        (b"tok\r\n", "tok"),
        (b"tok\r", "tok"),
        (b"tok", "tok"),
        (b"\xef\xbb\xbftok\r\n", "tok"),
        (b"tok\ttab\n", "tok\ttab"),
    ],
)
@pytest.mark.usefixtures("no_tty")
def test_set_stdin_drops_one_line_ending(capsys, monkeypatch, memory_store, piped, stored):
    monkeypatch.setattr(cli, "read_stdin", lambda: piped)
    monkeypatch.setattr("getpass.getpass", lambda prompt="": pytest.fail("must not prompt"))
    assert cli.main(["set", "acme", "--stdin"]) == 0
    assert memory_store.data == {"acme": stored}
    out, err = capsys.readouterr()
    assert err == ""
    assert json.loads(out) == {"ok": True, "name": "acme", "length": len(stored)}


@pytest.mark.parametrize(("piped", "stored"), [(b"tok\n\n", "tok\n"), (b"line1\nline2\n", "line1\nline2"), (b"tok\n\r", "tok\n"), (b"t\x1bok", "t\x1bok")])
@pytest.mark.usefixtures("no_tty")
def test_set_stdin_warns_about_a_control_character_it_keeps(capsys, monkeypatch, memory_store, piped, stored):
    # A producer that printed its error or a whole JSON item to stdout shows up here, not at the next launch.
    monkeypatch.setattr(cli, "read_stdin", lambda: piped)
    assert cli.main(["set", "acme", "--stdin"]) == 0
    assert memory_store.data == {"acme": stored}
    payload = json.loads(capsys.readouterr().out)
    assert payload["length"] == len(stored)
    assert "control character" in payload["warnings"][0]


@pytest.mark.parametrize("piped", [b"t\x00ok\n", b"   \n", b"\t\n"])
@pytest.mark.usefixtures("no_tty")
def test_set_stdin_refuses_nul_and_whitespace_only(capsys, monkeypatch, memory_store, piped):
    # NUL would crash run at launch with a traceback; whitespace alone is trimmed to no token by an HTTP client.
    monkeypatch.setattr(cli, "read_stdin", lambda: piped)
    assert cli.main(["set", "acme", "--stdin"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] in {"control_character", "empty_value"}
    assert memory_store.data == {}


@pytest.mark.usefixtures("tty")
def test_set_stdin_refuses_a_terminal(capsys, monkeypatch, memory_store):
    monkeypatch.setattr(cli, "read_stdin", lambda: pytest.fail("must not read a terminal"))
    assert cli.main(["set", "acme", "--stdin", "--json"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "stdin_is_a_tty"
    assert memory_store.data == {}


@pytest.mark.parametrize("piped", [b"", b"\n", b"\r\n"])
@pytest.mark.usefixtures("no_tty")
def test_set_stdin_rejects_empty(capsys, monkeypatch, memory_store, piped):
    monkeypatch.setattr(cli, "read_stdin", lambda: piped)
    assert cli.main(["set", "acme", "--stdin"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "empty_value"
    assert memory_store.data == {}


@pytest.mark.usefixtures("no_tty")
def test_set_stdin_rejects_non_utf8(capsys, monkeypatch, memory_store):
    monkeypatch.setattr(cli, "read_stdin", lambda: b"\xff\xfe")
    assert cli.main(["set", "acme", "--stdin"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "usage"
    assert memory_store.data == {}


@pytest.mark.usefixtures("no_tty")
def test_set_stdin_rejects_too_long(capsys, monkeypatch, memory_store):
    monkeypatch.setattr(memory_store, "MAX_VALUE_BYTES", 4)
    monkeypatch.setattr(cli, "read_stdin", lambda: b"s3cr3t\n")
    assert cli.main(["set", "acme", "--stdin"]) == 2
    err = capsys.readouterr().err
    assert json.loads(err)["error"]["code"] == "value_too_long"
    assert "s3cr3t" not in err
    assert memory_store.data == {}


@pytest.mark.usefixtures("no_tty")
def test_set_stdin_reads_bytes_not_the_locale_code_page(monkeypatch, memory_store):
    # The real read_stdin: a text-mode read would decode the pipe as cp1252 and store mojibake.
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO("\ufeffték\r\n".encode()), encoding="cp1252"))
    assert cli.main(["set", "acme", "--stdin"]) == 0
    assert memory_store.data == {"acme": "ték"}


def test_set_stdin_from_a_terminal_prints_text(capsys, monkeypatch, memory_store):
    # The common case: `sops ... | keyexec set x --stdin` typed at a terminal, so stdout is a TTY and stdin a pipe.
    monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
    monkeypatch.setattr(cli, "stdout_is_tty", lambda: True)
    monkeypatch.setattr(cli, "read_stdin", lambda: b"tok\n")
    assert cli.main(["set", "acme", "--stdin"]) == 0
    assert capsys.readouterr().out == "Stored acme (3 characters).\n"
    assert memory_store.data == {"acme": "tok"}


@pytest.mark.parametrize("name", ["Acme", "a b", "ghp_" + "X" * 36])
@pytest.mark.usefixtures("no_tty")
def test_set_stdin_invalid_name_reads_nothing(capsys, monkeypatch, name):
    monkeypatch.setattr(cli, "read_stdin", lambda: pytest.fail("must not read before the name is checked"))
    assert cli.main(["set", name, "--stdin"]) == 2
    err = capsys.readouterr().err
    assert json.loads(err)["error"]["code"] == "invalid_name"
    assert name not in err


PASTED = "ghp_" + "Z" * 36


@pytest.mark.parametrize(
    "argv",
    [
        [PASTED],
        ["set", "acme", PASTED],
        ["list", PASTED],
        ["credential", PASTED, "acme"],
        ["credential", "kubernetes", "acme", PASTED],
        ["headers", "--header", "X={acme}", PASTED],
        ["doctor", PASTED],
        ["list", f"--token={PASTED}"],
        ["list", f"-{PASTED}"],
        ["set", "acme", "--stdin", f"--force={PASTED}"],
        ["credential", "kubernetes", "acme", f"--header=Authorization=Bearer {PASTED}"],
        # argparse quotes an invalid choice with %r, which doubles a backslash.
        ["credential", f"kube{chr(92)}{PASTED}", "acme"],
    ],
)
@pytest.mark.usefixtures("no_tty")
def test_parse_errors_do_not_repeat_arguments(capsys, argv):
    assert cli.main(argv) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert PASTED not in err
    assert " chars>" in json.loads(err)["error"]["message"]


@pytest.mark.parametrize(
    ("argv", "readable"),
    [
        (["run", "--env"], "--env"),
        # Only the choices list can put "kubernetes" in this message; 3.12 lists choices unquoted, other versions quote them.
        (["credential", "my-entry", "kubernetes"], "kubernetes"),
        (["set", "acme", "--stdin", "--force=x"], "--force"),
        (["credential", "format", "acme"], "argument format:"),
    ],
)
@pytest.mark.usefixtures("no_tty")
def test_parse_errors_keep_keyexec_words_readable(capsys, argv, readable):
    assert cli.main(argv) == 2
    assert readable in json.loads(capsys.readouterr().err)["error"]["message"]


@pytest.mark.usefixtures("no_tty")
def test_set_stdin_overwrite_needs_force(monkeypatch):
    store.set_secret("acme", "old")
    monkeypatch.setattr(cli, "read_stdin", lambda: pytest.fail("must not read before the existence check"))
    assert cli.main(["set", "acme", "--stdin"]) == 2
    monkeypatch.setattr(cli, "read_stdin", lambda: b"new\n")
    assert cli.main(["set", "acme", "--stdin", "--force"]) == 0
    assert store.get_secret("acme") == "new"


@pytest.mark.parametrize("name", ["Acme", "-acme", "_x", "a" * 65, "a b", ""])
@pytest.mark.usefixtures("tty")
def test_set_rejects_invalid_name(monkeypatch, name):
    monkeypatch.setattr("getpass.getpass", lambda prompt="": "v")
    assert cli.main(["set", name]) == 2


@pytest.mark.usefixtures("no_tty")
def test_list_names_only(capsys, monkeypatch, memory_store):
    store.set_secret("beta", "value-b")
    store.set_secret("alpha", "value-a")
    monkeypatch.setattr(memory_store, "get", lambda name: pytest.fail("list must not read a value"))
    assert cli.main(["list"]) == 0
    out, _ = capsys.readouterr()
    assert json.loads(out) == {"ok": True, "entries": ["alpha", "beta"]}


@pytest.mark.usefixtures("tty")
def test_list_human_on_tty(capsys):
    store.set_secret("alpha", "value-a")
    assert cli.main(["list"]) == 0
    out, _ = capsys.readouterr()
    assert "alpha" in out
    assert "value-a" not in out


@pytest.mark.usefixtures("no_tty")
def test_delete_requires_yes_without_tty(capsys):
    store.set_secret("alpha", "v")
    assert cli.main(["delete", "alpha"]) == 2
    assert store.get_secret("alpha") == "v"
    assert cli.main(["delete", "alpha", "--yes"]) == 0
    assert store.get_secret("alpha") is None
    assert store.list_names() == []


@pytest.mark.usefixtures("no_tty")
def test_delete_missing_is_exit_3():
    assert cli.main(["delete", "ghost", "--yes"]) == 3


@pytest.mark.usefixtures("tty")
def test_delete_tty_confirmation(monkeypatch):
    store.set_secret("alpha", "v")
    monkeypatch.setattr("builtins.input", lambda prompt="": "n")
    assert cli.main(["delete", "alpha"]) == 2
    assert store.get_secret("alpha") == "v"
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli.main(["delete", "alpha"]) == 0


@pytest.mark.usefixtures("no_tty")
def test_store_error_maps_to_exit_4(monkeypatch, capsys, memory_store):
    def boom():
        raise StoreError("locked")

    monkeypatch.setattr(memory_store, "names", boom)
    assert cli.main(["list"]) == 4
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "store_error"


def test_value_past_the_store_limit_is_refused_before_writing(monkeypatch, memory_store):
    monkeypatch.setattr(memory_store, "MAX_VALUE_BYTES", 2560)
    with pytest.raises(UsageError) as caught:
        store.set_secret("acme", "x" * 2561)
    assert caught.value.code == "value_too_long"
    assert memory_store.data == {}
    store.set_secret("acme", "x" * 2560)


@pytest.mark.usefixtures("tty")
@pytest.mark.parametrize("interruption", [KeyboardInterrupt, EOFError])
def test_interrupted_prompt_aborts_cleanly_and_stores_nothing(monkeypatch, capsys, memory_store, interruption):
    def interrupt(prompt=""):
        raise interruption

    monkeypatch.setattr("getpass.getpass", interrupt)
    assert cli.main(["set", "acme"]) == 2
    assert memory_store.data == {}
    assert "aborted" in capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as caught:
        cli.main(["--version"])
    assert caught.value.code == 0
    assert capsys.readouterr().out.startswith("keyexec ")


@pytest.mark.usefixtures("no_tty")
@pytest.mark.parametrize("argv", [["list", "--js"], ["run", "--en", "X=acme", "--", "x"]])
def test_abbreviated_flags_are_refused(argv):
    assert cli.main(argv) == 2


def test_unsupported_platform_refuses_rather_than_falling_back(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(StoreError, match="no supported credential store"):
        platform_backend.__wrapped__()


@pytest.mark.usefixtures("no_tty")
def test_parse_error_placeholders_are_never_rewritten(capsys):
    # A short argument such as "chars" or "40" must not match inside a placeholder written for a longer one.
    assert cli.main(["list", PASTED, "chars", "40"]) == 2
    assert json.loads(capsys.readouterr().err)["error"]["message"].startswith("unrecognized arguments: <40 chars> <5 chars> <2 chars> (")


@pytest.mark.usefixtures("no_tty")
def test_run_without_double_dash_says_where_the_command_goes(capsys):
    # Redaction hides the command's words, so the message has to say what went wrong on its own.
    assert cli.main(["run", "--env", "A=acme", "npx", "server"]) == 2
    message = json.loads(capsys.readouterr().err)["error"]["message"]
    assert "npx" not in message
    assert "put the command after `--`" in message


@pytest.mark.usefixtures("no_tty")
def test_run_refuses_a_whitespace_only_entry(capsys, memory_store):
    # resolve treats it as missing, so a value stored before this check existed still fails before launch.
    memory_store.data["acme"] = "   "
    assert cli.main(["run", "--env", "A=acme", "--", "python", "-c", "0"]) == 3
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "missing_secret"
