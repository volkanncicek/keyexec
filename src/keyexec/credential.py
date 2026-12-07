from collections.abc import Callable

from keyexec import store
from keyexec.config import JSONObject
from keyexec.errors import ErrorCode, MissingSecretError, UsageError


def kubernetes(token: str) -> JSONObject:
    # No expirationTimestamp: client-go then keeps the token until the process exits or the server answers 401, so a long-running client does not read the store per request.
    # Go's HTTP client refuses such a header with an error that never names keyexec.
    if store.has_control_character(token):
        raise UsageError(
            "the entry holds a line break or another control character, which a bearer token cannot carry; store it again with `keyexec set <entry> --force`",
            ErrorCode.CONTROL_CHARACTER,
        )
    return {"apiVersion": "client.authentication.k8s.io/v1", "kind": "ExecCredential", "status": {"token": token}}


FORMATS: dict[str, Callable[[str], JSONObject]] = {"kubernetes": kubernetes}


def render(fmt: str, name: str) -> JSONObject:
    found, missing = store.resolve([name])
    if missing:
        raise MissingSecretError(f"missing entries: {store.missing_hint(missing)}")
    return FORMATS[fmt](found[name])
