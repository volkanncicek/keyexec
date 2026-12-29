# CLI reference

The machine contract behind the commands in the README: output formats, exit codes, and exactly what `migrate` does. The reasons for each choice are in `design.md`.

## Commands

| Command | What it does |
| --- | --- |
| `keyexec set <entry> [--force] [--stdin]` | Prompt for a value on the TTY and store it. With `--stdin`, read it from a pipe instead (refused when stdin is a terminal), dropping one trailing line ending (LF, CRLF or CR) and a leading UTF-8 BOM; without it, refused when stdin is not a TTY. A value is never read from argv. An empty, whitespace-only or NUL-holding value is refused. Reports the stored value's length, and warns when it keeps a line break or another control character. |
| `keyexec list` | Entry names, read from the OS store without reading any value. |
| `keyexec delete <entry> [--yes]` | Remove an entry. `--yes` is required when stdin is not a TTY. |
| `keyexec run --env VAR=entry [...] -- CMD [ARGS...]` | Resolve every mapping (any missing: exit 3, nothing launched), then run `CMD` with the parent environment plus the injected variables, stdio inherited. Writes nothing to stdout itself and returns the child's exit code. |
| `keyexec headers --header 'Name=template' [...]` | For `headersHelper`: prints one JSON object of headers. `{entry}` is replaced by the entry's value; `{{` and `}}` are literal braces. Always JSON. |
| `keyexec credential <format> <entry>` | Print the entry in a tool's credential-plugin format, always JSON, nothing on stdout when it fails. `kubernetes` is a `client.authentication.k8s.io/v1` `ExecCredential` with the value as `status.token` and no expiry; a value holding a line break or another control character (tab excepted) is refused. |
| `keyexec doctor [--config PATH]` | Check that every entry a keyexec server refers to exists, without reading any value, so an entry holding only whitespace (which 0.1 could store) passes here and is missing to `run`; warn about tokens still in plaintext and about migrate backups not yet deleted. |
| `keyexec migrate [--config PATH] [--apply] [--yes] [--force]` | Move plaintext secrets out of the config. Plan only unless `--apply`. |
| `keyexec --version` | The installed version. |

Entry names match `^[a-z0-9][a-z0-9._-]{0,63}$`. Flags must be written in full (`--env`, not `--en`), because `doctor` reads them as written. Error messages never repeat an argument that fails validation, so a token pasted where an entry name belongs does not reach Claude Code's MCP log; a missing entry is named.

## Output and exit codes

Output is JSON when stdout is not a TTY or `--json` is given, human text otherwise. Data goes to stdout, diagnostics to stderr. In JSON mode an error is `{"ok": false, "error": {"code": "...", "message": "..."}}` on stderr, where `code` is one of the values of `ErrorCode` in `src/keyexec/errors.py`.

| Code | Meaning |
| --- | --- |
| 0 | success |
| 1 | `run` on Windows: the child could not be bound to keyexec's lifetime (job object), so nothing was launched |
| 2 | usage error, or a needed confirmation, `--yes` or `--force` was missing |
| 3 | a referenced entry is missing from the credential store (`doctor` still prints its report) |
| 4 | the credential store failed (locked, unavailable, or not Windows or macOS) |
| 5 | the Claude Code config could not be read, parsed or safely written, or changed during `migrate` |
| 127 | `run`: command not found |
| 130 | `run`: interrupted |
| other | `run`: the child's own exit code (128+N when signal N ended it) |

`keyexec --help` prints the same table; `tests/test_exit_codes.py` fails when the two differ.

## doctor

### JSON report

```text
{
  "ok": true | false,
  "config": "<path>",
  "servers": [{
    "scope": "user" | "local",
    "project": "<path>" | null,
    "server": "<name>",
    "transport": "stdio" | "http" | "sse",
    "entries": [{"name": "<entry>", "resolves": true | false}]
  }],
  "plaintext": [{"scope": "...", "project": ..., "server": "<name>", "key": "<env var or header name>"}],
  "backups": ["<path>"],
  "missing": ["<entry>"],
  "warnings": ["<text>"]
}
```

