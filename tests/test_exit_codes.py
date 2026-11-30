import re
from pathlib import Path

from keyexec import cli

CLI_MD = Path(__file__).parent.parent / "docs" / "cli.md"


def test_docs_list_the_exit_codes_help_prints():
    documented = [
        (int(code), meaning.replace("`", "")) for code, meaning in re.findall(r"^\| (\d+) \| (.+) \|$", CLI_MD.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert documented == cli.EXIT_CODES
