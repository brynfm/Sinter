"""Store honour check (j325 S1 T4; spec D1, plan R3-R5): may the machine store be trusted? Every verdict: None =
honoured, text = why not. Fails closed: an unreadable ACL, attribute, stat, setting or probe gives a text, never an
exception and never None.

Stdlib only (R21: stdlib + `outside_hook_*`), never a sessions module: hooks load it alone. Seams, patched on this
module only: SDDL_OF, ATTRIBUTES_OF, REGISTRY_DWORD, TOKEN_ELEVATED, BUILTIN_ADMIN, SUDO_PROBE. `winreg` and
`ctypes` load only on win32."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath
from typing import Any, Literal, NamedTuple

Role = Literal['store', 'file', 'parent']

TRUSTED_SIDS = frozenset({'S-1-5-18', 'S-1-5-32-544',  # R4: SYSTEM, Administrators, TrustedInstaller
                          'S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464'})
SUDO = '/usr/bin/sudo'
SUDO_MISSING = 127  # SUDO_PROBE's answer when SUDO is absent ("not found", as a shell says it)
SUDO_TIMESTAMP_SAFE = frozenset({'tty', 'ppid', 'kernel'})  # sudo timestamp_type values T8's helper may record;
# `global` (or `!tty_tickets`) shares one ticket across terminals; anything else is unknown: untrusted
FILE_ATTRIBUTE_REPARSE_POINT = 0x400

_SID_ALIASES = {'SY': 'S-1-5-18', 'BA': 'S-1-5-32-544'}  # trusted aliases only: any other alias stays untrusted
# SDDL right codes (sddl.h). Names come from directory rights; on files the bits mean file rights: DC = 0x2 add
# file / write data, LC = 0x4 add folder / append, RP = 0x10 write EA, DT = 0x40 delete child, CR = 0x100 write
# attributes.
_RIGHTS = {'GA': 0x10000000, 'GR': 0x80000000, 'GW': 0x40000000, 'GX': 0x20000000,
           'RC': 0x20000, 'SD': 0x10000, 'WD': 0x40000, 'WO': 0x80000,
           'CC': 0x1, 'DC': 0x2, 'LC': 0x4, 'SW': 0x8, 'RP': 0x10, 'WP': 0x20, 'DT': 0x40, 'LO': 0x80, 'CR': 0x100,
           'FA': 0x1F01FF, 'FR': 0x120089, 'FW': 0x120116, 'FX': 0x1200A0,
           'KA': 0xF003F, 'KR': 0x20019, 'KW': 0x20006, 'KX': 0x20019}
# Allow-lists, so an unknown bit is refused: read data, read EA, execute, read attributes, READ_CONTROL,
# SYNCHRONIZE, GENERIC_READ, GENERIC_EXECUTE. Parents add the create rights default C:\ and ProgramData grant
# Users (R3): add file, add folder, write EA, write attributes. Everything else (delete, delete child, ACL or owner
# change, generic write or all, full control) is refused.
_READ_CLASS = 0x1 | 0x8 | 0x20 | 0x80 | 0x20000 | 0x100000 | 0x80000000 | 0x20000000
_PARENT_ALLOWED = _READ_CLASS | 0x2 | 0x4 | 0x10 | 0x100
_DENY_KINDS = frozenset({'D', 'OD', 'XD'})  # R4: deny ACEs ignored
_ALLOW_KINDS = frozenset({'A', 'OA', 'XA', 'ZA'})  # judged by mask (R3); any other type fails (spec D1 [P-m3])
_SEAM_ERRORS = (OSError, ValueError, subprocess.SubprocessError)


class _Ace(NamedTuple):
    kind: str
    flags: frozenset[str]
    mask: int
    sid: str


class _Descriptor(NamedTuple):
    owner: str
    protected: bool
    aces: tuple[_Ace, ...]


def _scan(text: str) -> list[tuple[int, str, int]]:
    """(index, char, depth after it) for every char outside quotes: quoted text (conditional ACEs) holds no parens."""
    found: list[tuple[int, str, int]] = []
    depth, quoted = 0, False
    for index, char in enumerate(text):
        if quoted or (char == '"' and depth):
            quoted = not quoted if char == '"' else quoted
            continue
        if char == '(':
            depth += 1
        elif char == ')':
            depth -= 1
            if depth < 0:
                raise ValueError('unbalanced parentheses')
        found.append((index, char, depth))
    if depth or quoted:
        raise ValueError('unbalanced parentheses or quotes')
    return found


def _sections(sddl: str) -> dict[str, str]:
    colons = [index for index, char, depth in _scan(sddl) if char == ':' and depth == 0]
    if not colons or colons[0] != 1:
        raise ValueError('no owner/DACL sections')
    sections: dict[str, str] = {}
    for position, colon in enumerate(colons):
        tag = sddl[colon - 1]
        end = colons[position + 1] - 1 if position + 1 < len(colons) else len(sddl)
        if tag not in 'OGDS' or tag in sections:
            raise ValueError(f'section {tag!r} unknown or repeated')
        sections[tag] = sddl[colon + 1:end]
    return sections


def _mask(text: str) -> int:
    if text[:2].lower() == '0x':
        mask = int(text[2:], 16)
    elif text.isdigit():
        mask = int(text, 8) if len(text) > 1 and text[0] == '0' else int(text)
    elif text and len(text) % 2 == 0 and all(text[i:i + 2] in _RIGHTS for i in range(0, len(text), 2)):
        mask = 0
        for index in range(0, len(text), 2):
            mask |= _RIGHTS[text[index:index + 2]]
    else:
        raise ValueError(f'rights {text!r} unknown')
    if not 0 <= mask <= 0xFFFFFFFF:
        raise ValueError(f'rights {text!r} out of range')
    return mask


def _ace(body: str) -> _Ace:
    fields = body.split(';', 5)  # type;flags;rights;object guid;inherit guid;sid[;condition]
    if len(fields) != 6:
        raise ValueError(f'ACE ({body}) has too few fields')
    kind, flag_text, rights = fields[0], fields[1], fields[2]
    sid = fields[5].split(';', 1)[0]
    if not re.fullmatch(r'[A-Z]{1,2}', kind) or not re.fullmatch(r'(?:[A-Z]{2})*', flag_text) or \
            not re.fullmatch(r'[A-Za-z0-9-]+', sid):
        raise ValueError(f'ACE ({body}) malformed')
    flags = frozenset(flag_text[i:i + 2] for i in range(0, len(flag_text), 2))
    return _Ace(kind, flags, _mask(rights), sid)


def _dacl(text: str) -> tuple[bool, tuple[_Ace, ...]]:
    start = text.find('(')
    flags, body = (text, '') if start < 0 else (text[:start], text[start:])
    tokens = re.findall(r'NO_ACCESS_CONTROL|AI|AR|P', flags)
    if ''.join(tokens) != flags:
        raise ValueError(f'DACL flags {flags!r} unknown')
    if 'NO_ACCESS_CONTROL' in tokens:  # a null DACL lets everyone do anything
        return 'P' in tokens, (_Ace('A', frozenset(), _RIGHTS['GA'], 'WD (null DACL)'),)
    aces: list[_Ace] = []
    opened = 0
    for index, char, depth in _scan(body):
        if depth == 1 and char == '(':
            opened = index + 1
        elif depth == 0 and char == ')':
            aces.append(_ace(body[opened:index]))
        elif depth == 0:
            raise ValueError(f'text {char!r} between ACEs')
    return 'P' in tokens, tuple(aces)


def _parse(sddl: str) -> _Descriptor:
    sections = _sections(sddl)
    owner = sections.get('O', '')
    if not re.fullmatch(r'[A-Za-z0-9-]+', owner):
        raise ValueError('no owner')
    if 'D' not in sections:
        raise ValueError('no DACL (everyone may write)')
    protected, aces = _dacl(sections['D'])
    return _Descriptor(owner, protected, aces)


def sddl_verdict(sddl: str, role: Role, trusted: frozenset[str]) -> str | None:
    """R3, R4. `store`: folder DACL protected, no write-class right for an untrusted SID; `file`: the same, DACL may
    inherit; `parent`: create rights allowed, never delete (itself or children), ACL or owner change. Every role:
    owner trusted, an unknown ACE type fails, inherit-only ACEs skipped, deny ACEs ignored."""
    try:
        descriptor = _parse(sddl)
    except ValueError as error:
        return f'ACL unreadable ({error})'
    if _SID_ALIASES.get(descriptor.owner, descriptor.owner) not in trusted:
        return f'owner {descriptor.owner} is not a trusted account'
    if role not in ('store', 'file', 'parent'):
        return f'role {role!r} unknown'
    if role == 'store' and not descriptor.protected:
        return 'store folder ACL inherits from its parent (D:P missing)'
    allowed = _PARENT_ALLOWED if role == 'parent' else _READ_CLASS
    for ace in descriptor.aces:
        if ace.kind not in _ALLOW_KINDS | _DENY_KINDS:  # before any skip: whatever its flags, SID or mask
            return f'unknown ACE type {ace.kind!r}'
        if 'IO' in ace.flags or ace.kind in _DENY_KINDS or _SID_ALIASES.get(ace.sid, ace.sid) in trusted:
            continue
        refused = ace.mask & ~allowed
        if refused:
            what = 'rights refused on a parent' if role == 'parent' else 'write-class rights'
            return f'{ace.sid} holds {what} (0x{refused:x})'
    return None


def windows_verdict(path: Path, role: Literal['store', 'file'] = 'store') -> str | None:
    """The store folder (`store`) or a store file or subfolder (`file`: DACL may inherit), then every parent to the
    drive root: no reparse point, each ACL by `sddl_verdict` with the R4 trusted SIDs."""
    if not path.is_absolute():
        return f'{path}: not an absolute path'
    walk: list[tuple[Path, Role]] = [(path, role), *((parent, 'parent') for parent in path.parents)]
    for item, item_role in walk:
        try:
            attributes = ATTRIBUTES_OF(item)
        except _SEAM_ERRORS as error:
            return f'{item}: attributes unreadable ({error})'
        if attributes & FILE_ATTRIBUTE_REPARSE_POINT:
            return f'{item}: reparse point (junction or symlink)'
        try:
            sddl = SDDL_OF(item)
        except _SEAM_ERRORS as error:
            return f'{item}: ACL unreadable ({error})'
        reason = sddl_verdict(sddl, item_role, TRUSTED_SIDS)
        if reason:
            return f'{item}: {reason}'
    return None


def posix_verdict(path: Path, stat_of: Callable[[str], Any] = os.lstat) -> str | None:
    """The store folder or file and every parent to `/`: root-owned, no group or other write, no symlink."""
    target = PurePosixPath(path.as_posix())
    if not target.is_absolute():
        return f'{path}: not an absolute path'
    for item in (target, *target.parents):
        try:
            status = stat_of(str(item))
        except _SEAM_ERRORS as error:
            return f'{item}: unreadable ({error})'
        if stat.S_ISLNK(status.st_mode):
            return f'{item}: symlink'
        if status.st_uid != 0:
            return f'{item}: owner uid {status.st_uid} is not root'
        if status.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return f'{item}: group or other may write (mode {stat.S_IMODE(status.st_mode):o})'
    return None


def elevation_verdict(platform: str, store_json: Mapping[str, Any] | None) -> str | None:
    """R5: untrusted when elevation needs no person. `store_json` = the store's store.json (POSIX only)."""
    try:
        if TOKEN_ELEVATED():
            return 'caller already elevated (admin token or root): no person confirms the change'
        return _windows_elevation() if platform == 'win32' else _posix_elevation(store_json)
    except _SEAM_ERRORS as error:
        return f'elevation settings unreadable ({error})'


