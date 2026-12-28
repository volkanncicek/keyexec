import argparse
import getpass
import json
import os
import re
import sys
from collections.abc import Callable
from importlib import metadata
from pathlib import Path
from typing import Any, NoReturn

from keyexec import credential, doctor, inject, migrate, store
from keyexec.config import JSONObject, Scope, default_config_path
from keyexec.errors import ErrorCode, KeyexecError, MissingSecretError, UsageError
from keyexec.lookup import find_executable

EXIT_CODES = [
    (0, "success"),
    *sorted((error.exit_code, error.meaning) for error in KeyexecError.__subclasses__()),
    (inject.INTERRUPTED, "run: interrupted"),
]
EPILOG = "\n".join(
    [
        "exit codes:",
        *(f"  {code:<4} {meaning}" for code, meaning in EXIT_CODES),
        "  run otherwise returns the child's own exit code (128+N when signal N ended it).",
    ]
)

Result = tuple[JSONObject, str]


class Parser(argparse.ArgumentParser):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        # No abbreviations: doctor reads `--env` as written in the config, so `--en`, which argparse would accept, would launch a server doctor cannot check.
        super().__init__(*args, **kwargs, allow_abbrev=False)

    def error(self, message: str) -> NoReturn:
        raise UsageError(message)


def _vocabulary(parser: argparse.ArgumentParser) -> set[str]:
    words: set[str] = set()
    for action in parser._actions:
        words.update(action.option_strings)
        # dest and metavar label argparse's own messages ("argument format: ...").
        words.add(action.dest)
        if isinstance(action.metavar, str):
            words.add(action.metavar)
        if isinstance(action, argparse._SubParsersAction):
            for name, subparser in action.choices.items():
                words.add(name)
                words |= _vocabulary(subparser)
        elif action.choices:
            words.update(str(choice) for choice in action.choices)
    return words


def _redact(message: str, argv: list[str], vocabulary: set[str]) -> str:
    # argparse quotes a bad choice and lists unrecognized arguments verbatim, so a token pasted in the wrong place would reach kubectl's terminal or Claude Code's MCP log.
    # Only keyexec's own words stay readable, so "invalid choice ... (choose from 'kubernetes')" still says what to type; a token can start with "-", so looking like a flag is not enough.
    hidden: set[str] = set()
    for arg in argv:
        flag, sep, value = arg.partition("=")
        if arg not in vocabulary:
            hidden.add(value if sep and flag in vocabulary else arg)
    # The repr form too: argparse quotes a bad choice with %r, which doubles a backslash.
    lengths = {form: len(secret) for secret in hidden - {""} for form in (secret, repr(secret)[1:-1])}
    if not lengths:
        return message
    # One pass over one alternation, longest first, so a short argument never matches inside a placeholder already written.
    alternation = "|".join(map(re.escape, sorted(lengths, key=len, reverse=True)))
    return re.sub(rf"(?<![\w-])(?:{alternation})(?![\w-])", lambda match: f"<{lengths[match.group()]} chars>", message)


def stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def stdout_is_tty() -> bool:
    return sys.stdout.isatty()


def read_stdin() -> bytes:
    # Bytes, decoded as UTF-8 below: outside UTF-8 mode, text-mode stdin decodes a pipe with the locale's code page on Windows.
    return sys.stdin.buffer.read()


def find_keyexec() -> str | None:
    # absolute(), not resolve(): the PATH shim survives a `uv tool upgrade`, the symlink target inside the tool venv may not. On Windows argv[0] can lack `.exe`.
    for candidate in (find_executable("keyexec", os.environ.get("PATH")), sys.argv[0], f"{sys.argv[0]}.exe"):
        if candidate and Path(candidate).is_file() and Path(candidate).stem.lower() == "keyexec":
            return str(Path(candidate).absolute())
    return None


