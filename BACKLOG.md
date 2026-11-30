# Backlog

## Later

- [ ] **Store values past Credential Manager's size limit.** Such a value is refused today with `value_too_long`, and `migrate` skips it visibly. Splitting it over several credentials works, but the write must be all-or-nothing: Claude Code's own split store loses the login when one piece fails to write (anthropics/claude-code#103633). **Trigger:** a real MCP token longer than that limit (README, Platform notes).
- [ ] **Read project-scope servers from a repo's `.mcp.json`.** `migrate` and `doctor` read only `~/.claude.json` (user and local scope). A `.mcp.json` is usually committed, so a plaintext token there is a bigger leak, but rewriting it means choosing which file to edit and accepting that teammates need keyexec too. **Trigger:** a `.mcp.json` with a plaintext token that should be migrated.
- [ ] **Retire `run` if Claude Code keeps MCP secrets in the OS store itself.** Claude Code has started moving its own login into Credential Manager (anthropics/claude-code#103633) and an open proposal covers API credentials (anthropics/claude-code#73582), but nothing covers MCP `env` or `headers`. **Trigger:** a Claude Code release that stores MCP server secrets outside `~/.claude.json`.
