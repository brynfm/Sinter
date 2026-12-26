"""Floors, project identity, floor verbs, guard paths (j325 S1 T9; spec D2; plan R8, R13, R14, Q-B; Rulings F4, F8).

Identity (R8): `git:<lexically smallest root commit of HEAD>` where the root holds `.git` (a worktree: its repository's);
else the marker `<root>/.sinter-project` (`marker:<32 hex>`), minted unwritten and written by this, unelevated, only
after the helper applied the batch. A floor applies at its recorded roots only (outside_hook_store).

A privacy.json mark is unconfirmed while the floor pinned at its root lacks it or holds it lower; it counts `restricted`
till then (level_of). Only `lower` and `unmark` send a level below the stored one. One admin prompt (sessions_trust_change helper batch) per verb, terminal only: `privacy
confirm [PATH...]`, `privacy lower PATH --level L`, `privacy unmark` of a floor-held mark; `privacy mark` in the owner's
terminal offers it at once (Q-B). Each batch offers the root's other unconfirmed marks. No trusted store: `lower` and
`unmark` write privacy.json alone, terminal only (spec D2); `confirm` refuses. A linked worktree (`.git` file)
takes no floor change: it borrows the main tree's floor raise-only (Ruling T5 I1; owner choice pending).

Guard paths (R14, F8): `<config root>/sinter/guard-paths.json` `{schema, marked, writeProtected}`: absolute `/` globs
(`*`, `?`, `[...]`, `**` any names; a name's own glob characters as one-character classes); a path is covered when it
or a folder above it matches. Projects: the roots named, the previous file's (its privacy.json entries), every floor
root of a trusted store; one without privacy.json and floor drops out. Rewritten by every mark or floor change,
`privacy guard-paths` (SessionStart notice hook) and `check` (T22). No guard reads it since the guard cut (G12 gone):
its projects feed known_roots (trust setup)."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import datetime
from pathlib import Path

import outside_hook_core as core
import outside_hook_high_water as high_water
import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions_privacy as privacy_verbs
import sessions_privacy_mark as marks
import sessions_trust_change as trust_change
from outside_hook_privacy import CONFIG, LEVELS, ConfigUnreadable, Level, StoreView, level_rank, marks_at, one_form
from privacy_hooks_install import CHANGED, Change as FileChange, apply_changes
from sessions_base import Refusal, config_root
from sessions_privacy_paths import _literal, _same, mark_pattern

Change = trust_change.Change
MARKER = '.sinter-project'
MARKER_ID = re.compile(r'marker:[0-9a-f]{32}')
COMMIT = re.compile(r'[0-9a-f]{40}|[0-9a-f]{64}')
GUARD_PATHS = 'guard-paths.json'
PI_HANDOFFS = 'pi-handoffs'  # R13: S2's Pi session handoff notes
CHANGE_FOLDER = 'store-changes'
KIT = Path(__file__).resolve().parent / 'store'
PLATFORM = sys.platform  # the store's platform rules; tests set it with the honour stubs they use
GIT_ERRORS = (OSError, ValueError, subprocess.SubprocessError)
QUESTION = 'Confirm now with the admin prompt? [y/N] '
STAYS = 'stays unconfirmed: it counts restricted until sessions.py privacy confirm in your own terminal'
NO_STORE = ('no trusted machine store: every mark counts restricted, so there is nothing to confirm; an '
            'administrator runs sessions.py store setup first')
NO_STORE_LOWER = ('no trusted machine store: privacy.json alone holds the level; every mark counts restricted until '
                  'sessions.py store setup confirms it')
KIT_OVER_STORE = ("store: the store's helper fails its check (honour or helper.sha256): this admin prompt also "
                  "replaces it with this release's helper (its full text shown)")
NO_STORE_UNTRUSTED = ('the machine store fails its honour check (untrusted): every mark counts restricted; '
                      'sessions.py check says why')
WORKTREE = ("a linked worktree (its .git is a file) borrows its main tree's floor, raise-only: confirm, lower or unmark "
            'in the main tree')
UNKNOWN_FLOOR_LEVEL = ('store: the floor holds this mark at a level the helper does not know (hand-edited), so it '
                       'cannot take it out; run sessions.py privacy confirm on the same path first (it resets the '
                       'floor to restricted), then unmark again; nothing changed')
REPOINT = "store:this project's floor is recorded at another folder; the admin prompt re-points it here"
MARKER_UNWRITTEN = ('store: applied, but the project marker could not be written in {name} ({why}): the floor holds at '
                    'this folder; moved, its marks count restricted until confirmed again')
OUTCOME = {1: 'store: declined at the admin prompt; nothing changed',
           2: 'store: the helper refused the change (exit 2); nothing changed',
           3: 'store: the store changed since this was planned (exit 3); nothing changed, run again'}


def helper_not_built() -> bool:
    return trust_change.helper_not_built(KIT / trust_change.helper_name(PLATFORM), PLATFORM)


def no_store_text(store: StoreView, lowering: bool) -> str:
    """Why confirm or lower finds no store; never sends an untrusted store or a helper-less Windows to store setup."""
    if getattr(store, 'reason', None) == 'untrusted':
        return NO_STORE_UNTRUSTED
    if helper_not_built():
        held = 'privacy.json alone holds the level; ' if lowering else ''
        return f'no trusted machine store: {held}{trust_change.HELPER_NOT_BUILT}'
    return NO_STORE_LOWER if lowering else NO_STORE


def _answer(question: str) -> str:
    try:
        return input(question)
    except EOFError:  # no terminal input: no
        return ''


ANSWER: Callable[[str], str] = _answer  # seam: the owner's typed answer


def _yes(question: str) -> bool:
    return ANSWER(question).strip().lower() in ('y', 'yes')


# -- identity (R8) ---------------------------------------------------------------------------------------------------

def project_id(root: Path, mint: bool = False) -> str | None:
    """`git:` id where `root` holds `.git` and HEAD has a commit; else its marker; else a new marker id when `mint`
    (not written), else None."""
    if os.path.lexists(os.path.join(root, '.git')):
        found = sorted(commit for commit in _root_commits(root) if COMMIT.fullmatch(commit))
        if found:
            return 'git:' + found[0]
    marker = read_marker(root)
    return marker if marker is not None or not mint else _mint()


def _root_commits(root: Path) -> list[str]:
    """HEAD's root commits; [] on git's clean "no commit yet" (`rev-parse -q --verify HEAD` exits 1). Any other git
    failure (git missing, a refusal, a timeout) refuses: a repo with history never gets a marker id (R8, review M4)."""
    try:
        return store_reader.GIT(['-C', str(root), 'rev-list', '--max-parents=0', 'HEAD']).split()
    except GIT_ERRORS as error:
        failure = type(error).__name__
    try:
        store_reader.GIT(['-C', str(root), 'rev-parse', '-q', '--verify', 'HEAD'])
    except subprocess.CalledProcessError as probe:
        if probe.returncode == 1:
            return []
    except GIT_ERRORS:
        pass
    raise Refusal(f"git cannot read this project's history ({failure}): fix git here, then run again")


def _mint() -> str:
    return 'marker:' + uuid.uuid4().hex


def read_marker(root: Path) -> str | None:
    try:
        text = (Path(root) / MARKER).read_text(encoding='utf-8').strip()
    except (OSError, UnicodeDecodeError):
        return None
    return text if MARKER_ID.fullmatch(text) else None


# -- floors ----------------------------------------------------------------------------------------------------------

def _key(path: str) -> str:
    normal = os.path.normpath(path)
    return normal.casefold() if PLATFORM == 'win32' else normal


def _folded(pattern: str) -> str:
    return one_form(pattern, PLATFORM in ('win32', 'darwin'))


def unconfirmed(root: Path, store: StoreView) -> list[str]:
    """Patterns of root's privacy.json marks the floor pinned at `root` lacks or holds lower. Raises
    ConfigUnreadable as marks_at."""
    pinned = store.floor_for_root(Path(root)) if store.trusted else None
    held = {_folded(pattern): level for pattern, level in (pinned.marks if pinned else {}).items()}
    found: dict[str, None] = {}
    for mark in marks_at(Path(root)):
        level = held.get(_folded(mark.pattern))
        if level is None or level_rank(level) < level_rank(mark.level):
            found[mark.pattern] = None
    return list(found)


def file_levels(root: Path) -> dict[str, Level]:
    """Each privacy.json pattern at `root` -> its highest level; unreadable -> Refusal."""
    levels: dict[str, Level] = {}
    try:
        for mark in marks_at(Path(root)):
            levels[mark.pattern] = max(levels.get(mark.pattern, mark.level), mark.level, key=level_rank)
    except ConfigUnreadable as why:
        raise Refusal(f'{CONFIG} cannot be read ({why}): fix it, then run again') from None
    return levels


def _records(store: StoreView) -> list[store_reader.FloorRecord]:
    return store.floor_records() if isinstance(store, store_reader.TrustedStore) else []


def _raw_marks(store: StoreView, project: str) -> dict[str, Level | None]:
    """`project`'s floor marks as the helper compares `old` (T10 C1): an out-of-set level reads None (helper.py
    `_known`), never the read side's fail-closed `restricted`, which the helper would call stale."""
    files = store.files() if isinstance(store, store_reader.TrustedStore) else {}
    for name, raw in files.items():
        data = trust_change.shaped(name, raw) if name.startswith(store_reader.FLOOR_DIR + '/') else None
        if data is not None and data.get('project') == project:
            return {str(path): level if level in LEVELS else None for path, level in data['marks'].items()}
    return {}


