import json
import shlex
import sys
from pathlib import Path

import pytest
from conftest import write_config

from keyexec import cli, migrate, store
from keyexec.errors import ConfigError, UsageError

GH_TOKEN = "ghp_FIXTURESECRET_github_0001"
DB_PASSWORD = "FIXTURESECRET-db-pass-0002"
API_KEY = "FIXTURESECRET-apikey-0003"
BEARER = "FIXTURESECRET-bearer-0004"
PROJECT_TOKEN = "FIXTURESECRET-project-0005"
SECRETS = [GH_TOKEN, DB_PASSWORD, API_KEY, BEARER, PROJECT_TOKEN]


def fixture_data():
    return {
        "numStartups": 3,
        "mcpServers": {
            "github": {"type": "stdio", "command": "npx", "args": ["-y", "gh-mcp"], "env": {"GITHUB_TOKEN": GH_TOKEN, "GITHUB_HOST": "github.com"}},
            "db": {"command": "db-mcp", "env": {"DB_PASSWORD": DB_PASSWORD, "DB_URL_REF": "${DB_URL}", "API_TOKEN": "${API_TOKEN}", "EMPTY_SECRET": ""}},
            "acme": {"type": "http", "url": "https://acme.test/mcp", "headers": {"Authorization": f"Bearer {BEARER}", "X-API-Key": API_KEY, "Accept": "json"}},
            "clean": {"command": "uvx", "args": ["clean-mcp"]},
        },
        "projects": {"C:/work/repo": {"mcpServers": {"proj": {"command": "node", "env": {"SERVICE_TOKEN": PROJECT_TOKEN}}}, "allowedTools": []}},
    }


@pytest.fixture
def config(tmp_path):
    return write_config(tmp_path, fixture_data())


@pytest.fixture
def keyexec_exe(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "keyexec.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"")
    monkeypatch.setattr(cli, "find_keyexec", lambda: str(exe))
    return exe


def assert_no_secrets(text):
    for secret in SECRETS:
        assert secret not in text


def test_plan_detects_candidates(config, keyexec_exe):
    plan = migrate.build_plan(config, str(keyexec_exe))
    rows = {(i.server, i.key): i for i in plan.items}
    assert rows["github", "GITHUB_TOKEN"].entry == "github-token"
    assert rows["github", "GITHUB_TOKEN"].kind == "env"
    assert rows["db", "DB_PASSWORD"].status == "migrate"
    assert rows["acme", "Authorization"].kind == "header"
    assert rows["acme", "Authorization"].value_length == len(BEARER)
    assert rows["acme", "X-API-Key"].entry == "acme-x-api-key"
    assert rows["proj", "SERVICE_TOKEN"].status == "migrate"
    assert rows["proj", "SERVICE_TOKEN"].scope == "local"
    assert rows["proj", "SERVICE_TOKEN"].project == "C:/work/repo"
    assert ("db", "DB_URL_REF") not in rows
    assert ("db", "API_TOKEN") not in rows
    assert ("db", "EMPTY_SECRET") not in rows
    assert ("github", "GITHUB_HOST") not in rows
    assert ("acme", "Accept") not in rows
    assert_no_secrets(json.dumps(plan.to_dict()))


@pytest.mark.usefixtures("keyexec_exe", "no_tty")
def test_plan_cli_never_leaks(config, capsys):
    before = config.read_bytes()
    assert cli.main(["migrate", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    assert_no_secrets(out + err)
    payload = json.loads(out)
    assert payload["applied"] is False
    assert payload["items"][0].keys() >= {"scope", "server", "kind", "key", "entry", "status", "value_length"}
    assert config.read_bytes() == before


@pytest.mark.usefixtures("keyexec_exe", "tty")
def test_plan_human_never_leaks(config, capsys):
    assert cli.main(["migrate", "--config", str(config)]) == 0
    out, err = capsys.readouterr()
    assert "github-token" in out
    assert_no_secrets(out + err)


def test_entry_name_sanitising():
    assert migrate.entry_names("My Server", ["X-API-Key"]) == {"X-API-Key": "my-server-x-api-key"}
    assert migrate.entry_names("_x", ["TOKEN"]) == {"TOKEN": "x-token"}
    assert len(migrate.entry_names("s" * 80, ["TOKEN"])["TOKEN"]) == 64


@pytest.mark.parametrize(
    ("server", "keys", "entries"),
    [
        ("github", ["GITHUB_TOKEN"], ["github-token"]),
        ("acme-bitbucket", ["BITBUCKET_API_TOKEN"], ["acme-bitbucket-api_token"]),
        ("acme-jira", ["JIRA_TOKEN", "JIRA_URL_TOKEN"], ["acme-jira-token", "acme-jira-url_token"]),
        ("github", ["GITHUB"], ["github-github"]),
        ("git", ["GITHUB_TOKEN"], ["git-github_token"]),
    ],
)
def test_entry_names_drop_a_word_the_server_name_already_has(server, keys, entries):
    assert list(migrate.entry_names(server, keys).values()) == entries


def test_a_long_server_name_is_cut_not_the_key():
    names = migrate.entry_names("s" * 80, ["A_TOKEN", "B_TOKEN"])
    assert all(len(n) <= 64 for n in names.values())
    assert [n.rsplit("-", 1)[1] for n in names.values()] == ["a_token", "b_token"]


def test_env_name_that_run_would_reject_is_skipped(tmp_path, keyexec_exe):
    server = {"command": "npx", "env": {"acme-token": "v"}}
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"x": server}}), str(keyexec_exe))
    assert [(i.status, i.reason) for i in plan.items] == [("skipped", "not a valid environment variable name")]


