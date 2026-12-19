"""pi local remove (j299 T9; plan R15, R19, I4, M4; lead d336, d337; spec D5): uninstall what Sinter installed for a
local entry, or one unused artefact, and nothing else. Deletion rules here (T5 keeps manifest I/O): owned_refusal,
removal_list. A manifest file goes only from its R4 folder, its real path the one written, no link on any component,
size + sha256 as recorded, its manifest installed and owned (d336); a found file (owned: false), a changed file and a
file no manifest lists stay, named; then only folders left empty. Key, log + rotation, template and server state by
derived path only; the server's `.lock` always stays (server_lock holds that path). Stop first (d337): Sinter's server
stopped, none running, or NotOurs (main cleared its record) -> the whole removal; UNCHECKABLE, STOP_FAILED or an
unreadable record -> NOT_STOPPED, nothing removed, non-zero. Every path deleted is on the list shown before the yes
(apply passes the paths its proposal showed as `only`). Adopted (always-on): never stopped, its server's files never
touched; Sinter's records and its key copy go. orphan_identity_lines: trust entries no destination here has now.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import json
import os
import stat
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

import outside_hook_privacy as privacy
import sessions_pi_local
import sessions_pi_server
from sessions_base import Refusal
from sessions_gpu import Waiter, wake_lines
from sessions_land_state import pid_view
from sessions_pi_local import (PI_MODELS_FILE, LocalProvider, check_unchanged_data, is_local_name, is_loopback,
                               key_env_name, key_path, local_root)
from sessions_pi_local_fetch import ARTEFACT_BUSY
from sessions_pi_local_template import template_path
from sessions_pi_manifest import (KIND_CLASH, artefact_folder, artefact_name_refusal, artefact_path, entry_uses_path,
                                  file_digest, placement_refusal, read_artefact, read_uses, users_of)
from sessions_pi_propose_rules import shown
from sessions_pi_run_local import DOWN_SUFFIX
from sessions_pi_server import MachineBusy, server_lock, stop_server
from sessions_pi_server_stop import (HOST_VIEWS, MAY_RUN, STILL_ANSWERS, NotOurs, _read_file, _server_int, port_held,
                                     server_file, woken_of)
from sessions_pi_state import _write_atomic, load_models, models_lock, pi_file_lock, save_models, state_dir
from sessions_trust_change import Change

UNLINK = os.unlink  # seams: a test sees the order of deletions
RMDIR = os.rmdir
GIB = 1024 ** 3
YES = 'yes'
LOCK_WAIT_SECONDS = 10.0
SERVER_STATE = ('.json', '.pid', DOWN_SUFFIX)  # R15: server state by derived path; '.lock' never deleted
REPARSE_POINT = 0x400

QUESTION = 'Remove them? Type yes to remove; anything else stops: '
NOT_STOPPED = 'Not stopped: {why}. Nothing removed: run this again once it is stopped.'
NOT_LISTED = 'its server record was not on the list shown before the yes'
STARTED_AGAIN = 'its server started again after the stop (a run started it on demand)'
NO_RECORD = 'its server record {path} holds no record Sinter can read, and {state}'
RECORD_KEPT = 'its server record {path} is no file Sinter reads ({why})'
NOT_REMOVED = 'Not removed: nothing changed.'
NO_SUCH = 'No local entry {name}: nothing to remove (pi local status lists them).'
NO_ARTEFACT = 'No artefact {artefact}: no manifest names it, so Sinter removes nothing of it.'
ARTEFACT_USED = 'Artefact {artefact} is used by {entries}: remove those entries first (pi local remove NAME).'
ONE_TARGET = 'pi local remove takes an entry NAME or --artefact A, one of them.'
IDENTITY_WITH_ARTEFACT = '--drop-identity goes with an entry NAME: an artefact has no trust identity.'
PI_UNUSABLE = "{path} cannot be read as Pi's models.json ({detail}): fix it or move it away; nothing removed."
ENTRY_LINE = ("Removes local entry {name}: Sinter's record of it, its model entries and its Pi provider block; its "
              'server stopped first when Sinter started it, which ends any run or Pi session using it then.')
RUN_ENDS = 'Ends run {run}: it runs on this server, which the removal stops.'
SESSION_ENDS = 'Pi session {session} loses its local model: it runs on this server, which the removal stops.'
IDENTITY_LINE = 'Drops the trust identity of local:{name} from the machine store (one admin prompt).'
IDENTITY_KEPT = ('Trust identity of local:{name} not dropped ({why}): sessions.py check lists it with the sessions.py '
                 'trust remove identity:<hex> line that drops it.')
ORPHAN = 'orphan identity: {key} ({label}): no destination here has it now; sessions.py trust remove identity:{key}'
FREED = 'Freed {gb:.2f} GB.'
# kept: why
CHANGED = 'changed since Sinter installed it'
NOT_SINTER = 'not installed by Sinter'
FOUND = 'found in place, not installed by Sinter'
PENDING = 'its fetch did not finish: pi local fetch --name {artefact} completes it'
USED = 'used by {entries}'
ADOPTED = 'used by the adopted server {name}: Sinter never touches its files'
LOCK = 'left to the server lock: empty, harmless; it removes it when free'
NOT_SHOWN = 'not on the list shown before the yes'
NOT_FILE = 'a link or not a regular file: Sinter deletes only files it wrote'
NOT_REAL = 'reached through a link or junction: Sinter deletes only by real path'
NOT_EMPTY = 'folder not empty'
USES_KEPT = 'kept until its artefacts are removed: run this again'
BLOCK_CHANGED = 'Pi provider block {name}: changed since Sinter set it up'
GONE = 'gone already'
STUCK = 'cannot be deleted now ({detail}): run this again'

Item = tuple[str, int]  # path (a folder ends in os.sep), size
Kept = tuple[str, int, str]  # path, size, why


@dataclass(frozen=True)
class RemoveResult:
    freed_bytes: int
    kept: tuple[Kept, ...]
    removed: tuple[str, ...]


@dataclass
class _Artefact:
    name: str
    files: list[tuple[str, int, str]] = field(default_factory=list)  # path, size, kind: deletable now
    folders: list[str] = field(default_factory=list)  # deepest first, <A> last; each ends in os.sep
    manifest: Item | None = None  # None: pending, kept for its fetch
    kept: list[Kept] = field(default_factory=list)


@dataclass
class _Plan:
    artefacts: list[_Artefact] = field(default_factory=list)
    derived: list[Item] = field(default_factory=list)  # key, log, template, server state; the uses file last
    kept: list[Kept] = field(default_factory=list)

    def delete(self) -> list[Item]:
        items = [(path, size) for part in self.artefacts for path, size, _ in part.files]
        items += [(folder, 0) for part in self.artefacts for folder in part.folders]
        items += [part.manifest for part in self.artefacts if part.manifest is not None]
        return items + self.derived

    def kept_all(self) -> list[Kept]:
        return [item for part in self.artefacts for item in part.kept] + self.kept


# -- the rules (I4) ---------------------------------------------------------------------------------------------------


def _key(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.abspath(path))


def _size(path: str | os.PathLike[str]) -> int:
    try:
        return os.lstat(path).st_size
    except OSError:
        return 0


def _plain(found: os.stat_result, folder: bool = False) -> bool:
    kind = stat.S_ISDIR(found.st_mode) if folder else stat.S_ISREG(found.st_mode)
    return kind and not getattr(found, 'st_file_attributes', 0) & REPARSE_POINT


def owned_refusal(env: Mapping[str, str], artefact: str, path: str | os.PathLike[str], kind: str) -> str | None:
    """Why `path` is no file Sinter may delete for `artefact` now (R15), else None: placement_refusal (its R4 folder,
    incl. <folder>/sinter-models/<A>/; real path == lexical; no link), recorded in the artefact's manifest of that kind,
    installed and owned (d336), a regular file, size + sha256 as recorded. A damaged manifest -> Refusal."""
    text = os.fspath(path)
    refusal = placement_refusal(env, artefact, text, kind)
    if refusal is not None:
        return refusal
    manifest = read_artefact(env, artefact)
    if manifest is None:
        return NOT_SINTER
    if manifest.kind != kind:
        return KIND_CLASH.format(artefact=artefact, recorded=manifest.kind, kind=kind)
    recorded = next((item for item in manifest.files if _key(item.path) == _key(text) and item.kind == kind), None)
    if recorded is None:
        return NOT_SINTER
    if manifest.state != 'installed':
        return PENDING.format(artefact=artefact)
    if not manifest.owned:
        return FOUND
    try:
        found = os.lstat(text)
        if not _plain(found):
            return NOT_FILE
        if found.st_size != recorded.size or file_digest(text) != recorded.sha256:
            return CHANGED
    except FileNotFoundError:
        return GONE
    except OSError as error:
        return STUCK.format(detail=error.strerror or error)
    return None


def _derived_refusal(env: Mapping[str, str], path: Path) -> str | None:
    """A derived file (key, log, template, server state, uses file): a regular file, no link below <localRoot>."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return GONE
    except OSError as error:
        return STUCK.format(detail=error.strerror or error)
    if not _plain(found):
        return NOT_FILE
    root, lexical = os.path.abspath(local_root(env)), os.path.abspath(path)
    expected = os.path.join(os.path.realpath(root), os.path.relpath(lexical, root))
    return None if os.path.normcase(os.path.realpath(lexical)) == os.path.normcase(expected) else NOT_REAL