def _windows_elevation() -> str | None:
    lua = REGISTRY_DWORD('EnableLUA')
    if lua is None:
        return 'EnableLUA unreadable'
    if lua == 0:
        return 'UAC is off (EnableLUA 0)'
    consent = REGISTRY_DWORD('ConsentPromptBehaviorAdmin')
    if consent is None:
        return 'ConsentPromptBehaviorAdmin unreadable'
    if consent == 0:
        return 'admins elevate without a prompt (ConsentPromptBehaviorAdmin 0)'
    if not REGISTRY_DWORD('FilterAdministratorToken') and BUILTIN_ADMIN():  # absent = 0 = off
        return 'built-in Administrator without admin approval mode (FilterAdministratorToken 0)'
    return None


def _posix_elevation(store_json: Mapping[str, Any] | None) -> str | None:
    if not isinstance(store_json, Mapping):
        return 'store.json missing: sudo ticket scope unknown'
    scope = store_json.get('sudoTimestamp')
    if not isinstance(scope, str) or scope not in SUDO_TIMESTAMP_SAFE:  # a list or dict would raise on `in`
        return f'sudo ticket shared across terminals or unknown (sudoTimestamp {scope!r})'
    probe = SUDO_PROBE()
    if probe == 0:
        return 'passwordless sudo (sudo -n true succeeds)'
    if probe == SUDO_MISSING:
        return f'no {SUDO}: root is reached some other way, unchecked'
    return None