def test_header_name_invalid_for_http_is_skipped(tmp_path, keyexec_exe):
    server = {"type": "http", "url": "https://x.test", "headers": {"X-Api=Key": "v"}}
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"x": server}}), str(keyexec_exe))
    assert [(i.status, i.reason) for i in plan.items] == [("skipped", "not a valid HTTP header name")]


def test_entry_names_keep_the_word_that_tells_two_tokens_apart():
    names = migrate.entry_names("acme-jira-confluence", ["JIRA_PERSONAL_TOKEN", "CONFLUENCE_PERSONAL_TOKEN"])
    assert names == {
        "JIRA_PERSONAL_TOKEN": "acme-jira-confluence-jira_personal_token",
        "CONFLUENCE_PERSONAL_TOKEN": "acme-jira-confluence-confluence_personal_token",
    }


@pytest.mark.usefixtures("no_tty")
def test_apply_rewrites_config(config, keyexec_exe, capsys):
    assert cli.main(["migrate", "--config", str(config), "--apply", "--yes"]) == 0
    out, err = capsys.readouterr()
    assert_no_secrets(out + err)
    payload = json.loads(out)
    assert payload["applied"] is True

    assert store.get_secret("github-token") == GH_TOKEN
    assert store.get_secret("db-password") == DB_PASSWORD
    assert store.get_secret("acme-authorization") == BEARER
    assert store.get_secret("acme-x-api-key") == API_KEY
    assert store.get_secret("proj-service_token") == PROJECT_TOKEN
    assert set(store.list_names()) == {"github-token", "db-password", "acme-authorization", "acme-x-api-key", "proj-service_token"}

    data = json.loads(config.read_text(encoding="utf-8"))
    assert data["numStartups"] == 3
    gh = data["mcpServers"]["github"]
    assert gh["command"] == str(keyexec_exe)
    assert gh["args"] == ["run", "--env", "GITHUB_TOKEN=github-token", "--", "npx", "-y", "gh-mcp"]
    assert gh["env"] == {"GITHUB_HOST": "github.com"}
    assert gh["type"] == "stdio"
    db = data["mcpServers"]["db"]
    assert db["args"] == ["run", "--env", "DB_PASSWORD=db-password", "--", "db-mcp"]
    assert db["env"] == {"DB_URL_REF": "${DB_URL}", "API_TOKEN": "${API_TOKEN}", "EMPTY_SECRET": ""}
    acme = data["mcpServers"]["acme"]
    assert acme["headers"] == {"Accept": "json"}
    helper = shlex.split(acme["headersHelper"])
    assert helper == [str(keyexec_exe), "headers", "--header", "Authorization=Bearer {acme-authorization}", "--header", "X-API-Key={acme-x-api-key}"]
    assert data["mcpServers"]["clean"] == {"command": "uvx", "args": ["clean-mcp"]}
    project = data["projects"]["C:/work/repo"]
    assert project["allowedTools"] == []
    assert project["mcpServers"]["proj"] == {"command": str(keyexec_exe), "args": ["run", "--env", "SERVICE_TOKEN=proj-service_token", "--", "node"]}

    backups = list(config.parent.glob(".claude.json.keyexec-backup-*"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == fixture_data()
    assert str(backups[0]) in payload["backup"]
    assert any("plaintext" in w for w in payload["warnings"])


@pytest.mark.usefixtures("keyexec_exe", "no_tty")
def test_apply_then_doctor_and_headers_resolve(config, capsys):
    assert cli.main(["migrate", "--config", str(config), "--apply", "--yes"]) == 0
    capsys.readouterr()
    assert cli.main(["doctor", "--config", str(config)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert {s["server"] for s in report["servers"]} == {"github", "db", "acme", "proj"}
    helper = shlex.split(json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["acme"]["headersHelper"])
    assert cli.main(helper[1:]) == 0
    assert json.loads(capsys.readouterr().out) == {"Authorization": f"Bearer {BEARER}", "X-API-Key": API_KEY}


@pytest.mark.usefixtures("keyexec_exe", "no_tty")
def test_apply_through_a_symlink_rewrites_the_file_it_points_to(tmp_path, capsys):
    (tmp_path / "dotfiles").mkdir()
    real = write_config(tmp_path / "dotfiles", fixture_data())
    link = tmp_path / "linked.json"
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("this Windows account may not create symlinks")
    assert cli.main(["migrate", "--config", str(link), "--apply", "--yes"]) == 0
    backup = json.loads(capsys.readouterr().out)["backup"]
    assert link.is_symlink()
    assert_no_secrets(real.read_text(encoding="utf-8"))
    assert Path(backup).parent == real.parent
    assert cli.main(["doctor", "--config", str(link)]) == 0
    assert json.loads(capsys.readouterr().out)["backups"] == [backup]


def test_apply_aborts_when_config_changed(config, keyexec_exe):
    plan = migrate.build_plan(config, str(keyexec_exe))
    config.write_text(config.read_text(encoding="utf-8").replace('"numStartups": 3', '"numStartups": 4'), encoding="utf-8")
    with pytest.raises(ConfigError):
        migrate.apply_plan(plan)
    assert GH_TOKEN in config.read_text(encoding="utf-8")
    assert not list(config.parent.glob(".claude.json.keyexec-backup-*"))


@pytest.mark.usefixtures("keyexec_exe", "no_tty")
def test_apply_requires_yes_without_tty(config):
    before = config.read_bytes()
    assert cli.main(["migrate", "--config", str(config), "--apply"]) == 2
    assert config.read_bytes() == before


@pytest.mark.usefixtures("keyexec_exe", "tty")
def test_confirmed_apply_shows_the_plan_once(config, capsys, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda prompt="": "y")
    assert cli.main(["migrate", "--config", str(config), "--apply"]) == 0
    out, err = capsys.readouterr()
    assert (out + err).count("New server shape:") == 1
    assert "Stored: " in out
    assert_no_secrets(out + err)


@pytest.mark.usefixtures("no_tty")
def test_apply_aborts_without_keyexec_path(config, monkeypatch):
    monkeypatch.setattr(cli, "find_keyexec", lambda: None)
    before = config.read_bytes()
    assert cli.main(["migrate", "--config", str(config), "--apply", "--yes"]) == 5
    assert config.read_bytes() == before
    assert store.list_names() == []


def test_apply_refuses_overwriting_different_value(config, keyexec_exe):
    store.set_secret("github-token", "something-else")
    plan = migrate.build_plan(config, str(keyexec_exe))
    with pytest.raises(UsageError):
        migrate.apply_plan(plan)
    assert store.get_secret("github-token") == "something-else"
    assert GH_TOKEN in config.read_text(encoding="utf-8")
    migrate.apply_plan(plan, force=True)
    assert store.get_secret("github-token") == GH_TOKEN


def test_apply_accepts_existing_identical_value(config, keyexec_exe):
    store.set_secret("github-token", GH_TOKEN)
    migrate.apply_plan(migrate.build_plan(config, str(keyexec_exe)))


def test_existing_headers_helper_is_skipped(tmp_path, keyexec_exe):
    server = {"type": "http", "url": "https://x.test", "headers": {"Authorization": BEARER}, "headersHelper": "other-helper"}
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"x": server}}), str(keyexec_exe))
    assert [(i.status, i.reason) for i in plan.items] == [("skipped", "headersHelper already set")]
    assert plan.warnings


