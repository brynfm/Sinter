"""sinter.py uninstall --harness codex. From the record alone, but for the first step, in order:
Sinter's tool in Codex (as Codex's config.toml has it, taken out by Codex, before the file it starts goes),
hooks.json (a hook naming a missing script may block every command), the guard folder, AGENTS.md (own.md's
current bytes back, else deleted), the shared skill folders no other tool uses, the rules on demand, the shared skill record without Codex
(removed with the last tool), what no other tool needs of Sinter's own root ~/.sinter, never the user's data there,
then of its launcher and their record (own_root), ~/.codex/sinter (record, backups, own.md, proof, log).
Every check runs before the first removal; any failure refuses, nothing removed. A failed step stops the run: later
steps not run, the record kept, so the same command finishes the job. Never removed: ~/.codex, ~/.agents,
~/.agents/skills, another tool's skill folders, nor anything else in ~/.codex (config.toml, auth.json, history,
sessions, worktrees)."""
import dataclasses
import shutil
import types
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex, codex_checks, codex_mcp, codex_rules, config, own_root, shared_skills
from sinterlib import plan as planning
from sinterlib.config import Refusal, posix

STATE = '.codex/sinter'  # the install's own folder: step 5 removes it whole
GUARD = codex.GUARD_DIR.rstrip('/')
SKILLS = codex.SKILLS_DIR.rstrip('/')
RULES = codex_rules.RULES_DIR.rstrip('/')
KNOWN_STATE = ('installed.json', 'machine.json', 'own.md', 'guard-proven.json', 'guard-log', 'guard-stdin.jsonl',
               'backup', 'guard', 'launched.json', 'run.py',
               codex.VERDICTS_ID.rsplit('/', 1)[1])  # every name the install, the hook or the owner's opt-in puts here
RECORD_NAME, BACKUP_NAME = 'installed.json', 'backup'  # step 5 removes these last, the record very last (T7-2)
REMOVE, RESTORE, RELEASE, REMOVE_OWN = 'remove', 'restore', 'release', 'remove own root'
REMOVE_TOOL, RELEASE_OWN = 'remove tool', 'release own record'
NOTHING = 'Nothing was removed.'
NOT_INSTALLED = 'Sinter for Codex is not installed here: no install record at {path}. ' + NOTHING
EMPTY = 'The Codex install record at {path} names no files: nothing to uninstall safely. ' + NOTHING
OUTSIDE = ("The install record names a path outside Sinter's Codex folders ({prefixes}): {item_id}. The record was "
           'changed by hand or is damaged. ' + NOTHING)
CHANGED = ('Changed since Sinter installed them: {names}. Uninstall would delete your changes: move them aside (or put '
           'back what Sinter wrote), then uninstall. ' + NOTHING)
UNRECORDED = ("Not Sinter's: {names}. Uninstall removes these folders whole, so move your files out of them, then "
              'uninstall. ' + NOTHING)
UNKNOWN_STATE = ("{folder} holds files the install never writes: {names}. Uninstall removes that folder whole, so move "
                 'them out, then uninstall. ' + NOTHING)
INSTALL_FIRST = (' Install Sinter for Codex once more, then uninstall. If the install says scripts were edited here and '
                 "you did not edit them, take Sinter's version (--discard). " + NOTHING)  # after own_root.MISSING
LINK_TAIL = ('then install.', 'then uninstall. ' + NOTHING)  # codex.refuse_links' text is the install's
KEPT = ('Kept: ~/.codex and what Codex keeps there (config.toml, auth.json, history, sessions, worktrees); '
        '~/.agents/skills and ~/.agents, even when empty.')
KEPT_FOR = ' Kept for {tools}: the shared skills they use ({names}) and their record, {record}.'
LAST_TOOL = (' Codex was the last tool using the shared skills, so their folders and their record ({record}) are '
             'removed.')
BY_HAND = f'{{problem}}. You can also take [mcp_servers.{codex_mcp.NAME}] out of {{config}} yourself'
TOOL_FIRST = ("No codex command that Sinter can start was found here, so --apply would stop at Sinter's tool. First "
              f'take the lines of [mcp_servers.{codex_mcp.NAME}], and of any table whose name starts with '
              f'mcp_servers.{codex_mcp.NAME}, out of {{config}} by hand.')
KEPT_TOOL = " The tool called sinter in {config} is not Sinter's, so it stays."
TOOL_UNREADABLE = ("Sinter cannot read {config}, so it cannot tell whether Sinter's tool is in it. If it is, Codex "
                   'would keep starting a file that is gone. Mend that file, then uninstall. ' + NOTHING)
