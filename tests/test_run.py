import json
import signal
import subprocess
import sys
import time

import pytest

from keyexec import cli, inject, store

pytestmark = pytest.mark.usefixtures("no_tty")

WRITE_ENV = (
    "import os, pathlib, sys; pathlib.Path(sys.argv[1]).write_text(os.environ.get('ACME_TOKEN', '<unset>') + '|' + os.environ.get('KEEP', '')); sys.exit(7)"
)


def test_run_injects_env_and_returns_child_code(tmp_path, capfd, monkeypatch):
    store.set_secret("acme", "tok-123")
    monkeypatch.setenv("KEEP", "parent")
    target = tmp_path / "out.txt"
    code = cli.main(["run", "--env", "ACME_TOKEN=acme", "--", sys.executable, "-c", WRITE_ENV, str(target)])
    assert code == 7
    assert target.read_text() == "tok-123|parent"
    assert capfd.readouterr() == ("", "")


def test_run_missing_entry_does_not_launch(tmp_path, capfd):
    store.set_secret("acme", "tok")
    target = tmp_path / "out.txt"
    code = cli.main(["run", "--env", "ACME_TOKEN=acme", "--env", "B=nope", "--env", "C=gone", "--", sys.executable, "-c", WRITE_ENV, str(target)])
    assert code == 3
    assert not target.exists()
    out, err = capfd.readouterr()
    assert out == ""
    error = json.loads(err)["error"]
    assert error["code"] == "missing_secret"
    assert "nope" in error["message"]
    assert "gone" in error["message"]


def test_run_child_stdout_passes_through(capfd):
    store.set_secret("acme", "tok")
    code = cli.main(["run", "--env", "X=acme", "--", sys.executable, "-c", "import sys; sys.stdout.write('hello')"])
    assert code == 0
    assert capfd.readouterr().out == "hello"


def test_run_requires_command():
    assert cli.main(["run", "--env", "X=acme"]) == 2
    assert cli.main(["run", "--env", "X=acme", "--"]) == 2


def test_run_rejects_bad_mapping():
    assert cli.main(["run", "--env", "noequals", "--", sys.executable, "-c", "pass"]) == 2
    assert cli.main(["run", "--env", "1X=acme", "--", sys.executable, "-c", "pass"]) == 2
    assert cli.main(["run", "--env", "X=Bad Name", "--", sys.executable, "-c", "pass"]) == 2


def test_run_unknown_command_is_127():
    store.set_secret("acme", "tok")
    assert cli.main(["run", "--env", "X=acme", "--", "definitely-not-a-real-command-xyz"]) == 127


def test_an_assignment_in_place_of_the_command_is_not_echoed(capfd):
    assert cli.main(["run", "--", "ACME_TOKEN=FIXTURESECRET", "npx"]) == 127
    out, err = capfd.readouterr()
    assert out == ""
    assert "--env" in err
    assert "FIXTURESECRET" not in err


def test_double_dash_rejected_for_other_commands():
    assert cli.main(["list", "--", "x"]) == 2


SYNCHRONIZE = 0x00100000


def _process_gone(pid: int) -> bool:
    import ctypes

    assert sys.platform == "win32"
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
    if not handle:
        return True
    try:
        return kernel32.WaitForSingleObject(handle, 10_000) == 0
    finally:
        kernel32.CloseHandle(handle)


@pytest.mark.skipif(sys.platform != "win32", reason="job objects are Windows-only; POSIX forwards signals instead")
def test_hard_killed_parent_takes_its_descendants(tmp_path):
    pid_file = tmp_path / "pid"
    sleeper = f"import os, pathlib, time; pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid())); time.sleep(120)"
    parent = f"import subprocess, sys, time; from keyexec import winjob; winjob.bind_descendants_to_this_process(); subprocess.Popen([sys.executable, '-c', {sleeper!r}]); time.sleep(120)"
    proc = subprocess.Popen([sys.executable, "-c", parent])
    deadline = time.monotonic() + 30
    while not pid_file.exists() or not pid_file.read_text():
        assert time.monotonic() < deadline, "the child never started"
        time.sleep(0.1)
    proc.kill()
    proc.wait()
    assert _process_gone(int(pid_file.read_text()))


@pytest.mark.parametrize("mapping", ["GITHUB_TOKEN=ghp_FAKEsecret0123456789", "ghp_FAKEsecret0123456789"])
def test_errors_never_echo_what_was_passed(capfd, mapping):
    assert cli.main(["run", "--env", mapping, "--", sys.executable, "-c", "pass"]) == 2
    out, err = capfd.readouterr()
    assert "FAKEsecret" not in out + err


def test_header_errors_never_echo_the_template(capfd):
    assert cli.main(["headers", "--header", "Authorization=Bearer ghp_FAKEsecret0123 {unclosed"]) == 2
    assert "FAKEsecret" not in "".join(capfd.readouterr())


FORWARDED = "import pathlib, signal, sys, time; out = pathlib.Path(sys.argv[1]); signal.signal(signal.SIGTERM, lambda n, f: (out.write_text(str(n)), sys.exit(3))); out.write_text('ready'); time.sleep(60)"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal forwarding")
def test_sigterm_reaches_the_child_and_its_exit_code_comes_back(tmp_path):
    out = tmp_path / "child.txt"
    launcher = "import sys; from keyexec import cli; sys.exit(cli.main(sys.argv[1:]))"
    keyexec = subprocess.Popen([sys.executable, "-c", launcher, "run", "--", sys.executable, "-c", FORWARDED, str(out)])
    deadline = time.monotonic() + 30
    while not out.exists() or out.read_text() != "ready":
        assert time.monotonic() < deadline, "the child never started"
        time.sleep(0.05)
    keyexec.send_signal(signal.SIGTERM)
    assert keyexec.wait(timeout=30) == 3
    assert out.read_text() == str(signal.SIGTERM.value)


def test_ctrl_c_on_windows_stops_the_child_and_returns_130(monkeypatch):
    class Child:
        terminated = False

        def __init__(self, *args, **kwargs):
            self.waits = 0

        def wait(self):
            self.waits += 1
            if self.waits == 1:
                raise KeyboardInterrupt
            return 1

        def terminate(self):
            Child.terminated = True

    monkeypatch.setattr(sys, "platform", "win32")
    # The lookup reads sys.platform too and would apply Windows rules on a POSIX runner.
    monkeypatch.setattr(inject, "find_executable", lambda command, path: command)
    monkeypatch.setattr(subprocess, "Popen", Child)
    assert inject.run([], [sys.executable, "-c", "pass"]) == 130
    assert Child.terminated