def floor_changes(root: Path, store: StoreView, paths: Iterable[str], new: Level | None) -> list[Change]:
    """Floor changes setting each path to `new` (None = unmark; one stored higher stays) at `root`, plus a `floor-root`
    when the root is not yet pinned: a new record, or the project's re-pointed here (old roots still holding it kept)."""
    return floor_batch(Path(root), store, {path: new for path in paths})


def floor_batch(root: Path, store: StoreView, targets: Mapping[str, Level | None],
                minted: dict[str, str] | None = None, lowers: bool = False) -> list[Change]:
    """Floor changes setting each target pattern at `root` to its level (None = unmark), plus the `floor-root` that
    pins `root` when needed. Without `lowers` a pattern stored higher keeps that level, wherever the project is pinned:
    a second clone's privacy.json is no word to lower it. `minted`: the batch's new marker id per root, shared by a verb and its offer (T9 review
    I1: one id per batch)."""
    if os.path.isfile(os.path.join(root, '.git')):
        raise Refusal(WORKTREE)
    real = os.path.realpath(root)
    records = _records(store)
    here = [record for record in records if any(_key(text) == _key(real) for text in record.roots)]
    project = project_id(root)
    if project is None and not here:
        project = (minted if minted is not None else {}).setdefault(_key(real), _mint())
    record = next((item for item in here if item.project == project), here[0] if here else None)
    changes: list[Change] = []
    if record is not None:
        project = record.project
        pinned = next(text for text in record.roots if _key(text) == _key(real))
    else:
        assert project is not None  # minted
        record = next((item for item in records if item.project == project), None)
        kept = [text for text in (record.roots if record else ()) if project_id(Path(text)) == project]
        changes.append({'kind': 'floor-root', 'project': project, 'old': list(record.roots) if record else None,
                        'new': [*kept, real]})
        pinned = real
    held = _raw_marks(store, project) if record else {}
    levels = {} if lowers else _stored_levels(root, store, project)
    for path, new in targets.items():
        if new is not None:
            new = max(new, levels.get(_folded(path), new), key=level_rank)
        stored = next((pattern for pattern in held if _folded(pattern) == _folded(path)), path)
        if held.get(stored) != new:
            changes.append({'kind': 'floor', 'project': project, 'root': pinned, 'path': stored,
                            'old': held.get(stored), 'new': new})
    if record is None and len(changes) == 1:
        return []  # review M1: a new record with no mark pins nothing; a re-point stays
    return changes


