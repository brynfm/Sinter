"""A process's command line as it was started (Windows, Linux), and whether it is a `claude -p` run.
Part of sessions.py, one module per area."""

from __future__ import annotations

import sys

from outside_hook_process import _kernel32, PROCESS_QUERY_LIMITED_INFORMATION

PROCESS_COMMAND_LINE_INFORMATION = 60  # NtQueryInformationProcess's class for the command line, Windows 8.1 on


def _windows_arguments(pid: int) -> list[str] | None:
    import ctypes
    from ctypes import wintypes

    class UnicodeString(ctypes.Structure):
        _fields_ = (('Length', wintypes.USHORT), ('MaximumLength', wintypes.USHORT), ('Buffer', ctypes.c_void_p))

    ntdll = ctypes.WinDLL('ntdll')
    ntdll.NtQueryInformationProcess.restype = wintypes.LONG
    ntdll.NtQueryInformationProcess.argtypes = (wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG,
                                                ctypes.POINTER(wintypes.ULONG))
    shell32 = ctypes.WinDLL('shell32')
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    shell32.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    kernel32 = _kernel32()
    kernel32.LocalFree.restype = ctypes.c_void_p
    kernel32.LocalFree.argtypes = (ctypes.c_void_p,)
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        size = wintypes.ULONG()
        ntdll.NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, None, 0, ctypes.byref(size))
        if not size.value:
            return None
        buffer = ctypes.create_string_buffer(size.value)  # a UNICODE_STRING, its text after it in this buffer
        if ntdll.NtQueryInformationProcess(handle, PROCESS_COMMAND_LINE_INFORMATION, buffer, size,
                                           ctypes.byref(size)) != 0:
            return None
        text = UnicodeString.from_buffer(buffer)
        line = ctypes.wstring_at(text.Buffer, text.Length // 2) if text.Buffer else ''
    finally:
        kernel32.CloseHandle(handle)
    count = ctypes.c_int()
    argv = shell32.CommandLineToArgvW(line, ctypes.byref(count))
    if not argv:
        return None
    try:
        return [argv[index] for index in range(count.value)]
    finally:
        kernel32.LocalFree(ctypes.cast(argv, ctypes.c_void_p))


def process_arguments(pid: int) -> list[str] | None:
    """A process's command line as it was started, `argv[0]` first; None when it cannot be read (gone, not ours, or
    a platform not read here)."""
    if sys.platform == 'win32':
        return _windows_arguments(pid)
    if sys.platform.startswith('linux'):
        try:
            with open(f'/proc/{pid}/cmdline', 'rb') as file:
                raw = file.read()
        except OSError:
            return None
        return raw.decode(errors='replace').split('\0')[:-1] or None
    return None


def started_to_print(arguments: list[str]) -> bool:
    """A `claude -p` run: no person at a prompt, whatever its record says. One a session starts inherits the
    session's environment, so its record reads `interactive`, entrypoint `claude-vscode` (j631 live check
    2026-10-27)."""
    return any(word in ('-p', '--print') for word in arguments[1:])
