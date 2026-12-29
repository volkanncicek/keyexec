# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [0.2.2] - 2026-12-29

### Security

- On macOS, keyexec loads the Security and CoreFoundation frameworks from their absolute paths, no longer from a folder of the same name in the current directory.
- `run -- VAR=value command` no longer repeats the value in its "command not found" error.

### Fixed

- `migrate` skips an environment variable whose name `run` does not take, such as one with a hyphen, instead of writing a server that cannot start.

## [0.2.1] - 2026-12-29

### Security

- On Windows, `run` and `migrate` look up a bare command name only in the absolute folders on `PATH`, no longer in the current directory. `run` also sets `NoDefaultCurrentDirectoryInExePath=1` for the command, so a `.cmd` shim does not start its interpreter from the current directory either.
- `migrate --apply` on a symlinked config rewrites the file the link points to and keeps the link. The backup is written beside that file, and `doctor` looks for it there.

## [0.2.0] - 2026-12-07

### Added

- `credential kubernetes <entry>` prints the entry as a `client.authentication.k8s.io/v1` `ExecCredential`, so a kubeconfig's `users[].user.exec` can take its token from the credential store instead of holding it in plaintext; kubectl, k9s and other client-go tools read it.
- `set --stdin` reads the value from a pipe, so a token kept in another store (`sops decrypt --extract ... |`, `bw get password ... |`) moves into keyexec without reaching the screen, the clipboard or the command line. It refuses a terminal and drops one trailing line ending and a leading UTF-8 BOM.

### Changed

- `set` reports the stored value's length (`"length"` in JSON) and warns when the value keeps a line break or another control character, so a producer that wrote its error or a whole item to stdout is noticed when the value is stored.
- `set` refuses a whitespace-only value or one holding NUL, which no environment variable or header can carry; `run`, `headers` and `credential` treat an entry holding only whitespace as missing, and `migrate` leaves such a value in place, skipping a NUL-holding one with its reason in the plan.

### Fixed

- A parse error no longer repeats the arguments it complains about: argparse quoted an invalid choice and listed unrecognized arguments verbatim, so a token pasted in the wrong place reached the terminal or an MCP log. Each one is now replaced by its length; keyexec's own command, option and format names stay readable, and `run` without `--` says where the command goes.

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

[0.2.2]: https://github.com/volkanncicek/keyexec/releases/tag/v0.2.2
[0.2.1]: https://github.com/volkanncicek/keyexec/releases/tag/v0.2.1
[0.2.0]: https://github.com/volkanncicek/keyexec/releases/tag/v0.2.0
[0.1.1]: https://github.com/volkanncicek/keyexec/releases/tag/v0.1.1
[0.1.0]: https://github.com/volkanncicek/keyexec/releases/tag/v0.1.0