def _stored_levels(root: Path, store: StoreView, project: str | None) -> dict[str, Level]:
    """Folded pattern -> level the store holds for `root`: the floor pinned there, else `project`'s, pinned elsewhere."""
    pinned = store.floor_for_root(Path(root)) if store.trusted else None
    marks = pinned.marks if pinned else next(
        (record.marks for record in _records(store) if project is not None and record.project == project), {})
    levels: dict[str, Level] = {}
    for pattern, level in marks.items():
        levels[_folded(pattern)] = max(levels.get(_folded(pattern), level), level, key=level_rank)
    return levels


def offer_unconfirmed(roots: Iterable[Path], store: StoreView | None = None, skip: Collection[str] = (),
                      minted: dict[str, str] | None = None) -> list[Change]:
    """Every elevated verb: the roots' unconfirmed marks (but `skip`), at floor_batch's levels, joining its
    batch when the owner says yes; else none. A worktree or unreadable config offers nothing. `minted`: the verb's
    (floor_batch)."""
    view = store if store is not None else privacy.current_store(PLATFORM)
    changes: list[Change] = []
    for root in roots:
        if os.path.isfile(os.path.join(root, '.git')):
            continue
        try:
            waiting = [pattern for pattern in unconfirmed(root, view) if pattern not in skip]
        except ConfigUnreadable:
            continue
        if waiting and _yes(f'{len(waiting)} other unconfirmed mark(s) here: add them to this admin prompt? [y/N] '):
            levels = file_levels(root)
            changes += floor_batch(Path(root), view, {pattern: levels[pattern] for pattern in waiting}, minted)
    return changes