`ok` is `false` exactly when `missing` is not empty, and the exit code is then 3. `servers` lists only servers that start through keyexec.

## migrate

**What counts as a secret.** An `env` key or header name ending in a secret word (`TOKEN`, `SECRET`, `PASSWORD`, `KEY`, `PASS`, `PASSPHRASE`, `CREDENTIALS`, `PAT`, or `Authorization` and `Proxy-Authorization` themselves), except public keys and key ids; and any value in a format a vendor documents for its tokens (`ghp_`, `github_pat_`, `glpat-`, `sk-`, Stripe `sk_live_`/`rk_live_`, Slack `xox?-` and `xapp-`, Google `AIza`, a JWT) or a URL with a password in it, whatever the variable is called. Empty and whitespace-only values and `${...}` references are skipped. A token-shaped value in a server's `args` is not moved, but the plan warns about it. The rules are `SECRET_NAME_RE`, `NOT_SECRET_NAME_RE`, `TOKEN_VALUE_RE` and `CREDENTIAL_URL_RE` in `src/keyexec/migrate.py`; `uv run python scripts/measure_migrate.py <cache-dir>` scores them against the MCP Registry.

**Where it looks.** User scope (`mcpServers`) and local scope (`projects.<path>.mcpServers`) in `~/.claude.json`. A repo's `.mcp.json` is not read.

**Entry names.** `<server>-<key>`, lowercased, other characters replaced with `-`, at most 64 characters, cutting the server part rather than the key. Leading words of the key that the server name already has are dropped (`github` with `GITHUB_TOKEN` gives `github-token`), unless two keys of one server would then share a name (`jira-confluence` keeps `jira_personal_token` and `confluence_personal_token`). The same token under the same server name in several scopes shares one entry; the same name with different values is refused. A header of the form `Bearer|Basic|Token <value>` keeps its scheme in the template and stores only the value.

**Skipped, with the reason in the plan:** a header on a server that already has a `headersHelper`; an env value on a server already wrapped by keyexec; a stdio server with no `command`; a header name that would need shell quoting or is not a valid HTTP header name; an environment variable name that `run` does not take, such as one with a hyphen; a value longer than the store holds (the README's Platform notes give the limit); a value holding NUL, which the store refuses.

**`--apply`** asks for confirmation on a TTY and needs `--yes` otherwise. It aborts before any write if the installed `keyexec` cannot be found, if an entry already holds a different value (unless `--force`), or if the config changed since the plan was made. It then stores the values, writes a backup `<config>.keyexec-backup-<timestamp>` (mode 0600 on macOS; on Windows it takes the profile folder's ACL, which keeps out other ordinary users but not administrators or SYSTEM), writes the new config to a temp file, checks the config's hash again and replaces it atomically. A write by Claude Code in the instant between that last check and the replace would be lost; anything earlier aborts the run. If the replace fails, the config is untouched and the backup is removed.

### JSON plan

```text
{
  "ok": true,
  "config": "<path>",
  "keyexec": "<absolute path>" | null,
  "applied": false,
  "items": [{
    "scope": "user" | "local",
    "project": "<path>" | null,
    "server": "<name>",
    "kind": "env" | "header",
    "key": "<env var or header name>",
    "entry": "<proposed entry name>",
    "value_length": <int>,
    "status": "migrate" | "skipped",
    "reason": null | "headersHelper already set" | "already wrapped by keyexec" | "no command to wrap" | "header name needs shell quoting" | "not a valid HTTP header name" | "not a valid environment variable name" | "value too long for the credential store" | "value holds a NUL character",
    "template": null | "<header template>"
  }],
  "servers": [
    {"scope": "...", "project": ..., "server": "<name>", "transport": "stdio", "launch": "<keyexec> run --env VAR=entry -- <original command and args>", "env_keys": ["<kept key>"]},
    {"scope": "...", "project": ..., "server": "<name>", "transport": "http" | "sse", "headersHelper": "<command string>", "header_keys": ["<kept header>"]}
  ],
  "warnings": ["<text>"]
}
```

After `--apply`, `applied` is `true` and the object adds `backup` (path), `stored` (entry names) and `next_steps` (strings). No value, and no original argument list, ever appears in the output.
