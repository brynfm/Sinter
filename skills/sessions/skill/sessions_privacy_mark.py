"""`privacy mark` / `privacy unmark` (j277 T9; spec D22, D24; plan P7, P9, P10): mark a path of this git repo private at
a level. A mark = a privacy.json `private` entry (pattern P10), the same pattern as a .gitignore line, Claude Code's
Read deny in the repo's .claude/settings.json and, for a repo inside a workspace (P9: sessions there load no inner
repo settings), in the workspace's settings too, prefixed with the repo's path from there; and the
private-paths block (D24) in the project's instruction file (AGENTS.md or CLAUDE.md). Works with privacy mode off: no
lists or hooks needed. A plan by default; `--apply` writes each file through privacy_hooks_install.apply_changes
(bytes still as planned, temp + replace); `git rm --cached` of tracked files only on `--untrack`. `unmark`: terminal only. The `private:` check line. Patterns, deny rules, the
workspace and file bytes: sessions_privacy_paths.
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from typing import Any

import sessions_privacy as privacy  # a cycle (it registers these verbs): its attributes are read at call time only
import sessions_privacy_report as report
from outside_hook_privacy import CONFIG, LEVELS, ConfigUnreadable, Level, check_pattern, level_value, marks_at, \
    matches
from privacy_commits import GitFailed, mode_of, run_git
from privacy_config import config_bytes
from privacy_hooks_install import CHANGED, Change, apply_changes
from sessions_base import Refusal
from sessions_claude_md import block_problem, both_refusals, file_label, project_file, project_state, remove_section, \
    section_hash, write_section
from sessions_own_folder import outside_problem, refuse_outside
from sessions_own_store import refuse_foreign_store
from sessions_privacy_paths import GLOB_CHARS, SETTINGS, SettingsUnreadable, _bytes, _fold, _gitignore_change, \
    _json_bytes, _prefix, _same, deny_of, deny_rule, mark_pattern, read_settings, stale_rules, workspace_of

DEFAULT_FOLDER = 'private'  # `mark` with no path creates and marks it (D22)
LOWERING = ('`mark` never lowers a mark. Lowering is the owner\'s: sessions.py privacy lower PATH --level L in your '
            'own terminal, through the machine store\'s admin prompt (no store: every mark counts restricted).')  # P7
GLOB_WARNING = ('warning: a glob also covers stand-ins and outputs that match it (an --out matching a mark is refused); '
                'mark their folder instead where you can')
TRACKED = ("warning: {count} tracked file(s) under it are in git history (history is the owner's call); --apply "
           '--untrack also takes them out of the index (git rm --cached; the files stay on disk)')
SETTINGS_FIX = '{file}: {why}, left as it is; fix: make it a JSON object with a permissions.deny list, then {need}'
SETTINGS_LINKED = '{file} is a link, left as it is; fix: put a real file there with its contents copied into it, then {need}'
UNMARKED_PRIVATE = 'private: `private/` not marked; fix: sessions.py privacy mark private --apply'
MARK_FIX = 'sessions.py privacy mark <path> --apply again for each path in .claude/privacy.json `private`'
CREATED = 'created'  # privacy.json: files and folders mark made (path from the repo, a folder ends `/`) (final-b M3)
MADE_GONE = 'removed (mark made it; nothing left in it)'


@dataclass
class Plan:
    """What `mark` or `unmark` writes: file changes, lines that say them, the block's fate, tracked files."""
    top: Path
    pattern: str
    level: Level
    changes: list[Change] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)  # str(path) -> path as shown
    warnings: list[str] = field(default_factory=list)
    refused: list[str] = field(default_factory=list)  # a settings file left as it is, with its fix
    tracked: list[str] = field(default_factory=list)  # tracked files the mark covers: git rm --cached on yes only
    create: Path | None = None  # the folder `mark` with no path makes
    block: str = 'same'  # the private-paths block: write, remove or same
    secrets: set[str] = field(default_factory=set)  # rules and the workspace prefix: hidden when nothing can mask
    kept: list[str] = field(default_factory=list)  # unmark: the marks left, whose deny lines stay
    recorded: set[str] = field(default_factory=set)  # workspace rules this repo's marks wrote: only these go as stale
    removes: list[tuple[Path, bytes]] = field(default_factory=list)  # unmark: files mark made, left empty: deleted
    folders: list[Path] = field(default_factory=list)  # unmark: folders mark made: removed when empty

    def add(self, change: Change | None, line: str) -> None:
        if change is not None:
            self.changes.append(change)
            self.said.append(line)


