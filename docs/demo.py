"""Print a migrate plan, the migration and a doctor report for an invented config, so the README screenshot shows real output without anyone's tokens.

Nothing here touches your credential store or your `~/.claude.json`: the store is swapped for an in-memory one before keyexec runs, and the config is written to a temporary directory whose path is shown as `C:\\Users\\me`.

Run it in a Windows Terminal window about 160 columns wide, take the screenshot, then press Enter: uv run python docs/demo.py
"""

import io
import json
import sys
import tempfile
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from keyexec import cli, store

PROMPT = "\x1b[32mPS C:\\Users\\me>\x1b[0m "

# Invented values, shaped like the real thing only as far as migrate needs: the plan prints their length, never the value.
CONFIG = {
    "mcpServers": {
        "github": {
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-github"],
            "env": {"GITHUB_TOKEN": "ghp_demo_not_a_real_token_000000", "GITHUB_HOST": "github.com"},
        },
        "postgres": {"command": "uvx", "args": ["postgres-mcp"], "env": {"DATABASE_URI": "postgresql://app:demo-password@localhost:5432/app"}},
        "linear": {"type": "http", "url": "https://mcp.linear.app/mcp", "headers": {"Authorization": "Bearer lin_demo_not_a_real_key_0000"}},
    },
}


class MemoryStore:
    MAX_VALUE_BYTES: int | None = 2560

    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    def get(self, name: str) -> str | None:
        return self.data.get(name)

    def put(self, name: str, value: str) -> None:
        self.data[name] = value

    def delete(self, name: str) -> bool:
        return self.data.pop(name, None) is not None

    def names(self) -> list[str]:
        return sorted(self.data)


def keyexec(home: Path, *args: str, after: str | None = None) -> None:
    """Run one command as a TTY user would see it, with the temporary home shown as C:\\Users\\me; `after` drops the lines before the first one starting with it."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        cli.main(list(args))
    lines = (err.getvalue() + out.getvalue()).replace(str(home), "C:\\Users\\me").splitlines()
    if after:
        lines = lines[next(i for i, line in enumerate(lines) if line.startswith(after)) :]
    print(f"{PROMPT}keyexec {' '.join(a for a in args if not a.startswith('--config') and a != str(home / '.claude.json'))}")
    print("\n".join(lines), end="\n\n")


def main() -> None:
    memory = MemoryStore()
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as patches:
        home = Path(tmp)
        exe = home / ".local" / "bin" / "keyexec.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        patches.enter_context(patch.object(store, "backend", lambda: memory))
        patches.enter_context(patch.object(cli, "stdout_is_tty", lambda: True))
        patches.enter_context(patch.object(cli, "find_keyexec", lambda: str(exe)))
        config = home / ".claude.json"
        config.write_text(json.dumps(CONFIG, indent=2), encoding="utf-8")

        # Cleared first, titled, and held open at the end, so the shot holds only the demo: the real prompt shows the user name and the real path, and Windows Terminal's default tab title the user name.
        print("\x1b]0;keyexec\x07\x1b[2J\x1b[3J\x1b[H", end="")
        keyexec(home, "migrate", "--config", str(config))
        keyexec(home, "migrate", "--apply", "--yes", "--config", str(config), after="Stored:")
        keyexec(home, "doctor", "--config", str(config))
        print(PROMPT, end="", flush=True)
        input()


if __name__ == "__main__":
    sys.exit(main())
