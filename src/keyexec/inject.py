import os
import re
import signal
import string
import subprocess
import sys

from keyexec import store, winjob
from keyexec.errors import CommandNotFoundError, MissingSecretError, UsageError
from keyexec.lookup import find_executable

ENV_VAR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
HEADER_NAME_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")


def parse_env_mapping(spec: str) -> tuple[str, str]:
    var, sep, name = spec.partition("=")
    if not sep or not ENV_VAR_RE.fullmatch(var):
        raise UsageError(f"--env expects VAR=entry, an entry name rather than the secret itself; got {len(spec)} characters that do not match")
    return var, store.validate_name(name)


def parse_header_spec(spec: str) -> tuple[str, str]:
    name, sep, template = spec.partition("=")
    if not sep or not HEADER_NAME_RE.fullmatch(name):
        raise UsageError(f"--header expects Name=template; got {len(spec)} characters that do not match")
    template_entries(template)
    return name, template


def _template_parts(template: str) -> list[tuple[str, str | None]]:
    try:
        parsed = list(string.Formatter().parse(template))
    except ValueError as exc:
        raise UsageError(f"malformed header template: {exc}") from exc
    parts = []
    for literal, field, spec, conversion in parsed:
        if field is not None and (spec or conversion):
            raise UsageError("malformed header template: placeholders take an entry name only")
        parts.append((literal, None if field is None else store.validate_name(field)))
    return parts


def template_entries(template: str) -> list[str]:
    return [field for _, field in _template_parts(template) if field is not None]


def render_template(template: str, values: dict[str, str]) -> str:
    return "".join(literal + (values[field] if field is not None else "") for literal, field in _template_parts(template))


def _resolve_or_fail(names: list[str]) -> dict[str, str]:
    found, missing = store.resolve(names)
    if missing:
        raise MissingSecretError(f"missing entries: {store.missing_hint(missing)}")
    return found


def render_headers(specs: list[str]) -> dict[str, str]:
    parsed = [parse_header_spec(spec) for spec in specs]
    values = _resolve_or_fail([name for _, template in parsed for name in template_entries(template)])
    return {name: render_template(template, values) for name, template in parsed}


def build_env(mappings: list[str]) -> dict[str, str]:
    parsed = [parse_env_mapping(spec) for spec in mappings]
    values = _resolve_or_fail([name for _, name in parsed])
    return {**os.environ, **{var: values[name] for var, name in parsed}}


# 128 + SIGINT, what a POSIX shell reports for Ctrl+C, so both platforms return the same code.
INTERRUPTED = 130


def run(mappings: list[str], command: list[str]) -> int:
    if not command:
        raise UsageError("run needs `-- COMMAND [ARGS...]` after the --env mappings")
    env = build_env(mappings)
    # A bare name like `npx` is a .cmd shim on Windows, which CreateProcess will not find without the extension.
    executable = find_executable(command[0], env.get("PATH"))
    if executable is None and "=" in command[0]:
        # `VAR=token npx`, as a shell takes it: echoing it would put the token in the MCP log.
        raise CommandNotFoundError("command not found: it starts with an assignment; store the value with `keyexec set` and pass it with --env VAR=entry")
    if executable is None:
        raise CommandNotFoundError(f"command not found: {command[0]}")
    argv = [executable, *command[1:]]
    if sys.platform == "win32":
        # A .cmd shim starts its interpreter by bare name (`node`), and cmd.exe would take that from the current directory first.
        env.setdefault("NoDefaultCurrentDirectoryInExePath", "1")
        winjob.bind_descendants_to_this_process()
        child = subprocess.Popen(argv, env=env)
        try:
            return child.wait()
        except KeyboardInterrupt:
            child.terminate()
            child.wait()
            return INTERRUPTED
    return _run_forwarding_signals(argv, env)


def _run_forwarding_signals(argv: list[str], env: dict[str, str]) -> int:
    # The parent of an MCP server stops it with SIGTERM, and POSIX has no parent-death signal: forwarding is what lets the server shut down instead of being orphaned.
    # The handlers go in before the spawn, so a signal arriving during it is held and delivered rather than killing keyexec with the child already running.
    assert sys.platform != "win32"
    child: subprocess.Popen[bytes] | None = None
    held: list[int] = []

    def forward(signum: int, _frame: object) -> None:
        if child is None:
            held.append(signum)
        else:
            child.send_signal(signum)

    previous = {sig: signal.signal(sig, forward) for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        child = subprocess.Popen(argv, env=env)
        for signum in held:
            child.send_signal(signum)
        code = child.wait()
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 128 - code if code < 0 else code