def _folder_refusal(folder: str) -> str | None:
    lexical = os.path.abspath(folder)
    try:
        found = os.lstat(lexical)
    except FileNotFoundError:
        return GONE
    except OSError as error:
        return STUCK.format(detail=error.strerror or error)
    if not _plain(found, folder=True):
        return NOT_FILE
    return None if os.path.normcase(os.path.realpath(lexical)) == os.path.normcase(lexical) else NOT_REAL


def _unlisted(top: Path, listed: set[str]) -> list[Kept]:
    """Every file, link or junction under `top` no manifest lists (Q2c); links never followed."""
    found: list[Kept] = []
    pending = [top]
    while pending:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            linked = stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & REPARSE_POINT
            if stat.S_ISDIR(info.st_mode) and not linked:
                pending.append(Path(entry.path))
            elif _key(entry.path) not in listed:
                found.append((entry.path, 0 if linked else info.st_size, NOT_SINTER))
    return sorted(found)


def _artefact_plan(env: Mapping[str, str], artefact: str) -> _Artefact | None:
    manifest = read_artefact(env, artefact)
    if manifest is None:
        return None
    part, listed = _Artefact(artefact), set()
    folders: dict[str, str] = {}
    tops: dict[str, Path] = {}
    for item in manifest.files:
        listed.add(_key(item.path))
        why = owned_refusal(env, artefact, item.path, item.kind)
        if why is None:
            part.files.append((os.path.abspath(item.path), item.size, item.kind))
        elif why != GONE:
            part.kept.append((item.path, _size(item.path), why))
        top = artefact_folder(env, artefact, item.path, item.kind)
        if top is None or placement_refusal(env, artefact, item.path, item.kind) is not None:
            continue
        tops[_key(top)] = top
        for folder in Path(os.path.abspath(item.path)).parents:
            if _folder_refusal(str(folder)) is None:
                folders[_key(folder)] = str(folder)
            if _key(folder) == _key(top):
                break
    parts = {_key(item.path + '.part') for item in manifest.files} if manifest.state != 'installed' else set()
    for top in tops.values():  # F-6: a pending fetch's own .part is Sinter's, kept for that fetch
        part.kept += [(path, size, PENDING.format(artefact=artefact) if _key(path) in parts else why)
                      for path, size, why in _unlisted(top, listed)]
    part.folders = [folders[key].rstrip(os.sep) + os.sep for key in sorted(folders, key=len, reverse=True)]
    path = artefact_path(env, artefact)
    if manifest.state == 'installed':
        part.manifest = (str(path), _size(path))
    else:
        part.kept.append((str(path), _size(path), PENDING.format(artefact=artefact)))
    return part


