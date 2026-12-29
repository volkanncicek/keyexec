import json
import os
import re
import shlex
import shutil
import tempfile
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from keyexec import store
from keyexec.config import JSONObject, Scope, ServerRef, Transport, digest, is_http, is_keyexec, iter_servers, read_config, transport_of
from keyexec.errors import ConfigError, ErrorCode, UsageError
from keyexec.inject import ENV_VAR_RE, HEADER_NAME_RE

# Scored against the MCP Registry's isSecret labels by scripts/measure_migrate.py; docs/design.md has the numbers and the alternatives that were refused.
SECRET_NAME_RE = re.compile(r"(token|secret|password|passwd|credentials?|key)$|(^|[_-])(pat|pass|pwd)$|passphrase$|^(proxy-)?authorization$", re.IGNORECASE)
NOT_SECRET_NAME_RE = re.compile(r"pub(lic)?[_-]?key$|(^|[_-])key[_-]?id$|^idempotency[_-]key$", re.IGNORECASE)
CREDENTIAL_URL_RE = re.compile(r"^[a-z][a-z0-9+.-]*://[^/\s:@]*:[^/\s@]+@", re.IGNORECASE)
# The same, found anywhere: an argument usually wraps the URL (`--url=postgres://u:p@h`, `jdbc:postgresql://u:p@h`).
CREDENTIAL_URL_IN_TEXT_RE = re.compile(r"(?<![a-z0-9+.-])[a-z][a-z0-9+.-]*://[^/\s:@]*:[^/\s@]+@", re.IGNORECASE)
# Formats the vendors document for their tokens, so a match is a secret whatever the variable is called. AWS's AKIA key id is left out: it identifies a key, it is not one.
TOKEN_VALUE_RE = re.compile(
    r"\b(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|glpat-[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9_-]{20,}|[sr]k_(live|test)_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|xapp-[A-Za-z0-9-]{10,}|AIza[A-Za-z0-9_-]{35}|eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+)"
)
AUTH_SCHEME_RE = re.compile(r"(Bearer|Basic|Token)\s+(\S+)", re.IGNORECASE)
# The helper runs through sh or cmd.exe and doctor re-splits it with shlex; these characters stay special inside double quotes in one of them, so they are refused, not quoted. A single backslash is literal in all three, which is what lets a Windows path through.
SHELL_UNSAFE_RE = re.compile(r'["$`!%]|\\\\')
PLACEHOLDER = "<keyexec>"
ORIGINAL_ARGS = "<original command and args>"


class Kind(StrEnum):
    ENV = "env"
    HEADER = "header"


class Status(StrEnum):
    MIGRATE = "migrate"
    SKIPPED = "skipped"


class SkipReason(StrEnum):
    HELPER_SET = "headersHelper already set"
    ALREADY_WRAPPED = "already wrapped by keyexec"
    NEEDS_QUOTING = "header name needs shell quoting"
    INVALID_HEADER = "not a valid HTTP header name"
    INVALID_ENV = "not a valid environment variable name"
    TOO_LONG = "value too long for the credential store"
    NO_COMMAND = "no command to wrap"
    NUL = "value holds a NUL character"


@dataclass(frozen=True, slots=True, kw_only=True)
class Item:
    scope: Scope
    project: str | None
    server: str
    kind: Kind
    key: str
    entry: str
    value_length: int
    reason: SkipReason | None = None
    template: str | None = None
    value: str = field(default="", repr=False)

    @property
    def status(self) -> Status:
        return Status.SKIPPED if self.reason else Status.MIGRATE

    def to_dict(self) -> JSONObject:
        data = asdict(self)
        del data["value"]
        return {**data, "status": self.status}


@dataclass(frozen=True, slots=True, kw_only=True)
class Preview:
    """A migrated server's new shape, holding no value and not the original args, which can carry secrets of their own."""

    scope: Scope
    project: str | None
    server: str
    kind: Kind
    transport: Transport
    launch: str
    kept_keys: tuple[str, ...]

    def to_dict(self) -> JSONObject:
        where = {"scope": self.scope, "project": self.project, "server": self.server}
        if self.kind is Kind.ENV:
            return {**where, "transport": self.transport, "launch": f"{self.launch} {ORIGINAL_ARGS}", "env_keys": list(self.kept_keys)}
        return {**where, "transport": self.transport, "headersHelper": self.launch, "header_keys": list(self.kept_keys)}


