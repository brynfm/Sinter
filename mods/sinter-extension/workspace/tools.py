"""Fixed Windows terminal routes. The caller owns workspace trust and user consent."""

from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import unicodedata


# Native lists can extend beyond this folder. Only the user chooses a session.
_PICKERS = {"pi": "--resume", "claude": "--resume", "codex": "resume"}
RESUMABLE = frozenset(_PICKERS)
_TOOLS = (*_PICKERS, "agy")
# The only parent settings a child sees, each when set and checked. Proxies and certificates
# reach the API behind an inspecting proxy; config folders keep the user's login and hooks.
_PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
_CONFIGS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "PI_CODING_AGENT_DIR")
_FOLDERS = ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", *_CONFIGS)
# ProgramData comes from Windows and SystemDrive must name the Windows folder's drive:
# a project-controlled terminal must not point either into the project.
_NAMES = ("SystemDrive", "ProgramData", "USERNAME", "COMPUTERNAME", "PATHEXT")
_PATHEXT = re.compile(r"(\.[A-Za-z0-9]{1,8})(;\.[A-Za-z0-9]{1,8})*")
_VALUE_LIMIT = 4096


def _shell_folder(csidl: int) -> Path:
    if os.name != "nt":
        raise OSError("Unsupported platform")
    import ctypes
    shell = ctypes.WinDLL("shell32.dll", winmode=0x800)  # LOAD_LIBRARY_SEARCH_SYSTEM32
    buf = ctypes.create_unicode_buffer(260)
    if shell.SHGetFolderPathW(None, csidl, None, 0, buf) != 0:
        raise OSError("Folder unavailable")
    return Path(buf.value)


def _folders() -> tuple[Path, Path, Path]:
    """Use Windows' profile, Program Files and Windows folders, never PATH or npm config."""
    return _shell_folder(0x28), _shell_folder(0x26), _shell_folder(0x24)


def _program_data() -> Path:
    return _shell_folder(0x23)  # CSIDL_COMMON_APPDATA


def _local(path: Path) -> bool:
    if not path.is_absolute() or ".." in path.parts:
        return False
    if os.name == "nt":
        import ctypes
        if len(path.drive) != 2 or path.drive[1] != ":" or ctypes.windll.kernel32.GetDriveTypeW(path.anchor) != 3:
            return False
    return path.resolve(strict=True) == path


def _command(tool: str, folders: tuple[Path, Path, Path], root: Path | None) -> list[str]:
    home, programs, _ = folders

    def installed(path: Path) -> str:
        if (root is not None and path.is_relative_to(root)) or not _local(path) or not path.is_file():
            raise OSError("Unavailable installation")
        return str(path)

    if tool == "claude":
        native = home / ".local/bin/claude.exe"
        if os.path.lexists(native):
            return [installed(native)]  # present but odd: refused, never passed over
        # No native install: its npm package, under the same checks as Pi and Codex.
    if tool == "agy":
        return [installed(home / "AppData/Local/agy/bin/agy.exe")]

    def package(folder: Path, name: str) -> dict:
        with open(installed(folder / "package.json"), "rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Oversized package metadata")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("name") != name:
            raise ValueError("Unexpected package")
        return data

    node = installed(programs / "nodejs/node.exe")
    name, entry = {"pi": ("@earendil-works/pi-coding-agent", "dist/bundle/cli.js"),
                   "codex": ("@openai/codex", "bin/codex.js"),
                   "claude": ("@anthropic-ai/claude-code", "cli.js")}[tool]
    directory = home / "AppData/Roaming/npm/node_modules" / name
    metadata = package(directory, name)
    if metadata.get("bin") != {tool: entry}:
        raise ValueError("Unexpected npm entry point")
    if tool == "codex":
        # The npm wrapper needs its platform package as well as Node.
        platform = "@openai/codex-win32-x64"
        native = directory / "node_modules" / platform
        binary = package(native, name)
        deps = metadata.get("optionalDependencies")
        version = binary.get("version")
        if (binary.get("os") != ["win32"] or binary.get("cpu") != ["x64"]
                or not isinstance(version, str) or not version.endswith("-win32-x64")
                or not isinstance(deps, dict) or deps.get(platform) != f"npm:{name}@{version}"):
            raise ValueError("Unexpected Codex platform package")
        installed(native / "vendor/x86_64-pc-windows-msvc/bin/codex.exe")
    return [node, installed(directory / entry)]