def _users(env: Mapping[str, str], artefact: str, skip: str | None = None) -> list[str]:
    """Entries using `artefact`: its uses list names it (users_of), or (T9-4) a path in its start command lies under
    the artefact's folders (an entry set up by hand on its files has no uses list). `skip`: the entry being removed."""
    manifest = read_artefact(env, artefact)
    tops = {_key(top) + os.sep for item in (manifest.files if manifest else ())
            if (top := artefact_folder(env, artefact, item.path, item.kind)) is not None}
    found = set(users_of(env, artefact))
    for entry, p in load_models(state_dir(env)).local.items():
        paths = [part for arg in p.start for part in (arg, arg.partition('=')[2]) if part and os.path.isabs(part)]
        if any(_key(path).startswith(top) for path in paths for top in tops):
            found.add(entry)
    return sorted(found - {skip})


def _entry_plan(env: Mapping[str, str], name: str) -> tuple[_Plan, LocalProvider | None]:
    if not isinstance(name, str) or not is_local_name(name):
        raise Refusal(NO_SUCH.format(name=repr(name)))
    local = load_models(state_dir(env)).local.get(name)
    uses_file = entry_uses_path(env, name)
    if local is None and not os.path.lexists(uses_file):
        raise Refusal(NO_SUCH.format(name=name))
    adopted = local is not None and local.mode == 'always-on'
    plan = _Plan()
    for artefact in read_uses(env, name):
        others = _users(env, artefact, name)
        if others or adopted:
            manifest = read_artefact(env, artefact)
            why = USED.format(entries=', '.join(others)) if others else ADOPTED.format(name=name)
            plan.kept += [(item.path, item.size, why) for item in (manifest.files if manifest else ())]
            continue
        part = _artefact_plan(env, artefact)
        if part is not None:
            plan.artefacts.append(part)
    derived = [key_path(env, name)]
    if not adopted:
        log = sessions_pi_server._log(env, name)
        derived += [log, log.with_name(log.name + '.1'), template_path(env, name)]
        derived += [server_file(env, name, suffix) for suffix in SERVER_STATE]
        lock = server_file(env, name, '.lock')
        if os.path.lexists(lock):
            plan.kept.append((str(lock), _size(lock), LOCK))
    for path in [*derived, uses_file]:
        refusal = _derived_refusal(env, path)
        if refusal is None:
            plan.derived.append((str(path), _size(path)))
        elif refusal != GONE:
            plan.kept.append((str(path), _size(path), refusal))
    pi_path = sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE
    block = _block_kept(local, _pi_models(pi_path)[0])
    if block is not None:
        plan.kept.append(block)
    return plan, local


