"""j456: fixed, demand-only managed policy inputs. No policy selection or permission decisions.

Windows returns the original JSON string. On macOS only forced keys relevant to this gate are requested.
A CFPreferences negative cannot prove an empty managed domain. Never use it to fall through to another tier.
"""
from __future__ import annotations

import sys
from typing import Literal

_PLATFORM = sys.platform
_KEY = r'SOFTWARE\Policies\ClaudeCode'
_DOMAIN = b'com.anthropic.claudecode'
_KEYS = ('allowManagedPermissionRulesOnly', 'permissions', 'sandbox', 'managedSourcesBehavior', 'policyHelper')
_LIMIT = 1024 * 1024
_FAILURE = 'Managed policy could not be verified.'


def _windows_api():
    """Load only on request. QueryValueExW preserves the byte count, including any embedded terminator."""
    import ctypes as ct
    import winreg
    from ctypes import wintypes as wt

    query = ct.WinDLL('advapi32.dll', winmode=0x800).RegQueryValueExW  # LOAD_LIBRARY_SEARCH_SYSTEM32
    query.argtypes = [wt.HKEY, wt.LPCWSTR, ct.c_void_p, ct.POINTER(wt.DWORD), ct.c_void_p, ct.POINTER(wt.DWORD)]
    query.restype = wt.LONG

    def value(key):
        size, kind = wt.DWORD(_LIMIT), wt.DWORD()
        data = ct.create_string_buffer(_LIMIT)
        status = query(int(key), 'Settings', None, ct.byref(kind), data, ct.byref(size))
        if status:
            return status, None, None
        if not 2 <= size.value <= _LIMIT:
            raise ValueError
        return status, kind.value, data.raw[:size.value]

    return winreg, value


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _plain(value) -> None:
    """Reject indirect paths even when a JSON escape concealed the variable marker."""
    import math
    import re

    if type(value) is str:
        if '\0' in value or re.search(r'%[^%]+%|\$(?:[{(]|[a-zA-Z_])|![a-zA-Z_]\w*!', value):
            raise ValueError
        value.encode('utf-8', 'strict')
    elif type(value) is dict:
        for k, v in value.items():
            if k != '$schema':
                _plain(k)
            _plain(v)
    elif type(value) is list:
        for item in value:
            _plain(item)
    elif type(value) is float:
        if not math.isfinite(value):
            raise ValueError
    elif value is not None and type(value) not in (int, bool):
        raise ValueError


def _windows(scope: str) -> str | None:
    import json

    reg, value = _windows_api()
    root = {'HKLM': reg.HKEY_LOCAL_MACHINE, 'HKCU': reg.HKEY_CURRENT_USER}[scope]
    try:
        key = reg.OpenKey(root, _KEY, 0, reg.KEY_QUERY_VALUE)
    except FileNotFoundError as error:
        if getattr(error, 'winerror', None) == 2:  # ERROR_FILE_NOT_FOUND only
            return None
        raise
    with key:
        status, kind, data = value(key)
    if status == 2:
        return None
    if status != 0:
        raise OSError
    if kind not in (reg.REG_SZ, reg.REG_EXPAND_SZ) or type(data) is not bytes or len(data) > _LIMIT:
        raise ValueError
    text = data.decode('utf-16-le', 'strict')
    if not text.endswith('\0') or '\0' in text[:-1]:
        raise ValueError
    text = text[:-1]
    if kind == reg.REG_EXPAND_SZ and '%' in text:
        raise ValueError
    # Transport validity only. Return the unmodified document to the gate's own parser.
    doc = json.loads(text, object_pairs_hook=_unique)
    if type(doc) is not dict:
        raise ValueError
    _plain(doc)
    return text


def _mac_api():
    import ctypes as ct

    lib = ct.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    ref, index = ct.c_void_p, ct.c_long
    for name, result, args in (
        ('CFStringCreateWithCString', ref, [ref, ct.c_char_p, ct.c_uint32]),
        ('CFPreferencesAppValueIsForced', ct.c_ubyte, [ref, ref]),
        ('CFPreferencesCopyAppValue', ref, [ref, ref]),
        ('CFDictionaryCreateMutable', ref, [ref, index, ref, ref]),
        ('CFDictionaryAddValue', None, [ref, ref, ref]),
        ('CFPropertyListCreateData', ref, [ref, ref, index, ct.c_ulong, ref]),
        ('CFDataGetLength', index, [ref]),
        ('CFDataGetBytePtr', ref, [ref]),
        ('CFRelease', None, [ref]),
    ):
        fn = getattr(lib, name)
        fn.argtypes, fn.restype = args, result
    return lib, ct.string_at


def _managed_snapshot(cf, copy_bytes) -> bytes:
    """One bounded binary plist of imposed values only. No domain/key listing, defaults or sync."""
    import contextlib
    import plistlib

    with contextlib.ExitStack() as refs:
        def own(ptr):
            if not ptr:
                raise OSError
            refs.callback(cf.CFRelease, ptr)
            return ptr

        def string(data):
            return own(cf.CFStringCreateWithCString(None, data, 0x08000100))  # UTF-8

        domain = string(_DOMAIN)
        values = {}
        for name in _KEYS:
            key = string(name.encode('ascii'))
            forced = cf.CFPreferencesAppValueIsForced(key, domain)
            if forced == 0:
                continue
            if forced != 1:
                raise OSError
            item = own(cf.CFPreferencesCopyAppValue(key, domain))
            if cf.CFPreferencesAppValueIsForced(key, domain) != 1:
                raise OSError
            values[name] = (key, item)
        # A control key alone cannot establish which policy tier delivers a policy key.
        if not values.keys() - {'managedSourcesBehavior'}:
            raise OSError
        # NULL callbacks borrow the existing references. ExitStack releases the dictionary first.
        obj = own(cf.CFDictionaryCreateMutable(None, len(values), None, None))
        for key, item in values.values():
            cf.CFDictionaryAddValue(obj, key, item)
        data = own(cf.CFPropertyListCreateData(None, obj, 200, 0, None))  # binary plist v1
        size = cf.CFDataGetLength(data)
        if not 0 < size <= _LIMIT:
            raise ValueError
        address = cf.CFDataGetBytePtr(data)
        if not address:
            raise OSError
        encoded = copy_bytes(address, size)
    if type(encoded) is not bytes or len(encoded) != size or not encoded.startswith(b'bplist00'):
        raise ValueError
    obj = plistlib.loads(encoded, fmt=plistlib.FMT_BINARY)
    if type(obj) is not dict or obj.keys() != values.keys():
        raise ValueError
    _plain(obj)
    return encoded


def read_policy(scope: Literal['HKLM', 'HKCU', 'MDM']) -> str | bytes | None:
    """Only a proven missing Windows key/value returns None. Failures carry no native or document text."""
    if type(scope) is not str or scope not in ('HKLM', 'HKCU', 'MDM'):
        raise ValueError('Unsupported policy scope.')
    try:
        if _PLATFORM == 'win32' and scope in ('HKLM', 'HKCU'):
            return _windows(scope)
        if _PLATFORM == 'darwin' and scope == 'MDM':
            api = _mac_api()
            first = _managed_snapshot(*api)
            if _managed_snapshot(*api) == first:
                return first
    except Exception:
        pass
    # Raise outside the handler so exceptions containing source data are not chained.
    raise OSError(_FAILURE)
