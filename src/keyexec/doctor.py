import shlex
from dataclasses import asdict, dataclass
from enum import StrEnum
from itertools import pairwise
from pathlib import Path

from keyexec import migrate, store
from keyexec.config import JSONObject, Scope, is_keyexec, iter_servers, read_config
from keyexec.errors import ConfigError, UsageError
from keyexec.inject import parse_env_mapping, parse_header_spec, template_entries


class Injection(StrEnum):
    RUN = "run"
    HEADERS = "headers"


@dataclass(frozen=True, slots=True, kw_only=True)
class EntryCheck:
    name: str
    resolves: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerCheck:
    scope: Scope
    project: str | None
    server: str
    kind: Injection
    entries: tuple[EntryCheck, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class Plaintext:
    scope: Scope
    project: str | None
    server: str
    key: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Report:
    config: Path
    servers: tuple[ServerCheck, ...]
    plaintext: tuple[Plaintext, ...]
    backups: tuple[str, ...]

    @property
    def missing(self) -> list[str]:
        return sorted({e.name for s in self.servers for e in s.entries if not e.resolves})

    @property
    def warnings(self) -> list[str]:
        found = [f"server {p.server!r} still holds {p.key!r} in plaintext; run `keyexec migrate`" for p in self.plaintext]
        return found + [f"{backup} still holds plaintext tokens; delete it once Claude Code works with the migrated config" for backup in self.backups]

    def to_dict(self) -> JSONObject:
        return {"ok": not self.missing, **asdict(self), "config": str(self.config), "missing": self.missing, "warnings": self.warnings}


def _values(tokens: list[str], flag: str) -> list[str]:
    # argparse takes both `--env X=y` and `--env=X=y` (and no abbreviation), so both must be read here or doctor passes a server that fails at launch.
    values = []
    for token, following in pairwise([*tokens, ""]):
        if token == flag:
            values.append(following)
        elif token.startswith(f"{flag}="):
            values.append(token[len(flag) + 1 :])
    return values


def run_entries(args: list[object]) -> list[str]:
    head = [arg for arg in (args[: args.index("--")] if "--" in args else args) if isinstance(arg, str)]
    if not head or head[0] != "run":
        return []
    return [parse_env_mapping(spec)[1] for spec in _values(head, "--env")]


def helper_entries(helper: str) -> list[str] | None:
    """None, not [], when the helper is not a keyexec invocation or cannot be split, so the caller can tell "not ours" from "ours with no entries"."""
    try:
        tokens = shlex.split(helper)
    except ValueError:
        return None
    if len(tokens) < 2 or not is_keyexec(tokens[0]) or tokens[1] != "headers":
        return None
    return [entry for spec in _values(tokens, "--header") for entry in template_entries(parse_header_spec(spec)[1])]


def _keyexec_use(server: JSONObject) -> tuple[Injection, list[str]] | None:
    args, helper = server.get("args"), server.get("headersHelper")
    if is_keyexec(server.get("command")) and isinstance(args, list):
        return Injection.RUN, run_entries(args)
    if isinstance(helper, str) and (entries := helper_entries(helper)) is not None:
        return Injection.HEADERS, entries
    return None


def diagnose(path: Path) -> Report:
    _, data = read_config(path)
    # Names, not values: existence is all doctor needs, and on macOS each value read can raise a Keychain prompt.
    stored = set(store.list_names())
    checks = []
    for ref in iter_servers(data):
        try:
            use = _keyexec_use(ref.server)
        except UsageError as exc:
            raise ConfigError(f"server {ref.name!r} has a malformed keyexec invocation: {exc.message}") from exc
        if use is None:
            continue
        kind, entries = use
        checks.append(
            ServerCheck(
                scope=ref.scope,
                project=ref.project,
                server=ref.name,
                kind=kind,
                entries=tuple(EntryCheck(name=e, resolves=e in stored) for e in entries),
            )
        )
    plaintext = tuple(Plaintext(scope=ref.scope, project=ref.project, server=ref.name, key=key) for ref, key in migrate.plaintext_keys(data))
    backups = tuple(sorted(str(p) for p in path.parent.glob(f"{path.name}.keyexec-backup-*")))
    return Report(config=path, servers=tuple(checks), plaintext=plaintext, backups=backups)