def merged(changes: Iterable[Change]) -> list[Change]:
    """One floor change per (project, path), the first kept (a verb and its offer both add one), at the highest level
    any names (two clones of one project; an unmark stays an unmark). One `floor-root` per
    project: a later root of it (a second clone) folds into the first's `new` (T10 review I1: every root the batch
    confirms marks at is pinned). Other kinds pass as they are. Two projects' `floor-root` pinning one folder:
    refused, nothing launched (T9 review I1: later verbs would edit one record only)."""
    seen: dict[tuple[str, str], Change] = {}
    pins: dict[str, Change] = {}
    kept: list[Change] = []
    for change in changes:
        if change['kind'] == 'floor-root':
            first = pins.get(change['project'])
            if first is None:
                first = pins[change['project']] = {**change, 'new': []}
                kept.append(first)
            elif first['old'] != change['old']:  # one store view reads one record: never expected
                raise Refusal("store: one project's floor read two ways in this batch; nothing changed, run again")
            held = {_key(text) for text in first['new']}
            first['new'] += [text for text in change['new'] if _key(text) not in held]
            continue
        if change['kind'] == 'floor':
            earlier = seen.get((change['project'], change['path']))
            if earlier is None:
                change = seen[(change['project'], change['path'])] = {**change}
            else:  # two clones of one project: the higher level holds both; an unmark (None) stays as sent
                if earlier['new'] is not None and change['new'] is not None and \
                        level_rank(change['new']) > level_rank(earlier['new']):
                    earlier['new'] = change['new']
                continue
        kept.append(change)
    pinned: dict[str, str] = {}
    for pin in pins.values():
        if any(pinned.setdefault(_key(text), pin['project']) != pin['project'] for text in pin['new']):
            raise Refusal('store: two projects would pin one folder in this batch; nothing changed')
    return kept


