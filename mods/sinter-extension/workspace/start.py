"""Shared local workspace entry for Sinter, Zed and an ordinary terminal.

Start with python -I -B -S start.py in the project directory. Commands have no
prompt, shell, conversation ID, role, environment or arbitrary option channel.
"""
import argparse
from collections import Counter
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import stat
import sys
import unicodedata


if not (sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site):
    raise SystemExit("Run Sinter Workspace with python -I -B -S.")

# Isolated Python does not import modules from the working directory. Import
# only the companion code installed with this file, even for a local checkout.
HERE = Path(__file__).absolute().parent
if HERE.resolve(strict=True) != HERE:
    raise SystemExit("Open the installed workspace from a local folder without links.")
sys.path.insert(0, str(HERE))
import tools  # noqa: E402
import connection_plan  # noqa: E402
import connectors  # noqa: E402
import machine  # noqa: E402
import sinter_capacity_report  # noqa: E402
from board_viewer import cli, live, snapshot  # noqa: E402


LABELS = {"pi": "Pi", "claude": "Claude Code", "codex": "Codex", "agy": "Antigravity"}
VIEWS = ("sessions", "jobs", "needs")
REFUSAL = "Sinter could not verify this folder or action. Reopen the project and try again."


def require(condition):
    if not condition:
        raise ValueError("Unavailable")


def refusal(error):
    """The one refusal line. A live-read check adds its fixed reason code, never data."""
    reason = error.reason if isinstance(error, snapshot.Unavailable) else None
    return REFUSAL + (f" Reason: {reason}." if reason in live._REASONS else "")