def build_parser() -> Parser:
    common = Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="force JSON output (the default when stdout is not a TTY)")
    config = Parser(add_help=False)
    config.add_argument("--config", type=Path, default=None, help="Claude Code config file (default: ~/.claude.json)")

    parser = Parser(
        prog="keyexec",
        description="Keep MCP server tokens in the OS credential store and inject them only into the server process.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"keyexec {metadata.version('keyexec')}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("set", parents=[common], help="store a secret, typed at a TTY prompt or piped in with --stdin")
    p.add_argument("name", metavar="entry")
    p.add_argument("--force", action="store_true", help="overwrite an existing entry")
    p.add_argument("--stdin", action="store_true", help="read the value from a pipe instead of a prompt; one trailing newline is dropped")

    sub.add_parser("list", parents=[common], help="list entry names; never values")

    p = sub.add_parser("delete", parents=[common], help="delete an entry")
    p.add_argument("name", metavar="entry")
    p.add_argument("--yes", action="store_true", help="skip the confirmation (required when stdin is not a TTY)")

    p = sub.add_parser(
        "run",
        help="run a command with secrets injected as environment variables",
        usage="keyexec run --env VAR=entry [--env ...] -- COMMAND [ARGS...]",
    )
    p.add_argument("--env", action="append", default=[], metavar="VAR=entry", help="inject entry as VAR; repeatable")

    p = sub.add_parser("headers", help="print HTTP headers as JSON for Claude Code's headersHelper")
    p.add_argument("--header", action="append", required=True, metavar="Name=template", help="{entry} is replaced; {{ and }} are literal braces; repeatable")

    p = sub.add_parser("credential", help="print an entry in a tool's credential-plugin format, such as kubectl's ExecCredential")
    p.add_argument("format", choices=sorted(credential.FORMATS))
    p.add_argument("name", metavar="entry")

    sub.add_parser("doctor", parents=[common, config], help="check every keyexec reference in the Claude Code config")

    p = sub.add_parser("migrate", parents=[common, config], help="move plaintext MCP tokens into the credential store (plan only unless --apply)")
    p.add_argument("--apply", action="store_true", help="store the secrets and rewrite the config")
    p.add_argument("--yes", action="store_true", help="skip the confirmation (required with --apply when stdin is not a TTY)")
    p.add_argument("--force", action="store_true", help="overwrite entries that already hold a different value")
    return parser


def _confirm(question: str, yes: bool) -> None:
    if yes:
        return
    if not stdin_is_tty():
        raise UsageError("confirmation needed: pass --yes when stdin is not a TTY", ErrorCode.CONFIRMATION_REQUIRED)
    print(f"{question} [y/N] ", end="", file=sys.stderr, flush=True)
    if _ask(input).strip().lower() not in ("y", "yes"):
        raise UsageError("aborted", ErrorCode.ABORTED)


def _ask(prompt: Callable[[str], str], text: str = "") -> str:
    try:
        return prompt(text)
    except (EOFError, KeyboardInterrupt):
        # Ctrl+C or Ctrl+D at a prompt is a refusal, not a crash; nothing has been written at that point.
        print(file=sys.stderr)
        raise UsageError("aborted", ErrorCode.ABORTED) from None


def _where(server: str, scope: Scope, project: str | None) -> str:
    return server if scope is Scope.USER else f"{server} (local to {project})"


def _piped_value() -> str:
    try:
        # utf-8-sig: Windows PowerShell 5.1 with a UTF-8 $OutputEncoding starts a pipe with a BOM, which would otherwise be stored as an invisible first character.
        value = read_stdin().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UsageError("the piped value is not UTF-8") from None
    # One line ending, which echo and PowerShell add to a string they pipe (sops --extract and bw print the value bare); anything else is part of the value.
    for ending in ("\r\n", "\n", "\r"):
        if value.endswith(ending):
            return value.removesuffix(ending)
    return value


def _prompted_value(name: str) -> str:
    value = store.validate_value(_ask(getpass.getpass, f"Value for {name}: "))
    if _ask(getpass.getpass, "Repeat to confirm: ") != value:
        raise UsageError("the two values did not match", ErrorCode.MISMATCH)
    return value


def cmd_set(args: argparse.Namespace) -> Result:
    store.validate_name(args.name)
    if args.stdin and stdin_is_tty():
        raise UsageError("--stdin reads a pipe; at a terminal, leave it out and type the value at the prompt", ErrorCode.STDIN_IS_A_TTY)
    if not args.stdin and not stdin_is_tty():
        raise UsageError("set prompts on a TTY; pass --stdin to read the value from a pipe. It never reads one from the command line", ErrorCode.NOT_A_TTY)
    if store.get_secret(args.name) is not None and not args.force:
        raise UsageError(f"entry {args.name!r} exists; pass --force to overwrite it", ErrorCode.ENTRY_EXISTS)
    value = _piped_value() if args.stdin else _prompted_value(args.name)
    store.set_secret(args.name, value)
    # The length and the warning are the only sign of what a pipe delivered, so a producer that printed its error or a whole JSON item to stdout is noticed here rather than at the next launch.
    payload: JSONObject = {"ok": True, "name": args.name, "length": len(value)}
    if store.has_control_character(value):
        payload["warnings"] = [
            "the value holds a line break or another control character: `credential` refuses it, and `run` and `headers` pass it on as it is"
        ]
    return payload, f"Stored {args.name} ({len(value)} characters)."


def cmd_list(args: argparse.Namespace) -> Result:
    names = store.list_names()
    return {"ok": True, "entries": names}, "\n".join(names) or "No entries."


def cmd_delete(args: argparse.Namespace) -> Result:
    store.validate_name(args.name)
    _confirm(f"Delete {args.name}?", args.yes)
    store.delete_secret(args.name)
    return {"ok": True, "name": args.name}, f"Deleted {args.name}."


def _doctor_text(report: doctor.Report) -> str:
    lines = [f"Config: {report.config}"]
    for s in report.servers:
        lines.append(f"{_where(s.server, s.scope, s.project)}  [{s.transport}]")
        lines.extend(f"  {'ok     ' if e.resolves else 'MISSING'}  {e.name}" for e in s.entries)
    if not report.servers:
        lines.append("No server uses keyexec.")
    if report.missing:
        lines.append(f"Missing entries: {store.missing_hint(report.missing)}")
    return "\n".join(lines)


def cmd_doctor(args: argparse.Namespace) -> Result:
    report = doctor.diagnose(args.config or default_config_path())
    return report.to_dict(), _doctor_text(report)


def _plan_text(plan: migrate.Plan) -> list[str]:
    lines = [f"Config:  {plan.config}", f"keyexec: {plan.keyexec or '(not found)'}", ""]
    for i in plan.items:
        target = f"-> {i.entry}" if i.status is migrate.Status.MIGRATE else f"({i.reason})"
        lines.append(f"  {i.status:<8} {_where(i.server, i.scope, i.project):<20} {i.kind:<6} {i.key} {target}  [{i.value_length} chars]")
    if not plan.items:
        lines.append("  No plaintext secrets found.")
    if plan.servers:
        lines.append("\nNew server shape:")
        for s in plan.servers:
            launch = f"{s.launch} {migrate.ORIGINAL_ARGS}" if s.kind is migrate.Kind.ENV else f"headersHelper={s.launch}"
            lines.append(f"  {_where(s.server, s.scope, s.project)}: {launch}  kept keys={list(s.kept_keys)}")
    return lines


def _applied_text(applied: migrate.Applied, plan_shown: bool) -> str:
    lines = [] if plan_shown else [*_plan_text(applied.plan), ""]
    lines += [f"Stored: {', '.join(applied.stored)}", f"Backup: {applied.backup}", "Next steps:"]
    lines.extend(f"  - {step}" for step in applied.next_steps)
    return "\n".join(lines)


def cmd_migrate(args: argparse.Namespace) -> Result:
    plan = migrate.build_plan(args.config or default_config_path(), find_keyexec())
    if not (args.apply and plan.migrating()):
        lines = _plan_text(plan)
        if plan.servers:
            lines.append("\nNothing changed. Re-run with --apply to store the secrets and rewrite the config.")
        return plan.to_dict(), "\n".join(lines)
    if not args.yes:
        print("\n".join(_plan_text(plan)), file=sys.stderr)
    _confirm("Store these secrets and rewrite the config?", args.yes)
    applied = migrate.apply_plan(plan, force=args.force)
    # The confirmation already showed the plan; repeat it only when --yes skipped that.
    return applied.to_dict(), _applied_text(applied, plan_shown=not args.yes)


COMMANDS: dict[str, Callable[[argparse.Namespace], Result]] = {
    "set": cmd_set,
    "list": cmd_list,
    "delete": cmd_delete,
    "doctor": cmd_doctor,
    "migrate": cmd_migrate,
}


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # Split by hand so the child's own flags never reach argparse, and decide JSON before parsing so a parse error is JSON too.
    head, tail = argv, None
    if "--" in argv:
        split = argv.index("--")
        head, tail = argv[:split], argv[split + 1 :]
    as_json = "--json" in head or not stdout_is_tty()
    try:
        parser = build_parser()
        # Collected before parsing: if argparse's internals ever change, the failure surfaces here rather than inside the handler, whose traceback would print the unredacted message.
        vocabulary = _vocabulary(parser)
        try:
            args = parser.parse_args(head)
        except UsageError as exc:
            message = _redact(exc.message, head, vocabulary)
            if message != exc.message:
                message += " (arguments other than keyexec's own words are shown by their length)"
            if head[:1] == ["run"] and exc.message.startswith("unrecognized arguments"):
                message += "; put the command after `--`: keyexec run --env VAR=entry -- COMMAND [ARGS...]"
            raise UsageError(message, exc.code) from None
        if args.command == "run":
            return inject.run(args.env, tail or [])
        if tail is not None:
            raise UsageError("`--` is only meaningful for run")
        if args.command == "headers":
            # Always JSON: Claude Code parses this output, and a TTY check would only matter to a human debugging it.
            print(json.dumps(inject.render_headers(args.header)))
            return 0
        if args.command == "credential":
            # Always JSON, like headers: the tool that runs it parses stdout.
            print(json.dumps(credential.render(args.format, args.name)))
            return 0
        payload, text = COMMANDS[args.command](args)
        if not as_json:
            for warning in payload.get("warnings", []):
                print(f"warning: {warning}", file=sys.stderr)
        print(json.dumps(payload, indent=2) if as_json else text)
        # doctor is the only command that reports ok: false, and only for a missing entry.
        return 0 if payload.get("ok", True) else MissingSecretError.exit_code
    except KeyexecError as exc:
        if as_json:
            print(json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message}}), file=sys.stderr)
        else:
            print(f"keyexec: {exc.message}", file=sys.stderr)
        return exc.exit_code