def _artefact_only(env: Mapping[str, str], artefact: str) -> _Plan:
    refusal = artefact_name_refusal(artefact)
    if refusal is not None:
        raise Refusal(refusal)
    part = _artefact_plan(env, artefact)
    if part is None:
        raise Refusal(NO_ARTEFACT.format(artefact=artefact))
    users = _users(env, artefact)
    if users:
        raise Refusal(ARTEFACT_USED.format(artefact=artefact, entries=', '.join(users)))
    return _Plan([part])


def removal_list(env: Mapping[str, str], name: str | None = None,
                 artefact: str | None = None) -> tuple[list[Item], list[Kept]]:
    """(delete, kept): what `pi local remove NAME` or `--artefact A` deletes now (paths + sizes; a folder ends in
    os.sep, size 0, removed only once empty) and what it keeps, with why. Refusal: no such entry or artefact, an
    artefact still used, a damaged manifest or uses list."""
    if (name is None) == (artefact is None):
        raise Refusal(ONE_TARGET)
    plan = _entry_plan(env, name)[0] if name is not None else _artefact_only(env, str(artefact))
    return plan.delete(), plan.kept_all()


def list_lines(delete: Sequence[Item], kept: Sequence[Kept]) -> list[str]:
    lines = [f'delete: {path} (folder, once empty)' if path.endswith(os.sep) else f'delete: {path} ({size:,} bytes)'
             for path, size in delete]
    lines += [f'kept: {path} ({why})' for path, _, why in kept]
    total = sum(size for path, size in delete if not path.endswith(os.sep))
    return lines + [f'Frees {total / GIB:.2f} GB.']


# -- removal ----------------------------------------------------------------------------------------------------------


def _shown(plan: _Plan, only: Sequence[str] | None, header: Sequence[str],
           confirm: Callable[[str], str] | None) -> tuple[set[str], set[tuple[str, str]]]:
    """The list printed (with `only`: the paths a proposal showed, nothing else), then the yes. (the keys that may
    be deleted, the kept lines shown)."""
    delete, kept = plan.delete(), plan.kept_all()
    if only is not None:
        wanted = {_key(path) for path in only}
        kept += [(path, size, NOT_SHOWN) for path, size in delete if _key(path) not in wanted]
        delete = [item for item in delete if _key(item[0]) in wanted]
    for line in [*header, *list_lines(delete, kept)]:
        print(shown(line))
    try:
        answer = (confirm or input)(QUESTION)
    except EOFError:
        answer = ''
    if answer.strip().lower() != YES:
        raise Refusal(NOT_REMOVED)
    return {_key(path) for path, _ in delete}, {(_key(path), why) for path, _, why in kept}


@contextlib.contextmanager
def _artefact_locks(env: Mapping[str, str], names: Sequence[str], now: datetime) -> Iterator[set[str]]:
    """fetch's own per-artefact lock (T6) on each: no fetch of one runs while its files go."""
    with contextlib.ExitStack() as held:
        for name in names:
            path = local_root(env) / 'downloads' / 'artefacts' / f'{name}.lock'
            held.enter_context(pi_file_lock(path, now, ARTEFACT_BUSY.replace('{artefact}', name), 0.0))
        yield set(names)


def _server_up(env: Mapping[str, str], name: str) -> bool:
    return any(os.path.lexists(server_file(env, name, suffix)) for suffix in ('.json', '.pid'))


def _wake(waiters: list[Waiter], project: Path | None) -> None:
    for line in wake_lines(waiters, project if project is not None else Path.cwd()):
        print(line)


