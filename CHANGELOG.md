# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [0.1.1] - 2026-11-30

No code changes; the release carries the corrected README to the PyPI page.

### Changed

- The README names exactly what Claude Code keeps in plaintext: the `env` and `headers` values of a server added with `claude mcp add`, not its plugin or OAuth secrets.
- The upgrade warning names every change that can delete and recreate a running tool environment on Windows: `uv tool install --force`, `--reinstall`, and a `uv tool install` that switches where keyexec comes from. `uv tool upgrade` remains the one to use while Claude Code runs.
- The Python badge reads `requires-python` instead of trove classifiers.

## [0.1.0] - 2026-11-30

First public release.

### Added

- `set`, `list` and `delete` manage entries in Windows Credential Manager or the macOS Keychain, called directly with no runtime dependencies; `set` reads the value only from a TTY prompt, and `list` never reads a value.
- `run` launches an MCP stdio server with entries injected as environment variables, refusing to launch when any entry is missing.
- `run` ties the server's lifetime to its own: a kill-on-close job object on Windows, so a killed keyexec leaves no orphaned server, and signal forwarding on macOS.
- `headers` prints HTTP headers as JSON for Claude Code's `headersHelper`.
- `doctor` checks that every keyexec reference in the Claude Code config resolves, without reading any value, and warns about tokens still in plaintext and about migrate backups not yet deleted.
- `--version`.
- `migrate` plans, and with `--apply` performs, the move of plaintext tokens from user- and local-scope servers in `~/.claude.json` into the credential store, with a hash check against concurrent writes, a backup other users cannot read, and an atomic rewrite. Secrets are found by name, with the rules scored against the MCP Registry's `isSecret` labels by `scripts/measure_migrate.py`, and by value for vendor token formats and URLs carrying a password.

[0.1.1]: https://github.com/volkanncicek/keyexec/releases/tag/v0.1.1
[0.1.0]: https://github.com/volkanncicek/keyexec/releases/tag/v0.1.0