def helper_update(release: str, store_root: Path) -> Change:
    """A `helper-update` to the kit helper at the release hash (refused otherwise); old = the store helper's sha256
    (null: none)."""
    name = trust_change.helper_name(PLATFORM)
    kit, held = KIT / name, store_root / name
    try:
        data = kit.read_bytes()
        text = data.decode('utf-8')
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal(f'store: kit helper {kit} unreadable ({type(error).__name__})') from None
    if hashlib.sha256(data).hexdigest() != release:
        raise Refusal(f'store: kit helper {kit}: sha256 is not the recorded release hash; install the release')
    try:
        old = hashlib.sha256(held.read_bytes()).hexdigest() if privacy.is_present(held) else None
    except OSError as error:
        raise Refusal(f'store: {held} unreadable ({type(error).__name__})') from None
    return {'kind': 'helper-update', 'oldSha256': old, 'newSha256': release, 'text': text}


def run_batch(changes: list[Change], env: Mapping[str, str]) -> bool:
    """One admin prompt for `changes` (R19 helper choice); True once the helper applied them, else says why. The kit
    chosen over a held store helper that fails its check: a kit helper applies a batch only with a helper-update to
    itself, so every verb's batch carries one (T6 note)."""
    state = core.state_dir(config_root(env))
    release = trust_change.recorded_helper_hash(state / 'installed.json', PLATFORM)
    name = trust_change.helper_name(PLATFORM)
    try:
        root = privacy.STORE_ROOT_OF(PLATFORM)
        choice = trust_change.choose_helper(root, KIT / name, release, PLATFORM)
        if (choice[0] == 'kit' and release is not None and privacy.is_present(root / name)
                and not any(change['kind'] == 'helper-update' for change in changes)):
            print(KIT_OVER_STORE)
            changes = [helper_update(release, root), *changes]
        path, sha = trust_change.write_change_file(changes, state / CHANGE_FOLDER)
    except ValueError as error:
        raise Refusal(f'store: {error}') from None
    print(f'store: {len(changes)} change(s) shown in the admin prompt; type yes there to apply them')
    try:
        code = trust_change.launch_helper(path, sha, choice, release, PLATFORM)
    except ValueError as error:
        raise Refusal(f'store: {error}') from None
    finally:
        with contextlib.suppress(OSError):
            path.unlink()
    print('store: applied' if code == 0 else OUTCOME.get(code, f'store: helper exit {code}; nothing changed'))
    return code == 0


def apply_batch(env: Mapping[str, str], batch: list[Change], roots: Iterable[Path],
                after: Callable[[], None] | None = None) -> int:
    """`batch` (merged) through the helper; once applied: minted markers, `after` (privacy.json), guard paths for
    `roots`, each tried. 0 applied; 1 not applied (said why); 2 applied, a marker unwritten (said: the store changed,
    T10 review M5, T9 R1 N2)."""
    if batch and not run_batch(batch, env):
        return 1
    unwritten = write_markers(batch)
    for line in unwritten:
        print(line)
    try:
        if after is not None:
            after()
    finally:
        refresh_guard_paths(env, roots)
    return 2 if unwritten else 0


def write_markers(batch: Iterable[Change]) -> list[str]:
    """R8: the minted marker, unelevated, at each root an applied `floor-root` pins that holds none. Never raises:
    each root it cannot write -> a line to say."""
    unwritten: list[str] = []
    for change in batch:
        if change['kind'] != 'floor-root' or not MARKER_ID.fullmatch(change['project']):
            continue
        for text in change['new']:
            if read_marker(Path(text)) is not None:
                continue
            try:
                _write(Path(text) / MARKER, change['project'] + '\n')
            except (Refusal, OSError) as error:
                why = CHANGED if isinstance(error, Refusal) else type(error).__name__
                unwritten.append(MARKER_UNWRITTEN.format(name=Path(text).name, why=why))
    return unwritten