def _why(error: BaseException) -> str:
    text = str(error).strip()
    return text.removeprefix('Not stopped: ').rstrip('.')


def _no_record(env: Mapping[str, str], name: str) -> Path | None:
    """The server file main reads that holds no record Sinter can read (junk, not a JSON object; no pid in it nor in
    the pidfile of a start not finished), else None. Lock-free; main's stop clears such a file as stopped."""
    path, pidfile = server_file(env, name, '.json'), server_file(env, name, '.pid')
    record = _read_file(path)
    if record is None and not os.path.lexists(pidfile):
        return None
    if record == {}:
        return path
    if record is not None and (port_held(record) or _server_int(record.get('pid')) is not None):  # marker: PortHeld
        return None
    started = _read_file(pidfile)
    if started is None:
        return path if record is not None else None
    return None if _server_int(started.get('pid')) is not None else pidfile


def _ending_lines(env: Mapping[str, str], name: str) -> list[str]:
    """T9-8: what the stop ends, named before the yes: each live run on the server (stop_server's end_run) and each
    live Pi session on it (no spare_session_leases here: it loses its server). Lock-free read."""
    record, state = _read_file(server_file(env, name, '.json')) or {}, state_dir(env)
    lines = []
    for lease in sessions_pi_server._leases(record):
        run = lease.get('run')
        if isinstance(run, str) and run and sessions_pi_server._run_live(state, lease):
            lines.append(RUN_ENDS.format(run=run))
        elif sessions_pi_server._session_held(lease):
            lines.append(SESSION_ENDS.format(session=str(lease.get('session', ''))[:8]))
    return lines


def _record_check(env: Mapping[str, str], name: str, local: LocalProvider | None) -> None:
    """T9-1 (d337: an unreadable record confirms no stop): such a record -> Refusal(NOT_STOPPED), unless the entry's
    loopback port is silent. Probe as main's: loopback only, short timeout, outside every lock, never from a nested pid
    view (it may not reach the host's server)."""
    path = _no_record(env, name)
    if path is None:
        return
    url = local.base_url if local is not None else ''
    state = MAY_RUN
    if url and is_loopback(url) and pid_view() in HOST_VIEWS:
        if sessions_pi_server._get(url.rstrip('/') + sessions_pi_server.MODELS_ROUTE, None)[0] is None:
            return
        state = STILL_ANSWERS
    raise Refusal(NOT_STOPPED.format(why=NO_RECORD.format(path=path, state=state)))


def _stop(env: Mapping[str, str], name: str, now: datetime, allowed: set[str], shown_kept: set[tuple[str, str]],
          project: Path | None) -> None:
    """d337: main's stop_server before any deletion. Stopped, none running, or NotOurs (record cleared, the other
    program never touched) -> returns; any other refusal with the record still there -> Refusal(NOT_STOPPED)."""
    present = [server_file(env, name, suffix) for suffix in ('.json', '.pid')]
    present = [path for path in present if os.path.lexists(path)]
    if not present:
        return
    for path in present:
        why = next((why for key, why in shown_kept if key == _key(path) and why != NOT_SHOWN), None)
        if why is not None:  # shown as kept (a link, not a regular file): no record Sinter reads
            raise Refusal(NOT_STOPPED.format(why=RECORD_KEPT.format(path=path, why=why)))
        if _key(path) not in allowed:
            raise Refusal(NOT_STOPPED.format(why=NOT_LISTED))
    import sessions_pi_local_cli  # call time: it imports this module at call time too
    try:
        woken = stop_server(env, name, now, sessions_pi_local_cli._end_run(state_dir(env), now))
    except NotOurs as other:
        _wake(woken_of(other), project)
        print(other)
        return
    except (Refusal, MachineBusy) as error:
        _wake(woken_of(error), project)
        if _server_up(env, name):
            raise Refusal(NOT_STOPPED.format(why=_why(error))) from None
        return
    _wake(woken, project)
    print(f'Local model {name} stopped.')


def _gone(path: str, folder: bool = False) -> str | None:
    """Deleted (None), else why not."""
    try:
        (RMDIR if folder else UNLINK)(os.path.abspath(path))
    except FileNotFoundError:
        return GONE
    except OSError as error:
        if folder and os.path.isdir(path) and any(os.scandir(path)):
            return NOT_EMPTY
        return STUCK.format(detail=error.strerror or error)
    return None