KEPT_DATA = " Your data stays too: {names}. Delete it by hand if you no longer want it."
STOPPED = 'Uninstall stopped'
KNOWN_STATE += (codex.GUARD_OFF_ID.rsplit('/', 1)[1],)  # the hook's guard-off record (codex_hook.record_off)


def _skill_folders(record) -> list[str]:
    """Each recorded skill's folder (`.agents/skills/<name>`), sorted: only what the record lists (with_shared: the
    folders Codex releases)."""
    return sorted({'/'.join(item_id.split('/')[:3]) for item_id in record.files
                   if item_id.startswith(codex.SKILLS_DIR) and item_id.count('/') >= 3})


def _is_empty(folder: Path) -> bool:
    return folder.is_dir() and not any(folder.iterdir())


def steps(home: Path, record) -> list[tuple[str, Path]]:
    """(action, path) in the spec's order. Step 3 is RESTORE when own.md exists (its bytes go to AGENTS.md)."""
    agents_action = RESTORE if (home / codex.OWN_FILE).is_file() else REMOVE
    shared, own = home / shared_skills.SHARED_SKILL_RECORD, home / own_root.RECORD
    return [*([(REMOVE_TOOL, home / codex_checks.CONFIG_FILE)] if codex_mcp.state(home).kind == 'ours' else []),
            (REMOVE, home / codex.HOOKS), (REMOVE, home / GUARD), (agents_action, home / codex.AGENTS),
            *((REMOVE, home / folder) for folder in _skill_folders(record)),
            *([(REMOVE, home / RULES)] if (home / RULES).is_dir() else []),  # before the record: its folder goes once empty
            *([(RELEASE, shared)] if shared.is_file() else []),
            *([(REMOVE_OWN, home / own_root.OWN)] if own_root.plan_release(home, config.CODEX).root_paths() else []),
            *([(RELEASE_OWN, own)] if own.is_file() or _is_empty(own.parent) else []),  # empty: a stop at its removal
            (REMOVE, home / STATE)]


def with_shared(home: Path, data: Path, record):
    """The record uninstall works from: Codex's own ids, plus what it releases of Sinter's own root and launcher
    (own_root), plus the files of the shared skill folders it releases (shared_skills.release: no other tool lists
    them), from the shared record and from a stopped apply (stopped_files, live bytes matching); a folder another tool
    lists is left out, so never touched."""
    shared = shared_skills.load(home)
    rest = shared_skills.SharedRecord(dict(shared.tools), dict(shared.files))
    released = set(shared_skills.release(rest, config.CODEX))
    stopped = {**codex_checks.stopped_files(data), **record.files}
    stopped = {item_id: sha for item_id, sha in stopped.items() if shared_skills.folder_of(item_id) is not None
               and (item_id in record.files or codex_checks.live_sha(home, item_id) == sha)}
    released |= {shared_skills.folder_of(item_id) for item_id in stopped
                 if not shared_skills.held(rest, shared_skills.folder_of(item_id))}
    files = {item_id: sha for item_id, sha in record.files.items()
             if shared_skills.folder_of(item_id) is None and not own_root.owns(item_id)}
    files.update(own_root.plan_release(home, config.CODEX).recorded())
    files.update({item_id: sha for item_id, sha in {**shared.files, **stopped}.items()
                  if shared_skills.folder_of(item_id) in released})
    return dataclasses.replace(record, files=files)


def kept_line(home: Path) -> str:
    """What stays, the user's data in Sinter's own root included (read before the first removal)."""
    names = own_root.kept(home)
    tool = (KEPT_TOOL.format(config=posix(home / codex_checks.CONFIG_FILE))
            if codex_mcp.state(home).kind == 'foreign' else '')
    return _kept_for_others(home) + tool + (
        KEPT_DATA.format(names=', '.join(f'~/{name}' for name in names)) if names else '')


def _kept_for_others(home: Path) -> str:
    """KEPT, then what stays for other tools, or that Codex was the last one (read before the release step)."""
    shared = shared_skills.load(home)
    if not shared.tools:
        return KEPT
    shared_skills.release(shared, config.CODEX)
    record = posix(home / shared_skills.SHARED_SKILL_RECORD)
    if not shared.tools:
        return KEPT + LAST_TOOL.format(record=record)
    names = sorted({name for names in shared.tools.values() for name in names})
    return KEPT + KEPT_FOR.format(tools=', '.join(sorted(shared.tools)), names=', '.join(names), record=record)


def _release(home: Path) -> None:
    """The shared record without Codex; no tool left -> removed. Already done -> unchanged."""
    shared = shared_skills.load(home)
    shared_skills.release(shared, config.CODEX)
    if shared.tools:
        shared_skills.save(home, shared)
    else:
        shared_skills.remove(home)