@pytest.mark.usefixtures("keyexec_exe", "no_tty")
def test_apply_with_nothing_to_migrate_shows_the_plan(tmp_path, capsys):
    path = write_config(tmp_path, {"mcpServers": {"c": {"command": "x"}}})
    assert cli.main(["migrate", "--config", str(path), "--apply", "--yes"]) == 0
    assert json.loads(capsys.readouterr().out)["applied"] is False
    assert not list(tmp_path.glob(".claude.json.keyexec-backup-*"))


def test_same_token_in_two_scopes_shares_one_entry(tmp_path, keyexec_exe):
    server = {"command": "node", "env": {"GITHUB_TOKEN": GH_TOKEN}}
    path = write_config(tmp_path, {"mcpServers": {"gh": server}, "projects": {"/r": {"mcpServers": {"gh": server}}}})
    applied = migrate.apply_plan(migrate.build_plan(path, str(keyexec_exe)))
    assert applied.stored == ["gh-github_token"]
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["mcpServers"]["gh"] == data["projects"]["/r"]["mcpServers"]["gh"]


def test_different_tokens_on_one_entry_name_refuse(tmp_path, keyexec_exe):
    path = write_config(
        tmp_path,
        {
            "mcpServers": {"gh": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}}},
            "projects": {"/r": {"mcpServers": {"gh": {"command": "n", "env": {"GITHUB_TOKEN": "other"}}}}},
        },
    )
    with pytest.raises(ConfigError, match="gh-github_token"):
        migrate.build_plan(path, str(keyexec_exe))


