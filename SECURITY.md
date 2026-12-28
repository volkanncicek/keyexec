# Security

## Reporting a vulnerability

Report privately through GitHub: **[Security → Report a vulnerability](https://github.com/volkanncicek/keyexec/security/advisories/new)**. Please do not open a public issue for a security problem.

This is a small single-maintainer project. Expect an acknowledgement within a week, and a fix released as a new version on PyPI once the problem is confirmed. The advisory is published with the fix; if no fix has shipped 90 days after your report, you are free to disclose it yourself.

## What the tool touches

The threat model, including what keyexec does **not** protect against, is in the README's Security model section. This is the list of what it reads, writes and runs.

- **The OS credential store.** One item per entry in Windows Credential Manager or the login Keychain, laid out as the README's Platform notes describe. `list` reads entry names only, never values.
- **`~/.claude.json`, or the file given with `--config`.** `doctor` and `migrate` read it. Only `migrate --apply` writes it, after re-checking its hash, through a temp file and an atomic replace, and only after writing a backup beside it whose permissions `docs/cli.md` gives per OS. **That backup holds the plaintext tokens** until you delete it; if the rewrite fails, keyexec removes it again, since the config was left untouched.
- **Error messages.** They never repeat an argument that fails validation, so a token pasted where an entry name belongs does not reach Claude Code's MCP logs or kubectl's terminal through keyexec's stderr. A missing entry is named, and a token that happens to be a valid entry name is the one exception (`docs/design.md` says why).
- **The command you give `run`.** It is resolved through `PATH` and started with the parent environment plus the injected variables. On Windows a bare name is looked up only in the absolute folders on `PATH`, never in the current directory, and the command gets `NoDefaultCurrentDirectoryInExePath=1` so that `cmd.exe` shims follow the same rule; keyexec also first joins a kill-on-close job object (`winjob.py`) so the command and its descendants end when keyexec does.
- **Nothing on the network.** keyexec makes no network requests of its own.

## Scope

Anything that makes keyexec print, log or write a secret value; read a value from somewhere other than the credential store, a TTY prompt or the pipe `set --stdin` reads; write the config without the hash check and backup; or inject a value into a process other than the one named after `--` is in scope. The OS credential store's own access model, and what an MCP server does with a token once it has it, are not.
