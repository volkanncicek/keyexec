import json

import pytest

from keyexec import cli, store
from keyexec.errors import StoreError


@pytest.mark.parametrize("fixture", ["tty", "no_tty"])
def test_kubernetes_prints_exec_credential(capsys, request, fixture):
    request.getfixturevalue(fixture)
    store.set_secret("kube-token", "tok-1")
    assert cli.main(["credential", "kubernetes", "kube-token"]) == 0
    out, err = capsys.readouterr()
    assert json.loads(out) == {"apiVersion": "client.authentication.k8s.io/v1", "kind": "ExecCredential", "status": {"token": "tok-1"}}
    assert err == ""


@pytest.mark.usefixtures("no_tty")
def test_missing_entry_prints_nothing_on_stdout(capsys):
    # kubectl reads stdout as the credential, so a failure must leave it empty and explain itself on stderr.
    assert cli.main(["credential", "kubernetes", "nope"]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    assert json.loads(err)["error"]["code"] == "missing_secret"


@pytest.mark.usefixtures("no_tty")
def test_empty_value_counts_as_missing(capsys, memory_store):
    memory_store.data["kube-token"] = ""
    assert cli.main(["credential", "kubernetes", "kube-token"]) == 3
    assert capsys.readouterr().out == ""


@pytest.mark.usefixtures("no_tty")
def test_unknown_format_is_a_usage_error(capsys):
    store.set_secret("kube-token", "tok-1")
    pasted = "ghp_" + "X" * 36
    assert cli.main(["credential", pasted, "kube-token"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert pasted not in err
    assert "tok-1" not in err


@pytest.mark.usefixtures("no_tty")
def test_invalid_entry_name_is_not_echoed(capsys):
    pasted = "ghp_" + "X" * 36
    assert cli.main(["credential", "kubernetes", pasted]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert pasted not in err


@pytest.mark.usefixtures("no_tty")
def test_store_failure_leaves_stdout_empty(capsys, monkeypatch, memory_store):
    # A locked Keychain is the likeliest real failure; kubectl must see an empty stdout, not a partial credential.
    def locked(name):
        raise StoreError("the credential store is locked")

    monkeypatch.setattr(memory_store, "get", locked)
    assert cli.main(["credential", "kubernetes", "kube-token"]) == 4
    out, err = capsys.readouterr()
    assert out == ""
    assert json.loads(err)["error"]["code"] == "store_error"


@pytest.mark.parametrize("control", [10, 13, 0, 27, 127])
@pytest.mark.usefixtures("no_tty")
def test_value_with_a_control_character_is_refused(capsys, memory_store, control):
    value = f"s3cr3t{chr(control)}more"
    memory_store.data["kube-token"] = value
    assert cli.main(["credential", "kubernetes", "kube-token"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "s3cr3t" not in err
    assert json.loads(err)["error"]["code"] == "control_character"


@pytest.mark.usefixtures("no_tty")
def test_double_dash_is_refused(capsys):
    store.set_secret("kube-token", "tok-1")
    assert cli.main(["credential", "kubernetes", "kube-token", "--", "x"]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert "only meaningful for run" in json.loads(err)["error"]["message"]


@pytest.mark.usefixtures("no_tty")
def test_tab_is_allowed(capsys, memory_store):
    # Go accepts a horizontal tab in a header value, so refusing it would break a token that works.
    memory_store.data["kube-token"] = f"tok{chr(9)}x"
    assert cli.main(["credential", "kubernetes", "kube-token"]) == 0
    assert json.loads(capsys.readouterr().out)["status"]["token"] == f"tok{chr(9)}x"