def _finish(top: Path, env: Mapping[str, str], batch: list[Change], after: Callable[[], None] | None = None) -> int:
    """A floor verb's batch, merged, through the helper (apply_batch), guard paths for `top`."""
    batch = merged(batch)
    if any(change['kind'] == 'floor-root' and change['old'] for change in batch):
        print(REPOINT)
    return apply_batch(env, batch, [top], after)


def _write(path: Path, text: str) -> None:
    before = path.read_bytes() if path.is_file() else None
    said = apply_changes([FileChange(path, 'file', before, text.encode('utf-8'))], lambda change: True)
    if any(line.endswith(CHANGED) for line in said):
        raise Refusal(f'{path.name}: {CHANGED}')


def stored_pattern(top: Path, target: str) -> str:
    """The privacy.json pattern `target` names: as stored, or a path as mark stores it (as unmark finds it)."""
    patterns = list(file_levels(top))
    found = next((pattern for pattern in patterns if _same(pattern, target)), None)
    if found is None:
        typed = mark_pattern(top, target)
        found = next((pattern for pattern in patterns if _same(pattern, typed) or _same(pattern, typed + '/')), None)
    if found is None:
        raise Refusal(f'{target}: no such mark in {CONFIG} `private`')
    return found


def _set_level(top: Path, pattern: str, level: Level, floored: bool = True) -> None:
    before, config = marks._config_of(top)
    entries = [dict(entry) for entry in (config or {}).get('private', [])]
    for entry in entries:
        if _same(entry['path'], pattern):
            entry['level'] = level
    change = marks._config_change(top, before, {**(config or {}), 'private': entries})
    said = apply_changes([change], lambda item: True) if change is not None else []
    if any(line.endswith(CHANGED) for line in said):
        raise Refusal(f'{CONFIG}: {CHANGED}' + (' (the floor is already lowered: run lower again to match it)'
                                                if floored else ''))
    print(f'{CONFIG}: 1 mark now {level}')  # D20: never the pattern (review M2)


# -- verbs -----------------------------------------------------------------------------------------------------------

def add_floor_parsers(verbs: argparse._SubParsersAction) -> None:
    """`confirm`, `lower`, `guard-paths` on the `privacy` verbs parser."""
    confirm = verbs.add_parser('confirm', help='pin marks in the machine store through the admin prompt (your own '
                                               'terminal); no path: every unconfirmed mark here')
    confirm.add_argument('paths', nargs='*', metavar='PATH|GLOB')
    lower = verbs.add_parser('lower', help="lower a mark's level through the admin prompt (your own terminal; no "
                                           'machine store: privacy.json alone)')
    lower.add_argument('target', metavar='PATH|GLOB')
    lower.add_argument('--level', choices=LEVELS, required=True)
    verbs.add_parser('guard-paths', help='rewrite the list of marked and write-protected paths (trust setup reads its projects)')