def _config_of(top: Path) -> tuple[bytes | None, dict[str, Any] | None]:
    """privacy.json's bytes and object, read once: the plan's `before` is what was parsed."""
    refuse_outside(top, top / CONFIG, replaced=True)
    before = _bytes(top / CONFIG)
    if before is None:
        return None, None
    try:
        data = json.loads(before.decode('utf-8'))
        entries = data.get('private', []) if isinstance(data, dict) else None
        if not isinstance(entries, list) or not all(isinstance(entry, dict) and isinstance(entry.get('path'), str)
                                                    for entry in entries):
            raise ValueError('`private` is not a list of {path, level}')
        for entry in entries:
            check_pattern(entry['path'])
    except (UnicodeDecodeError, ValueError, ConfigUnreadable) as error:
        raise Refusal(f'{CONFIG} cannot be read ({type(error).__name__}): fix or remove it, then run again.') from None
    return before, data


def _added(entry: Mapping[str, Any]) -> tuple[bool, list[str]]:
    """An entry's `added` record: whether mark added its .gitignore line, the settings files (path from the repo) it
    added the deny to. No record (a hand-written entry) = nothing added: unmark keeps every line."""
    record = entry.get('added')
    record = record if isinstance(record, dict) else {}
    deny = record.get('deny')
    return record.get('gitignore') is True, [place for place in (deny if isinstance(deny, list) else [])
                                             if isinstance(place, str)]


def _rules(entry: Mapping[str, Any]) -> list[str]:
    """The workspace rule texts mark wrote for this entry (final-b M1: a stale-looking line not among them is the
    user's own and stays)."""
    record = entry.get('added')
    rules = record.get('rules') if isinstance(record, dict) else None
    return [rule for rule in (rules if isinstance(rules, list) else []) if isinstance(rule, str)]


def _recorded(config: Mapping[str, Any] | None) -> set[str]:
    entries = (config or {}).get('private')
    return {rule for entry in (entries if isinstance(entries, list) else []) if isinstance(entry, dict)
            for rule in _rules(entry)}


def _created(config: Mapping[str, Any] | None) -> list[str]:
    made = (config or {}).get(CREATED)
    return [path for path in (made if isinstance(made, list) else []) if isinstance(path, str)]


def _made(plan: Plan, config_new: bool) -> list[str]:
    """final-b M3: what this mark makes, path from the repo: files planned over no file (privacy.json when new), the
    folders missing above them, `private/`."""
    paths = [change.path for change in plan.changes if change.before is None]
    paths += [plan.top / CONFIG] if config_new else []
    made = []
    for path in paths:
        made += ([_label(plan.top, path.parent) + '/'] if not path.parent.exists() else []) + [_label(plan.top, path)]
    return made + ([DEFAULT_FOLDER + '/'] if plan.create is not None else [])


def _left_empty(name: str, data: bytes) -> bool:
    """A file mark made holds nothing but what mark wrote, emptied: a blank .gitignore, settings with an empty deny,
    privacy.json with mode off and no mark (its block hashes and record only)."""
    if name == '.gitignore':
        return not data.strip()
    try:
        value = json.loads(data.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError):
        return False
    if not isinstance(value, dict):
        return False
    if name == Path(CONFIG).name:
        return set(value) <= {'version', 'mode', 'private', 'blocks', CREATED} and value.get('mode') is False \
            and value.get('private') == []
    permissions = value.get('permissions', {})
    return set(value) <= {'permissions'} and isinstance(permissions, dict) and set(permissions) <= {'deny'} \
        and permissions.get('deny', []) == []