def _execute(env: Mapping[str, str], plan: _Plan, allowed: set[str], locked: set[str],
             after_files: Callable[[], list[Kept]] | None) -> RemoveResult:
    """Each path on the shown list and in `plan` (made now, under the locks) re-checked, then deleted: artefact files,
    their folders once empty, manifests, derived files; then `after_files` (the entry's records); the uses file last,
    once every artefact's manifest went."""
    removed: list[str] = []
    kept: list[Kept] = []
    freed, whole = 0, True

    def keep(path: str, size: int, why: str | None) -> bool:
        if why is None:
            return False
        if why != GONE:
            kept.append((path, size, why))
        return True
    for part in plan.artefacts:
        kept += part.kept
        mine = part.name in locked
        done = True
        for path, size, kind in part.files:
            why = NOT_SHOWN if not mine or _key(path) not in allowed else owned_refusal(env, part.name, path, kind)
            why = why or placement_refusal(env, part.name, path, kind) or _gone(path)  # T9-3: again after the hash
            if keep(path, size, why):
                done = done and why != NOT_SHOWN and not str(why).startswith('cannot')  # a retry needs the manifest
                continue
            removed.append(path)
            freed += size
        for folder in part.folders:
            allowed_here = mine and _key(folder) in allowed
            if not keep(folder, 0, (None if allowed_here else NOT_SHOWN) or _folder_refusal(folder) or
                        _gone(folder, folder=True)):
                removed.append(folder)
        if part.manifest is not None and done and mine and _key(part.manifest[0]) in allowed:
            if not keep(part.manifest[0], part.manifest[1], _derived_refusal(env, Path(part.manifest[0])) or
                        _gone(part.manifest[0])):
                removed.append(part.manifest[0])
                freed += part.manifest[1]
                continue
        whole = False
    kept += plan.kept
    *files, uses = plan.derived or [('', 0)]
    for path, size in files:
        if not keep(path, size, (None if _key(path) in allowed else NOT_SHOWN) or
                    _derived_refusal(env, Path(path)) or _gone(path)):
            removed.append(path)
            freed += size
    if after_files is not None:
        kept += [item for item in after_files() if item not in kept]
    if uses[0]:
        why = None if whole and _key(uses[0]) in allowed else USES_KEPT if not whole else NOT_SHOWN
        if not keep(uses[0], uses[1], why or _derived_refusal(env, Path(uses[0])) or _gone(uses[0])):
            removed.append(uses[0])
            freed += uses[1]
    return RemoveResult(freed, tuple(kept), tuple(removed))


def _report(result: RemoveResult, shown_kept: set[tuple[str, str]]) -> None:
    for path, _, why in result.kept:
        if (_key(path), why) not in shown_kept and why != LOCK:  # a lock not shown: server_lock's own, released
            print(shown(f'kept: {path} ({why})'))
    print(f'Removed {len(result.removed)} path(s).')
    print(FREED.format(gb=result.freed_bytes / GIB))


def _pi_models(path: Path) -> tuple[dict[str, Any] | None, int]:
    """Pi's models.json and its mode; None when there is none. Not a regular file or not a JSON object -> Refusal."""
    try:
        found = os.lstat(path)
    except FileNotFoundError:
        return None, 0
    try:
        if not stat.S_ISREG(found.st_mode):
            raise ValueError('not a regular file')
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('providers', {}), dict):
            raise ValueError('not an object with a providers object')
    except (OSError, ValueError) as error:
        raise Refusal(PI_UNUSABLE.format(path=path, detail=error)) from None
    return data, stat.S_IMODE(found.st_mode)


def _block_kept(local: LocalProvider | None, data: dict[str, Any] | None) -> Kept | None:
    """T9-2: Pi's provider block of `local`, kept with why, when there and no longer setup's own (check_unchanged_data:
    record checksum, baseUrl; apiKey setup's form); None: no such block, or setup's own (it goes)."""
    import sessions_pi_local_cli  # call time: it imports this module at call time too
    providers = data.get('providers', {}) if data is not None else {}
    if local is None or local.name not in providers:
        return None
    own_key = sessions_pi_local_cli.KEYLESS_API_KEY if local.keyless else '$' + key_env_name(local.name)
    block = providers[local.name]
    try:
        check_unchanged_data(local, data)
        if isinstance(block, dict) and block.get('apiKey') == own_key:
            return None
    except Refusal:
        pass
    path = sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE
    return str(path), _size(path), BLOCK_CHANGED.format(name=local.name)