@dataclass(frozen=True, slots=True, kw_only=True)
class Plan:
    config: Path
    config_digest: str
    keyexec: str | None
    items: tuple[Item, ...]
    servers: tuple[Preview, ...]
    warnings: tuple[str, ...]

    def migrating(self) -> list[Item]:
        return [i for i in self.items if i.status is Status.MIGRATE]

    def to_dict(self) -> JSONObject:
        return {
            "ok": True,
            "config": str(self.config),
            "keyexec": self.keyexec,
            "applied": False,
            "items": [i.to_dict() for i in self.items],
            "servers": [s.to_dict() for s in self.servers],
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class Applied:
    plan: Plan
    backup: Path

    @property
    def stored(self) -> list[str]:
        return list(dict.fromkeys(i.entry for i in self.plan.migrating()))

    @property
    def warnings(self) -> list[str]:
        return [*self.plan.warnings, backup_warning(self.backup)]

    @property
    def next_steps(self) -> list[str]:
        return ["restart Claude Code", "run `keyexec doctor`", f"delete {self.backup}"]

    def to_dict(self) -> JSONObject:
        return {
            **self.plan.to_dict(),
            "applied": True,
            "backup": str(self.backup),
            "stored": self.stored,
            "warnings": self.warnings,
            "next_steps": self.next_steps,
        }


def backup_warning(backup: Path | str) -> str:
    return f"{backup} still holds plaintext tokens; delete it once Claude Code works with the migrated config"


def entry_names(server: str, keys: list[str]) -> dict[str, str]:
    # Env vars usually open with words the server name already has (`github` and `GITHUB_TOKEN`, `reddit-ads` and `REDDIT_ADS_TOKEN`), so they are dropped: `github-token`, `reddit-ads-token`.
    # Not when two keys of one server would then collide: `jira-confluence` keeps `jira_` and `confluence_`, which are what tell its two tokens apart.
    words = set(re.split(r"[^a-z0-9]+", server.lower()))

    def trimmed(key: str) -> str:
        key = key.lower()
        while (split := re.fullmatch(r"([a-z0-9]+)[_-](.+)", key)) and split[1] in words:
            key = split[2]
        return key

    def slug(name: str) -> str:
        prefix, key = (re.sub(r"[^a-z0-9._-]", "-", part.lower()) for part in (server, name))
        # A long server name is cut, never the key: cutting the key would give every key of that server the same entry.
        prefix = prefix[: max(0, 63 - len(key))].rstrip("._-")
        return f"{prefix}-{key}".lstrip("._-")[:64] if prefix else key.lstrip("._-")[:64]

    short = {key: trimmed(key) for key in keys}
    chosen = short if len(set(short.values())) == len(short) else {key: key.lower() for key in keys}
    return {key: slug(name) for key, name in chosen.items()}


def _candidates(server: JSONObject) -> tuple[Kind, dict[str, str]]:
    kind = Kind.HEADER if is_http(server) else Kind.ENV
    block = server.get("headers" if kind is Kind.HEADER else "env")
    if not isinstance(block, dict):
        return kind, {}
    # A `${VAR}` value names a variable set elsewhere, and whitespace alone is no token (the store refuses it), so neither has anything to move.
    return kind, {k: v for k, v in block.items() if isinstance(v, str) and v.strip() and "${" not in v and is_secret(k, v)}


def is_secret(key: str, value: str) -> bool:
    if CREDENTIAL_URL_RE.match(value) or TOKEN_VALUE_RE.search(value):
        return True
    return bool(SECRET_NAME_RE.search(key)) and not NOT_SECRET_NAME_RE.search(key)


def plaintext_keys(data: JSONObject) -> list[tuple[ServerRef, str]]:
    return [(ref, key) for ref in iter_servers(data) for key in _candidates(ref.server)[1]]


def _token_in_args(server: JSONObject) -> bool:
    args = server.get("args")
    return isinstance(args, list) and any(isinstance(a, str) and (TOKEN_VALUE_RE.search(a) or CREDENTIAL_URL_IN_TEXT_RE.search(a)) for a in args)


def _skip_reason(server: JSONObject, kind: Kind, key: str, secret: str) -> SkipReason | None:
    if not store.fits(secret):
        return SkipReason.TOO_LONG
    # The store refuses it, and refusing at apply time would fail the run after storing the entries before it.
    if chr(0) in secret:
        return SkipReason.NUL
    if kind is Kind.HEADER and "headersHelper" in server:
        return SkipReason.HELPER_SET
    if kind is Kind.ENV and not (isinstance(server.get("command"), str) and isinstance(server.get("args", []), list)):
        return SkipReason.NO_COMMAND
    if kind is Kind.ENV and is_keyexec(server.get("command")):
        return SkipReason.ALREADY_WRAPPED
    # `run` refuses such a name, so the migrated server would not start.
    if kind is Kind.ENV and not ENV_VAR_RE.fullmatch(key):
        return SkipReason.INVALID_ENV
    if kind is Kind.HEADER and SHELL_UNSAFE_RE.search(key):
        return SkipReason.NEEDS_QUOTING
    # `headers` would split `a=b` at its first `=` and send header `a`, so a key it cannot take is skipped here, not mangled at launch.
    if kind is Kind.HEADER and not HEADER_NAME_RE.fullmatch(key):
        return SkipReason.INVALID_HEADER
    return None


def _item(ref: ServerRef, kind: Kind, key: str, value: str, entry: str) -> Item:
    template, secret = None, value
    if kind is Kind.HEADER:
        scheme = AUTH_SCHEME_RE.fullmatch(value)
        template = f"{scheme[1]} {{{entry}}}" if scheme else f"{{{entry}}}"
        secret = scheme[2] if scheme else value
    return Item(
        scope=ref.scope,
        project=ref.project,
        server=ref.name,
        kind=kind,
        key=key,
        entry=entry,
        value_length=len(secret),
        reason=_skip_reason(ref.server, kind, key, secret),
        template=template,
        value=secret,
    )


def _rewrite(server: JSONObject, items: list[Item], keyexec: str) -> JSONObject:
    new = dict(server)
    keys = {i.key for i in items}
    if items[0].kind is Kind.ENV:
        mappings = [arg for i in items for arg in ("--env", f"{i.key}={i.entry}")]
        new["command"] = keyexec
        new["args"] = ["run", *mappings, "--", server["command"], *server.get("args", [])]
        block = "env"
    else:
        new["headersHelper"] = " ".join([f'"{keyexec}"', "headers", *(f'--header "{i.key}={i.template}"' for i in items)])
        block = "headers"
    remaining = {k: v for k, v in server[block].items() if k not in keys}
    if remaining:
        new[block] = remaining
    else:
        del new[block]
    return new


def _preview(ref: ServerRef, items: list[Item], keyexec: str) -> Preview:
    new = _rewrite(ref.server, items, keyexec)
    kind = items[0].kind
    if kind is Kind.ENV:
        args = new["args"]
        launch = shlex.join([new["command"], *args[: args.index("--") + 1]])
    else:
        launch = new["headersHelper"]
    kept = new.get("env" if kind is Kind.ENV else "headers", {})
    return Preview(
        scope=ref.scope, project=ref.project, server=ref.name, kind=kind, transport=transport_of(ref.server), launch=launch, kept_keys=tuple(sorted(kept))
    )


def _clashes(items: list[Item]) -> list[str]:
    # One entry may serve several servers when they carry the same token; only differing values would overwrite each other.
    values: defaultdict[str, set[str]] = defaultdict(set)
    for item in items:
        values[item.entry].add(item.value)
    return sorted(entry for entry, seen in values.items() if len(seen) > 1)


def build_plan(path: Path, keyexec: str | None) -> Plan:
    raw, data = read_config(path)
    # A symlinked config is rewritten where it points: replacing the link would leave the tokens in its target.
    path = path.resolve()
    items: list[Item] = []
    servers: list[Preview] = []
    warnings: list[str] = []
    if keyexec is None:
        warnings.append("keyexec executable not found on PATH; --apply will refuse until it is installed")
    elif SHELL_UNSAFE_RE.search(keyexec):
        raise ConfigError(f"keyexec path {keyexec!r} contains characters that cannot be quoted safely for Claude Code's shell")
    for ref in iter_servers(data):
        kind, candidates = _candidates(ref.server)
        names = entry_names(ref.name, list(candidates))
        server_items = [_item(ref, kind, key, value, names[key]) for key, value in candidates.items()]
        items.extend(server_items)
        warnings.extend(f"server {ref.name!r} {i.kind} {i.key!r} skipped: {i.reason}" for i in server_items if i.status is Status.SKIPPED)
        if _token_in_args(ref.server):
            warnings.append(f"server {ref.name!r} passes what looks like a token in its args; keyexec moves env and headers only, so move it to env by hand")
        if migrating := [i for i in server_items if i.status is Status.MIGRATE]:
            servers.append(_preview(ref, migrating, keyexec or PLACEHOLDER))
    if clashes := _clashes([i for i in items if i.status is Status.MIGRATE]):
        raise ConfigError(f"different secrets map to the same entry name: {', '.join(clashes)}")
    return Plan(config=path, config_digest=digest(raw), keyexec=keyexec, items=tuple(items), servers=tuple(servers), warnings=tuple(warnings))


def _unchanged(plan: Plan) -> bytes:
    raw, _ = read_config(plan.config)
    if digest(raw) != plan.config_digest:
        raise ConfigError(f"{plan.config} changed since the plan was made (Claude Code may have written it); run migrate again", ErrorCode.CONFIG_CHANGED)
    return raw


def _write_backup(path: Path, raw: bytes) -> Path:
    backup = path.with_name(f"{path.name}.keyexec-backup-{datetime.now().astimezone():%Y%m%dT%H%M%S}")
    try:
        # The backup holds every token in plaintext: owner-only on POSIX (a umask can only narrow 0600); Windows ignores the mode and applies the folder's ACL.
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
    except OSError as exc:
        raise ConfigError(f"could not write backup {backup}: {exc}") from exc
    return backup


def _replace_atomic(plan: Plan, text: str) -> None:
    path = plan.config
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        shutil.copymode(path, tmp)
        # Checked again as late as possible: Claude Code rewrites this file while it runs, and whatever it wrote since the plan would be lost.
        _unchanged(plan)
        Path(tmp).replace(path)
    except OSError as exc:
        raise ConfigError(f"could not write {path}: {exc}") from exc
    finally:
        Path(tmp).unlink(missing_ok=True)


def apply_plan(plan: Plan, force: bool = False) -> Applied:
    todo = plan.migrating()
    if not todo:
        raise UsageError("the plan has nothing to migrate", ErrorCode.NOTHING_TO_MIGRATE)
    if not plan.keyexec or not Path(plan.keyexec).is_file():
        raise ConfigError("cannot find the keyexec executable to point the servers at; install it with `uv tool install` first", ErrorCode.KEYEXEC_NOT_FOUND)
    conflicts = sorted({i.entry for i in todo if store.get_secret(i.entry) not in (None, i.value)})
    if conflicts and not force:
        raise UsageError(f"entries already hold a different value: {', '.join(conflicts)} (use --force to overwrite)", ErrorCode.ENTRY_EXISTS)
    raw = _unchanged(plan)
    for item in todo:
        store.set_secret(item.entry, item.value)

    data = json.loads(raw)
    by_server: defaultdict[tuple[Scope, str | None, str], list[Item]] = defaultdict(list)
    for item in todo:
        by_server[item.scope, item.project, item.server].append(item)
    for (scope, project, name), items in by_server.items():
        # The digest matched the plan, so this path holds the object iter_servers walked.
        block = data["mcpServers"] if scope is Scope.USER else data["projects"][project]["mcpServers"]
        block[name] = _rewrite(block[name], items, plan.keyexec)

    backup = _write_backup(plan.config, raw)
    try:
        _replace_atomic(plan, json.dumps(data, indent=2, ensure_ascii=False))
    except ConfigError:
        # The config is untouched, so the backup only duplicates it, plaintext tokens included: left behind, it would be a copy nobody was told about.
        backup.unlink(missing_ok=True)
        raise
    return Applied(plan=plan, backup=backup)
