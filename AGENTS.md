# keyexec

A CLI that keeps MCP server tokens in the OS credential store and injects them only when Claude Code launches the server. `docs/design.md` holds why each part is shaped as it is, the measurements behind it and what was refused; `BACKLOG.md` holds what is decided but not done, each later item with the trigger that would start it. **Read both before proposing work.**

## Non-negotiables

These four corrupt behaviour or leak a secret without failing loudly. `CONTRIBUTING.md` lists the same four.

1. **`inject.run` writes nothing to stdout.** The server's stdout is the MCP stdio stream and passes straight through; one stray line from keyexec breaks the protocol in a way Claude Code reports only as a server that never answered.
2. **No secret value reaches any output.** `migrate` plans and results carry entry names and value lengths only, `Item.value` is left out of `to_dict()` and `repr()`, and the original `args` of a server are never echoed, because they can carry secrets of their own. A value is read from a TTY prompt, or from a pipe only when `set --stdin` asks for one, never from argv. `run`, `headers` and `credential` are the only commands that hand a value on, and only to the process that asked for it.
3. **The OS store is reached only through `store.backend()`.** `wincred.py` and `keychain.py` are its two implementations, and the autouse fixture in `tests/conftest.py` replaces it with a memory store, which is what keeps every test away from real credentials. A second path to the OS store would bypass that fixture and could read or write a real token from a test; `tests/test_os_store.py` is the one deliberate exception and runs only on a GitHub Actions runner.
4. **`migrate --apply` re-hashes the config immediately before writing it.** Claude Code rewrites `~/.claude.json` continuously; a stale plan applied over a newer file would drop whatever it wrote. The write is a backup plus an atomic replace, never an in-place edit.

## Commands

```shell
uv run keyexec --help     # run from source
uv add <package>          # never hand-edit dependency pins
uv run prek run --all-files ; uv run ty check ; uv run pyright ; uv run pytest   # the CI checks
```

## Conventions

- The repository is public and entirely in English, including commits and comments.
- A functional core (modules of functions, frozen dataclasses for results, exceptions in `errors.py`) under a thin argparse shell; `cli.py` is the only module that prints or picks an exit code.
- Tests use the in-memory store from `tests/conftest.py` and fixture configs in a temp directory. Never run `keyexec run`, `keyexec headers`, `keyexec credential` or a direct `wincred` / `keychain` read against a real store, and never `migrate --apply` against a real `~/.claude.json`: each one puts a live token in a transcript or rewrites a config other sessions are using.
- Platform-specific behaviour is guarded by `sys.platform` so type checkers narrow it: `wincred.py` (Windows) and `keychain.py` (macOS) assert their platform at the top and are imported only by `store.backend()`; `winjob.py` is imported on every OS by `inject.py`, so it asserts inside each function instead, and a top-level assert there would break every command off Windows. A type check on one OS skips the other's module as unreachable, so a change to either must also pass `ty` and `pyright` on that OS (CI runs both).