def _drop_entry(env: Mapping[str, str], name: str, now: datetime) -> list[Kept]:
    """Sinter's local record, the model entries and budget on it, and its own Pi provider block (one Sinter set up:
    only while Sinter's record names it and the block is still setup's own, T9-2; another provider never touched),
    under models_lock. The block kept: [its kept line]."""
    state = state_dir(env)
    kept: list[Kept] = []
    with models_lock(state, now):
        models = load_models(state)
        path = sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE
        data, mode = _pi_models(path)
        if name in models.local and data is not None and name in data.get('providers', {}):
            block = _block_kept(models.local[name], data)
            if block is None:
                providers = {key: value for key, value in data['providers'].items() if key != name}
                _write_atomic(path, json.dumps({**data, 'providers': providers}, indent=2) + '\n', mode=mode)
            else:
                kept.append(block)
        save_models(state, replace(models, entries={key: entry for key, entry in models.entries.items()
                                                    if entry.provider != name},
                                   budgets={key: value for key, value in models.budgets.items() if key != name},
                                   local={key: value for key, value in models.local.items() if key != name}))
    return kept


def _identity_batch(env: Mapping[str, str], name: str) -> list[Change]:
    """`trust remove local:NAME`'s changes (shared trust_changes), built while the entry still resolves."""
    import outside_hook_store as store_reader
    import sessions_trust_cli as trust_cli
    try:
        _, _, batch = trust_cli.trust_changes(env, f'local:{name}', None,
                                              lambda: trust_cli.changing_store(store_reader.TRUST_JSON))
    except (Refusal, ValueError, privacy.ResolveRefused) as why:
        print(shown(IDENTITY_KEPT.format(name=name, why=why)))
        return []
    if not batch:
        print(f'trust: local:{name}: no store entry to drop')
    return batch


def _drop_identity(env: Mapping[str, str], name: str, batch: list[Change]) -> None:
    import sessions_trust_change as trust_change
    import sessions_trust_floor as floor
    try:
        trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': batch})
    except ValueError as why:
        print(shown(IDENTITY_KEPT.format(name=name, why=why)))
        return
    for change in batch:
        print(shown(f'trust: {change["label"]} {change["identity"][:12]}: {change["old"] or "(no entry)"} -> '
                    '(no entry)'))
    if not floor.run_batch(batch, env):  # one admin prompt
        print(shown(IDENTITY_KEPT.format(name=name, why='the admin prompt did not apply it')))


def remove_local(env: Mapping[str, str], name: str, now: datetime, drop_identity: bool,
                 confirm: Callable[[str], str] | None = None, only: Sequence[str] | None = None,
                 project: Path | None = None) -> RemoveResult:
    """`pi local remove NAME [--drop-identity]`: the list (paths + sizes, kept with why), the yes (`confirm`, default
    input; apply: always yes, `only` = its shown paths), stop first (d337), then each path re-checked and deleted, the
    entry's records dropped, the identity dropped through one admin prompt. Refusal: nothing removed."""
    plan, local = _entry_plan(env, name)
    adopted = local is not None and local.mode == 'always-on'
    _pi_models(sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE)  # unusable -> refused before anything
    batch = _identity_batch(env, name) if drop_identity else []
    header = [ENTRY_LINE.format(name=name)] + ([IDENTITY_LINE.format(name=name)] if batch else [])
    header += [] if adopted else _ending_lines(env, name)
    allowed, shown_kept = _shown(plan, only, header, confirm)
    if not adopted:
        _record_check(env, name, local)  # its probe outside every lock
    with _artefact_locks(env, [part.name for part in plan.artefacts], now) as locked:
        if not adopted:
            _stop(env, name, now, allowed, shown_kept, project)
        with contextlib.nullcontext() if adopted else server_lock(env, name, now, LOCK_WAIT_SECONDS):
            if not adopted and _server_up(env, name):
                raise Refusal(NOT_STOPPED.format(why=STARTED_AGAIN))  # F-7: up after _stop = started anew
            result = _execute(env, _entry_plan(env, name)[0], allowed, locked, lambda: _drop_entry(env, name, now))
    _report(result, shown_kept)
    if batch:
        _drop_identity(env, name, batch)
    return result


def remove_artefact(env: Mapping[str, str], artefact: str, now: datetime,
                    confirm: Callable[[str], str] | None = None, only: Sequence[str] | None = None) -> RemoveResult:
    """`pi local remove --artefact A`: refused while any entry's uses lists it; else as remove_local, files only."""
    allowed, shown_kept = _shown(_artefact_only(env, artefact), only, [], confirm)
    with _artefact_locks(env, [artefact], now) as locked:
        result = _execute(env, _artefact_only(env, artefact), allowed, locked, None)
    _report(result, shown_kept)
    return result