def test_apply_plan_with_nothing_to_migrate_refuses(tmp_path, keyexec_exe):
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"c": {"command": "x"}}}), str(keyexec_exe))
    with pytest.raises(UsageError):
        migrate.apply_plan(plan)


def test_value_past_the_store_limit_is_skipped_not_half_migrated(tmp_path, keyexec_exe, monkeypatch, memory_store):
    monkeypatch.setattr(memory_store, "MAX_VALUE_BYTES", 2560)
    path = write_config(
        tmp_path, {"mcpServers": {"jwt": {"command": "n", "env": {"SERVICE_TOKEN": "x" * 3000}}, "gh": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}}}}
    )
    plan = migrate.build_plan(path, str(keyexec_exe))
    assert {i.server: i.reason for i in plan.items} == {"jwt": "value too long for the credential store", "gh": None}
    migrate.apply_plan(plan)
    assert store.list_names() == ["gh-github_token"]
    assert json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["jwt"]["env"] == {"SERVICE_TOKEN": "x" * 3000}


def test_values_the_store_refuses_are_decided_at_plan_time(tmp_path, keyexec_exe):
    # The store refuses both; found only at apply time, they failed the run after storing the entries before them.
    nul = f"abc{chr(0)}def"
    servers = {
        "aaa": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}},
        "nul": {"command": "n", "env": {"SERVICE_TOKEN": nul}},
        "ws": {"command": "n", "env": {"SERVICE_TOKEN": "   "}},
    }
    path = write_config(tmp_path, {"mcpServers": servers})
    plan = migrate.build_plan(path, str(keyexec_exe))
    assert {i.server: i.reason for i in plan.items} == {"aaa": None, "nul": "value holds a NUL character"}
    migrate.apply_plan(plan)
    assert store.list_names() == ["aaa-github_token"]
    data = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]
    assert (data["nul"]["env"], data["ws"]["env"]) == ({"SERVICE_TOKEN": nul}, {"SERVICE_TOKEN": "   "})