def _absolute(relative: str) -> bool:
    return Path(relative).is_absolute() or PureWindowsPath(relative).anchor != '' or relative.startswith(('/', '\\'))


def _confined(plan: Plan, relative: str) -> Path | None:
    """final-d N2: `created` is read from a tracked file: an entry counts only when it stays under the repo or its
    workspace (mark makes files in both), itself no link; an absolute path or a `..` out of both is not one mark made.
    The path judged is the one returned: `..` is folded first, so no link before one can change what it means."""
    if _absolute(relative):
        return None
    path = Path(os.path.normpath(plan.top / relative))
    for root in (plan.top, workspace_of(plan.top)):
        if root is not None and Path(root) in path.parents:
            return path if outside_problem(Path(root), path, replaced=True) is None else None
    return None


def _removals(plan: Plan, created: list[str]) -> None:
    """final-b M3: unmark of the last mark deletes each file mark made that the plan leaves empty, and each folder it
    made once empty (as remove_section deletes an instruction file made for the block)."""
    after = {os.path.normcase(os.path.abspath(change.path)): change.after for change in plan.changes}
    for relative in created:
        path = _confined(plan, relative)
        if path is None:
            plan.warnings.append(f'{CONFIG} `{CREATED}`: an entry outside the repo and its workspace kept, not '
                                 f'removed ({"an absolute path" if _absolute(relative) else relative})')
            continue
        if relative.endswith('/'):
            plan.folders.append(path)
            continue
        key = os.path.normcase(os.path.abspath(path))
        try:
            data = after[key] if key in after else _bytes(path)
        except Refusal:
            continue  # unreadable: kept
        if data is not None and _left_empty(path.name, data):
            plan.removes.append((path, data))
            plan.said.append(f'{_label(plan.top, path)}: {MADE_GONE}')


def _config_change(top: Path, before: bytes | None, data: dict[str, Any]) -> Change | None:
    after = config_bytes(data)
    return None if after == before else Change(top / CONFIG, 'file', before, after)


def _settings_piece(plan: Plan, path: Path, label: str, add: list[str], drop: list[str],
                   leave: Collection[str] = ()) -> bool:
    """One settings file's deny list: `add` appended when missing, `drop` taken out; `leave` (unmark: lines mark did not
    add) stays and is said. Unreadable -> refused with its fix. True when a rule of `add` was missing (mark adds it)."""
    need = (f'run again (it should deny {", ".join(add)})' if add else
            f'take {", ".join(drop)} out of it by hand')
    if (add or drop) and outside_problem(path.parent.parent, path, replaced=True) is not None:
        plan.refused.append(SETTINGS_LINKED.format(file=label, need=need))
        return False
    try:
        before, data = read_settings(path)
    except SettingsUnreadable as why:
        plan.refused.append(SETTINGS_FIX.format(file=label, why=why, need=need))
        return False
    deny = deny_of(data)
    plan.warnings.extend(f'{label}: {rule} kept (there before the mark)' for rule in leave if rule in deny)
    kept = [rule for rule in deny if not (isinstance(rule, str) and rule in drop)]
    new = kept + [rule for rule in dict.fromkeys(add) if rule not in kept]
    if new == deny:
        return False
    permissions = data.get('permissions', {})
    data = {**data, 'permissions': {**permissions, 'deny': new}}
    plan.labels[str(path)] = label
    gone = [rule for rule in deny if rule not in new]
    plan.add(Change(path, 'file', before, _json_bytes(data, before)),
             f'{label}: ' + '; '.join([f'deny {rule}' for rule in new if rule not in deny]
                                      + [f'no longer deny {rule}' for rule in gone]))
    return any(rule not in deny for rule in add)


