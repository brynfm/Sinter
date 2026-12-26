"""sinter.py uninstall --harness pi. From Pi's record alone, in order: the session extension's index.ts first (Pi loads
it; a running Pi, by the session hook's process list, or a locked index.ts -> refused, nothing removed), the rest of the
extension folder, AGENTS.md (own.md's current bytes back, else deleted), Pi's skill folders, <agent>/sinter (own.md, the
record last). Its backups stay: a file of the user's that --discard replaced is nowhere else. Every check runs before
the first removal. A failed step stops the run with the record kept, so the same command finishes the job. Never
touched: Pi's settings.json, auth.json, models, sessions, its other extensions and skills, Pi's state folder, anything
outside the agent folder.
Once Pi's record is gone, Claude's install refreshes the extension again (pi_session._pi_owned)."""
import dataclasses
import json
import os
import shutil
import time
import types
import uuid
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import codex_checks, config, pi_extension, pi_harness, pi_session, pi_skills
from sinterlib import plan as planning
from sinterlib.config import Refusal, posix

AGENTS = pi_harness.AGENTS
STATE = 'sinter'  # the install's own folder under the agent folder: the last step leaves only its backups
RULES = f'{STATE}/rules'  # on_demand.CLAUDE_FOLDER: the full rule texts
KNOWN_STATE = ('installed.json', 'machine.json', 'own.md', 'backup', 'rules')  # what install puts there
RECORD_NAME, OWN_NAME, BACKUP_NAME = 'installed.json', 'own.md', 'backup'
LIST_ID = f'{STATE}/machine.json'  # planning.local_list: the user may have edited it
REMOVE, RESTORE = 'remove', 'restore'
NOTHING = 'Nothing was removed.'
COMMAND = 'python sinter.py uninstall --harness pi --apply'
NOT_INSTALLED = 'Sinter for Pi is not installed here: no install record at {path}. ' + NOTHING
EMPTY = 'The Pi install record at {path} names no files: nothing to uninstall safely. ' + NOTHING
OUTSIDE = ("The install record names a path outside Sinter's Pi folders: {item_id}. The record was changed by hand or "
           'is damaged. ' + NOTHING)
CHANGED = ('Changed since Sinter installed them: {names}. Uninstall would delete your changes: move them aside (or put '
           'back what Sinter wrote), then uninstall. ' + NOTHING)
UNRECORDED = ("Not Sinter's: {names}. Uninstall removes these folders whole, so move your files out of them, then "
              'uninstall. ' + NOTHING)
UNKNOWN_STATE = ("{folder} holds files the install never writes: {names}. Uninstall empties that folder, so move "
                 'them out, then uninstall. ' + NOTHING)
HELD = ('{path} is in use ({error}): close every running Pi, then run ' + COMMAND + ' again. ' + NOTHING)
RUNNING = ('Pi is running here (process {pids}): its session extension would go from under it. Close every running Pi, '
           'then run ' + COMMAND + ' again. When no Pi runs any more (a container that was restarted), delete what '
           'still names it: {files}. ' + NOTHING)
UNRECORDED_STOPPED = ("Not in the record of the install that stopped part way: {names}. Finish that install first: "
                      'python sinter.py install --harness pi --apply; then uninstall. ' + NOTHING)
NOT_BACK = ('Sinter renamed {path} to {probe} to see whether a running Pi holds it, and could not rename it back '
            '({error}): rename it back to {name}, then run ' + COMMAND + ' again. Nothing else was removed.')
LINK_TAIL = ('then install.', 'then uninstall. ' + NOTHING)  # pi_harness.refuse_links' text is the install's
KEPT = ("Kept: every backup, in {backups}; Pi's settings.json, auth.json, models, sessions and its "
        "other extensions and skills; Pi's state folder ({state}). Claude Code's install refreshes the session extension again from now.")
STOPPED = 'Uninstall stopped'


@dataclasses.dataclass(frozen=True)
class Install:
    """What the uninstall removes: the record's ids, plus what a stopped apply wrote."""
    agent: Path
    record: object


def extension_folder() -> str:
    """The session extension's folder as an agent-folder id; harness_dirs refused already without the installer."""
    return pi_extension.folder_id(pi_session.installer())


def index_id() -> str:
    return f'{extension_folder()}/index.ts'


def _uninstall_began(agent: Path) -> bool:
    """The newest backup is an uninstall's: the state here is one that stopped, never files deleted by hand."""
    folders = applying.backup_folders(agent)
    return bool(folders) and (folders[-1] / applying.UNINSTALL_MARK).is_file()


