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