def _sudo_probe() -> int:
    """`sudo -k -n true`: 0 = runs without a password; never prompts (-n), ignores a cached ticket (-k)."""
    try:
        return subprocess.run([SUDO, '-k', '-n', 'true'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin'}, timeout=5,
                              check=False).returncode
    except FileNotFoundError:
        return SUDO_MISSING


if sys.platform == 'win32':
    import ctypes
    import winreg
    from ctypes import wintypes

    _UAC_KEY = r'SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System'
    _SE_FILE_OBJECT = 1
    _OWNER_AND_DACL = 0x1 | 0x4  # OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION
    _TOKEN_QUERY = 0x8
    _TOKEN_USER, _TOKEN_ELEVATION = 1, 20  # TOKEN_INFORMATION_CLASS

    def _dlls() -> tuple[Any, Any]:
        advapi = ctypes.WinDLL('advapi32', use_last_error=True)
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                               ctypes.POINTER(wintypes.DWORD)]
        return advapi, kernel

    def _sddl_of(path: Path) -> str:
        advapi, kernel = _dlls()
        descriptor = ctypes.c_void_p()
        status = advapi.GetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, _OWNER_AND_DACL, None, None, None, None,
                                              ctypes.byref(descriptor))
        if status:
            raise OSError(status, f'GetNamedSecurityInfoW failed ({status})', str(path))
        try:
            text = ctypes.c_wchar_p()
            if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(descriptor, 1, _OWNER_AND_DACL,
                                                                               ctypes.byref(text), None):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                return text.value or ''
            finally:
                kernel.LocalFree(text)
        finally:
            kernel.LocalFree(descriptor)

    def _attributes_of(path: Path) -> int:
        return os.lstat(path).st_file_attributes  # lstat: a reparse point's own attributes, not its target's

    def _registry_dword(name: str) -> int | None:
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _UAC_KEY, 0,
                                winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                value, kind = winreg.QueryValueEx(key, name)
        except OSError:
            return None
        return value if kind == winreg.REG_DWORD and isinstance(value, int) else None

    def _token_information(info_class: int) -> Any:
        advapi, kernel = _dlls()
        token = wintypes.HANDLE()
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            size = wintypes.DWORD()
            advapi.GetTokenInformation(token, info_class, None, 0, ctypes.byref(size))  # sizes the buffer
            buffer = ctypes.create_string_buffer(size.value)
            if not advapi.GetTokenInformation(token, info_class, buffer, size, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            return buffer
        finally:
            kernel.CloseHandle(token)

    def _token_elevated() -> bool:
        return bool(wintypes.DWORD.from_buffer(_token_information(_TOKEN_ELEVATION)).value)

    def _builtin_admin() -> bool:
        """Caller is a built-in Administrator account (RID 500), local or domain."""
        buffer = _token_information(_TOKEN_USER)
        sid = ctypes.c_void_p.from_buffer(buffer).value  # TOKEN_USER.User.Sid, the first field
        advapi, kernel = _dlls()
        text = ctypes.c_wchar_p()
        if not advapi.ConvertSidToStringSidW(ctypes.c_void_p(sid), ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            value = text.value or ''
        finally:
            kernel.LocalFree(text)
        return value.startswith('S-1-5-21-') and value.rsplit('-', 1)[1] == '500'
else:
    def _sddl_of(path: Path) -> str:
        raise OSError(f'no Windows ACL on {sys.platform}')

    def _attributes_of(path: Path) -> int:
        raise OSError(f'no Windows attributes on {sys.platform}')

    def _registry_dword(name: str) -> int | None:
        return None

    def _token_elevated() -> bool:
        return os.geteuid() == 0

    def _builtin_admin() -> bool:
        return False


SDDL_OF: Callable[[Path], str] = _sddl_of
ATTRIBUTES_OF: Callable[[Path], int] = _attributes_of
REGISTRY_DWORD: Callable[[str], int | None] = _registry_dword
TOKEN_ELEVATED: Callable[[], bool] = _token_elevated
BUILTIN_ADMIN: Callable[[], bool] = _builtin_admin
SUDO_PROBE: Callable[[], int] = _sudo_probe