def _agents_done(home: Path) -> bool:
    """AGENTS.md already holds own.md's bytes: an earlier run did step 3 and stopped after it."""
    own, agents = home / codex.OWN_FILE, home / codex.AGENTS
    return own.is_file() and agents.is_file() and agents.read_bytes() == own.read_bytes()


def _unrecorded(home: Path, folder: Path, record) -> list[str]:
    if not folder.is_dir():
        return []
    found = []
    for path in own_root.walk(folder):
        rel = path.relative_to(home).as_posix()
        if config.is_link(path):
            found.append(rel)
        elif path.is_file() and rel not in record.files and not config.ignored(path.relative_to(folder)):
            found.append(rel)
    return found


def _temp_of_known(name: str) -> bool:
    """T7-1: `<known name>.<random>.tmp`, a temp file the adapter or write_bytes left when stopped: step 5 removes it."""
    return name.endswith('.tmp') and any(name.startswith(known + '.') for known in KNOWN_STATE)


def with_stopped(data: Path, record):
    """F-1: no record, but a first install stopped part way -> a record of every file its backups' apply.json list
    (codex_checks.stopped_first), so uninstall removes what it wrote; else `record` as it is."""
    stopped = codex_checks.stopped_first(data)
    return dataclasses.replace(record, files=stopped) if stopped else record


def check(home: Path, data: Path, record) -> None:
    """Every refusal, before any removal (plan and apply alike)."""
    path = planning.record_path(data)
    if not path.is_file() and not codex_checks.stopped_first(data):
        raise Refusal(NOT_INSTALLED.format(path=posix(path)))
    if not record.files:
        raise Refusal(EMPTY.format(path=posix(path)))
    missing = own_root.missing_line(home)
    if missing:
        raise Refusal(missing + INSTALL_FIRST)
    for item_id in sorted(record.files):  # (a) I4
        if not codex.inside_prefixes(home, item_id):
            raise Refusal(OUTSIDE.format(prefixes=', '.join(config.CODEX_PREFIXES), item_id=item_id))
    # (b) I4: refuse_links checks each id's parent folders, so a child name puts each step's folder itself in
    folders = [path.relative_to(home).as_posix() for action, path in steps(home, record)
               if action != REMOVE_TOOL]  # the user's file, which Codex writes: linked or not
    try:
        codex.refuse_links(home, [*record.files, *(f'{folder}/-' for folder in folders)])
    except Refusal as refusal:
        text = str(refusal)
        raise Refusal(text.replace(*LINK_TAIL) if LINK_TAIL[0] in text else f'{text} {NOTHING}') from None
    tool = codex_mcp.state(home)
    if tool.kind == 'unreadable' and tool.may_be_there:
        raise Refusal(TOOL_UNREADABLE.format(config=posix(home / codex_checks.CONFIG_FILE)))
    changed = []  # (c) M6: missing = skipped; AGENTS.md already own.md's = step 3 done by an earlier run
    for item_id in sorted(record.files):
        live = home / item_id
        if live.is_file() and planning.sha(live.read_bytes()) != record.files[item_id] \
                and not (item_id == codex.AGENTS and _agents_done(home)):
            changed.append(item_id)
    if changed:
        raise Refusal(CHANGED.format(names=', '.join(changed)))
    unrecorded = [rel for folder in (GUARD, RULES, *_skill_folders(record)) for rel in _unrecorded(home, home / folder, record)]
    if unrecorded:  # (d) M6
        raise Refusal(UNRECORDED.format(names=', '.join(unrecorded)))
    state = home / STATE  # (e) M6
    others = sorted(f'{STATE}/{path.name}' for path in state.iterdir()
                    if path.name not in KNOWN_STATE and not _temp_of_known(path.name)) if state.is_dir() else []
    if others:
        raise Refusal(UNKNOWN_STATE.format(folder=posix(state), names=', '.join(others)))


def _remove_entry(path: Path) -> None:
    if path.is_dir() and not config.is_link(path):
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _last(entry: Path) -> tuple:
    return (entry.name == RECORD_NAME, entry.name == BACKUP_NAME, entry.name)


def _remove(path: Path) -> None:
    """A folder whole (check refused every link inside), else the file; gone already = done. T7-2: a folder's own
    entries one by one, its backups next to last and its install record last, so a stop keeps the record for the
    rerun."""
    if not path.is_dir() or config.is_link(path):
        path.unlink(missing_ok=True)
        return
    for entry in sorted(path.iterdir(), key=_last):
        _remove_entry(entry)
    path.rmdir()