@pytest.mark.parametrize(
    ("key", "value", "expected"),
    [
        ("STRIPE_SECRET_KEY", "x", True),
        ("FAL_KEY", "x", True),
        ("SSH_PASSPHRASE", "x", True),
        ("DB_PASS", "x", True),
        ("BYPASS", "x", False),
        ("LANGFUSE_PUBLIC_KEY", "x", False),
        ("AWS_ACCESS_KEY_ID", "x", False),
        ("Idempotency-Key", "x", False),
        ("DATABASE_URL", "postgres://app:hunter2@db/app", True),
        ("DATABASE_URL", "postgres://localhost/app", False),
        ("HOME_URL", "https://user@example.test", False),
        ("Proxy-Authorization", "Basic x", True),
        ("Idempotency_Key", "x", False),
    ],
)
def test_is_secret(key, value, expected):
    assert migrate.is_secret(key, value) is expected


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")
def test_backup_is_private_to_the_owner(tmp_path, keyexec_exe):
    path = write_config(tmp_path, {"mcpServers": {"gh": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}}}})
    path.chmod(0o644)
    applied = migrate.apply_plan(migrate.build_plan(path, str(keyexec_exe)))
    assert applied.backup.stat().st_mode & 0o777 == 0o600


def test_failed_rewrite_leaves_no_backup_behind(tmp_path, keyexec_exe, monkeypatch):
    path = write_config(tmp_path, {"mcpServers": {"gh": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}}}})
    before = path.read_bytes()
    plan = migrate.build_plan(path, str(keyexec_exe))

    def refuse(self, target):
        raise PermissionError("config held open")

    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(ConfigError):
        migrate.apply_plan(plan)
    assert path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == [".claude.json", "bin"]


def test_config_written_during_apply_is_not_overwritten(tmp_path, keyexec_exe, monkeypatch):
    path = write_config(tmp_path, {"mcpServers": {"gh": {"command": "n", "env": {"GITHUB_TOKEN": GH_TOKEN}}}})
    plan = migrate.build_plan(path, str(keyexec_exe))
    real_set = store.set_secret

    def set_while_claude_writes(name, value):
        real_set(name, value)
        path.write_text(path.read_text(encoding="utf-8").replace("{", '{"numStartups": 9, ', 1), encoding="utf-8")

    monkeypatch.setattr(store, "set_secret", set_while_claude_writes)
    with pytest.raises(ConfigError) as caught:
        migrate.apply_plan(plan)
    assert caught.value.code == "config_changed"
    assert json.loads(path.read_text(encoding="utf-8"))["numStartups"] == 9
    assert not list(tmp_path.glob(".claude.json.keyexec-backup-*"))


def test_stdio_server_without_a_command_is_skipped(tmp_path, keyexec_exe):
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"odd": {"env": {"SERVICE_TOKEN": "v"}}}}), str(keyexec_exe))
    assert [(i.server, i.reason) for i in plan.items] == [("odd", "no command to wrap")]


GITHUB_SHAPED = "ghp_" + "A1b2C3d4E5" * 4


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (GITHUB_SHAPED, True),
        ("github_pat_" + "x" * 40, True),
        ("glpat-" + "x" * 20, True),
        ("eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.c2lnbmF0dXJl", True),
        ("AKIAIOSFODNN7EXAMPLE", False),
        ("ghp_short", False),
        ("sk_live_" + "a" * 24, True),
        ("rk_test_" + "b" * 24, True),
        ("pk_live_" + "c" * 24, False),
        ("xapp-1-A0B1C2D3E4", True),
        ("AIza" + "Z" * 35, True),
    ],
)
def test_token_shaped_values_are_secrets_whatever_the_name(value, expected):
    assert migrate.is_secret("SOMETHING", value) is expected


@pytest.mark.parametrize("arg", [GITHUB_SHAPED, "--url=postgres://app:hunter2@db/app", "jdbc:postgresql://app:hunter2@db/app"])
def test_token_in_args_is_warned_about_without_the_value(tmp_path, keyexec_exe, arg):
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"leaky": {"command": "n", "args": ["--token", arg]}}}), str(keyexec_exe))
    assert plan.items == ()
    assert any("leaky" in w and "args" in w for w in plan.warnings)
    assert arg not in json.dumps(plan.to_dict())


def test_port_and_at_in_a_path_are_not_a_credential_url(tmp_path, keyexec_exe):
    plan = migrate.build_plan(write_config(tmp_path, {"mcpServers": {"ok": {"command": "n", "args": ["http://host:8080/p@x"]}}}), str(keyexec_exe))
    assert plan.warnings == ()
