import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PureWindowsPath
from typing import Any

from keyexec.errors import ConfigError

# Any, because the shape is Claude Code's and changes without notice: a reader checks the type of each field it relies on instead of trusting a schema.
JSONObject = dict[str, Any]


class Scope(StrEnum):
    USER = "user"
    # Claude Code's name for servers kept per project directory inside ~/.claude.json; its "project" scope is a repo's .mcp.json, which keyexec does not read.
    LOCAL = "local"


class Transport(StrEnum):
    STDIO = "stdio"
    HTTP = "http"
    SSE = "sse"


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerRef:
    scope: Scope
    project: str | None
    name: str
    server: JSONObject


def default_config_path() -> Path:
    return Path.home() / ".claude.json"


def read_config(path: Path) -> tuple[bytes, JSONObject]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path} does not hold a JSON object")
    return raw, data


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def iter_servers(data: JSONObject) -> Iterator[ServerRef]:
    for name, server in _servers(data.get("mcpServers")):
        yield ServerRef(scope=Scope.USER, project=None, name=name, server=server)
    projects = data.get("projects")
    if isinstance(projects, dict):
        for project, settings in projects.items():
            if isinstance(settings, dict):
                for name, server in _servers(settings.get("mcpServers")):
                    yield ServerRef(scope=Scope.LOCAL, project=project, name=name, server=server)


def _servers(block: object) -> Iterator[tuple[str, JSONObject]]:
    if isinstance(block, dict):
        yield from ((name, server) for name, server in block.items() if isinstance(server, dict))


def is_keyexec(command: object) -> bool:
    # PureWindowsPath splits on both separators, so a config written on Windows is recognised on any OS; case is ignored as Windows and macOS ignore it.
    if not isinstance(command, str):
        return False
    path = PureWindowsPath(command)
    return path.stem.lower() == "keyexec" and path.suffix.lower() in {"", ".exe", ".cmd", ".bat"}


def transport_of(server: JSONObject) -> Transport:
    if not is_http(server):
        return Transport.STDIO
    return Transport.SSE if server.get("type") == "sse" else Transport.HTTP


def is_http(server: JSONObject) -> bool:
    return server.get("type") in ("http", "sse") or ("url" in server and "command" not in server)
