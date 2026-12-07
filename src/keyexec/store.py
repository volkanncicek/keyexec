import re
import sys
from functools import cache
from typing import Protocol

from keyexec.errors import ErrorCode, MissingSecretError, StoreError, UsageError

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class Backend(Protocol):
    MAX_VALUE_BYTES: int | None

    def get(self, name: str) -> str | None: ...
    def put(self, name: str, value: str) -> None: ...
    def delete(self, name: str) -> bool: ...
    def names(self) -> list[str]: ...


@cache
def backend() -> Backend:
    if sys.platform == "win32":
        from keyexec import wincred

        return wincred
    if sys.platform == "darwin":
        from keyexec import keychain

        return keychain
    raise StoreError(f"no supported credential store on {sys.platform}: keyexec uses Windows Credential Manager or the macOS Keychain")


def validate_name(name: str) -> str:
    if not NAME_RE.fullmatch(name):
        # The name is not echoed: a token pasted where an entry name belongs would otherwise land in the MCP server's log.
        raise UsageError(f"invalid entry name ({len(name)} characters): entry names match {NAME_RE.pattern}", ErrorCode.INVALID_NAME)
    return name


def fits(value: str) -> bool:
    limit = backend().MAX_VALUE_BYTES
    return limit is None or len(value.encode("utf-8")) <= limit


def validate_value(value: str) -> str:
    # Whitespace alone is as empty as nothing: an HTTP client trims it to no token at all.
    if not value.strip():
        raise UsageError("refusing to store an empty value", ErrorCode.EMPTY_VALUE)
    if "\x00" in value:
        # No environment variable or header can carry it: run would fail at launch with a traceback rather than an error.
        raise UsageError("the value holds a NUL character, which no environment variable or header can carry", ErrorCode.CONTROL_CHARACTER)
    if not fits(value):
        raise UsageError(
            f"the value is {len(value.encode('utf-8'))} bytes; the credential store holds at most {backend().MAX_VALUE_BYTES}", ErrorCode.VALUE_TOO_LONG
        )
    return value


def has_control_character(value: str) -> bool:
    # The set Go's HTTP client refuses in a header value: every C0 control but tab, and DEL.
    return any((char < " " and char != "\t") or char == "\x7f" for char in value)


def get_secret(name: str) -> str | None:
    return backend().get(validate_name(name))


def list_names() -> list[str]:
    return backend().names()


def set_secret(name: str, value: str) -> None:
    backend().put(validate_name(name), validate_value(value))


def delete_secret(name: str) -> None:
    if not backend().delete(validate_name(name)):
        raise MissingSecretError(f"no entry named {name!r}")


def resolve(names: list[str]) -> tuple[dict[str, str], list[str]]:
    """Every name is looked up before any is used, so a caller refuses as a whole rather than start a server with half its secrets; an empty or whitespace-only value counts as missing."""
    found: dict[str, str] = {}
    missing: list[str] = []
    for name in dict.fromkeys(names):
        value = get_secret(name)
        if value and value.strip():
            found[name] = value
        else:
            missing.append(name)
    return found, missing


def missing_hint(names: list[str]) -> str:
    return f"{', '.join(names)} (store them with `keyexec set <entry>`)"