def _own_files(agent: Path, record) -> dict:
    """The record's ids plus each file a stopped apply wrote that still holds those bytes (no record: a stopped first
    install's, codex_checks.stopped_first)."""
    found = {item_id: sha for item_id, sha in codex_checks.stopped_files(agent).items()
             if item_id not in record.files and pi_harness.inside(agent, item_id)
             and codex_checks.live_sha(agent, item_id) == sha}
    files = {**record.files, **found}
    if _uninstall_began(agent) and not (agent / pi_harness.OWN_ID).exists() \
            and not any((agent / item_id).exists() for item_id in files if item_id != AGENTS):
        if codex_checks.live_sha(agent, AGENTS) != files.get(AGENTS):  # a stop after own.md went: the user's text again
            files.pop(AGENTS, None)
    return files


def _skill_folders(files: dict) -> list[str]:
    return sorted({'/'.join(item_id.split('/')[:2]) for item_id in files
                   if item_id.startswith(pi_skills.AGENT_SKILLS) and item_id.count('/') >= 2})


def steps(found: Install) -> list[tuple[str, Path]]:
    """(action, path) in order. AGENTS.md: RESTORE when own.md is there (its bytes go back), REMOVE when recorded;
    else not Sinter's, left alone."""
    agent = found.agent
    if (agent / pi_harness.OWN_ID).is_file():
        agents = [(RESTORE, agent / AGENTS)]
    else:
        agents = [(REMOVE, agent / AGENTS)] if AGENTS in found.record.files else []
    return [(REMOVE, agent / index_id()), (REMOVE, agent / extension_folder()), *agents,
            *((REMOVE, agent / folder) for folder in _skill_folders(found.record.files)), (REMOVE, agent / STATE)]


def kept_line(agent: Path, env) -> str:
    return KEPT.format(backups=posix(agent / STATE / BACKUP_NAME),
                       state=posix(pi_session.installer().core.pi_state_dir(env)))


def _agents_done(agent: Path) -> bool:
    """AGENTS.md already holds own.md's bytes: an earlier run restored it (or a stopped install never replaced it)."""
    own, agents = agent / pi_harness.OWN_ID, agent / AGENTS
    return own.is_file() and agents.is_file() and agents.read_bytes() == own.read_bytes()


def _walk(folder: Path):
    """Every entry under `folder`, links named and never entered (config.is_link: junctions too)."""
    for path in sorted(folder.iterdir()):
        yield path
        if path.is_dir() and not config.is_link(path):
            yield from _walk(path)


def _unrecorded(root: Path, folder: str, files: dict, allowed=()) -> list[str]:
    """Entries under root/folder the files do not list (caches and temp files aside), links included."""
    base = root / folder
    if not base.is_dir():
        return []
    found = []
    for path in _walk(base):
        rel = path.relative_to(root).as_posix()
        if config.is_link(path):
            found.append(rel)
        elif path.is_file() and rel not in files and rel not in allowed \
                and not config.ignored(path.relative_to(base)):
            found.append(rel)
    return found


def _temp_of_known(name: str) -> bool:
    """`<known name>.<random>.tmp`: a temp file a stopped write left; the state step removes it."""
    return name.endswith('.tmp') and any(name.startswith(known + '.') for known in KNOWN_STATE)


def _changed(found: Install) -> list[str]:
    """Recorded files whose live bytes differ (missing = skipped: an earlier run removed it), and an unrecorded
    AGENTS.md the restore would overwrite."""
    agent = found.agent
    changed = [item_id for item_id, sha in sorted(found.record.files.items())
               if (agent / item_id).is_file() and planning.sha((agent / item_id).read_bytes()) != sha
               and not (item_id == AGENTS and _agents_done(agent))]
    agents = agent / AGENTS
    if AGENTS not in found.record.files and (agent / pi_harness.OWN_ID).is_file() and agents.exists() \
            and not _agents_done(agent):
        changed.append(AGENTS)
    return changed


