import json
from pathlib import Path

import pytest

from keyexec import cli, store, winjob


class MemoryStore:
    MAX_VALUE_BYTES: int | None = None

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


@pytest.fixture(autouse=True)
def memory_store(monkeypatch):
    # Every test gets this in place of the OS store before any of its code runs, so no test can reach a real credential.
    backend = MemoryStore()
    monkeypatch.setattr(store, "backend", lambda: backend)
    return backend


@pytest.fixture(autouse=True)
def no_job_object(monkeypatch):
    # In-process `run` tests would put pytest itself into a new kill-on-close job each time; the job's own behaviour is tested in a separate process.
    monkeypatch.setattr(winjob, "bind_descendants_to_this_process", lambda: None)


def write_config(tmp_path: Path, data: dict) -> Path:
    path = tmp_path / ".claude.json"
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


@pytest.fixture
def no_tty(monkeypatch):
    monkeypatch.setattr(cli, "stdin_is_tty", lambda: False)
    monkeypatch.setattr(cli, "stdout_is_tty", lambda: False)


@pytest.fixture
def tty(monkeypatch):
    monkeypatch.setattr(cli, "stdin_is_tty", lambda: True)
    monkeypatch.setattr(cli, "stdout_is_tty", lambda: True)
