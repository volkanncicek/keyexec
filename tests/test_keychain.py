import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.platform != "darwin", reason="the Keychain exists on macOS only")
def test_frameworks_are_not_loaded_from_the_current_directory(tmp_path):
    for name in ("Security", "CoreFoundation"):
        planted = tmp_path / f"{name}.framework" / name
        planted.parent.mkdir()
        # Not a library, so loading it fails the import.
        planted.write_bytes(b"planted")
    # In a process of its own: the libraries load once, on import. Nothing is read from the Keychain.
    result = subprocess.run([sys.executable, "-c", "import keyexec.keychain"], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
