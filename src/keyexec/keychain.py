"""The macOS login Keychain, one generic password per entry under the service `keyexec`.

Written against the Security framework rather than through keyring, which can neither list a service's items nor update one in place: it deletes and re-adds, which resets the item's access list and so the user's "Always Allow".
"""

import ctypes
import sys
from collections.abc import Generator
from contextlib import contextmanager
from ctypes import c_bool, c_char_p, c_int32, c_long, c_uint32, c_void_p

from keyexec.errors import StoreError

# Imported only on macOS (store.backend); the assert is what lets ty and pyright check the framework calls below.
assert sys.platform == "darwin"

SERVICE = "keyexec"
MAX_VALUE_BYTES: int | None = None
ERR_SEC_ITEM_NOT_FOUND = -25300
UTF8 = 0x08000100

# Absolute paths, not ctypes.util.find_library, which tries `Security.framework/Security` relative to the current directory first: a planted file there would run inside keyexec.
_security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
_cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")

_cf.CFDictionaryCreate.argtypes = (c_void_p, c_void_p, c_void_p, c_long, c_void_p, c_void_p)
_cf.CFDictionaryCreate.restype = c_void_p
_cf.CFDictionaryGetValue.argtypes = (c_void_p, c_void_p)
_cf.CFDictionaryGetValue.restype = c_void_p
_cf.CFStringCreateWithCString.argtypes = (c_void_p, c_char_p, c_uint32)
_cf.CFStringCreateWithCString.restype = c_void_p
_cf.CFStringGetCString.argtypes = (c_void_p, c_char_p, c_long, c_uint32)
_cf.CFStringGetCString.restype = c_bool
_cf.CFDataCreate.argtypes = (c_void_p, c_char_p, c_long)
_cf.CFDataCreate.restype = c_void_p
_cf.CFDataGetBytePtr.argtypes = (c_void_p,)
_cf.CFDataGetBytePtr.restype = c_void_p
_cf.CFDataGetLength.argtypes = (c_void_p,)
_cf.CFDataGetLength.restype = c_long
_cf.CFArrayGetCount.argtypes = (c_void_p,)
_cf.CFArrayGetCount.restype = c_long
_cf.CFArrayGetValueAtIndex.argtypes = (c_void_p, c_long)
_cf.CFArrayGetValueAtIndex.restype = c_void_p
_cf.CFRelease.argtypes = (c_void_p,)
_cf.CFRelease.restype = None
for _call in ("SecItemCopyMatching", "SecItemAdd", "SecItemUpdate"):
    getattr(_security, _call).argtypes = (c_void_p, c_void_p)
    getattr(_security, _call).restype = c_int32
_security.SecItemDelete.argtypes = (c_void_p,)
_security.SecItemDelete.restype = c_int32


def _constant(library: ctypes.CDLL, name: str) -> c_void_p:
    return c_void_p.in_dll(library, name)


@contextmanager
def _owned(*objects: int | None) -> Generator[None, None, None]:
    try:
        yield
    finally:
        for obj in objects:
            if obj:
                _cf.CFRelease(obj)


def _string(text: str) -> int:
    return _cf.CFStringCreateWithCString(None, text.encode("utf-8"), UTF8)


def _query(*pairs: tuple[str, c_void_p | int]) -> int:
    keys = (c_void_p * len(pairs))(*(_constant(_security, key) for key, _ in pairs))
    values = (c_void_p * len(pairs))(*(value for _, value in pairs))
    callbacks = (ctypes.addressof(c_void_p.in_dll(_cf, name)) for name in ("kCFTypeDictionaryKeyCallBacks", "kCFTypeDictionaryValueCallBacks"))
    return _cf.CFDictionaryCreate(None, keys, values, len(pairs), *callbacks)


def _item(name: str | None, *extra: tuple[str, c_void_p | int]) -> tuple[int, list[int]]:
    service = _string(SERVICE)
    created = [service]
    pairs: list[tuple[str, c_void_p | int]] = [("kSecClass", _constant(_security, "kSecClassGenericPassword")), ("kSecAttrService", service)]
    if name is not None:
        account = _string(name)
        created.append(account)
        pairs.append(("kSecAttrAccount", account))
    query = _query(*pairs, *extra)
    return query, created


def _check(status: int, operation: str) -> None:
    if status != 0:
        raise StoreError(f"macOS Keychain {operation} failed with OSStatus {status}")


def get(name: str) -> str | None:
    query, created = _item(name, ("kSecReturnData", _constant(_cf, "kCFBooleanTrue")), ("kSecMatchLimit", _constant(_security, "kSecMatchLimitOne")))
    data = c_void_p()
    with _owned(query, *created):
        status = _security.SecItemCopyMatching(query, ctypes.byref(data))
    if status == ERR_SEC_ITEM_NOT_FOUND:
        return None
    _check(status, "read")
    with _owned(data.value):
        blob = ctypes.string_at(_cf.CFDataGetBytePtr(data), _cf.CFDataGetLength(data))
    try:
        return blob.decode("utf-8")
    except UnicodeDecodeError:
        # `from None`: the decode error quotes the offending bytes, which are part of the value.
        raise StoreError(f"entry {name!r} does not hold UTF-8 text, so keyexec did not write it") from None


def put(name: str, value: str) -> None:
    blob = value.encode("utf-8")
    data = _cf.CFDataCreate(None, blob, len(blob))
    query, created = _item(name)
    changes = _query(("kSecValueData", data))
    with _owned(query, changes, data, *created):
        # Update in place so the item keeps its access list; add only when there is nothing to update.
        status = _security.SecItemUpdate(query, changes)
        if status == ERR_SEC_ITEM_NOT_FOUND:
            addition, more = _item(name, ("kSecValueData", data))
            with _owned(addition, *more):
                status = _security.SecItemAdd(addition, None)
    _check(status, "write")


def delete(name: str) -> bool:
    query, created = _item(name)
    with _owned(query, *created):
        status = _security.SecItemDelete(query)
    if status == ERR_SEC_ITEM_NOT_FOUND:
        return False
    _check(status, "delete")
    return True


def names() -> list[str]:
    query, created = _item(None, ("kSecReturnAttributes", _constant(_cf, "kCFBooleanTrue")), ("kSecMatchLimit", _constant(_security, "kSecMatchLimitAll")))
    found = c_void_p()
    with _owned(query, *created):
        status = _security.SecItemCopyMatching(query, ctypes.byref(found))
    if status == ERR_SEC_ITEM_NOT_FOUND:
        return []
    _check(status, "list")
    account_key = _constant(_security, "kSecAttrAccount")
    buffer = ctypes.create_string_buffer(256)
    accounts = []
    with _owned(found.value):
        for i in range(_cf.CFArrayGetCount(found)):
            account = _cf.CFDictionaryGetValue(_cf.CFArrayGetValueAtIndex(found, i), account_key)
            if account and _cf.CFStringGetCString(account, buffer, len(buffer), UTF8):
                accounts.append(buffer.value.decode("utf-8"))
    return sorted(accounts)