def _label(top: Path, path: Path) -> str:
    return Path(os.path.relpath(path, top)).as_posix()


def _deny_pieces(plan: Plan, add: bool, added_to: Collection[str] = ()) -> tuple[list[str], list[str], list[str]]:
    """The repo's settings and, inside a workspace, the workspace's: the pattern's rule added or dropped there, and the
    workspace lines this repo's marks wrote under an old repo path (`plan.recorded`) dropped. Returns the settings files
    (path from the repo) mark adds the rule to, the workspace rule it adds, the stale rules it drops. Unmark: the rule
    goes only from `added_to`, the files mark added it to (review M1)."""
    top, pattern = plan.top, plan.pattern
    rule = deny_rule(pattern)
    plan.secrets.add(rule)
    needed = {deny_rule(kept) for kept in plan.kept}  # another mark's same rule (`/a/` and `/a/**`) stays
    own = SETTINGS.as_posix()
    drop = not add and rule not in needed
    added = _settings_piece(plan, top / SETTINGS, own, [rule] if add else [],
                            [rule] if drop and own in added_to else [], [rule] if drop and own not in added_to else [])
    places = [own] if added else []
    workspace = workspace_of(top)
    if workspace is None:
        return places, [], []
    prefix = _prefix(top, workspace)
    path = workspace / SETTINGS
    try:
        looks_stale = stale_rules(deny_of(read_settings(path)[1]), workspace, prefix, [pattern])
    except SettingsUnreadable:
        looks_stale = []
    stale = [rule for rule in looks_stale if rule in plan.recorded]
    ours = deny_rule(pattern, prefix)
    plan.secrets.update((prefix, ours, *looks_stale))
    key = _label(top, path)
    plan.warnings.extend(f'{key} (workspace): {rule} kept (not written by mark; its folder is absent here)'
                         for rule in looks_stale if rule not in stale)
    drop = not add and ours not in {deny_rule(kept, prefix) for kept in plan.kept}
    if _settings_piece(plan, path, f'{key} (workspace)', [ours] if add else [],
                       stale + ([ours] if drop and key in added_to else []),
                       [ours] if drop and key not in added_to else []):
        places.append(key)
        return places, [ours] if add else [], stale
    return places, [], stale


def _block_state(top: Path) -> str:
    """The private-paths block's state; in both instruction files: `edited` (present, never rewritten)."""
    return project_state(top, privacy.private_block_text(),
                         written=privacy._block_hash(top, privacy.PRIVATE_KEY), heading=privacy.PRIVATE_HEADING)


def _both(top: Path) -> list[str]:
    return both_refusals(top, (privacy.PRIVATE_HEADING,))


def tracked_files(top: Path, pattern: str) -> list[str]:
    try:
        done = run_git(top, 'ls-files', '-z', '--cached')
    except GitFailed:
        done = None
    if done is None or done.returncode != 0:
        raise Refusal('git ls-files failed: whether the path is tracked cannot be told; run again')
    names = [name.decode('utf-8', 'surrogateescape') for name in done.stdout.split(b'\0') if name]
    return [name for name in names if matches(pattern, name, _fold())]


# -- mark / unmark plans -----------------------------------------------------------------------------------------------