def run_remove(project: Path, env: Mapping[str, str], now: datetime, args: Any) -> int:
    """The CLI (terminal-only: run_local checked it)."""
    if (args.name is None) == (args.artefact is None):
        raise Refusal(ONE_TARGET)
    if args.artefact is not None:
        if args.drop_identity:
            raise Refusal(IDENTITY_WITH_ARTEFACT)
        remove_artefact(env, args.artefact, now)
    else:
        remove_local(env, args.name, now, args.drop_identity, project=project)
    return 0


# -- the proposal row, check ------------------------------------------------------------------------------------------


def _facts(facts: object) -> tuple[list[Item], list[Kept]]:
    if not isinstance(facts, dict) or set(facts) != {'delete', 'kept'}:
        raise ValueError('facts are not the lists pi propose records')
    delete, kept = facts['delete'], facts['kept']
    if not isinstance(delete, list) or not isinstance(kept, list) or not all(
            isinstance(item, list) and len(item) == width and isinstance(item[0], str) and os.path.isabs(item[0])
            and type(item[1]) is int and item[1] >= 0 and (width == 2 or isinstance(item[2], str))
            for items, width in ((delete, 2), (kept, 3)) for item in items):
        raise ValueError('facts are not the lists pi propose records')
    return [(item[0], item[1]) for item in delete], [(item[0], item[1], item[2]) for item in kept]


def proposal_row(env: Mapping[str, str], name: str | None, artefact: str | None, drop_identity: bool,
                 facts: object) -> tuple[dict[str, Any], tuple[str, ...], list[str]]:
    """`pi propose remove` (T7 table): (facts, the step's words, the shown lines). Facts None = removal_list now;
    recorded = kept as shown (apply deletes only paths both on them and in the rules then)."""
    if (name is None) == (artefact is None):
        raise Refusal(ONE_TARGET)
    if artefact is not None and drop_identity:
        raise Refusal(IDENTITY_WITH_ARTEFACT)
    refusal = artefact_name_refusal(artefact) if artefact is not None else \
        None if is_local_name(str(name)) else NO_SUCH.format(name=repr(name))
    if refusal is not None:
        raise Refusal(refusal)
    if facts is None:
        delete, kept = removal_list(env, name, artefact)
        facts = {'delete': [[path, size] for path, size in delete], 'kept': [list(item) for item in kept]}
    delete, kept = _facts(facts)
    assert isinstance(facts, dict)
    if name is not None:
        command = ('pi', 'local', 'remove', name, *(('--drop-identity',) if drop_identity else ()))
        header = [ENTRY_LINE.format(name=name)] + ([IDENTITY_LINE.format(name=name)] if drop_identity else [])
    else:
        command, header = ('pi', 'local', 'remove', '--artefact', str(artefact)), []
    return facts, command, header + list_lines(delete, kept)


def orphan_identity_lines(env: Mapping[str, str], store: privacy.StoreView | None = None) -> list[str]:
    """sessions.py check: each trust entry labelled local:/pi: whose label resolves to no destination with its
    identity now (a removed entry's, or older fields). No trusted store or Sinter's models unreadable: none."""
    import outside_hook_store as store_reader
    import sessions_trust_change as trust_change
    import sessions_trust_cli as trust_cli
    import sessions_trust_floor as floor
    view = privacy.current_store(floor.PLATFORM) if store is None else store
    if not isinstance(view, store_reader.TrustedStore):
        return []
    try:
        load_models(state_dir(env))
        raw = view.files().get(store_reader.TRUST_JSON)
    except (Refusal, OSError):
        return []
    document = trust_change.shaped(store_reader.TRUST_JSON, raw) if raw is not None else None
    entries = document.get('destinations') if isinstance(document, dict) else None
    lines = []
    for key, entry in sorted(entries.items()) if isinstance(entries, dict) else ():
        label = entry.get('label') if isinstance(entry, dict) else None
        if not isinstance(label, str) or label.partition(':')[0] not in ('local', 'pi'):
            continue
        try:
            current: str | None = privacy.identity_of(trust_cli.resolve_destination(label, env))
        except (Refusal, ValueError, OSError, privacy.ResolveRefused):
            current = None
        if current != key:
            lines.append(ORPHAN.format(key=_unique_prefix(key, entries or {}), label=trust_change.shown(label)))
    return lines


def _unique_prefix(key: str, keys: Iterable[object]) -> str:
    """T9-9: the shortest prefix of `key`, 12 hex at least, no other store key starts with (trust remove takes it)."""
    others = [str(other) for other in keys if other != key]
    for length in range(12, len(key)):
        if not any(other.startswith(key[:length]) for other in others):
            return key[:length]
    return key
