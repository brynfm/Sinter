"""Render local Windows Zed tasks. The installer verifies files and owns all writes."""

import json
from pathlib import Path, PureWindowsPath
import re


_TASKS = (
    ("Workspace", "menu"),
    ("Roles", "board"),
    ("Jobs", "board --view jobs"),
    ("Requests", "board --view needs"),
    ("New Pi", "launch pi"),
    ("New Claude Code", "launch claude"),
    ("New Codex", "launch codex"),
    ("New Antigravity", "launch agy"),
    ("Resume Pi", "launch pi --resume"),
    ("Resume Claude Code", "launch claude --resume"),
    ("Resume Codex", "launch codex --resume"),
    ("Check tools", "doctor"),
)
_WARNING = "[Console]::WriteLine('The picker can show other projects. Check the folder before resuming.'); "


def _literal(path: Path, suffix: str) -> str:
    """Only simple drive paths safe for both Zed substitution and PowerShell literals."""
    if not isinstance(path, (Path, PureWindowsPath)):
        raise ValueError("Expected a Windows path")
    value = PureWindowsPath(str(path))
    if (not value.is_absolute() or not re.fullmatch(r"[A-Za-z]:", value.drive)
            or value.parts[-1].lower() != suffix):
        raise ValueError("Unexpected Windows executable or script path")
    for part in value.parts[1:]:
        if (not re.fullmatch(r"[\w .-]+", part) or part.endswith((" ", "."))
                or re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]", part.split(".")[0].rstrip(), re.I)):
            raise ValueError("Unsafe Windows path component")
    return str(value)


def render(python: Path, script: Path, token: str, powershell: Path) -> bytes:
    """Return the complete UTF-8 JSON array. Bind to the identity accepted by workspace/start.py."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        raise ValueError("Invalid workspace binding")
    exe = _literal(python, "python.exe")
    entry = _literal(script, "start.py")
    if PureWindowsPath(entry).parent.name.lower() != "workspace":
        raise ValueError("Expected workspace/start.py")
    shell = _literal(powershell, "powershell.exe")
    tasks = []
    for label, args in _TASKS:
        # Zed adds -C to the shell. No task args means it passes this command verbatim.
        # Only cwd uses a Zed variable. The worktree path never becomes PowerShell code.
        warning = _WARNING if args.endswith(" --resume") else ""
        tasks.append({
            "label": "Sinter: " + label,
            "command": f"{warning}& '{exe}' -I -B -S '{entry}' {args} --bound {token}",
            "cwd": "$ZED_WORKTREE_ROOT",
            # Windows PowerShell needs .EXE in PATHEXT to run Python as a console application.
            "env": {"PATHEXT": ".EXE"},
            "shell": {"with_arguments": {"program": shell, "args": ["-NoLogo", "-NoProfile"]}},
            "use_new_terminal": True,
            "allow_concurrent_runs": True,
            "reveal": "always",
            "reveal_target": "center",
            "save": "none",
            "show_command": False,
            "show_summary": False,
        })
    return (json.dumps(tasks, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