def check(found: Install) -> None:
    """Every refusal, before any removal (plan and apply alike)."""
    agent, files = found.agent, found.record.files
    path = planning.record_path(agent)
    if not path.is_file() and not files and not _agents_done(agent):  # done: only own.md is left to remove
        raise Refusal(NOT_INSTALLED.format(path=posix(path)))
    if path.is_file() and not files:
        raise Refusal(EMPTY.format(path=posix(path)))
    for item_id in sorted(files):
        if not pi_harness.inside(agent, item_id):
            raise Refusal(OUTSIDE.format(item_id=item_id))
    folders = [extension_folder(), STATE, *_skill_folders(files)]
    try:
        pi_harness.refuse_links(agent, [*files, *(f'{folder}/-' for folder in folders)])
    except Refusal as refusal:
        text = str(refusal)
        raise Refusal(text.replace(*LINK_TAIL) if LINK_TAIL[0] in text else f'{text} {NOTHING}') from None
    changed = _changed(found)
    if changed:
        raise Refusal(CHANGED.format(names=', '.join(changed)))
    retired = {f'{extension_folder()}/{name}' for name in pi_session.installer().RETIRED}  # install removes these too
    unrecorded = [*_unrecorded(agent, extension_folder(), files, retired),
                  *(rel for folder in (*_skill_folders(files), RULES) for rel in _unrecorded(agent, folder, files))]
    if unrecorded and not path.is_file() and all(rel.startswith(extension_folder() + '/') for rel in unrecorded):
        raise Refusal(UNRECORDED_STOPPED.format(names=', '.join(unrecorded)))  # Claude-written files it had not reached
    if unrecorded:
        raise Refusal(UNRECORDED.format(names=', '.join(unrecorded)))
    state = agent / STATE
    others = sorted(f'{STATE}/{entry.name}' for entry in state.iterdir()
                    if entry.name not in KNOWN_STATE and not _temp_of_known(entry.name)) if state.is_dir() else []
    if others:
        raise Refusal(UNKNOWN_STATE.format(folder=posix(state), names=', '.join(others)))


def _move(source: Path, target: Path) -> None:
    os.rename(source, target)  # no replace: the probe's name is new


def _retried(action, *args) -> None:
    """`action(*args)`, again after a pause while it fails (applying.REPLACE_TRIES): a scanner holding a file just
    written or renamed lets go in a moment."""
    for attempt in range(applying.REPLACE_TRIES):
        try:
            action(*args)
            return
        except OSError:
            if attempt == applying.REPLACE_TRIES - 1:
                raise
            time.sleep(applying.REPLACE_PAUSE_SECONDS)


def _process_entries(core, folder: Path):
    """(file, pid, start, view) of every process the session hook lists in a Pi row's state file there, rows marked
    ended skipped; unreadable files and odd entries skipped (only read, never written)."""
    try:
        files = sorted(folder.glob('*.json'))
    except OSError:
        return
    for path in files:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        entries = data.get(core.KEY_PROCESSES) if isinstance(data, dict) and not data.get(core.KEY_ENDED_AT) else None
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict):
                start, view = entry.get(core.PROCESS_START), entry.get(core.PROCESS_VIEW)
                yield (path, entry.get(core.PROCESS_PID), start if type(start) is int else None,
                       view if isinstance(view, str) else None)


def running_pis(env) -> dict[int, Path]:
    """{pid: the state file naming it} of the Pi processes the session hook listed that still run. Unsure (another pid
    view, the OS cannot answer, no start to compare) counts as running, as sessions_pi_state._alive."""
    module = pi_session.installer()
    core = module.core
    import outside_hook_process as process  # beside the installer: pi_session.installer put its folder on sys.path
    here = process.pid_view()
    found = {}
    for path, pid, start, view in _process_entries(core, core.pi_state_dir(env) / core.SESSIONS_FOLDER):
        if type(pid) is not int or not 0 < pid <= process.PID_MOST:
            continue
        if not process.same_view(view, here):
            found[pid] = path
            continue
        try:
            gone = process.process_state(pid, start) is process.State.GONE
        except OSError:
            gone = False
        if not gone:
            found[pid] = path
    return found


def refuse_running(env) -> None:
    found = running_pis(env)
    if found:
        raise Refusal(RUNNING.format(pids=', '.join(map(str, sorted(found))),
                                     files=', '.join(sorted({posix(path) for path in found.values()}))))


def refuse_held(index: Path) -> None:
    """A second signal beside running_pis: on Windows a file another program holds open without delete sharing
    cannot be renamed (Pi itself reads index.ts and closes it). A rename to a new name beside it and back (retried);
    the first rename failing -> Refusal, nothing changed."""
    if not index.is_file():
        return
    probe = index.with_name(f'{index.name}.{uuid.uuid4().hex}.tmp')  # a lock: another program holds index.ts open
    try:
        _move(index, probe)
    except OSError as error:
        raise Refusal(HELD.format(path=posix(index), error=error.strerror or error)) from None
    try:
        _retried(_move, probe, index)
    except OSError as error:
        raise Refusal(NOT_BACK.format(path=posix(index), probe=posix(probe), error=error.strerror or error,
                                      name=index.name)) from None