def discover() -> dict[str, bool]:
    found = dict.fromkeys(_TOOLS, False)
    try:
        folders = _folders()
    except OSError:
        return found
    for tool in _TOOLS:
        try:
            _command(tool, folders, None)
        except (OSError, ValueError, RuntimeError):
            continue
        found[tool] = True
    return found


def _text(value: str | None) -> bool:
    # No control, format or line and paragraph separator characters.
    return (isinstance(value, str) and 0 < len(value) <= _VALUE_LIMIT
            and not any(unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp")
                        for c in value))


def _outside(value: str, root: Path) -> bool:
    """An absolute local path, outside the project, with no links. Missing or relative fails."""
    try:
        path = Path(value)
        return os.pathsep not in value and not path.is_relative_to(root) and _local(path)
    except (OSError, ValueError, RuntimeError):
        return False


def _safe_folder(path: Path, root: Path) -> bool:
    try:
        return os.pathsep not in str(path) and not path.is_relative_to(root) and _local(path)
    except (OSError, RuntimeError):
        return False


def _shaped(name: str, value: str, windows: Path) -> bool:
    if name == "SystemDrive":
        return bool(re.fullmatch("[A-Za-z]:", value)) and value.upper() == windows.drive.upper()
    if name == "PATHEXT":
        return bool(_PATHEXT.fullmatch(value))
    if name in ("USERNAME", "COMPUTERNAME"):
        return not any(c in value for c in "\\/:")
    return True  # proxies: text checks only


def _inherited(root: Path, windows: Path) -> dict[str, str]:
    """The listed parent settings that pass their checks. A failing value is dropped, never repaired."""
    # Windows names ignore case: one entry each. Elsewhere lower-case proxies are their own names.
    proxies = _PROXIES if os.name == "nt" else (*_PROXIES, *(name.lower() for name in _PROXIES))
    passed = {}
    for name in (*proxies, *_NAMES, *_FOLDERS):
        if name == "ProgramData":
            continue  # never the parent's: see _environment
        value = os.environ.get(name)
        if name in _FOLDERS:
            config = name in _CONFIGS
            # A config folder holding the project would load project files as user config.
            if _text(value) and _outside(value, root) and not (config and root.is_relative_to(Path(value))):
                passed[name] = str(Path(value))
            elif value is not None:
                # The user set it and expects it: say so, never echo the value.
                kind = "folder" if config else "file"
                print(f"{name} ignored: not a safe {kind} outside this project.", file=sys.stderr)
        elif _text(value) and _shaped(name, value, windows):
            passed[name] = value
    return passed


