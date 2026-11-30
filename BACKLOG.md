# Backlog

## Later

- [ ] **Store values past Credential Manager's size limit.** Such a value is refused today with `value_too_long`, and `migrate` skips it visibly. Splitting it over several credentials works, but the write must be all-or-nothing: Claude Code's own split store loses the login when one piece fails to write (anthropics/claude-code#103633). **Trigger:** a real MCP token longer than that limit (README, Platform notes).
- [ ] **Read project-scope servers from a repo's `.mcp.json`.** `migrate` and `doctor` read only `~/.claude.json` (user and local scope). A `.mcp.json` is usually committed, so a plaintext token there is a bigger leak, but rewriting it means choosing which file to edit and accepting that teammates need keyexec too. **Trigger:** a `.mcp.json` with a plaintext token that should be migrated.
- [ ] **Retire `run` if Claude Code keeps MCP server secrets in the OS store itself.** Claude Code already keeps a plugin's `sensitive` settings and its MCP OAuth secrets out of `~/.claude.json`, and an open proposal would move API credentials and the tokens in MCP server configs into the OS secret store (anthropics/claude-code#73582), but the `env` and `headers` of a server added with `claude mcp add` still sit in `~/.claude.json`. **Trigger:** a Claude Code release that stores those values outside `~/.claude.json`.
