"""Prepare project-local Zed tasks using the same installed terminal code as VS Code.

Run python -I -B -S <path-to-this-file> in the desired project root for a plan.
--apply installs the exact runtime and tasks. --verify only checks the result.
--upgrade accepts only the unchanged output of this installer. --link-live
links the existing job database for local viewing. No Sinter membership changes.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "mods/sinter-extension/workspace"
sys.path.insert(0, str(HERE))
try:
    from sinter_zed import render
    from sinter_starter_files import STARTERS
finally:
    sys.path.pop(0)

LEGACY = ("start.py", "tools.py", *(f"board_viewer/{name}.py" for name in (
    "__init__", "cli", "demo", "display_text", "keyboard", "projection", "snapshot", "timestamps", "view"
)))
WITH_DATABASE = (*LEGACY, "board_viewer/live.py")
WITH_CONNECTIONS = (*WITH_DATABASE, "connectors.py", "connection_plan.py")
WITH_MACHINE = (*WITH_CONNECTIONS, "machine.py")
WITH_CAPACITY = (*WITH_MACHINE, "sinter_capacity.py", "sinter_capacity_read.py",
                 "sinter_capacity_report.py", "apu-families.json")
FILES = (*WITH_CAPACITY, "starter_menu.py", *STARTERS)


def source_for(name):
    return STARTERS.get(name, SOURCE / name)


def require(condition):
    if not condition:
        raise ValueError("Existing file, folder or installation does not match the plan.")


def system_shell():
    # The Windows system copy also has a hard link in the component store.
    import ctypes
    system = ctypes.create_unicode_buffer(32768)
    kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
    require(0 < kernel.GetSystemDirectoryW(system, len(system)) < len(system))
    return Path(system.value) / "WindowsPowerShell/v1.0/powershell.exe"


def ordinary(path, *, file=False):
    require(path.is_absolute() and not str(path).startswith(("\\", "//")) and ".." not in path.parts)
    for p in (*reversed(path.parents), path):
        info = p.lstat()
        require(not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        if file and p == path:
            require(stat.S_ISREG(info.st_mode) and (info.st_nlink == 1 or
                    (os.name == "nt" and path.name.casefold() == "powershell.exe" and path == system_shell())))
        else:
            require(stat.S_ISDIR(info.st_mode))
    require(path.resolve(strict=True) == path)
    return path


def binding(project, database=False, *, expected=None):
    """Ask the installed code to check this directory or an existing local database."""
    entry = ordinary(SOURCE / "start.py", file=True)
    command = "database-binding" if database else "binding"
    args = [sys.executable, "-I", "-B", "-S", str(entry), command]
    if expected is not None:
        require(database and re.fullmatch("[a-f0-9]{64}", expected))
        args.extend(["--expected", expected])
    p = subprocess.run(args,
                       cwd=ordinary(project), capture_output=True, stdin=subprocess.DEVNULL,
                       shell=False, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    require(not p.returncode and not p.stderr and re.fullmatch(rb"[a-f0-9]{64}\r?\n", p.stdout))
    return p.stdout.decode("ascii").strip()


def ensure(directory):
    if not os.path.lexists(directory):
        ordinary(directory.parent)
        directory.mkdir()
    ordinary(directory)


def verify_tree(directory, files):
    ordinary(directory)
    # Walk expected directories only. Reject links and unexpected children before descending.
    expected = {Path("."): set()}
    for name in files:
        child = Path(name)
        for parent in child.parents:
            expected.setdefault(parent, set()).add(child.name)
            child = parent
    for relative in sorted(expected, key=lambda p: len(p.parts)):
        folder = ordinary(directory / relative)
        require({p.name for p in folder.iterdir()} == expected[relative])
    for name, content in files.items():
        require(ordinary(directory / name, file=True).read_bytes() == content)


def identifier(payload):
    digest = hashlib.sha256()
    for name, body in payload.items():
        digest.update(name.encode("ascii") + b"\0" + hashlib.sha256(body).digest())
    return digest.hexdigest()[:20]


def exact_file(path, data):
    if not os.path.lexists(path):
        ordinary(path.parent)
        with path.open("xb") as f:
            f.write(data)
    require(ordinary(path, file=True).read_bytes() == data)


def previous_runtime(base, task_bytes, exe, token, shell):
    """Only accept a prior content-addressed copy with the exact generated task set."""
    require(len(task_bytes) <= 65536)
    candidates = set(re.findall(rb'(?<![a-f0-9])([a-f0-9]{20})(?![a-f0-9])', task_bytes))
    require(len(candidates) == 1)
    key = candidates.pop().decode("ascii")
    directory = base / key / "workspace"
    require(render(exe, directory / "start.py", token, shell) == task_bytes)
    ordinary(directory)
    names = LEGACY
    if os.path.lexists(directory / "board_viewer/live.py"):
        names = WITH_DATABASE
        if os.path.lexists(directory / "connectors.py"):
            names = WITH_CONNECTIONS
            if os.path.lexists(directory / "machine.py"):
                names = WITH_MACHINE
                if os.path.lexists(directory / "sinter_capacity.py"):
                    names = FILES if os.path.lexists(directory / "starter_menu.py") else WITH_CAPACITY
    payload = {}
    for name in names:
        f = ordinary(directory / name, file=True)
        require(f.stat().st_size <= 1024 * 1024)
        payload[name] = f.read_bytes()
    require(identifier(payload) == key)
    verify_tree(directory, payload)


def update_tasks(base, target, content, before, project, token):
    ensure(base / "recovery")
    backup = base / "recovery" / (hashlib.sha256(before).hexdigest() + ".json")
    exact_file(backup, before)
    with TemporaryDirectory(dir=ordinary(target.parent), prefix=".sinter-upgrade-") as tmp:
        stage = ordinary(Path(tmp)) / "tasks.json"
        exact_file(stage, content)
        require(binding(project) == token)
        require(ordinary(target, file=True).read_bytes() == before)
        os.replace(stage, target)


def configure(project, local, shell, mode, *, upgrade=False, link=False):
    require(os.name == "nt" and mode in ("plan", "apply", "verify"))
    ordinary(project)
    ordinary(project / ".git", file=(project / ".git").is_file())
    ordinary(local)
    require(not local.is_relative_to(project) and not project.is_relative_to(local))
    exe = ordinary(Path(sys.executable), file=True)
    ordinary(shell, file=True)
    require(not exe.is_relative_to(project) and not shell.is_relative_to(project))
    payload = {name: ordinary(source_for(name), file=True).read_bytes() for name in FILES}
    # Tasks point to a verified installation, never a mutable project entry point.
    base = local / "sinter" / "workspace"
    directory = base / identifier(payload) / "workspace"
    entry = directory / "start.py"
    token = binding(project)
    pin = None
    reference = base / "links" / (token + ".sha256")
    content = render(exe, entry, token, shell)
    target = project / ".zed/tasks.json"
    if os.path.lexists(target.parent):
        ordinary(target.parent)
    exists = os.path.lexists(target)
    previous = None
    if exists:
        require(ordinary(target, file=True).stat().st_size <= 65536)
        before = target.read_bytes()
        if before != content:
            require(upgrade and mode != "verify")
            previous_runtime(base, before, exe, token, shell)
            previous = before
    for part in (base.parent, base, directory.parent):
        if os.path.lexists(part):
            ordinary(part)
        else:
            break
    if os.path.lexists(directory.parent):
        verify_tree(directory, payload)
    if link:
        expected = None
        if os.path.lexists(reference.parent):
            ordinary(reference.parent)
        if os.path.lexists(reference):
            require(ordinary(reference, file=True).stat().st_size == 64)
            expected = reference.read_bytes().decode("ascii")
            require(re.fullmatch("[a-f0-9]{64}", expected))
        else:
            require(mode != "verify")
        # A replacement database must be refused before the first byte is read.
        pin = binding(project, database=True, expected=expected).encode("ascii")
        require(expected is None or expected.encode("ascii") == pin)
        require(binding(project) == token)
    if mode == "plan":
        return entry
    if mode == "apply":
        ensure(base.parent)
        ensure(base)
        if not os.path.lexists(directory.parent):
            with TemporaryDirectory(dir=base, prefix="stage-") as scratch:
                stage = ordinary(Path(scratch)) / "payload"
                work = stage / "workspace"
                for name, body in payload.items():
                    (work / name).parent.mkdir(parents=True, exist_ok=True)
                    with (work / name).open("xb") as f:
                        f.write(body)
                verify_tree(work, payload)
                ordinary(base)
                # Windows rename fails if the destination exists.
                stage.rename(directory.parent)
        verify_tree(directory, payload)
        require(binding(project) == token)
        ensure(target.parent)
        if not exists:
            exact_file(target, content)
        elif previous is not None:
            update_tasks(base, target, content, previous, project, token)
        if pin is not None:
            require(binding(project, database=True, expected=pin.decode("ascii")).encode("ascii") == pin)
            ensure(reference.parent)
            exact_file(reference, pin)
    verify_tree(directory, payload)
    require(ordinary(target, file=True).read_bytes() == content and binding(project) == token)
    if pin is not None:
        require(ordinary(reference, file=True).read_bytes() == pin)
    return entry


def main():
    if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode and os.name == "nt"):
        raise SystemExit("Use python -I -B -S on Windows.")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--verify", action="store_true")
    parser.add_argument("--upgrade", action="store_true", help="Replace unchanged Sinter tasks after saving a copy")
    parser.add_argument("--link-live", action="store_true", help="Link this project's existing job database for viewing")
    args = parser.parse_args()
    action = "apply" if args.apply else "verify" if args.verify else "plan"
    try:
        home = Path.home()
        local = home / "AppData/Local"
        shell = system_shell()
        entry = configure(Path.cwd(), local, shell, action, upgrade=args.upgrade, link=args.link_live)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError):
        raise SystemExit("Could not verify this local Windows project or installation. "
                         "Keep existing tasks and check the folder and file identities.") from None
    print({"plan": "Plan only. No files written.", "apply": "Installed and verified.", "verify": "Verified."}[action])
    print("Workspace runtime", entry)
    print("Zed project tasks", Path.cwd() / ".zed/tasks.json")
    if args.link_live:
        print("Includes a local view of the linked job database. No authority to change jobs.")


if __name__ == "__main__":
    main()