def mark_plan(root: Path, target: str | None, level: Level) -> Plan:
    """The changes marking `target` (None: `private/`, created) at `level` makes in the repo at `root`. A mark held at a
    higher level -> Refusal (P7); the same mark again repairs whatever piece is missing."""
    top = Path(root)
    before, config = _config_of(top)
    create = None
    if target is None:
        folder = top / DEFAULT_FOLDER
        if folder.exists() and not folder.is_dir():
            raise Refusal(f'{DEFAULT_FOLDER} is a file here: give the path to mark')
        pattern, create = f'/{DEFAULT_FOLDER}/', None if folder.is_dir() else folder
    else:
        pattern = mark_pattern(top, target)
    data = dict(config) if config is not None else {'version': 1, 'mode': False}
    entries = [dict(entry) for entry in data.get('private', [])]
    found = next((entry for entry in entries if _same(entry['path'], pattern)), None)
    if found is not None and LEVELS.index(level_value(found.get('level'))) > LEVELS.index(level):
        raise Refusal(LOWERING)
    if found is not None:
        pattern, found['level'] = found['path'], level  # the stored form wins (a folded volume's case)
    else:
        found = {'path': pattern, 'level': level}
        entries.append(found)
    data['private'] = entries
    plan = Plan(top, pattern, level, create=create, recorded=_recorded(config))
    refuse_outside(top, top / '.gitignore', replaced=True)
    ignore = _gitignore_change(top / '.gitignore', pattern, keep=True)
    plan.add(ignore, f'.gitignore: add {pattern}')
    places, wrote, dropped = _deny_pieces(plan, add=True)
    gitignore, deny = _added(found)  # review M1: what this mark added, so unmark takes out only that
    rules = [rule for rule in dict.fromkeys(_rules(found) + wrote) if rule not in dropped]
    found['added'] = {'gitignore': gitignore or ignore is not None, 'deny': list(dict.fromkeys(deny + places)),
                      **({'rules': rules} if rules else {})}
    for entry in entries:  # final-b M1: a stale rule dropped leaves every entry's record
        if entry is not found and _rules(entry) and set(_rules(entry)) & set(dropped):
            entry['added'] = {**entry['added'], 'rules': [rule for rule in _rules(entry) if rule not in dropped]}
    made = _made(plan, before is None)
    if made:
        data[CREATED] = list(dict.fromkeys(_created(config) + made))
    entry_change = _config_change(top, before, data)
    if entry_change is not None:  # the entry first in the plan, as said and as written
        plan.changes.insert(0, entry_change)
        plan.said.insert(0, f'{CONFIG}: `private` entry {pattern} ({level})')
    state, both = _block_state(top), _both(top)
    plan.block = 'write' if state in ('missing', 'older template') and not both else 'same'
    plan.refused += both  # both files hold the block, or one leads outside: the rest of the mark goes ahead
    if state == 'edited' and not both:
        plan.warnings.append(f'{file_label(top, privacy.PRIVATE_HEADING)} {privacy.PRIVATE_HEADING}: edited by hand, '
                             f'kept')
    unescaped = pattern.replace('[[]', '').replace('[*]', '').replace('[?]', '')  # an on-disk name's escapes: no glob
    if any(char in unescaped for char in GLOB_CHARS):
        plan.warnings.append(GLOB_WARNING)
    plan.tracked = tracked_files(top, pattern)
    return plan


