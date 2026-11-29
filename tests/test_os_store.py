import os
import sys
import uuid

import pytest

from keyexec.errors import StoreError
from keyexec.store import Backend
from keyexec.store import backend as platform_backend

# The rest of the suite swaps in a memory store; this file is the only one that talks to the real OS store, and only when GITHUB_ACTIONS is set, as on a disposable CI runner.
pytestmark = [
    pytest.mark.skipif(not os.environ.get("GITHUB_ACTIONS"), reason="writes to the real OS credential store; runs on CI runners only"),
    pytest.mark.skipif(sys.platform not in ("win32", "darwin"), reason="no supported credential store on this platform"),
]


@pytest.fixture
def os_store() -> Backend:
    # Bound at import, before the autouse fixture replaces store.backend, so this is the real platform choice.
    return platform_backend()


@pytest.fixture
def name(os_store):
    entry = f"ci-{uuid.uuid4().hex[:12]}"
    yield entry
    os_store.delete(entry)


def test_round_trip_update_list_delete(os_store, name):
    assert os_store.get(name) is None
    os_store.put(name, "first")
    assert os_store.get(name) == "first"
    os_store.put(name, "second")
    assert os_store.get(name) == "second"
    assert os_store.names().count(name) == 1
    assert os_store.delete(name) is True
    assert os_store.get(name) is None
    assert name not in os_store.names()
    assert os_store.delete(name) is False


def test_large_value_round_trips(os_store, name):
    # Credential Manager's limit exactly; the Keychain documents none, so a value larger than any token stands in.
    limit = os_store.MAX_VALUE_BYTES or 8192
    os_store.put(name, "x" * limit)
    assert os_store.get(name) == "x" * limit


@pytest.mark.skipif(sys.platform != "win32", reason="only Credential Manager has a blob limit")
def test_windows_refuses_past_the_limit(os_store, name):
    with pytest.raises(StoreError):
        os_store.put(name, "x" * ((os_store.MAX_VALUE_BYTES or 0) + 1))