def run_privacy_floor(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`privacy confirm|lower|guard-paths`; `root` (the Claude config) and `now` unused (run_store's order)."""
    verb = args.privacy_verb
    if verb == 'guard-paths':
        try:
            write_guard_paths(env)  # known_roots holds this repo
        except OSError as error:
            raise Refusal(f'guard paths: not written ({type(error).__name__})') from None
        print('guard paths: written')
        return 0
    import sessions_directory  # deferred: large
    sessions_directory._terminal_only(env)
    top = privacy_verbs.repo_top(Path.cwd())
    store = privacy.current_store(PLATFORM)
    levels = file_levels(top)
    minted: dict[str, str] = {}
    if verb == 'confirm':
        if not store.trusted:
            raise Refusal(no_store_text(store, lowering=False))
        named = [stored_pattern(top, target) for target in args.paths]
        try:
            targets = named or unconfirmed(top, store)
        except ConfigUnreadable as why:
            raise Refusal(f'{CONFIG} cannot be read ({why})') from None
        batch = floor_batch(top, store, {pattern: levels[pattern] for pattern in targets}, minted)
        batch += offer_unconfirmed([top], store, skip=targets, minted=minted) if named else []
        if not batch:
            print('privacy confirm: nothing to confirm (every mark is in the floor at its level)')
            return 0
        return _finish(top, env, batch)
    pattern = stored_pattern(top, args.target)
    held = _stored_levels(top, store, project_id(top)) if store.trusted else {}
    current = max(levels[pattern], held.get(_folded(pattern), levels[pattern]), key=level_rank)  # review M3: effective
    if level_rank(args.level) >= level_rank(current):
        raise Refusal(f'{args.level} is not below the mark\'s {current}: raising is sessions.py privacy mark '
                      f'PATH --level L --apply')
    if not store.trusted:
        _set_level(top, pattern, args.level, floored=False)
        print(no_store_text(store, lowering=True))
        refresh_guard_paths(env, [top])
        return 0
    batch = floor_batch(top, store, {pattern: args.level}, minted, lowers=True)
    batch += offer_unconfirmed([top], store, skip=[pattern], minted=minted)
    return _finish(top, env, batch, after=lambda: _set_level(top, pattern, args.level))


def after_mark(top: Path, env: Mapping[str, str], pattern: str) -> None:
    """After `privacy mark --apply`: guard paths rewritten; in the owner's terminal, trusted store, the mark
    unconfirmed: the admin prompt offered at once (Q-B); no = stays unconfirmed."""
    refresh_guard_paths(env, [top])
    import sessions_directory  # deferred: large
    try:
        sessions_directory._terminal_only(env, can_ask=False)
    except Refusal:
        return  # a session's mark stays unconfirmed; the next elevated verb offers it
    store = privacy.current_store(PLATFORM)
    try:
        waiting = store.trusted and not os.path.isfile(top / '.git') and pattern in unconfirmed(top, store)
    except ConfigUnreadable:
        return
    if not waiting:
        return
    if not _yes(QUESTION):
        print(STAYS)
        return
    try:
        minted: dict[str, str] = {}
        batch = floor_batch(top, store, {pattern: file_levels(top)[pattern]}, minted)
        _finish(top, env, batch + offer_unconfirmed([top], store, skip=[pattern], minted=minted))
    except Refusal as why:
        print(why)
    except OSError as error:  # review M7: the mark is made; the offer failed before the helper applied anything
        print(f'store: not offered ({type(error).__name__}); the mark {STAYS}')


def unmark_floor(top: Path, env: Mapping[str, str], pattern: str) -> bool:
    """`privacy unmark --apply`, trusted store, the floor pinned here holding the mark: the helper takes it out first
    (False: it did not, nothing else written). Otherwise nothing in the store to lower: True (j277's path)."""
    store = privacy.current_store(PLATFORM)
    pinned = store.floor_for_root(top) if store.trusted else None
    if pinned is None or not any(_folded(held) == _folded(pattern) for held in pinned.marks):
        return True
    minted: dict[str, str] = {}
    batch = floor_batch(top, store, {pattern: None}, minted)
    if not any(change['kind'] == 'floor' for change in batch):  # held at an out-of-set level: old null, new null
        raise Refusal(UNKNOWN_FLOOR_LEVEL)
    batch += offer_unconfirmed([top], store, skip=[pattern], minted=minted)
    return _finish(top, env, batch) != 1  # applied (a marker unwritten too): privacy.json follows the store


# -- guard paths (R14) -----------------------------------------------------------------------------------------------

def guard_paths_file(env: Mapping[str, str]) -> Path:
    return config_root(env) / 'sinter' / GUARD_PATHS  # Ruling F8's fixed path; no guard reads it since the guard cut


def _glob(path: Path | str) -> str:
    return _literal(Path(path).as_posix().rstrip('/'))


def _marked(root: Path, pattern: str) -> str:
    """A mark as an absolute glob (P10): anchored -> `<root>/<path>`, slash-less -> `<root>/**/<name>`."""
    if pattern == privacy.WHOLE_ROOT:
        return _glob(root) + '/**'
    anchored = pattern.startswith('/') or '/' in pattern.rstrip('/')
    return _glob(root) + '/' + ('' if anchored else '**/') + pattern.strip('/')


def _state_protected(env: Mapping[str, str]) -> list[str]:
    """Sinter state no agent writes: the Pi handoff notes (R13: in the state folder, an old install's too; review M5),
    this list itself (F8's fixed path), the high-water folder (R1, Ruling F4; OS-fixed: no env moves it). No
    high-water folder resolves -> that entry alone left out: no record can be written there (T14 M1)."""
    state = core.state_dir(config_root(env))
    try:
        records = [_glob(high_water.root())]
    except OSError:
        records = []
    return [_glob(state / PI_HANDOFFS), _glob(guard_paths_file(env)), *records]


def listed_roots(path: Path) -> list[Path]:
    """The projects the previous file listed: its privacy.json entries."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        entries = data.get('writeProtected', []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return []
    suffix = '/' + CONFIG
    return [Path(re.sub(r'\[([*?\[])\]', r'\1', entry[:-len(suffix)])) for entry in entries
            if isinstance(entry, str) and entry.endswith(suffix)]


def write_guard_paths(env: Mapping[str, str], roots: Iterable[Path] = ()) -> Path:
    """The marked-paths list rewritten (temp + replace); raises OSError when it cannot be. Projects: `roots` plus every one
    setup knows (security review F2: a list a file tool emptied is rebuilt, not only re-read)."""
    path = guard_paths_file(env)
    store = privacy.current_store(PLATFORM)
    found = [*roots, *known_roots(env, store)]
    projects: dict[str, Path] = {}
    for root in found:
        for form in (os.path.abspath(root), os.path.realpath(root)):
            projects.setdefault(_key(form), Path(form))
    marked: dict[str, None] = {}
    protected: dict[str, None] = {}
    for root in projects.values():
        pinned = store.floor_for_root(root) if store.trusted else None
        if not privacy.is_present(root / CONFIG) and pinned is None:
            continue
        try:
            patterns = [mark.pattern for mark in marks_at(root)]
        except ConfigUnreadable:
            patterns = [privacy.WHOLE_ROOT]  # P8: unreadable = the whole root
        for pattern in [*patterns, *(pinned.marks if pinned else {})]:
            marked[_marked(root, pattern)] = None
        protected.update(dict.fromkeys((_glob(root / CONFIG), _glob(root / MARKER))))
    protected.update(dict.fromkeys(_state_protected(env)))
    text = json.dumps({'schema': 1, 'marked': sorted(marked), 'writeProtected': sorted(protected)}, indent=1) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    try:
        temp.write_text(text, encoding='utf-8')
        os.replace(temp, path)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink()
    return path


def refresh_guard_paths(env: Mapping[str, str], roots: Iterable[Path]) -> None:
    """After a mark or floor change: a failure is said, never fails the change itself."""
    try:
        write_guard_paths(env, roots)
    except OSError as error:
        print(f'guard paths: not written ({type(error).__name__}); sessions.py privacy guard-paths writes them')


def here() -> list[Path]:
    """This repo's top folder; none outside a repo."""
    try:
        return [privacy_verbs.repo_top(Path.cwd())]
    except Refusal:
        return []


def known_roots(env: Mapping[str, str], store: StoreView) -> list[Path]:
    """Every project setup reads: this repo, the guard-paths list's projects, the store's floor roots; once each by
    real path."""
    found = [*here(), *listed_roots(guard_paths_file(env)),
             *(Path(text) for record in _records(store) for text in record.roots)]
    roots: dict[str, Path] = {}
    for root in found:
        roots.setdefault(_key(os.path.realpath(root)), root)
    return list(roots.values())