def unmark_plan(root: Path, target: str) -> Plan:
    """The changes taking the mark `target` (as stored, or a path) out again: entry, .gitignore line, deny lines (and
    stale workspace ones), the block when no mark is left and privacy mode is off. Terminal only (`run_unmark`)."""
    top = Path(root)
    before, config = _config_of(top)
    entries = [dict(entry) for entry in (config or {}).get('private', [])]
    found = next((entry for entry in entries if _same(entry['path'], target)), None)
    if found is None:  # a path as mark stores it (anchored, disk case, glob characters escaped)
        typed = mark_pattern(top, target)
        found = next((entry for entry in entries if _same(entry['path'], typed) or _same(entry['path'], typed + '/')),
                     None)
    if found is None or config is None:
        raise Refusal(f'{target}: no such mark in {CONFIG} `private`')
    left = [entry for entry in entries if not _same(entry['path'], found['path'])]  # a doubled entry goes too
    gitignore, deny = False, list[str]()
    for entry in entries:
        if _same(entry['path'], found['path']):
            ignored, denied = _added(entry)
            gitignore, deny = gitignore or ignored, deny + denied
    data = {**config, 'private': left}
    created = [] if left else _created(config)
    if not left:
        data.pop(CREATED, None)  # each made file goes now or, holding more, is the user's
    plan = Plan(top, found['path'], level_value(found.get('level')), kept=[str(entry['path']) for entry in left],
                recorded=_recorded(config))
    plan.add(_config_change(top, before, data), f'{CONFIG}: `private` entry {plan.pattern} removed')
    refuse_outside(top, top / '.gitignore', replaced=True)
    ignore = _gitignore_change(top / '.gitignore', plan.pattern, keep=False)
    if gitignore:
        plan.add(ignore, f'.gitignore: take out {plan.pattern}')
    elif ignore is not None:
        plan.warnings.append(f'.gitignore: {plan.pattern} kept (there before the mark)')
    _deny_pieces(plan, add=False, added_to=set(deny))
    _removals(plan, created)
    try:
        mode = mode_of(data)
    except ConfigUnreadable:
        mode = True  # unknown: keep the block
    state, both = _block_state(top), _both(top)
    if not left and not mode and state != 'missing':
        plan.block = 'remove' if state != 'edited' and not both else 'same'
        plan.refused += both  # both files hold the block: both kept
        if state == 'edited' and not both:
            plan.warnings.append(f'{file_label(top, privacy.PRIVATE_HEADING)} {privacy.PRIVATE_HEADING}: edited by '
                                 f'hand, kept; remove it by hand')
    return plan


# -- apply -------------------------------------------------------------------------------------------------------------

def apply_mark(plan: Plan, yes: Callable[[list[str]], bool]) -> tuple[list[str], bool]:
    """The plan's files (each checked unchanged, then temp + replace), the folder, the block; `git rm --cached` of the
    tracked files only when `yes(files)`. Returns (lines said, complete)."""
    done = apply_changes(plan.changes, lambda change: True)  # --apply = yes to the plan it showed
    said = [_relabel(plan, line) for line in done]
    if any(line.endswith(CHANGED) for line in done):
        return said + ['nothing else written: run again'], False
    complete = not plan.refused
    if plan.create is not None:
        plan.create.mkdir(parents=True, exist_ok=True)
        said.append(f'made {DEFAULT_FOLDER}/')
    text, top = privacy.private_block_text(), plan.top
    written = privacy._block_hash(top, privacy.PRIVATE_KEY)
    block_file = None
    if plan.block in ('write', 'remove'):
        try:
            block_file = project_file(top, privacy.PRIVATE_HEADING)
        except Refusal as refusal:  # both files came to hold the block since the plan: neither written
            said.append(str(refusal))
            complete = False
    if block_file is not None and plan.block == 'write':
        result = write_section(block_file, text, written=written, heading=privacy.PRIVATE_HEADING)
        if result != 'refused-edited':
            privacy._store_hashes(top, {privacy.PRIVATE_KEY: section_hash(text)})
        said.append(f'{block_file.name} {privacy.PRIVATE_HEADING}: {result}')
    elif block_file is not None and plan.block == 'remove':
        removed = remove_section(block_file, text, written=written, heading=privacy.PRIVATE_HEADING)
        said.append(f'{block_file.name} {privacy.PRIVATE_HEADING}: {removed}')
    for path, expected in plan.removes:
        try:
            same = _bytes(path) == expected
        except Refusal:
            same = False
        if same:
            path.unlink()
        said.append(f'{_label(top, path)}: ' + (MADE_GONE if same else 'kept (changed since the plan)'))
    for folder in plan.folders:
        with contextlib.suppress(OSError):  # not empty (or gone): kept
            folder.rmdir()
            said.append(f'{_label(top, folder)}/: {MADE_GONE}')
    if plan.tracked and yes(plan.tracked):
        names = b'\0'.join(name.encode('utf-8', 'surrogateescape') for name in plan.tracked)
        gone = run_git(top, '--literal-pathspecs', 'rm', '-r', '--cached', '-q', '--pathspec-from-file=-',
                       '--pathspec-file-nul', stdin=names)
        ok = gone.returncode == 0
        complete = complete and ok
        said.append(f'took {len(plan.tracked)} file(s) out of the index (git rm --cached; history unchanged)' if ok
                    else 'git rm --cached failed: the files stay tracked')
    elif plan.tracked:
        said.append(TRACKED.format(count=len(plan.tracked)))
    return said, complete


