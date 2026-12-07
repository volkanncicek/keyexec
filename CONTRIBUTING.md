# Contributing

Thanks for looking. This is a one-person project, so the honest picture first: bug reports and small fixes are easy to say yes to, larger changes need a conversation before you spend an evening on them, and I review when I get a free evening rather than on any schedule. Nothing here is abandoned if it sits for a week.

For a clear bug fix, a typo, or anything obviously self-contained, just open a pull request. For a new feature or a change to how something behaves, open an issue first; `BACKLOG.md` lists what is already decided and what waits on a trigger.

## Getting set up

The project uses [uv](https://docs.astral.sh/uv/) and needs the Python version that `requires-python` in `pyproject.toml` names.

```shell
uv sync
uv run keyexec --help
```

Add dependencies with `uv add <package>` rather than editing pins by hand, so `uv.lock` stays in step.

## Running the checks

CI runs exactly these: the hooks once, on Ubuntu, and the type checks and tests on Ubuntu at every supported Python and on Windows and macOS at the oldest and the newest.

```shell
uv run prek run --all-files   # ruff, secrets, workflows, markdown
uv run ty check
uv run pyright
uv run pytest
```

`uv run prek install` once makes the first of them run on every commit.

The tests never touch your credential store or your `~/.claude.json`: an autouse fixture replaces `store.backend()` with an in-memory store before any test runs, and every config is a fixture written to a temp directory. `tests/test_os_store.py` is the one exception: it round-trips throwaway entries through the real Credential Manager or Keychain, and only on a GitHub Actions runner. Do not add another test that reaches the real store; a token in a test log is a leaked token.

## Four things that break quietly

Most mistakes here announce themselves: a test fails, or ruff, ty or pyright complains. These four may not.

- **`inject.run` writes nothing to stdout.** It is the MCP server's stdio stream. A stray print does not fail a test that does not look; it makes Claude Code report a server that never answered.
- **No secret value reaches any output.** Plans and results carry entry names and value lengths, never values, and never a server's original `args`. Values come from a TTY prompt, or from a pipe with `set --stdin`, never from argv.
- **The OS store is reached only through `store.backend()`.** That is the seam the test fixture replaces; code that reaches Credential Manager or the Keychain any other way would run against your real credentials under test.
- **`migrate --apply` re-checks the config hash right before writing.** Claude Code rewrites `~/.claude.json` while it runs; applying a stale plan would silently drop its changes.

`AGENTS.md` in the repository root states the same four for anyone working with an AI agent here.

## Opening a pull request

One change per pull request, and a description of what it does rather than which files it touches. Run the checks locally first. If the change is user-visible, add a line under `## [Unreleased]` in `CHANGELOG.md`.
