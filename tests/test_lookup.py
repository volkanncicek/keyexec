import os
import sys
from pathlib import Path

import pytest

from keyexec import cli, inject

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="only Windows searches the current directory for a bare command name")

NO_CURDIR = "NoDefaultCurrentDirectoryInExePath"


@pytest.fixture(params=[None, "1"], ids=["curdir-searched", "curdir-excluded"], autouse=True)
def curdir_variable(request, monkeypatch):
    if request.param is None:
        monkeypatch.delenv(NO_CURDIR, raising=False)
    else:
        monkeypatch.setenv(NO_CURDIR, request.param)


@pytest.fixture
def folders(tmp_path, monkeypatch):
    cwd, on_path = tmp_path / "cwd", tmp_path / "bin"
    cwd.mkdir()
    on_path.mkdir()
    monkeypatch.chdir(cwd)
    # Empty, dot, relative and drive-less entries all lead back to the current directory or drive.
    entries = ["", ".", "..\\cwd", str(cwd)[2:], str(on_path), str(Path(os.environ["SYSTEMROOT"], "System32"))]
    monkeypatch.setenv("PATH", os.pathsep.join(entries))
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD")
    monkeypatch.setattr(sys, "argv", ["pytest"])
    return cwd, on_path


def script(path, code):
    path.write_text(f"@exit /b {code}\n")


@pytest.mark.parametrize("name", ["acme", "acme.cmd"])
def test_run_takes_a_bare_name_from_path_not_the_current_directory(folders, name):
    cwd, on_path = folders
    script(cwd / "acme.cmd", 66)
    script(on_path / "acme.cmd", 7)
    assert inject.run([], [name]) == 7


def test_run_does_not_find_a_command_only_in_the_current_directory(folders):
    script(folders[0] / "acme.cmd", 66)
    assert cli.main(["run", "--", "acme"]) == 127


def test_run_without_path_finds_nothing(folders, monkeypatch):
    script(folders[0] / "acme.cmd", 66)
    monkeypatch.delenv("PATH")
    assert cli.main(["run", "--", "acme"]) == 127


def test_run_keeps_an_explicit_path(folders):
    script(folders[0] / "acme.cmd", 7)
    assert inject.run([], [".\\acme.cmd"]) == 7
    assert inject.run([], [str(folders[0] / "acme.cmd")]) == 7


def test_a_shim_does_not_start_its_interpreter_from_the_current_directory(folders):
    cwd, on_path = folders
    script(cwd / "interpreter.cmd", 66)
    (on_path / "acme.cmd").write_text("@call interpreter\n")
    assert inject.run([], ["acme"]) != 66


def test_find_keyexec_ignores_the_current_directory(folders):
    cwd, on_path = folders
    script(cwd / "keyexec.cmd", 66)
    assert cli.find_keyexec() is None
    script(on_path / "keyexec.cmd", 0)
    found = cli.find_keyexec()
    assert found is not None
    assert os.path.normcase(found) == os.path.normcase(on_path / "keyexec.cmd")