def _relabel(plan: Plan, line: str) -> str:
    for path, label in sorted(plan.labels.items(), key=lambda item: -len(item[0])):
        line = line.replace(path, label)
    return line.replace(str(plan.top / CONFIG), CONFIG).replace(str(plan.top / '.gitignore'), '.gitignore')


# -- verbs -------------------------------------------------------------------------------------------------------------

def add_mark_parsers(commands: argparse._SubParsersAction) -> None:
    """`mark` and `unmark`, on the `privacy` verbs parser."""
    mark = commands.add_parser('mark', help='plan marking a path private (no path: private/); --apply does it')
    mark.add_argument('target', nargs='?', metavar='PATH|GLOB', help='a path in this repo, or a glob as typed')
    mark.add_argument('--level', choices=LEVELS, default='restricted', help='own, personal or restricted (default)')
    mark.add_argument('--apply', action='store_true')
    mark.add_argument('--untrack', action='store_true', help='with --apply: tracked files out of the index too')
    unmark = commands.add_parser('unmark', help="plan taking a mark out (your own terminal only); --apply does it")
    unmark.add_argument('target', metavar='PATH|GLOB', help='the mark as privacy.json holds it, or its path')
    unmark.add_argument('--apply', action='store_true')


def _shower(plan: Plan, env: Mapping[str, str]) -> Callable[[str], str]:
    """Lines as shown: names and run-time terms masked (D20); no masker -> the plan's paths hidden instead."""
    masker = privacy._masker(plan.top, env)
    if masker is not None:
        return masker
    hidden = sorted({plan.pattern, *plan.secrets} - {''}, key=len, reverse=True)

    def hide(text: str) -> str:
        for secret in hidden:
            text = text.replace(secret, '***')
        return text
    return hide


def _run(plan: Plan, env: Mapping[str, str], verb: str, apply: bool, untrack: bool) -> int:
    show = _shower(plan, env)
    if not apply:
        print(f'privacy {verb}: plan (nothing written; run again with --apply to do it):')
        lines = list(plan.said) + ([f'make {DEFAULT_FOLDER}/'] if plan.create else [])
        named = file_label(plan.top, privacy.PRIVATE_HEADING)
        lines += {'write': [f'{named}: the {privacy.PRIVATE_HEADING} block'],
                  'remove': [f'{named}: the {privacy.PRIVATE_HEADING} block taken out']}.get(plan.block, [])
        if plan.tracked:
            lines.append(f'git rm --cached: {len(plan.tracked)} tracked file(s)' if untrack else
                         TRACKED.format(count=len(plan.tracked)))
        lines += plan.warnings + plan.refused
        print(f'  mark: {show(plan.pattern)} ({plan.level})')
        for line in lines or ['nothing to change: every piece is in place']:
            print('  ' + show(line))
        return 1 if plan.refused else 0
    said, complete = apply_mark(plan, lambda files: untrack)
    print(f'privacy {verb}: {show(plan.pattern)} ({plan.level})')
    for line in said + plan.warnings + plan.refused or ['nothing to change: every piece is in place']:
        print('  ' + show(line))
    return 0 if complete else 1


