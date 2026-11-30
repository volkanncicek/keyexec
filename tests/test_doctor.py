import json

import pytest
from conftest import write_config

from keyexec import cli, doctor, store
from keyexec.config import is_keyexec

pytestmark = pytest.mark.usefixtures("no_tty")

KEYEXEC = "/opt/bin/keyexec"


def fixture_config(tmp_path):
    return write_config(
        tmp_path,
        {
            "mcpServers": {
                "acme": {"command": KEYEXEC, "args": ["run", "--env", "ACME_TOKEN=acme-token", "--env", "B=other", "--", "npx", "acme-mcp"]},
                "plain": {"command": "npx", "args": ["plain-mcp"], "env": {"FOO": "bar"}},
                "web": {
                    "type": "http",
                    "url": "https://example.test/mcp",
                    "headersHelper": f'"{KEYEXEC}" headers --header "Authorization=Bearer {{web-auth}}"',
                },
            },
            "projects": {
                "/repo": {"mcpServers": {"proj": {"command": "C:\\tools\\keyexec.exe", "args": ["run", "--env", "P=proj-token", "--", "node", "s.js"]}}},
            },
        },
    )


def test_doctor_reports_entries(tmp_path, capsys):
    config = fixture_config(tmp_path)
    for name in ["acme-token", "other", "web-auth", "proj-token"]:
        store.set_secret(name, f"value-of-{name}")
    assert cli.main(["doctor", "--config", str(config)]) == 0
    out, _ = capsys.readouterr()
    report = json.loads(out)
    assert report["ok"] is True
    assert report["missing"] == []
    servers = {s["server"]: s for s in report["servers"]}
    assert set(servers) == {"acme", "web", "proj"}
    assert [e["name"] for e in servers["acme"]["entries"]] == ["acme-token", "other"]
    assert servers["web"]["transport"] == "http"
    assert servers["proj"]["scope"] == "local"
    assert "value-of" not in out


def test_doctor_missing_exits_3(tmp_path, capsys):
    config = fixture_config(tmp_path)
    store.set_secret("acme-token", "v")
    assert cli.main(["doctor", "--config", str(config)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] is False
    assert sorted(report["missing"]) == ["other", "proj-token", "web-auth"]


def test_doctor_bad_config_exits_5(tmp_path):
    assert cli.main(["doctor", "--config", str(tmp_path / "absent.json")]) == 5
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert cli.main(["doctor", "--config", str(bad)]) == 5


def test_equals_form_of_flags_is_read():
    assert doctor.run_entries(["run", "--env=GH=gh-token", "--env", "X=x-token", "--", "npx"]) == ["gh-token", "x-token"]
    assert doctor.helper_entries('"keyexec" headers --header="Authorization=Bearer {acme}"') == ["acme"]


def test_reports_leftover_plaintext_and_backups_without_reading_values(tmp_path, monkeypatch, memory_store):
    store.set_secret("gh-token", "v")
    monkeypatch.setattr(memory_store, "get", lambda name: pytest.fail("doctor must not read a value"))
    servers = {"gh": {"command": "keyexec", "args": ["run", "--env", "GH=gh-token", "--", "n"]}, "new": {"command": "n", "env": {"API_TOKEN": "FAKEvalue0123"}}}
    config = write_config(tmp_path, {"mcpServers": servers})
    (tmp_path / ".claude.json.keyexec-backup-20260101T000000").write_text("{}", encoding="utf-8")
    report = doctor.diagnose(config).to_dict()
    assert report["ok"] is True
    assert [(p["server"], p["key"]) for p in report["plaintext"]] == [("new", "API_TOKEN")]
    assert len(report["backups"]) == 1
    assert len(report["warnings"]) == 2
    assert "FAKEvalue" not in json.dumps(report)


@pytest.mark.parametrize(
    ("command", "expected"),
    [(r"C:\tools\KeyExec.EXE", True), ("/usr/local/bin/keyexec", True), ("keyexec.cmd", True), ("keyexec.sh", False), ("notkeyexec", False), (None, False)],
)
def test_is_keyexec(command, expected):
    assert is_keyexec(command) is expected


@pytest.mark.usefixtures("no_tty")
def test_an_sse_server_is_reported_as_sse(tmp_path, capsys):
    helper = f'"{KEYEXEC}" headers --header "Authorization=Bearer {{feed-auth}}"'
    path = write_config(tmp_path, {"mcpServers": {"feed": {"type": "sse", "url": "https://example.test/sse", "headersHelper": helper}}})
    cli.main(["doctor", "--config", str(path)])
    assert json.loads(capsys.readouterr().out)["servers"][0]["transport"] == "sse"
