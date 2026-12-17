"""Foreground project starter for an already bound workspace. No launch or trust changes."""
from __future__ import annotations

import argparse
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import os
from pathlib import Path
import re
import stat
import sys

_BASE = Path(__file__).absolute().parent / "starters"
_ERRORS = (OSError, ValueError, RuntimeError, ImportError, KeyError, TypeError, AttributeError, SyntaxError)
_PARTIAL = "Creation incomplete or unverified. Inspect the reviewed destination before trying again."


class _Cancel(Exception):
    pass


class _Refused(Exception):
    pass


def _plain(path, *, file=False):
    item = path.lstat()
    normal = stat.S_ISREG(item.st_mode) and item.st_nlink == 1 if file else stat.S_ISDIR(item.st_mode)
    if not normal or getattr(item, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError()
    if path.resolve(strict=True) != path:
        raise ValueError()
    return item


class _Source(SourceFileLoader):
    """Load only the named installed sources. Do not consult a bytecode cache."""
    def get_code(self, fullname):
        return self.source_to_code(self.get_data(self.path), self.path)


def _load():
    new, stacks = _BASE / "new-project", _BASE / "stacks"
    for directory in (*reversed(_BASE.parents), _BASE, new, stacks, stacks / "stacks"):
        _plain(directory)
    _plain(stacks / "INDEX.md", file=True)
    for page in (stacks / "stacks").glob("*.md"):
        _plain(page, file=True)
    # The installed modules import each other by bare name. Preload all dependencies
    # explicitly, restoring both import tables even if one source fails.
    sources = {"stacks_rules": stacks, "stacks": stacks, "project_folder": new, "project_templates": new}
    saved = {name: sys.modules[name] for name in sources if name in sys.modules}
    before = sys.path[:]
    try:
        for name, folder in sources.items():
            path = folder / (name + ".py")
            _plain(path, file=True)
            spec = spec_from_loader(name, _Source(name, str(path)))
            if spec is None or spec.loader is None:
                raise ImportError()
            module = module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
        return sys.modules["project_templates"]
    finally:
        sys.path[:] = before
        for name in sources:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def _text(value):
    if type(value) is not str or not value or not value.isprintable():
        raise _Refused()
    return value


def _parent(raw, root):
    path = Path(raw)
    if (not path.is_absolute() or raw.startswith(("\\", "//")) or ".." in path.parts
            or path.is_relative_to(root) or (os.name == "nt" and not re.fullmatch("[a-zA-Z]:", path.drive))):
        raise ValueError()
    # The planner owns all Git, existing-project, device, configuration and write checks.
    # Also exclude THIS workspace even when it has no project markers yet.
    identity = root.stat()
    for directory in (*reversed(path.parents), path):
        if os.path.samestat(_plain(directory), identity):
            raise ValueError()
    return path


def menu(check):
    root = Path.cwd()

    def verify():
        if check() is False or Path.cwd() != root:
            raise ValueError("Unavailable")

    def ask(prompt):
        try:
            answer = input(prompt)
        except EOFError:
            raise _Cancel() from None
        verify()
        if not answer.strip() or answer.casefold() == "back":
            raise _Cancel()
        return _text(answer)

    def pick(prompt, choices):
        answer = ask(prompt)
        if not re.fullmatch("[1-9][0-9]{0,5}", answer) or int(answer) > len(choices):
            raise _Refused()
        return choices[int(answer) - 1]

    def request(template=None, *, parent=None, name=None, coordinator=None, apply=None):
        verify()
        args = argparse.Namespace(template=template, parent=parent, name=name, coordinator=coordinator,
                                  apply=apply, inspect=False, json=False)
        try:
            result = kit.request(args, os.environ)
        except kit.project_folder.PartialCreation:
            raise _Refused(_PARTIAL) from None
        except FileExistsError:
            raise _Refused("That folder already exists. Choose a new code name.") from None
        except _ERRORS:
            raise _Refused("Review the current template, code name and local parent outside Git.") from None
        try:
            verify()
        except (ValueError, OSError, RuntimeError):
            if apply is not None:
                print(_PARTIAL)
            raise
        return result

    verify()
    try:
        kit = _load()
    except _ERRORS:
        print("Project starters unavailable. Check the Sinter installation.")
        return
    try:
        listing = request()
        print("\nNew project   /   Enter or back cancels at any prompt")
        if listing["warning"]:
            print(_text(listing["warning"]))
        cards = listing["templates"]
        for number, card in enumerate(cards, 1):
            print(f"  {number:2}  {_text(card['label'])}  /  {_text(card['group'])}")
        card = pick("Template number  ", cards)
        print("\n" + _text(card["label"]) + "  /  " + _text(card["first"]))
        print("Start with one Coordinator; a building session joins once the brief is agreed."
              " Consider these roles later.")
        for row in listing["review"]:
            print("  " + _text(row["role"]) + "  /  " + _text(row["when"]))
        if card["roles"]:
            print("  Other roles to consider  /  " + ", ".join(map(_text, card["roles"])))
        print("\nCoordinator preference only")
        for number, label in enumerate(kit.HARNESS.values(), 1):
            print(f"  {number}  {_text(label)}")
        choice = pick("Preference number  ", list(kit.HARNESS))
        name = ask("Neutral code name (lowercase letters and digits, letter first)  ")
        if not re.fullmatch("[a-z][a-z0-9]{0,254}", name):
            raise _Refused("Use a lowercase code name beginning with a letter.")
        raw = ask("Existing parent outside the current project and Git (absolute path)  ")
        try:
            parent = _parent(raw, root)
        except _ERRORS:
            raise _Refused("Choose an existing ordinary local parent outside this project.") from None
        destination = _text(str(parent / name))
        args = dict(template=card["id"], coordinator=choice, name=name, parent=parent)
        plan = request(**args)
        if (plan["action"] != "plan" or plan["template"] != card or plan["folder"] != destination
                or plan["coordinator"] != choice or not re.fullmatch("[a-f0-9]{64}", plan["token"])):
            raise _Refused()
        print("\nReview   /   " + card["label"] + "   /   " + kit.HARNESS[choice])
        print("New folder  " + destination)
        print("Write only " + _text(plan["file"]) + " with the template, preference and suggested roles.")
        print("No trust, Git setup, installation or session launch. This workspace stays open.")
        if ask("Type CREATE " + name + " to confirm  ") != "CREATE " + name:
            raise _Cancel()
        result = request(**args, apply=plan["token"])
        if (result.get("action") != "created" or result.get("folder") != destination
                or result.get("template") != card or result.get("coordinator") != choice
                or result.get("prompt") != kit.PROMPT):
            raise _Refused(_PARTIAL)
        print("\nCreated  " + destination)
        print("Opening prompt for a future Coordinator chat in that folder")
        print(_text(kit.PROMPT))
    except _Cancel:
        print("Cancelled.")
    except _Refused as error:
        print(str(error) or "Choose a current listed option and review the project again.")
