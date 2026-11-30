# Design

Why keyexec is shaped the way it is: each section gives a decision and the evidence for it, and the last lists what was weighed and refused, so the next person refutes the reason instead of asking again. What the tool does is in `README.md` and `cli.md`; the four rules that break quietly are in `AGENTS.md`.

## Shape of the code

A functional core under a thin argparse shell, so every module except `cli.py` can be driven by a test, or by a future MCP or TUI shell, without capturing output. The CLI is a contract for agents as much as for people: JSON when stdout is not a TTY, one error envelope, an exit code per failure class, no prompt without a TTY. Commands that change state plan first and apply second, because the gap between the two runs is the only review point a user gets.

## The credential store

**The OS APIs directly, not keyring.** The first version used keyring and was dropped for three measured reasons:

- keyring cannot list a backend's entries ([jaraco/keyring#759](https://github.com/jaraco/keyring/issues/759)), which forced an index entry of keyexec's own, and that index could lose a name to two concurrent writes.
- Its Windows backend keeps one credential per service and moves the previous one to `<user>@<service>` on every write, leaving stale copies behind ([jaraco/keyring#545](https://github.com/jaraco/keyring/issues/545), open since 2021). `cmdkey /list` showed two copies of the index on a real machine; a rotated token would have left the old one in the store.
- Its macOS backend updates by deleting and re-adding the item, which resets the item's access list and with it any "Always Allow". `SecItemUpdate` changes the item in place.

Listing by target prefix with `CredEnumerate`, and by service with `SecItemCopyMatching` returning attributes only, is the pattern keytar shipped to VS Code for years. Targets persist with `CRED_PERSIST_LOCAL_MACHINE` because the enterprise default roams a token with the domain profile. Values are UTF-8 because keyring's UTF-16 halved the characters an entry can hold.

**Long values are refused, not split.** Splitting across credentials works only if the write is all-or-nothing, and Claude Code's own split store loses the login when one piece fails to write ([anthropics/claude-code#103633](https://github.com/anthropics/claude-code/issues/103633)). `BACKLOG.md` holds the item with its trigger.

**One door to the store.** Everything goes through `store.backend()`, so one autouse fixture keeps the whole suite away from real credentials. `tests/test_os_store.py` is the exception that proves the real path, and it runs only where `GITHUB_ACTIONS` is set.

## Running a server: `run`

Every mapping is resolved before anything starts, so a misconfigured server fails with the list of missing names instead of starting without its token.

**The child must die with keyexec.** However Claude Code stops a stdio server, it can reach only the process it started, which is keyexec. Windows has no parent-death signal, so keyexec joins a kill-on-close job object before spawning: descendants inherit it, so not even `npx`'s `node` can escape, and the OS closing the handle at exit ends them all. A control run showed the difference: without the job a hard-killed parent left its child running. On POSIX keyexec forwards signals instead, with the handlers installed before the spawn, because a signal arriving during it would otherwise kill keyexec with the server already running.

**No error message repeats an argument.** The likeliest mistake is pasting a token where an entry name belongs, and under `run` or `headers` an error goes to the server's stderr, which Claude Code keeps in its MCP logs.

## Migrating a config: `migrate`

**Detection is measured, not guessed.** The MCP Registry flags each environment variable and header its servers declare with `isSecret`, which makes it a labelled dataset; `scripts/measure_migrate.py` scores the live rules against it. On 2026-11-27, over 75,949 servers, the original name list found 84.2% of the secret env vars at 97.4% precision; adding names ending in `KEY`, `PASS`, `PWD` or `PASSPHRASE`, minus public keys and key ids, raised that to 91.7% at 97.1%, and headers from 94.1% to 95.4%. Most of the remaining "false positives" are real secrets their publishers left unflagged, since the registry never sends `isSecret: false`. The value rules (vendor token formats, URLs carrying a password) match only what is a secret by definition; the token formats are the ones passkey-mcp uses, minus AWS's `AKIA`, which marks a key id rather than a key.

**Entry names drop what the server name already says.** Env vars usually repeat their server (`github`, `GITHUB_TOKEN`). The rule is decided per server, because the two simpler versions each broke on a real config: trimming only the server's last word turned one of `jira-confluence`'s two tokens into a bare `personal_token`, and trimming only the key's first word left `reddit-ads-ads_access_token`. On the same registry data the rule shortens 47% of 13,816 names; about 1% still repeat a server word, either the word that tells two keys of one server apart or a generic word such as `mcp` inside the key.

**The apply sequence** checks the config's hash twice, before storing anything and again immediately before the atomic replace, because Claude Code rewrites the file while it runs and a plan applied over a newer file would drop what it wrote. The backup is written owner-only because it holds every token in plaintext, and it is removed again if the replace fails, because a plaintext copy nobody was told about is worse than none.

## Checking a config: `doctor`

`doctor` compares references with the store's list of names instead of reading values, because on macOS each value read can raise a Keychain prompt. It also warns about what keyexec cannot see at launch: tokens added in plaintext after a migration, and backups not yet deleted. It reads both flag forms argparse accepts, because reading only `--env X=y` once let a server with a missing entry pass.

## Rejected

- **Keeping keyring**, for the three reasons above. Would be refuted by a keyring release that lists entries and writes one credential per entry on Windows.
- **A file store on Linux.** Where no OS credential store is unlocked, as on most headless Linux machines, keyexec refuses to run rather than keep tokens in a file of its own, which would bring back the problem it removes. Supporting the Secret Service where one is unlocked is in `BACKLOG.md`. Would be refuted by a file store whose key does not sit beside it on the same disk.
- **Name rules for DB URLs and DSNs.** About 73% of their extra matches were secrets: most `DATABASE_URL`s are credential-free local addresses, and the credential-URL value rule catches the ones that matter. Cookie and session names (about 50%) and `*_HEADERS` blobs (worse) were refused the same way.
- **x402 `Payment-Signature` headers**, the largest remaining header miss: per-request payment proofs, not static secrets anyone writes into a config.
- **Narrowing `key$`** to a separator or a known prefix (`api`, `secret`, `private`...), so `MONKEY` or `HOTKEY` stop matching. Measured on the registry it removed one false positive and lost eight real secrets (`PRIVKEY`, `PASSKEY`, Duo's `SKEY`). Excluding database and UI keys (`SORT_KEY`, `PARTITION_KEY`) removed no false positive at all and lost one secret. A camelCase rule for `githubPat` or `dbPass` found nothing to catch: none of the registry's 93 camelCase secret names that the rules miss has that shape. Each would be refuted by a re-measurement showing the opposite.
- **A "long random string" value rule** (`^[a-zA-Z0-9]{32,}$`). It matches hashes, ids and checksums as readily as tokens.
- **Masking secrets in the child's output**, as `op run` does. On an MCP stdio stream it corrupts the protocol.
- **An `unwrap` command.** It would make writing a token back into plaintext easy, and the README's manual undo covers the rare case. Would be refuted by users asking for it after real use.
- **Rename, export, multi-client support, leases and audit logs**, as passkey-mcp offers. Each is surface for a need nobody here has. Would be refuted by a concrete need, one at a time.
- **A password manager as the store**, through Bitwarden Secrets Manager's `bws run` or 1Password's `op run`. Each needs, at every server start, either a credential that opens the vault or a person to approve. `bws` and a 1Password service account sign in with an access token that must itself sit where a launched server can read it: in `~/.claude.json` that is one plaintext token reaching every secret its account can, and in the OS store it needs a launcher like this one anyway. Those token paths also call the provider's cloud at every start, which fails offline and which both providers rate limit. 1Password's desktop app integration holds no token, but its authorization is per terminal session, lapses after 10 minutes idle and 12 hours in all, and on Windows is asked again for each sub-shell, so every server Claude Code starts in the background would raise a prompt. Bitwarden's Password Manager CLI has no `run` and reads a value only after `bw unlock`, whose session key is as strong as the vault password. And `op run` masks secrets in the child's output unless told not to. Would be refuted by a password-manager CLI that runs a command from a credential held in the OS store, with neither a prompt nor a network call at launch.
- **Running through `uvx`.** The config needs a stable absolute path to the executable, and a `uvx` cache path can disappear.