def _remove_entry(path: Path) -> None:
    """Retried: files this run wrote seconds before (its backup) may still be held by a scanner."""
    if path.is_dir() and not config.is_link(path):
        _retried(shutil.rmtree, path)
    else:
        _retried(path.unlink, True)


def _last(entry: Path) -> tuple:
    """own.md and the record last: a stop before own.md goes leaves the rerun its text to put back."""
    return (entry.name == RECORD_NAME, entry.name == OWN_NAME, entry.name)


def _remove(path: Path) -> None:
    """A folder whole (check refused every link inside) less STATE's backups, else the file; gone already = done.
    Entries one by one in _last order, so a stop keeps the record for the rerun."""
    if not path.is_dir() or config.is_link(path):
        path.unlink(missing_ok=True)
        return
    kept = [path / BACKUP_NAME] if path.name == STATE and (path / BACKUP_NAME).is_dir() else []
    for entry in sorted(path.iterdir(), key=_last):
        if entry not in kept:
            _remove_entry(entry)
    if not kept:
        path.rmdir()


def _label(found: Install, action: str, path: Path) -> str:
    agent = found.agent
    rel = path.relative_to(agent).as_posix() + ('' if path in (agent / index_id(), agent / AGENTS) else '/')
    if action == RESTORE:
        return f'  {RESTORE:<8} {rel} (from {pi_harness.OWN_ID}: your text, as it is now)'
    if path == agent / index_id():
        return f'  {REMOVE:<8} {rel} (first: Pi stops loading the session extension)'
    if path == agent / STATE:
        return f'  {REMOVE:<8} {rel} (the install record, own.md; its backups stay)'
    return f'  {REMOVE:<8} {rel}'


def _plan(found: Install, env) -> list[str]:
    record = found.record
    which = f'machine "{record.machine}", from {record.sinter}' if record.machine else 'a first install that stopped'
    return ([f'Uninstall Sinter for Pi ({which}) from {posix(found.agent)}:'] +
            [_label(found, action, path) for action, path in steps(found)] + [kept_line(found.agent, env)] +
            [f'Remove it: {COMMAND} (a backup of every file it removes goes to {posix(found.agent / STATE)}/backup/ '
             'first). Close every running Pi first.'])


def _backup(found: Install, now) -> Path:
    """The recorded files present and this machine's own list, into a new backup folder; no older one goes."""
    items = [planning.Item(item_id, REMOVE, (found.agent / item_id).read_bytes())
             for item_id in sorted({*found.record.files, LIST_ID}) if (found.agent / item_id).is_file()]
    ctx = types.SimpleNamespace(claude=found.agent, data=found.agent, harness=config.PI)
    folder = applying._backup(ctx, items, now, prune=False)
    (folder / applying.UNINSTALL_MARK).write_text(f'sinter.py uninstall started: {now.isoformat()}.\n',
                                                  encoding='utf-8')
    return folder


def run(found: Install, env, now) -> list[str]:
    order = steps(found)
    folder = _backup(found, now)
    out = []
    for index, (action, path) in enumerate(order):
        label = _label(found, action, path)
        try:
            if action == RESTORE:
                own = (found.agent / pi_harness.OWN_ID).read_bytes()
                if not _agents_done(found.agent):
                    applying.write_bytes(path, own)
            else:
                _remove(path)
        except OSError as error:
            rest = [_label(found, *later).split(None, 1)[1] for later in order[index + 1:]]
            out.append(f'{STOPPED} at {label.split(None, 1)[1]}: {error}. Not run: {"; ".join(rest) or "nothing"}. '
                       f'The backup is in {posix(folder)}. Fix the cause, then run {COMMAND} again.')
            return out
        out.append(label)
    return out + ['Uninstalled Sinter for Pi. ' + kept_line(found.agent, env)]


def main(agent: Path, env, record, apply: bool, now) -> list[str]:
    """Plan (default) or apply. A refusal raises Refusal (a held index.ts too, apply only, before the backup); a failed
    step ends the lines with STOPPED (exit 1)."""
    agent = Path(agent)
    pi_harness.refuse_overlap(env, agent, NOTHING)
    found = Install(agent, dataclasses.replace(record, files=_own_files(agent, record)))
    check(found)
    if not apply:
        return _plan(found, env)
    refuse_running(env)
    refuse_held(agent / index_id())
    return run(found, env, now)
