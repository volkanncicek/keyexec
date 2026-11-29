"""Windows Credential Manager, one generic credential per entry under the target `keyexec:<entry>`.

Written against the Win32 API rather than through keyring, whose Windows backend keeps one credential per service and renames the previous one on every write, leaving stale copies behind (jaraco/keyring#545) and offering no way to list entries (jaraco/keyring#759).
"""

import ctypes
import sys
from ctypes import wintypes

from keyexec.errors import StoreError

# Imported only on Windows (store.backend); the assert is what lets ty and pyright check the Win32 calls below.
assert sys.platform == "win32"

PREFIX = "keyexec:"
CRED_TYPE_GENERIC = 1
# Kept on this machine for this user; the default for many tools, ENTERPRISE, roams the token with a domain profile.
CRED_PERSIST_LOCAL_MACHINE = 2
# CRED_MAX_CREDENTIAL_BLOB_SIZE; values are stored as UTF-8, so an ASCII token may be this many characters.
MAX_VALUE_BYTES: int | None = 2560
ERROR_NOT_FOUND = 1168


class _Credential(ctypes.Structure):
    _fields_ = (
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    )


_PCredential = ctypes.POINTER(_Credential)
_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_advapi32.CredReadW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_PCredential))
_advapi32.CredReadW.restype = wintypes.BOOL
_advapi32.CredWriteW.argtypes = (_PCredential, wintypes.DWORD)
_advapi32.CredWriteW.restype = wintypes.BOOL
_advapi32.CredDeleteW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD)
_advapi32.CredDeleteW.restype = wintypes.BOOL
_advapi32.CredEnumerateW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(ctypes.POINTER(_PCredential)))
_advapi32.CredEnumerateW.restype = wintypes.BOOL
_advapi32.CredFree.argtypes = (ctypes.c_void_p,)
_advapi32.CredFree.restype = None


def get(name: str) -> str | None:
    credential = _PCredential()
    if not _advapi32.CredReadW(PREFIX + name, CRED_TYPE_GENERIC, 0, ctypes.byref(credential)):
        _raise_unless_missing("read")
        return None
    try:
        found = credential.contents
        blob = ctypes.string_at(found.CredentialBlob, found.CredentialBlobSize)
    finally:
        _advapi32.CredFree(credential)
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        # `from None`: the decode error quotes the offending bytes, which are part of the value.
        raise StoreError(f"entry {name!r} does not hold UTF-8 text, so keyexec did not write it") from None


def put(name: str, value: str) -> None:
    blob = value.encode("utf-8")
    buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    credential = _Credential(
        Type=CRED_TYPE_GENERIC,
        TargetName=PREFIX + name,
        CredentialBlobSize=len(blob),
        CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
        Persist=CRED_PERSIST_LOCAL_MACHINE,
        UserName=name,
    )
    if not _advapi32.CredWriteW(ctypes.byref(credential), 0):
        raise _error("write")


def delete(name: str) -> bool:
    if _advapi32.CredDeleteW(PREFIX + name, CRED_TYPE_GENERIC, 0):
        return True
    _raise_unless_missing("delete")
    return False


def names() -> list[str]:
    count = wintypes.DWORD()
    credentials = ctypes.POINTER(_PCredential)()
    if not _advapi32.CredEnumerateW(PREFIX + "*", 0, ctypes.byref(count), ctypes.byref(credentials)):
        _raise_unless_missing("enumerate")
        return []
    try:
        return sorted(credentials[i].contents.TargetName.removeprefix(PREFIX) for i in range(count.value))
    finally:
        _advapi32.CredFree(credentials)


def _raise_unless_missing(operation: str) -> None:
    if ctypes.get_last_error() != ERROR_NOT_FOUND:
        raise _error(operation)


def _error(operation: str) -> StoreError:
    return StoreError(f"Windows Credential Manager {operation} failed: {ctypes.WinError(ctypes.get_last_error())}")