def _restore(path: Path, data: bytes) -> None:
    applying.write_bytes(path, data)


def _label(home: Path, action: str, path: Path) -> str:
    is_file = path in (home / codex.HOOKS, home / codex.AGENTS, home / shared_skills.SHARED_SKILL_RECORD,
                       home / own_root.RECORD)
    rel = path.relative_to(home).as_posix() + ('' if is_file else '/')  # every other step is a folder
    if action == REMOVE_TOOL:
        return f"  {REMOVE:<8} Sinter's tool in Codex ({codex_mcp.REMOVE})"
    if action == REMOVE_OWN:
        return f'  {REMOVE:<8} {rel} (Sinter\'s scripts for Codex and their record; your data there stays)'
    if action == RELEASE_OWN:
        return (f"  {RELEASE:<8} {rel} (Codex leaves the record of Sinter's shared scripts; it goes, and "
                f'{own_root.LAUNCHER} with it, when no tool is left)')
    if action == RELEASE:
        return f'  {RELEASE:<8} {rel} (Codex leaves the shared skill record; removed when no tool is left)'
    if action == RESTORE:
        return f'  {RESTORE:<8} {rel} (from {codex.OWN_FILE}: your text, as it is now)'
    if rel == STATE + '/':
        return f'  {REMOVE:<8} {rel} (the install record, backups, own.md, the guard proof and log)'
    return f'  {REMOVE:<8} {rel}'


def _plan(home: Path, record, found: list) -> list[str]:
    which = f'machine "{record.machine}", from {record.sinter}' if record.machine else 'a first install that stopped'
    first = ([TOOL_FIRST.format(config=posix(home / codex_checks.CONFIG_FILE))]
             if any(action == REMOVE_TOOL for action, _ in found) and codex_mcp.program() is None else [])
    return ([f'Uninstall Sinter for Codex ({which}) from {posix(home)}:'] +
            [_label(home, action, path) for action, path in found] + first + [kept_line(home)] +
            [f'Remove it: python sinter.py uninstall --harness codex --apply (a backup of every file it removes goes '
             f'to {posix(home / STATE)}/backup/ first; the last step removes it too).'])


def _backup(home: Path, data: Path, record, now) -> Path:
    """The recorded files present, into a new backup folder; ctx names codex, so no settings.json (apply I3)."""
    items = [planning.Item(item_id, REMOVE, (home / item_id).read_bytes()) for item_id in sorted(record.files)
             if (home / item_id).is_file()]
    ctx = types.SimpleNamespace(claude=home, data=data, harness=config.CODEX)
    folder = applying._backup(ctx, items, now)
    (folder / applying.UNINSTALL_MARK).write_text(f'sinter.py uninstall started: {now.isoformat()}.\n',
                                                  encoding='utf-8')
    return folder


def run(home: Path, data: Path, record, now) -> list[str]:
    found = steps(home, record)
    kept = kept_line(home)  # before the release step changes the shared record
    folder = _backup(home, data, record, now)
    out = []  # no Backup: line: step 5 removes the folder; a stop names it
    for index, (action, path) in enumerate(found):
        label = _label(home, action, path)
        try:
            if action == RESTORE:
                own = (home / codex.OWN_FILE).read_bytes()
                if not _agents_done(home):
                    _restore(path, own)
            elif action == RELEASE:
                _release(home)
            elif action == REMOVE_TOOL:
                problem = codex_mcp.remove(home)
                if problem:
                    raise OSError(BY_HAND.format(problem=problem, config=posix(path)))
            elif action == REMOVE_OWN:
                own_root.plan_release(home, config.CODEX).clear_root()
            elif action == RELEASE_OWN:
                own_root.plan_release(home, config.CODEX).leave()
            else:
                _remove(path)
        except OSError as error:
            rest = [_label(home, *later).split(None, 1)[1] for later in found[index + 1:]]
            out.append(f'{STOPPED} at {label.split(None, 1)[1]}: {error}. Not run: {"; ".join(rest) or "nothing"}. '
                       f'The backup is in {posix(folder)}. Fix the cause, then run '
                       f'python sinter.py uninstall --harness codex --apply again.')
            return out
        out.append(label)
    return out + ['Uninstalled Sinter for Codex. ' + kept]


def main(home: Path, data: Path, record, apply: bool, now) -> list[str]:
    """Plan (default) or apply. A refusal raises Refusal; a failed step ends the lines with STOPPED (exit 1)."""
    if not planning.record_path(data).is_file():
        record = with_stopped(data, record)
    record = with_shared(home, data, record)
    check(home, data, record)
    if not apply:
        return _plan(home, record, steps(home, record))
    return run(home, data, record, now)