def identity(root):
    """Detect a different working directory or replacement. This never grants membership."""
    require(root.is_absolute() and root.parent != root and ".." not in root.parts)
    name = str(root)
    require(not name.startswith(("\\", "//")) and
            not any(unicodedata.category(c).startswith("C") for c in name))
    if os.name == "nt":
        require(re.fullmatch("[a-zA-Z]:", root.drive))
    keys = []
    for p in (*reversed(root.parents), root):
        item = p.lstat()
        require(stat.S_ISDIR(item.st_mode) and item.st_ino and
                not getattr(item, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        keys.append((item.st_dev, item.st_ino, getattr(item, "st_birthtime_ns", None)))
    require(root.resolve(strict=True) == root)
    return sha256(json.dumps([os.path.normcase(name), keys], separators=(",", ":")).encode("ascii")).hexdigest()


def match(root, token):
    require(isinstance(token, str) and re.fullmatch("[a-f0-9]{64}", token) and
            hmac.compare_digest(identity(root), token))


def interactive():
    return sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty()


def capabilities():
    found = tools.discover()
    enabled = {key: found.get(key) is True for key in LABELS}
    return enabled, sorted(key for key in tools.RESUMABLE if enabled.get(key))


def linked_pin(root, token):
    """Load only an installer-created, machine-local reference. A missing link disables database reads."""
    match(root, token)
    if os.name != "nt":
        return None
    # Only a missing folder or link file is "none"; any later failure is a broken link ("").
    try:
        home = tools._folders()[0]
        target = home / "AppData/Local/sinter/workspace/links" / (token + ".sha256")
        require(not target.is_relative_to(root))
        chain = tuple(snapshot._walk(target.parent))
        meta = target.lstat()
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RuntimeError):
        return ""
    try:
        before = snapshot._fingerprint(meta)
        require(before[1] == 64 and target.resolve(strict=True) == target)
        with target.open("rb") as handle:
            require(snapshot._fingerprint(os.fstat(handle.fileno())) == before)
            raw = handle.read(65)
        require(re.fullmatch(rb"[0-9a-f]{64}", raw))
        require(before == snapshot._fingerprint(target.lstat()) and chain == tuple(snapshot._walk(target.parent)))
        return raw.decode("ascii")
    except (OSError, ValueError, RuntimeError):
        return ""


def live_reader(root, token, links, pin=None, *, titles=True):
    expected = linked_pin(root, token) if pin is None else pin

    def load():
        if not expected or expected != linked_pin(root, token):
            raise snapshot.Unavailable("The local job list is unavailable. Check the project link.")
        view = live.read(root, links=links, expected=expected, titles=titles)
        if expected != linked_pin(root, token):
            raise snapshot.Unavailable("The project link changed. Open the job list again.")
        view["local"] = True
        return view
    return load


def brief(root, token, refs):
    """Small read-only restart check. Keep job text, questions and identity proofs out of chat."""
    require(len(refs) <= 8 and len(set(refs)) == len(refs))
    for ref in refs:
        require(re.fullmatch(r"j[1-9][0-9]{0,18}", ref) and int(ref[1:]) < 2**63)
    match(root, token)
    view = live_reader(root, token, "all", titles=False)()
    jobs = {job["ref"]: job for job in view["jobs"]}
    labels = {owner["key"]: owner["title"] for owner in view["sessions"]}
    counts = Counter(view["requestJobs"].values())
    # A current job can also be held. Never turn "current" into permission to start it.
    chosen = refs or sorted(jobs, key=lambda ref: (not jobs[ref].current, -counts[ref], int(ref[1:])))[:6]
    rows = []
    for ref in chosen:
        if ref not in jobs:
            continue
        label = labels.get(view["jobOwners"].get(ref))
        if not label or label == "Session" or label != jobs[ref]["source"]:
            label = "Unknown"
        rows.append({"job": ref, "recorded_owner": label, "state": jobs[ref]["state"],
                     "linked_requests": counts[ref]})
    match(root, token)
    # Same display check as the editor prompt. Never return the actual binding or accept this as proof.
    check = sha256(str(root).lower().encode("utf-8")).hexdigest()[:16]
    return {"source": "local-database", "read_only": True, "read_at": view["at"], "folder_check": check,
            "visible_open_jobs": len(jobs), "unanswered_requests": len(view["needs"]),
            "without_visible_job_link": len(view["needs"]) - sum(counts.values()),
            "jobs": rows, "other_open_jobs": len(jobs) - len(rows),
            "not_listed": [ref for ref in refs if ref not in jobs]}


def board_view(root, token, view, source="auto", pin=None):
    match(root, token)
    args = ["--project", str(root), "--view", view]
    if source == "saved" or source == "auto" and (view == "sessions" or linked_pin(root, token) is None):
        return cli.main(args)
    return cli.main(args, load=live_reader(root, token, "all", pin))


def status(root, token):
    enabled, resume = capabilities()
    match(root, token)
    try:
        board = snapshot.reader(root, links="all")()
    except snapshot.Unavailable:
        # Launchers don't depend on a board or automation. Never try another root.
        board = None
    match(root, token)
    pin = linked_pin(root, token)
    local = reason = None
    if pin:
        try:
            local = live_reader(root, token, "all", pin)()
        except snapshot.Unavailable as error:
            # Only a fixed code from the live read's closed set goes out, never message text.
            if type(error.reason) is str and error.reason in live._REASONS:
                reason = error.reason
    match(root, token)
    # linked keeps its meaning (a link file exists). linkState tells a link that could not
    # be read ("" from linked_pin) from an empty or refused job list.
    state = "none" if pin is None else "ok" if pin else "broken"
    return {"version": 1, "project": token, "tools": enabled, "resume": resume, "board": board,
            "linked": pin is not None, "linkState": state, "local": local, "localReason": reason}


def start(tool, resume, root, token):
    match(root, token)
    require(interactive() and type(resume) is bool and tool in LABELS)
    found, pickers = capabilities()
    require(found[tool] and (not resume or tool in pickers))
    match(root, token)
    return tools.launch(tool, resume, root)


def connections(root, token, service, change=None):
    match(root, token)
    enabled, _ = capabilities()
    local = tools._folders()[0] / "AppData/Local"
    return connection_plan.view(local, root, token, service, change, enabled, lambda: match(root, token))


def show_connections(root, token):
    """Only explicit setup-list actions write preferences. Guides never run a command."""
    service = "github"
    while True:
        result = connections(root, token, service)
        print("\nProject setup list  /  " + connection_plan.SERVICES[service])
        print("Planning only. Access unknown. Sign-ins and permissions stay unchanged.\n")
        for i, row in enumerate(result["entries"], 1):
            label = "detected" if row["installed"] else "not detected"
            mark = "x" if row["wanted"] else " "
            print(f'  {i}  [{mark}] {row["name"]:<18} {label}')
        print("\n  G GitHub   D Google Drive   M Custom MCP   Q Back")
        choice = input("View steps 1-4, change list with T1-T4, or choose a service  ").strip().lower()
        match(root, token)
        if choice == "q":
            return
        if choice in ("g", "d", "m"):
            service = {"g": "github", "d": "drive", "m": "custom"}[choice]
        elif re.fullmatch("t?[1-4]", choice):
            index = int(choice[-1]) - 1
            row = result["entries"][index]
            if choice.startswith("t"):
                try:
                    connections(root, token, service, (row["id"], result["etag"]))
                except (ValueError, OSError):
                    print("Could not update the list. Check the latest choices and retry.")
                continue
            print("\n" + row["name"] + "  /  " + row["scope"])
            for step in row["steps"]:
                print("  - " + step)
            print(row["notes"])
            links = connectors.catalog({})[index]["docs"]
            name = {"github": "GitHub", "drive": "Drive", "custom": "MCP"}[service]
            print(links.get(name, links.get("Plugins", links["MCP"])))
            input("Press Enter to return  ")


def menu(root, token):
    """The foreground process owns the terminal until it exits. No background service."""
    require(interactive())
    while True:
        match(root, token)
        found, pickers = capabilities()
        print("\nSinter  /  " + root.name + "\n")
        shown = linked_pin(root, token)
        if shown is not None:
            print("  S  Saved board   J  Local jobs   A  Local requests")
        else:
            print("  S  Roles         J  Jobs      A  Requests")
        print()
        for number, tool in enumerate(LABELS, 1):
            note = "" if found[tool] else "  (unavailable)"
            hint = "    R%d  Resume" % number if tool in pickers else ""
            print(f"  {number}  {LABELS[tool]:<17}{note}{hint}")
        print("\n  C  Connections       M  Machine       Q  Exit\n")
        print("  N  New project (choose a template)\n")
        print("Starts a native chat in this folder. Joining a Sinter role is separate.")
        choice = input("Choose  ").strip().lower()
        if choice == "q":
            return 0
        match(root, token)
        if choice == "n":
            import starter_menu
            starter_menu.menu(lambda: match(root, token))
        elif choice == "c":
            show_connections(root, token)
        elif choice == "m":
            machine.menu(lambda: match(root, token))
        elif choice in ("s", "j", "a"):
            view = {"s": "sessions", "j": "jobs", "a": "needs"}[choice]
            if view != "sessions" and shown != linked_pin(root, token):
                print("The job source changed. Check the list and choose again.")
                continue
            source = "saved" if view == "sessions" or shown is None else "live"
            board_view(root, token, view, source, shown)
        elif re.fullmatch(r"r?[1-4]", choice):
            tool = tuple(LABELS)[int(choice[-1]) - 1]
            resume = choice.startswith("r")
            if not found[tool] or (resume and tool not in pickers):
                print("That command is unavailable here.")
                continue
            if resume:
                print("Check the folder before resuming. The picker can show other projects.", flush=True)
            code = start(tool, resume, root, token)
            if code:
                print(f"{LABELS[tool]} exited with code {code}.")
        else:
            print("Choose a listed option.")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid workspace command. Use --help to list supported options.\n")


def options(argv):
    parser = Parser(prog="sinter-workspace", allow_abbrev=False,
                    description="Open local sessions or a native agent in this project.")
    commands = parser.add_subparsers(dest="action")
    for action in ("status", "brief", "board", "launch", "menu", "doctor", "binding", "database-binding", "connections", "machine", "capacity"):
        p = commands.add_parser(action, allow_abbrev=False)
        p.add_argument("--bound", help=argparse.SUPPRESS)
        if action == "brief":
            p.add_argument("jobs", nargs="*", metavar="jN", help="Check up to eight job IDs, or show up to six current or requested jobs first")
        if action == "database-binding":
            p.add_argument("--expected", help=argparse.SUPPRESS)
        if action == "connections":
            p.add_argument("--json", action="store_true")
            p.add_argument("--service", choices=connection_plan.SERVICES, default="github")
            p.add_argument("--toggle", choices=LABELS, help=argparse.SUPPRESS)
            p.add_argument("--etag", help=argparse.SUPPRESS)
        if action == "launch":
            p.add_argument("tool", choices=LABELS)
            p.add_argument("--resume", action="store_true", help="Open the native conversation picker")
        if action == "board":
            p.add_argument("--view", choices=VIEWS, default="sessions")
            p.add_argument("--source", choices=("auto", "live", "saved"), default="auto")
    return parser.parse_args(argv)


def main(argv=None):
    args = options(argv)
    root = Path.cwd()
    token = identity(root)
    if getattr(args, "bound", None) is not None:
        match(root, args.bound)
        token = args.bound
    if args.action == "binding":
        print(token)
        return 0
    if args.action == "database-binding":
        pin = live.binding(root)
        if args.expected is not None:
            require(re.fullmatch("[a-f0-9]{64}", args.expected) and hmac.compare_digest(pin, args.expected))
        live.read(root, expected=pin)
        match(root, token)
        print(pin)
        return 0
    if args.action in ("machine", "capacity"):
        require(args.bound)
        row = machine.sample() if args.action == "machine" else sinter_capacity_report.snapshot()
        match(root, token)
        print(json.dumps(row, allow_nan=False, separators=(",", ":")))
        return 0
    if args.action == "connections":
        change = None
        if args.toggle is not None or args.etag is not None:
            require(args.bound and args.json and args.toggle and args.etag)
            change = args.toggle, args.etag
        result = connections(root, token, args.service, change)
        if args.json:
            print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
        else:
            print(connection_plan.SERVICES[args.service] + "  /  Setup list only. Access unknown.")
            for row in result["entries"]:
                print(("[x] " if row["wanted"] else "[ ] ") + row["name"] + "  /  " + row["scope"])
                for step in row["steps"]:
                    print("    " + step)
        return 0
    if args.action == "doctor":
        enabled, resume = capabilities()
        for key, name in LABELS.items():
            state = "ready" if enabled[key] else "unavailable"
            if key in resume:
                state += " with resume picker"
            print(f"{name:<16} {state}")
        return 0
    if args.action == "brief":
        print(json.dumps(brief(root, token, args.jobs), ensure_ascii=True, separators=(",", ":")))
        return 0
    if args.action == "status":
        print(json.dumps(status(root, token), ensure_ascii=True, separators=(",", ":")))
        return 0
    if args.action == "board":
        return board_view(root, token, args.view, args.source)
    if args.action == "launch":
        return start(args.tool, args.resume, root, token)
    return menu(root, token)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except (ValueError, OSError, EOFError, RuntimeError, KeyError, snapshot.Unavailable) as error:
        print(refusal(error), file=sys.stderr)
        raise SystemExit(2) from None
