import os
import shutil
import sys
from pathlib import Path


def find_executable(name: str, path: str | None) -> str | None:
    # On Windows shutil.which looks in the current directory before PATH, so a file in an untrusted repository could stand in for `npx` and receive the token. NoDefaultCurrentDirectoryInExePath turns that off only from Python 3.12, hence a search of our own.
    if sys.platform != "win32" or Path(name).name != name:
        return shutil.which(name, path=path)
    extensions = [ext for ext in (os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD").split(os.pathsep) if ext]
    names = [name + ext for ext in extensions]
    if name.lower().endswith(tuple(ext.lower() for ext in extensions)):
        names.insert(0, name)
    for directory in (path or "").split(os.pathsep):
        # A relative entry leads back to the current directory, and `\dir` to the current drive.
        if Path(directory).is_absolute():
            for candidate in names:
                if (found := Path(directory, candidate)).is_file():
                    return str(found)
    return None
