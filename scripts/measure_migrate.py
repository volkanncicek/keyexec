"""Score migrate against the MCP Registry, whose server.json files flag environment variables and headers with isSecret: how well it finds secrets, and what entry names it gives them.

Usage: uv run python scripts/measure_migrate.py CACHE_DIR

Pages are cached in CACHE_DIR, so a second run scores without downloading. The registry never sends isSecret: false, so an absent flag counts as "not secret"; many of those are unflagged real secrets, which makes the printed precision a lower bound. For naming, the last segment of a registry name (`io.github.acme/github` gives `github`) stands in for the server name a user would pick.
"""

import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

from keyexec.migrate import entry_names, is_secret

API = "https://registry.modelcontextprotocol.io/v0/servers"


def fetch(cache: Path) -> list[Path]:
    cache.mkdir(parents=True, exist_ok=True)
    pages = sorted(cache.glob("page_*.json"))
    cursor = json.loads(pages[-1].read_text(encoding="utf-8"))["metadata"].get("nextCursor") if pages else ""
    while cursor is not None:
        query = urllib.parse.urlencode({"version": "latest", "limit": 100, **({"cursor": cursor} if cursor else {})})
        with urllib.request.urlopen(f"{API}?{query}", timeout=60) as response:
            body = response.read()
        page = cache / f"page_{len(pages) + 1:04d}.json"
        page.write_bytes(body)
        pages.append(page)
        cursor = json.loads(body)["metadata"].get("nextCursor")
    return pages


def labelled(pages: list[Path]) -> dict[str, dict[tuple[str, str], bool]]:
    found: dict[str, dict[tuple[str, str], bool]] = {"env": {}, "header": {}}

    def add(kind: str, server: str, field: dict[str, object]) -> None:
        key = (server, str(field.get("name", "")).strip())
        found[kind][key] = found[kind].get(key, False) or bool(field.get("isSecret"))

    for page in pages:
        for entry in json.loads(page.read_text(encoding="utf-8"))["servers"]:
            server = entry["server"]
            for package in server.get("packages") or []:
                for env in package.get("environmentVariables") or []:
                    add("env", server["name"], env)
                for header in (package.get("transport") or {}).get("headers") or []:
                    add("header", server["name"], header)
            for remote in server.get("remotes") or []:
                for header in remote.get("headers") or []:
                    add("header", server["name"], header)
    return found


def main() -> None:
    pages = fetch(Path(sys.argv[1]))
    for kind, items in labelled(pages).items():
        # Names only: the registry carries no values, so the value rules (token formats, credential URLs) cannot fire here.
        hits = {key: is_secret(key[1], "") for key in items}
        tp = sum(hits[k] and s for k, s in items.items())
        fp = sum(hits[k] and not s for k, s in items.items())
        fn = sum(not hits[k] and s for k, s in items.items())
        print(f"{kind}: {len(items)} fields, precision {tp / (tp + fp):.3f}, recall {tp / (tp + fn):.3f}")
        print("  missed:", Counter(k[1] for k, s in items.items() if s and not hits[k]).most_common(15))
        print("  flagged without label:", Counter(k[1] for k, s in items.items() if hits[k] and not s).most_common(15))
    naming(labelled(pages)["env"])


def naming(env: dict[tuple[str, str], bool]) -> None:
    keys: defaultdict[str, list[str]] = defaultdict(list)
    for (registry_name, key), secret in env.items():
        if secret and key:
            keys[registry_name].append(key)
    total = shortened = repeated = withheld = 0
    for registry_name, server_keys in keys.items():
        server = re.sub(r"[^a-z0-9-]", "-", registry_name.split("/")[-1].lower()).strip("-")
        words = set(re.split(r"[^a-z0-9]+", server))
        names = entry_names(server, server_keys)
        alone = {key: entry_names(server, [key])[key] for key in server_keys}
        total += len(names)
        shortened += sum(names[k] != re.sub(r"[^a-z0-9._-]", "-", f"{server}-{k.lower()}")[:64] for k in server_keys)
        repeated += sum(bool(words & set(re.split(r"[^a-z0-9]+", name[len(server) + 1 :]))) for name in names.values())
        # Servers where a collision made entry_names keep every key's full name, though each key named alone would have been trimmed.
        withheld += names != alone
    print(
        f"naming: {total} secret env vars on {len(keys)} servers; {shortened / total:.1%} shortened, {repeated / total:.1%} still repeat a server word, trimming withheld on {withheld} servers"
    )


if __name__ == "__main__":
    main()