def run_mark(root: Path, env: Mapping[str, str], args: argparse.Namespace) -> int:
    """`privacy mark [PATH|GLOB] [--level L] [--apply [--untrack]]` in the repo the command runs in. `root` unused."""
    top = privacy.repo_top(Path.cwd())
    refuse_foreign_store(Path.cwd())
    plan = mark_plan(top, args.target, args.level)
    code = _run(plan, env, 'mark', args.apply, args.untrack)
    if args.apply:  # j325 T9: guard paths; the owner's terminal is offered the admin prompt (Q-B)
        import sessions_trust_floor  # a cycle: it imports this module
        sessions_trust_floor.after_mark(top, env, plan.pattern)
    return code


def run_unmark(root: Path, env: Mapping[str, str], args: argparse.Namespace) -> int:
    """`privacy unmark PATH|GLOB [--apply]`: the user's own terminal only (P7: no session takes a deny away). A mark
    the store's floor holds here leaves it through the admin prompt first (j325 T9)."""
    import sessions_directory  # deferred: a large module the other privacy verbs never need
    import sessions_trust_floor
    sessions_directory._terminal_only(env)
    top = privacy.repo_top(Path.cwd())
    refuse_foreign_store(Path.cwd())
    plan = unmark_plan(top, args.target)
    if args.apply and not sessions_trust_floor.unmark_floor(top, env, plan.pattern):
        return 1
    code = _run(plan, env, 'unmark', args.apply, False)
    if args.apply:
        sessions_trust_floor.refresh_guard_paths(env, [top])
    return code


# -- check (D24) -------------------------------------------------------------------------------------------------------

def mark_check_lines(root: Path) -> list[tuple[bool, str]]:
    """`private: N paths, ignored, denied`, or the missing pieces with the fix; an unmarked `private/` flagged. Counts
    only, never a pattern (D20). None when there is no mark and no `private/`; an unreadable config: the privacy line."""
    top = Path(root)
    try:
        marks = marks_at(top)
    except ConfigUnreadable:
        return []
    lines: list[tuple[bool, str]] = []
    if (top / DEFAULT_FOLDER).is_dir() and not any(matches(mark.pattern, DEFAULT_FOLDER, _fold()) for mark in marks):
        lines.append((False, UNMARKED_PRIVATE))
    if not marks:
        return lines
    patterns = [mark.pattern for mark in marks]
    problems = []
    unignored = report.missing_lines(top / '.gitignore', patterns)
    if unignored:
        problems.append(f'{len(unignored)} not in .gitignore')
    problems += _deny_problems(top / SETTINGS, SETTINGS.as_posix(), [deny_rule(pattern) for pattern in patterns])
    workspace = workspace_of(top)
    if workspace is not None:
        prefix = _prefix(top, workspace)
        try:
            recorded = _recorded(_config_of(top)[1])
        except Refusal:
            recorded = set()
        problems += _deny_problems(workspace / SETTINGS, 'the workspace .claude/settings.json',
                                   [deny_rule(pattern, prefix) for pattern in patterns],
                                   (workspace, prefix, patterns, recorded))
    block = block_problem(top, privacy.PRIVATE_HEADING, f'the {privacy.PRIVATE_HEADING} block')
    if block is not None:
        problems.append(block)
    count = f'{len(marks)} path' + ('' if len(marks) == 1 else 's')
    lines.append((False, f'private: {count}; ' + '; '.join(problems) + f'; fix: {MARK_FIX}') if problems
                 else (True, f'private: {count}, ignored, denied'))
    return lines


def _deny_problems(path: Path, label: str, rules: list[str],
                   stale_for: tuple[Path, str, list[str], set[str]] | None = None) -> list[str]:
    try:
        deny = deny_of(read_settings(path)[1])
    except SettingsUnreadable as why:
        return [f'{label} {why}']
    missing = [rule for rule in rules if rule not in deny]
    problems = [f'{len(missing)} missing from {label} (not denied)'] if missing else []
    stale = [rule for rule in stale_rules(deny, *stale_for[:3]) if rule in stale_for[3]] if stale_for else []
    if stale:
        problems.append(f'{len(stale)} stale line(s) in {label} (a repo renamed or moved)')
    return problems