def _environment(folders: tuple[Path, Path, Path], root: Path) -> dict[str, str]:
    # Start fresh: only _inherited's checked names and Windows' own ProgramData. No parent
    # session identity, credentials, provider overrides or Node preload.
    home, programs, windows = folders
    system = windows / "System32"
    tmp = home / "AppData/Local/Temp"
    python = Path(sys.executable)
    if not python.is_absolute():
        raise OSError("Unknown interpreter")
    python = python.resolve(strict=True)
    if not python.is_file() or (os.name == "nt" and python.name.lower() != "python.exe"):
        raise OSError("Unsupported interpreter")
    paths = [p for p in (python.parent, system, windows, system / "WindowsPowerShell/v1.0",
                         programs / "Git/cmd", programs / "Git/bin", programs / "nodejs") if p.is_dir()]
    if not all(_safe_folder(p, root) for p in paths):
        raise OSError("Unsafe child search path")
    # User bins last (hooks call claude, gh, npm tools), optional: an odd one is left out.
    paths += [p for p in (home / ".local/bin", home / "AppData/Roaming/npm") if p.is_dir() and _safe_folder(p, root)]
    try:
        data = str(_program_data())
        program_data = {"ProgramData": data} if _text(data) and _outside(data, root) else {}
    except OSError:
        program_data = {}  # unavailable: left out, never the parent's value
    return {
        **_inherited(root, windows), **program_data,
        "SystemRoot": str(windows), "WINDIR": str(windows), "ComSpec": str(system / "cmd.exe"),
        "USERPROFILE": str(home), "HOME": str(home), "ProgramFiles": str(programs),
        "APPDATA": str(home / "AppData/Roaming"), "LOCALAPPDATA": str(home / "AppData/Local"),
        "TMP": str(tmp), "TEMP": str(tmp), "NoDefaultCurrentDirectoryInExePath": "1",
        "PATH": os.pathsep.join(map(str, paths)), "PYTHONUTF8": "1", "TERM": "xterm-256color",
        **({"NO_COLOR": "1"} if "NO_COLOR" in os.environ else {"COLORTERM": "truecolor"}),
    }


@contextmanager
def _pin_root(root: Path, original: os.stat_result):
    # Keep the Windows directory open without FILE_SHARE_DELETE through CreateProcess.
    # The caller checks trust before launch. Check identity again after tool resolution.
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32.dll", use_last_error=True)
        create = kernel.CreateFileW
        create.restype = wintypes.HANDLE
        # FILE_LIST_DIRECTORY makes the sharing restriction effective even without reading entries.
        handle = create(str(root), 1, 3, None, 3, 0x02000000, None)  # OPEN_EXISTING, BACKUP_SEMANTICS
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not original.st_ino or not _local(root) or not os.path.samestat(original, root.stat()):
            raise OSError("Workspace changed")
        yield
    finally:
        if os.name == "nt":
            kernel.CloseHandle(wintypes.HANDLE(handle))


def _interactive() -> bool:
    return all(stream is not None and stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def launch(tool: str, resume: bool, root: Path) -> int:
    """Wait in this terminal. Return 2 for invalid requests, 126 for unavailable launches."""
    if (type(tool) is not str or tool not in _TOOLS or type(resume) is not bool
            or (resume and tool not in RESUMABLE) or not isinstance(root, Path)):
        return 2
    try:
        folders = _folders()
        if not _interactive() or not _local(root) or not root.is_dir():
            return 2
        original = root.stat()
        argv = _command(tool, folders, root)
        if resume:
            argv.append(_PICKERS[tool])
        env = _environment(folders, root)
        ignore_ctrl_c = None
        if os.name == "nt":
            import ctypes
            ignore_ctrl_c = ctypes.WinDLL("kernel32.dll", use_last_error=True).SetConsoleCtrlHandler
        # Set up before spawning so failure cannot orphan a child. A Python handler
        # stays in the parent, whereas SIG_IGN can disable Ctrl+C in the child too.
        previous = signal.signal(signal.SIGINT, lambda *_: None)
        try:
            with _pin_root(root, original):
                child = subprocess.Popen(argv, executable=argv[0], cwd=root, env=env, shell=False)
            # Only after spawn: the child must still receive Ctrl+C. Keep the parent's
            # copy out of Python's console input handling until the child exits.
            ignored = ignore_ctrl_c and ignore_ctrl_c(None, True)
            try:
                code = child.wait()
            finally:
                if ignored and not ignore_ctrl_c(None, False):
                    raise ctypes.WinError(ctypes.get_last_error())
        finally:
            signal.signal(signal.SIGINT, previous)
        return 130 if code == 0xC000013A else code
    except (OSError, ValueError, RuntimeError):
        return 126
