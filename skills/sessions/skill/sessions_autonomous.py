"""`mode` (j68, spec 2026-11-10 D1, D2): autonomous project mode, switched from the user's own terminal only. The switch
lives in the project's database (`settings` keys `mode`, `dayStart`, `share`); absent = attended, which changes nothing.
An autonomous project's share is also registered in {claude}/cide/shares.json, one per account (D10).
Switching on writes the root CLAUDE.md's decision section from autonomous.md and installs the pre-push secret scan
hook (prepush_scan.py); off removes the section when unedited and the hook when it is ours.
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_accounts import _resets, accounts_path, in_use, load as load_accounts
from sessions_base import (
    config_root, FILES_DIR, LINE_MAX, NOT_SET_UP, notebook_line, _one_line, _parse_moment, _parse_stamp,
    process_state, record_state, RecordsUnavailable, Refusal, _stamp, State)
from sessions_coordination import (
    Coordinator, _day_data, file_lock, plan_items, _plan_named, _project_lock, _save_coordinator)
from sessions_day import _coordinating, _new_day, week_used
from sessions_files import _reading, _writing, write_atomic
from sessions_directory import (build_directory, Caller, find_caller, _owner_name, _session_caller,
                                _terminal_caller)
from sessions_handover import _tied_job

ATTENDED, AUTONOMOUS = 'attended', 'autonomous'
DEFAULT_DAY_START = '08:00'
_CLOCK = re.compile(r'(?:[01]\d|2[0-3]):[0-5]\d')
TEMPLATE_PATH = Path(__file__).with_name('autonomous.md')
HEADING = '## Decisions: autonomous project'
CLAUDE_MD = 'CLAUDE.md'
CLAUDE_MD_LOCK = 'claude-md.lock'
_BOM = b'\xef\xbb\xbf'
CHANGED = 'CLAUDE.md changed under me: run again'
EDITED_REFUSED = 'edited by hand: run with --rewrite to replace it'
EDITED_KEPT = 'edited by hand: remove it yourself'
SCANNER_PATH = Path(__file__).with_name('prepush_scan.py')
HOOK_NAME = 'pre-push'
HOOK_MARKER = '# cide prepush-scan'  # line 2 of our hook: install overwrites and attended removes only a marked hook
NO_PUSH_SCAN = ' (no push scan)'
PYTHON = 'python' if sys.platform == 'win32' else 'python3'  # as the hook's sh finds it on PATH
NO_GIT = ('mode autonomous needs git: the project is not a git repository, or git is missing; the pre-push secret '
          'scan cannot be installed.')


def read_mode(project: Path) -> str:
    """`autonomous` when the project's switch says so; else `attended` (never set, or damaged)."""
    with _reading(project) as conn:
        value = store.get_setting(conn, 'mode') if conn is not None else None
    return AUTONOMOUS if value == AUTONOMOUS else ATTENDED


def read_day_start(project: Path) -> str:
    with _reading(project) as conn:
        value = store.get_setting(conn, 'dayStart') if conn is not None else None
    return value if isinstance(value, str) and _CLOCK.fullmatch(value) else DEFAULT_DAY_START


SHARES_LOCK = 'shares.json.lock'  # beside shares.json
SHARE_SPENT = ('This project used its share of the week ({share}%): nothing starts until the week turns or the share '
               'grows.')


def shares_path(env: Mapping[str, str]) -> Path:
    """{claude}/cide/shares.json: project -> percent of the account's week (D10); Claude's config folder is the
    account's."""
    return config_root(env) / 'cide' / 'shares.json'


def share_key(project: Path) -> str:
    """A project's key in shares.json: its resolved path, case-folded on Windows (one folder, any case)."""
    key = str(project.resolve())
    return key.casefold() if sys.platform == 'win32' else key


def _valid_share(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 100


def _read_shares(path: Path) -> dict[str, int]:
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise Refusal(f'{path.as_posix()} cannot be read ({error}); run again in a moment.') from error
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if not isinstance(data, dict) or not all(_valid_share(value) for value in data.values()):
        raise Refusal(f"{path.as_posix()} is damaged: fix or delete it (it holds each autonomous project's share "
                      'of the week), then run again.')
    return data


def set_share_entry(env: Mapping[str, str], project: Path, percent: int | None) -> int | None:
    """Register the project's share in shares.json (`percent`), or delete its entry (None); refused when the shares
    would sum past 100. Read-modify-write under a file lock; nothing written when nothing changes. Returns the
    entry it replaced."""
    path = shares_path(env)
    if percent is None and not path.exists():
        return None  # nothing to delete: no folder, lock or file made
    key = share_key(project)
    with file_lock(path.with_name(SHARES_LOCK), f'{path.as_posix()} is busy: run again in a moment.'):
        shares = _read_shares(path)
        others = {name: value for name, value in shares.items() if name != key}
        taken = sum(others.values())
        if percent is not None and taken + percent > 100:
            raise Refusal(f"A share of {percent}% would put this account's week past 100%: other projects hold "
                          + ', '.join(f'{name} {value}%' for name, value in sorted(others.items()))
                          + f' ({taken}% taken, {100 - taken}% left). Lower a share, or switch a project to attended.')
        changed = others if percent is None else {**others, key: percent}
        if changed != shares:
            write_atomic(path, json.dumps(changed, indent=2, sort_keys=True) + '\n')
    return shares.get(key)


def past_share(project: Path, now: datetime) -> int | None:
    """The project's share when it is autonomous and its week-to-date use reached it (D10); else None."""
    with _reading(project) as conn:
        mode = store.get_setting(conn, 'mode') if conn is not None else None
        share = store.get_setting(conn, 'share') if conn is not None else None
    if mode != AUTONOMOUS or not isinstance(share, int) or not _valid_share(share):
        return None
    return share if week_used(project, now) >= share else None


def template_text() -> str:
    """The section `mode autonomous` writes (autonomous.md, beside this script)."""
    return TEMPLATE_PATH.read_text(encoding='utf-8')


def mode_label(root: Path) -> str:
    """The mode as `mode` and the board header show it: autonomous, with the CLAUDE.md section's integrity and
    ` (no push scan)` unless our pre-push hook is in place (absent, foreign, or git cannot say)."""
    if read_mode(root) == ATTENDED:
        return ATTENDED
    state = section_state(root / CLAUDE_MD, template_text())
    label = AUTONOMOUS if state == 'same' else f'{AUTONOMOUS} (section {state})'
    return label if hook_state(root) == 'ours' else label + NO_PUSH_SCAN


# -- the pre-push hook (j68 T3) ------------------------------------------------------------------------------------


def hooks_dir(project: Path) -> Path | None:
    """The folder git runs this project's hooks from (`git rev-parse --git-path hooks`: honours core.hooksPath and
    worktrees); None when git is absent or says nothing usable."""
    try:
        done = subprocess.run(['git', 'rev-parse', '--git-path', 'hooks'], cwd=project, capture_output=True, text=True)
    except OSError:
        return None
    path = done.stdout.strip()
    return (project / path).resolve() if done.returncode == 0 and path else None


def _sh_quoted(path: Path) -> str:
    """Single-quoted for sh: `$`, backticks and `"` stay literal; a `'` becomes `'\\''`."""
    return "'" + path.as_posix().replace("'", "'\\''") + "'"


def hook_text(scanner: Path) -> str:
    return (f'#!/bin/sh\n{HOOK_MARKER}\n# Installed by mode autonomous; the skill moved -> file not found -> every '
            f'push refused: switch mode autonomous again.\nexec {PYTHON} {_sh_quoted(scanner)} "$@"\n')


def chain_line(scanner: Path = SCANNER_PATH) -> str:
    return f'{PYTHON} {_sh_quoted(scanner)} "$@" || exit 1'


def _marked(hook: Path) -> bool | None:
    """True = our hook, False = another, None = none there."""
    try:
        lines = hook.read_bytes().decode('utf-8', 'replace').splitlines()
    except FileNotFoundError:
        return None
    except OSError:
        return False
    return len(lines) > 1 and lines[1].strip() == HOOK_MARKER


def hook_state(project: Path) -> str:
    """`ours`, `foreign`, `absent` or `unknown` (git cannot say where hooks live)."""
    folder = hooks_dir(project)
    if folder is None:
        return 'unknown'
    marked = _marked(folder / HOOK_NAME)
    return 'absent' if marked is None else 'ours' if marked else 'foreign'


def install_hook(project: Path, scanner: Path = SCANNER_PATH) -> str:
    """`installed` (new, or ours rewritten), or `foreign`: another hook is there and is never overwritten.
    Refusal when git cannot say where hooks live."""
    folder = hooks_dir(project)
    if folder is None:
        raise Refusal(NO_GIT)
    hook = folder / HOOK_NAME
    if _marked(hook) is False:
        return 'foreign'
    folder.mkdir(parents=True, exist_ok=True)
    hook.write_bytes(hook_text(scanner).encode('utf-8'))
    if sys.platform != 'win32':
        hook.chmod(0o755)
    return 'installed'


def remove_hook(project: Path) -> str:
    """`removed` when ours was there; `unknown` when git cannot say where hooks live; else `none` (absent or
    foreign). Only `removed` touches anything."""
    folder = hooks_dir(project)
    if folder is None:
        return 'unknown'
    if not _marked(folder / HOOK_NAME):
        return 'none'
    (folder / HOOK_NAME).unlink()
    return 'removed'


def _normal(text: str) -> list[str]:
    """Lines as compared: CRLF as LF, each line's trailing spaces cut, blank lines at the end dropped."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def _split(data: bytes) -> tuple[bytes, bytes, bytes]:
    """(BOM or b'', the rest, the file's line ending: CRLF when any line has it, else LF)."""
    bom = _BOM if data.startswith(_BOM) else b''
    body = data[len(bom):]
    return bom, body, b'\r\n' if b'\r\n' in body else b'\n'


_TOP_HEADING = re.compile(rb'##?(?:[ \t]|$)')  # `# ` or `## ` ends the section; `### ` stays inside


def _find(body: bytes) -> tuple[int, int, bool] | None:
    """The section in `body`: (its heading line's offset, the offset after its last non-blank line, runs to EOF);
    None when absent. Blank lines after it stay outside: bytes outside the section are never touched."""
    heading = HEADING.encode('utf-8')
    offset, start, end = 0, None, 0
    for line in body.splitlines(keepends=True):
        bare = line.rstrip(b'\r\n')
        if start is None:
            if bare.rstrip() == heading:
                start, end = offset, offset + len(line)
        elif _TOP_HEADING.match(bare):
            return start, end, False
        elif bare.strip():
            end = offset + len(line)
        offset += len(line)
    return None if start is None else (start, end, True)


def _section_of(body: bytes, found: tuple[int, int, bool]) -> list[str]:
    return _normal(body[found[0]:found[1]].decode('utf-8', errors='replace'))


def _ending_length(data: bytes) -> int:
    return 2 if data.endswith(b'\r\n') else 1 if data.endswith((b'\n', b'\r')) else 0


def _separator(prefix: bytes, at_eof: bool) -> int:
    """How many bytes before the heading go with the section: the one line ending write_section put there (a blank
    line, or the end of a last line that had none); in the middle of a file only a blank line's."""
    first = _ending_length(prefix)
    if not first or at_eof:
        return first
    rest = prefix[:-first]
    return first if not rest or _ending_length(rest) else 0


def section_state(path: Path, template: str) -> str:
    """`same` (equal to the template), `edited`, or `missing` (no file, or no section in it)."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return 'missing'
    _, body, _ = _split(data)
    found = _find(body)
    if found is None:
        return 'missing'
    return 'same' if _section_of(body, found) == _normal(template) else 'edited'


def _seen(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


def _edit_claude_md(path: Path, change: Callable[[bytes | None], tuple[str, bytes | None]],
                    before_write: Callable[[], None] | None) -> str:
    """Read-modify-write `path` under the project's own CLAUDE.md lock. `change(bytes, or None: no file)` gives
    (result, the new bytes; None: leave the file; b'': delete it), computed whole before anything is written; a
    file changed since it was read is refused untouched. `before_write`: the tests' change in between."""
    with _project_lock(path.parent, CLAUDE_MD_LOCK,
                       'CLAUDE.md is busy (another write holds it): try again in a moment.'):
        seen = _seen(path)
        try:
            data: bytes | None = path.read_bytes()
        except FileNotFoundError:
            data = None
        result, new = change(data)
        if new is None:
            return result
        if before_write is not None:
            before_write()
        if _seen(path) != seen:
            raise Refusal(CHANGED)
        if not new:
            path.unlink()
            return result
        temporary = path.with_name(f'{path.name}.{os.getpid()}.tmp')
        try:
            temporary.write_bytes(new)
            os.replace(temporary, path)
        except OSError as error:
            raise Refusal(f'CLAUDE.md could not be written ({error.strerror or error}): run again.') from None
        finally:
            temporary.unlink(missing_ok=True)
    return result


def write_section(path: Path, template: str, rewrite: bool = False,
                  before_write: Callable[[], None] | None = None) -> str:
    """Put the template's section in CLAUDE.md: appended when absent (a new file holds it alone), in the file's line
    ending, after one separating line ending. `written` (also when already equal), `replaced` (an edited one, only
    with `rewrite`), or `refused-edited` (file untouched)."""
    lines = _normal(template)

    def change(data: bytes | None) -> tuple[str, bytes | None]:
        bom, body, ending = _split(data or b'')
        section = ending.join(line.encode('utf-8') for line in lines) + ending
        found = _find(body)
        if found is None:
            return 'written', bom + (body + ending if body else b'') + section
        if _section_of(body, found) == lines:
            return 'written', None
        if not rewrite:
            return 'refused-edited', None
        return 'replaced', bom + body[:found[0]] + section + body[found[1]:]

    return _edit_claude_md(path, change, before_write)


def remove_section(path: Path, template: str, before_write: Callable[[], None] | None = None) -> str:
    """Take a template-equal section out with its separator, restoring the bytes it was written over (a file left
    empty is deleted: it was made for the section). `removed`, `edited-kept` (file untouched), or `absent`."""
    def change(data: bytes | None) -> tuple[str, bytes | None]:
        if data is None:
            return 'absent', None
        bom, body, _ = _split(data)
        found = _find(body)
        if found is None:
            return 'absent', None
        if _section_of(body, found) != _normal(template):
            return 'edited-kept', None
        start, end, at_eof = found
        return 'removed', bom + body[:start - _separator(body[:start], at_eof)] + body[end:]

    return _edit_claude_md(path, change, before_write)


def run_mode(root: Path, env: Mapping[str, str], now: datetime, action: str | None, share: int | None,
             start: str | None, rewrite: bool) -> int:
    """Show the mode with the CLAUDE.md section's integrity (any caller), or switch it (the terminal only): on writes
    the section (`rewrite`: over an edited one), off removes it unless edited by hand."""
    if action is None:
        if share is not None or start is not None or rewrite:
            raise Refusal('--share, --start and --rewrite go with mode autonomous.')
        print(f'mode: {mode_label(find_caller(root, env, need_records=False).root)}')
        return 0
    project = _terminal_caller(root, env)
    if action == ATTENDED:
        if share is not None or start is not None or rewrite:
            raise Refusal('mode attended takes no --share, --start or --rewrite.')
        if remove_section(project / CLAUDE_MD, template_text()) == 'edited-kept':
            print(EDITED_KEPT)
        if remove_hook(project) == 'unknown':
            print(f'git cannot say where this project\'s hooks are: a pre-push scan hook (usually '
                  f'{(project / ".git" / "hooks" / HOOK_NAME).as_posix()}) may remain and keep scanning pushes; '
                  f'delete it by hand to stop it.')
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', ATTENDED)
        try:
            set_share_entry(env, project, None)
        except Refusal as refusal:  # the switch is made; its share stays registered until the file is fixed
            print(refusal)
        print(f'mode: {ATTENDED}')
        return 0
    if start is not None and not _CLOCK.fullmatch(start):
        raise Refusal(f'--start is a time of day, HH:MM from 00:00 to 23:59 (got {start}).')
    if share is not None and not 1 <= share <= 100:
        raise Refusal(f'--share is a percent of the account\'s week, 1 to 100 (got {share}).')
    hooks = hooks_dir(project)
    if hooks is None:  # checked before anything changes
        raise Refusal(NO_GIT)
    if share is None:  # without --share the stored one counts again
        with _reading(project) as conn:
            kept = store.get_setting(conn, 'share') if conn is not None else None
        share = kept if isinstance(kept, int) and _valid_share(kept) else None
    replaced = set_share_entry(env, project, share) if share is not None else None  # may refuse: nothing changed yet
    try:
        if write_section(project / CLAUDE_MD, template_text(), rewrite=rewrite) == 'refused-edited':
            raise Refusal(EDITED_REFUSED)
        if install_hook(project) == 'foreign':
            print(f'{(hooks / HOOK_NAME).as_posix()} is not ours: kept, and no push scan installed. To chain the scan, '
                  f'add this line to it before its own work:\n  {chain_line()}')
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', AUTONOMOUS)
            if start is not None:
                store.set_setting(conn, 'dayStart', start)
            if share is not None:
                store.set_setting(conn, 'share', share)
    except BaseException:
        if share is not None:  # the switch failed: its share goes back to what it was
            with contextlib.suppress(Refusal, OSError):
                set_share_entry(env, project, replaced)
        raise
    print(f'mode: {mode_label(project)}')
    return 0


# -- decisions taken for the user and the digest (j68 T6, spec D5, D7) -----------------------------------------------

DECIDED_DAYS = 7  # `decided` alone lists this many days back; `digest --since last` with no digest yet starts here
DIGEST_FOLDER = FILES_DIR / 'digest'  # gitignored with the rest of session-roles (sessions_base.EXCLUDES)
DIGEST_NAME = re.compile(r'(\d{4}-\d{2}-\d{2}-\d{4})(?:-\d+)?\.md')  # local time; `-2`, `-3`: same minute
TRY_PREFIX = 'Try:'  # an ask so worded is for the user to try, not to answer


def _namer(root: Path, env: Mapping[str, str], now: datetime) -> Callable[[str], str]:
    """A session's name by its conversation id, as `jobs --all` names owners; the id's start when records cannot
    be read."""
    try:
        directory = build_directory(root, env, now, caller=find_caller(root, env, need_records=False))
    except RecordsUnavailable:
        return lambda owner_id: owner_id[:8]
    names: dict[str, str] = {}

    def name(owner_id: str) -> str:
        if owner_id not in names:
            names[owner_id] = _owner_name(root, directory, owner_id)
        return names[owner_id]
    return name


def _local(stamp: str) -> str:
    moment = _parse_stamp(stamp)
    return f'{moment.astimezone():%Y-%m-%d %H:%M}' if moment is not None else stamp


def _decision_text(row: sqlite3.Row, name: str) -> str:
    tied = f', j{row["job"]}' if row['job'] is not None else ''
    return f'{"taste: " if row["taste"] else ""}{row["text"]} (where: {row["where_"]}; {name}{tied})'


def run_decided(root: Path, env: Mapping[str, str], now: datetime, text: str | None, where: str | None,
                taste: bool, job: str | None) -> int:
    """`decided`: with text, log a decision this session took for the user (any session, any mode); alone, list the
    last DECIDED_DAYS days' decisions, newest first."""
    if text is None:
        if where is not None or taste or job is not None:
            raise Refusal('--where, --taste and --job go with the decision: sessions.py decided "<what>" --where '
                          '<file|commit>.')
        project = find_caller(root, env, need_records=False).root
        with _reading(project) as conn:
            rows = store.decisions_since(conn, _stamp(now - timedelta(days=DECIDED_DAYS))) if conn is not None else []
        if not rows:
            print(f'No decisions in the last {DECIDED_DAYS} days.')
            return 0
        name = _namer(root, env, now)
        print('\n'.join(f'{_local(row["at"])}  {_decision_text(row, name(row["session"]))}' for row in rows))
        return 0
    line, place = _one_line(text), _one_line(where or '')
    if not line:
        raise Refusal('decided needs what was decided, one line.')
    if len(line) > LINE_MAX:
        raise Refusal(f'Keep the decision to one line of {LINE_MAX} characters; the detail goes in the --where file.')
    if not place:
        raise Refusal('decided needs --where: the file or commit that holds the decision, so the user can find and '
                      'reverse it.')
    caller = _session_caller(root, env, need_records=False)
    tied = _tied_job(caller.root, job) if job is not None else None
    with _writing(caller.root) as conn:
        number = store.add_decision(conn, _stamp(now), caller.session_id, line, place, taste, tied)
    print(f'Logged d{number}: it shows in the digest under Decided for you.')
    return 0


def _digest_start(folder: Path, now: datetime, since: str | None) -> datetime:
    """`--since last` (the default): the newest digest file's stamp, local time; none yet -> DECIDED_DAYS back.
    `--since <date>`: that local midnight."""
    if since is None or since == 'last':
        stamps = [datetime.strptime(match.group(1), '%Y-%m-%d-%H%M').astimezone()
                  for match in (DIGEST_NAME.fullmatch(path.name) for path in folder.glob('*.md')) if match]
        return max(stamps) if stamps else now - timedelta(days=DECIDED_DAYS)
    try:
        return datetime.strptime(since, '%Y-%m-%d').astimezone()
    except ValueError as error:
        raise Refusal('--since is a date, like 2026-11-03, or last (since the newest digest).') from error


def _week_usage(env: Mapping[str, str], now: datetime) -> str:
    """The account in use's newest seven-day reading."""
    account = in_use(load_accounts(accounts_path(env)), now)
    if account is None or account.seven_day is None:
        return 'Week usage: no reading'
    return f'Week usage: {account.seven_day["percentUsed"]:g}% used, resets {_resets(account)}'


def _wait_line(row: sqlite3.Row, name: str) -> str:
    if not row['run']:
        return f'- {name} asks: {row["why"]}'
    return f'- {name}: run `{row["run"]}`' + (f' ({row["why"]})' if row['why'] else '')


def _digest_text(root: Path, env: Mapping[str, str], now: datetime, project: Path, start: datetime) -> str:
    since = _stamp(start)
    with _reading(project) as conn:
        done = store.done_jobs_since(conn, since) if conn is not None else []
        decided = store.decisions_since(conn, since) if conn is not None else []
        asks = store.open_asks(conn) if conn is not None else []
    name = _namer(root, env, now)
    by_owner: dict[str, list[str]] = {}
    for row in done:
        by_owner.setdefault(row['owner_id'], []).append(f'j{row["id"]} {row["title"]}')
    tries = [row for row in asks if not row['run'] and row['why'].startswith(TRY_PREFIX)]
    waits = [row for row in asks if row['run'] or not row['why'].startswith(TRY_PREFIX)]
    lines = [f'# Digest {now.astimezone():%Y-%m-%d %H:%M}, since {start.astimezone():%Y-%m-%d %H:%M}', '',
             '## Done by session']
    lines += [f'- {name(owner)}: {"; ".join(titles)}' for owner, titles in by_owner.items()] or ['- none']
    lines += ['', '## Decided for you']
    if decided:
        lines.append('All reversible: where names the file or commit that holds each one.')
    lines += [f'- {_decision_text(row, name(row["session"]))}'
              for row in sorted(decided, key=lambda row: not row['taste'])] or ['- none']
    lines += ['', '## To try']
    lines += [f'- {row["why"][len(TRY_PREFIX):].strip()} ({name(row["owner_id"])})' for row in tries] or ['- none']
    lines += ['', '## Waits on you']
    lines += [_wait_line(row, name(row['owner_id'])) for row in waits] or ['- none']
    lines += ['', _week_usage(env, now), f'Mode: {mode_label(project)}']
    return '\n'.join(lines) + '\n'


def _write_digest(folder: Path, now: datetime, text: str) -> Path:
    """The digest under its local minute's name; one already there (same minute) -> `-2`, `-3`, ...: none
    overwritten."""
    folder.mkdir(parents=True, exist_ok=True)
    base = f'{now.astimezone():%Y-%m-%d-%H%M}'
    number = 1
    while True:
        path = folder / (f'{base}.md' if number == 1 else f'{base}-{number}.md')
        try:
            with open(path, 'x', encoding='utf-8', newline='\n') as handle:
                handle.write(text)
            return path
        except FileExistsError:
            number += 1


def run_digest(root: Path, env: Mapping[str, str], now: datetime, since: str | None = None) -> int:
    """`digest`: what the sessions did and decided for the user since `since` (a local date, or `last`: the
    newest digest; the default), printed and written to DIGEST_FOLDER. Any caller, any mode."""
    project = find_caller(root, env, need_records=False).root
    if not (project / '.claude' / 'rules' / 'sessions.md').is_file():
        raise Refusal(NOT_SET_UP)
    folder = project / DIGEST_FOLDER
    text = _digest_text(root, env, now, project, _digest_start(folder, now, since))
    path = _write_digest(folder, now, text)
    print(text, end='')
    print(f'Saved: {path.relative_to(project).as_posix()}')
    return 0


# -- the day roll (j68 T7, spec D6) --------------------------------------------------------------------------------

# The zone for the start hour and day dates; None = the machine's. Tests set one (no tzset on Windows).
LOCAL_ZONE: tzinfo | None = None
NO_ROLL = 'no roll'
NO_FIRST_DAY = 'no roll: no earlier day to carry; open the first day with day open'


def _local_moment(moment: datetime) -> datetime:
    return moment.astimezone(LOCAL_ZONE)


def _carried_grants(project: Path, grants: object) -> dict:
    """The grants whose session still has a current, open job: its work goes on across the roll; the rest drop."""
    if not isinstance(grants, dict):
        return {}
    kept = {}
    with _reading(project) as conn:
        if conn is None:
            return {}
        for session_id, grant in grants.items():
            key = store.key_of(conn, session_id)
            job = store.current_job(conn, key) if key is not None else None
            if job is not None and job['closed_at'] is None:
                kept[session_id] = grant
    return kept


def _dropped(data: Mapping) -> list[str]:
    """The pending plan items a roll drops: the jobs each names (`j1`), else its plan id (`p2`)."""
    dropped: list[str] = []
    for item in plan_items(data):
        if item['state'] == 'pending':
            dropped += [f'j{number}' for number in _plan_named(item['tasks'])] or [item['id']]
    return list(dict.fromkeys(dropped))


def _roll(caller: Caller, coordinator: Coordinator, now: datetime) -> tuple[str, int, list[str]] | str:
    """Today's auto day from the last one, in one write: (its id, grants carried, items dropped). Else why not:
    a day (open or closed) already carries today's local date (a day closed today stays closed), or no day to carry
    (none ever opened, or its record unreadable: the first day's numbers are the user's, j364)."""
    last = coordinator.day
    if last is None:
        return NO_FIRST_DAY
    opened = _parse_stamp(last.id)
    if opened is not None and _local_moment(opened).date() == _local_moment(now).date():
        return NO_ROLL
    # The record holds one day: today's replaces the last, closed or open (a close and an open, as one write).
    day = _new_day(None, now, 'open', at_once=last.at_once, total=last.total, unlimited=last.total is None,
                   auto=True, pace=last.pace, roll=True)  # D6: always auto, even after a `day set --normal`
    data = {**coordinator.data, 'day': _day_data(day),
            'grants': _carried_grants(caller.root, coordinator.data.get('grants'))}
    dropped = _dropped(coordinator.data)
    data.pop('plan', None)  # as day close: the plan goes, its ids start again (j549 D1)
    data.pop('planLast', None)
    _save_coordinator(caller, data, 'roll the day', now)
    return day.id, len(data['grants']), dropped


def run_day_roll(root: Path, env: Mapping[str, str], now: datetime, as_json: bool = False,
                 state_of: Callable[[int, int | None], State] = process_state) -> int:
    """`day roll` (j68 D6): the coordinator mod's every tick. In an autonomous project, at or after its start hour
    (local), with no day carrying today's local date: today's auto day opens with the last day's at once, total and
    pace (unlimited allowed), the last closed. Grants of sessions on a current job carry, the rest drop with the
    plan. Else `no roll`, nothing changed. Text mode ends with day close's notebook prune hint; json stays one line.
    Lives here, not in sessions_day: sessions_day cannot import this module
    (sessions_autonomous -> sessions_handover -> sessions_day)."""
    project = find_caller(root, env, need_records=False).root
    rolled: tuple[str, int, list[str]] | str = NO_ROLL
    if read_mode(project) == AUTONOMOUS and f'{_local_moment(now):%H:%M}' >= read_day_start(project):
        with _coordinating(root, env, state_of) as (caller, coordinator):
            rolled = _roll(caller, coordinator, now)
    if as_json:
        done = not isinstance(rolled, str)
        print(json.dumps({'rolled': done, 'day': rolled[0] if done else None, 'dropped': rolled[2] if done else []}))
    elif isinstance(rolled, str):
        print(rolled)
    else:
        print(f'rolled: {rolled[1]} dropped: {" ".join(rolled[2]) or "none"}')
        prune = notebook_line(project, at_close=True)
        if prune:
            print(prune)
    return 0


# -- restore (j68 D8) -----------------------------------------------------------------------------------------------

LIVE_LIST = FILES_DIR / 'live.json'  # the coordinator mod's list of the project's running sessions (register.ts)
RESTORE_URI = 'vscode://anthropic.claude-code/open?session='  # the extension opens that session (2.1.322)
RESTORE_GAP_SECONDS = 3
RESTORE_STALE = timedelta(hours=24)
RESTORE_TASK_WAIT_SECONDS = 60  # restore --at-logon: VS Code starts, the extension loads, then restore
RESTORE_OPEN_TIMEOUT_SECONDS = 30  # a `code` that blocks (first-run dialog, broken wrapper) never hangs restore
RESTORE_LOGON_OPEN_TIMEOUT_SECONDS = 120  # --at-logon's `code .`: a cold start at logon (disk, AV busy) is slow
RESTORE_TASK_LIMIT = 261  # schtasks' cap on the /TR text
RESTORE_SCRIPT = str(Path(__file__).with_name('sessions.py').resolve())  # the logon task's script
RESTORE_PYTHON = sys.executable or PYTHON  # the logon task's python: the task's PATH may not find ours
_CMD_SPECIAL = '&^%"'  # cmd.exe reads these in a path as its own: the task's command would break
_ACCOUNT_DIR = re.compile(r'\.claude-([a-z0-9]{1,16})')  # cidelib/account_window.py's rule, D9 (no import: standalone)
NOTHING_LISTED = f'restore: no live list ({LIVE_LIST.as_posix()}): nothing to open'
ATTENDED_RESTORE = 'attended: opens nothing; open them from the list or switch the project to autonomous'
TASK_NOT_BUILT = 'restore --task: not built on this system'
TASK_PRINTED = 'Run that in your own terminal: restore printed it and ran nothing.'
AUTO_LOGON = ('The task runs at your logon: after a restart nothing opens until you log on; auto-logon is your own '
              'security choice.')


def _is_windows() -> bool:
    return sys.platform == 'win32'


def _live_list(project: Path) -> list[dict[str, object]] | None:
    """live.json's rows with a string id, in its order; None when missing, unreadable or holding none."""
    try:
        parsed = json.loads((project / LIVE_LIST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(parsed, list):
        return None
    rows = [row for row in parsed if isinstance(row, dict) and isinstance(row.get('id'), str) and row['id']]
    return rows or None


def _restore_label(row: Mapping[str, object]) -> str:
    short = str(row['id'])[:8]
    name = row.get('name')
    label = f'{name} ({short})' if isinstance(name, str) and name else short
    return f'{label}, coordinator' if row.get('coordinator') is True else label


def _account_name(env: Mapping[str, str]) -> str | None:
    """The second account's name when CLAUDE_CONFIG_DIR is its `.claude-<name>` (D9), else None."""
    last = re.split(r'[\\/]', env.get('CLAUDE_CONFIG_DIR', '').rstrip('\\/'))[-1]
    named = _ACCOUNT_DIR.fullmatch(last)
    return None if named is None else named.group(1)


def _account_window(env: Mapping[str, str]) -> list[str]:
    """`--user-data-dir <APPDATA>\\Code-<name>` for a second account (_account_name): its sessions live in that VS Code
    instance. Else nothing."""
    name = _account_name(env)
    if name is None:
        return []
    appdata = env.get('APPDATA', '')
    if not appdata:
        raise Refusal(f'CLAUDE_CONFIG_DIR names account {name}, and APPDATA is not set: its VS Code '
                      f'window (--user-data-dir <APPDATA>\\Code-{name}) cannot be named.')
    return ['--user-data-dir', f'{appdata.rstrip(chr(92))}\\Code-{name}']


def _open_in_code(command: list[str], cwd: Path, timeout: float = RESTORE_OPEN_TIMEOUT_SECONDS) -> int:
    """Runs `code ...` in `cwd`: shutil.which finds code.cmd on Windows, so no shell. Review M2: a `code` that blocks
    raises subprocess.TimeoutExpired after `timeout` seconds."""
    found = shutil.which(command[0])
    if found is None:
        raise OSError(f'{command[0]} is not on PATH')
    return subprocess.run([found, *command[1:]], check=False, timeout=timeout,
                          cwd=cwd).returncode


def _open_failure(open_one: Callable[[list[str], Path], int], command: list[str], cwd: Path) -> str:
    """Why `command` did not open; '' when it did."""
    try:
        exit_code = open_one(command, cwd)
    except subprocess.TimeoutExpired as error:  # a SubprocessError, not an OSError
        return f'timed out after {error.timeout:g} s'
    except OSError as error:
        return str(error)
    return '' if exit_code == 0 else f'code exited {exit_code}'


def _shown(command: list[str]) -> str:
    return ' '.join(f'"{part}"' if ' ' in part else part for part in command)


def _restore_task(project: Path, env: Mapping[str, str], task: str) -> int:
    """Prints the Windows logon task's command (on) or its delete (off); runs neither. The task runs
    `restore --at-logon` (review I3: one quoted python call, no cmd.exe wait). A second account (review I2): its
    CLAUDE_CONFIG_DIR set inside the cmd /c (the task's process has none), its own task name. Refuses a command
    schtasks would cap or cmd.exe would break (review M1)."""
    if not _is_windows():
        print(TASK_NOT_BUILT)
        return 1
    account = _account_name(env)
    name = f'CIDE restore {project.name}' + (f' ({account})' if account else '')
    if task == 'off':
        print(f'schtasks /Delete /TN "{name}" /F')
        print(TASK_PRINTED)
        return 0
    config = env.get('CLAUDE_CONFIG_DIR', '').rstrip('\\/') if account else ''
    paths = [path for path in (config, str(project), RESTORE_PYTHON, RESTORE_SCRIPT) if path]
    bad = next((path for path in paths if any(char in path for char in _CMD_SPECIAL)), None)
    if bad is not None:
        print(f'restore --task: {bad} holds one of & ^ % " which cmd.exe reads as its own, so the task would break: '
              f'move it to a path without them')
        return 1
    setting = f'set CLAUDE_CONFIG_DIR={config}&& ' if account else ''
    run = f'cmd /c {setting}cd /d "{project}" && "{RESTORE_PYTHON}" "{RESTORE_SCRIPT}" restore --at-logon'
    if len(run) > RESTORE_TASK_LIMIT:
        print(f"restore --task: the task's command is {len(run)} characters, over the {RESTORE_TASK_LIMIT} schtasks "
              f'allows: move the project or CIDE to a shorter path')
        return 1
    print('Run in cmd.exe (not PowerShell):')
    escaped = run.replace('"', '\\"')
    print(f'schtasks /Create /TN "{name}" /SC ONLOGON /RL LIMITED /F /TR "{escaped}"')
    print(TASK_PRINTED)
    print(AUTO_LOGON)
    return 0


def run_restore(root: Path, env: Mapping[str, str], now: datetime, dry_run: bool, task: str | None,
                opener: Callable[[list[str], Path], int] | None = None,
                sleeper: Callable[[float], None] = time.sleep,
                state_of: Callable[[int, int | None], State] = process_state, at_logon: bool = False) -> int:
    """`restore` (j68 D8), the user's terminal or the logon task only: reopens the sessions on the coordinator mod's
    live list that are not running, each by `code --open-url vscode://anthropic.claude-code/open?session=<id>`,
    coordinator last, RESTORE_GAP_SECONDS apart. Attended: prints the list, opens nothing. A row older than
    RESTORE_STALE (re-review N1: each row's own `at`) is listed, not opened; none younger: dry run only. `task`: prints the logon task's commands.
    `at_logon` (the task's own run): first `code .` in the project (its account's window), RESTORE_TASK_WAIT_SECONDS
    for the extension to load, then as above. `code` is stopped after RESTORE_LOGON_OPEN_TIMEOUT_SECONDS for that
    window, RESTORE_OPEN_TIMEOUT_SECONDS for each session.
    A reopened session is idle: nothing here wakes it. The coordinator, opened last, wakes work as it does each day
    (the cold guard files a peer's model send; the coordinator mod's send goes). Exit 1 when any open failed."""
    project = _terminal_caller(root, env)
    if task is not None:
        return _restore_task(project, env, task)
    open_one = opener or _open_in_code
    window_failed = 0
    if at_logon:
        window = ['code', *_account_window(env), '.']
        if dry_run:
            print(f'would open VS Code: {_shown(window)}')
        else:
            why = _open_failure(opener or _open_window, window, project)
            if why:
                window_failed = 1
                print(f'VS Code did not open: {why}')
            sleeper(RESTORE_TASK_WAIT_SECONDS)
    return max(window_failed, _reopen(root, env, project, now, dry_run, open_one, sleeper, state_of))


def _open_window(command: list[str], cwd: Path) -> int:
    return _open_in_code(command, cwd, RESTORE_LOGON_OPEN_TIMEOUT_SECONDS)


def _within_a_day(row: Mapping[str, object], now: datetime) -> bool:
    at = row.get('at')
    stamp = _parse_moment(at) if isinstance(at, str) else None
    return stamp is not None and now - stamp <= RESTORE_STALE


def _name_and_short_id(row: Mapping[str, object]) -> str:
    name = row.get('name')
    short = str(row['id'])[:8]
    return f'{name} {short}' if isinstance(name, str) and name else short


def _reopen(root: Path, env: Mapping[str, str], project: Path, now: datetime, dry_run: bool,
            open_one: Callable[[list[str], Path], int], sleeper: Callable[[float], None],
            state_of: Callable[[int, int | None], State]) -> int:
    """run_restore's reopening of the live list's sessions; 1 when any open failed."""
    rows = _live_list(project)
    if rows is None:
        print(NOTHING_LISTED)
        return 0
    records = find_caller(root, env, need_records=False).records
    running = {record.session_id for record in records if record_state(record, state_of) != State.GONE}
    waiting = []
    for row in rows:
        if row['id'] in running:
            print(f'{_restore_label(row)}: running already, skipped')
        else:
            waiting.append(row)
    waiting = ([row for row in waiting if row.get('coordinator') is not True]
               + [row for row in waiting if row.get('coordinator') is True])
    if not waiting:
        print('restore: nothing to open')
        return 0
    if read_mode(project) != AUTONOMOUS:
        for row in waiting:
            print(_restore_label(row))
        print(ATTENDED_RESTORE)
        return 0
    # Each row's own stamp (re-review N1): the mod keeps rows not yet back after a reboot with their old `at`, so a
    # fresh coordinator row never makes a weekend-old session's row fresh.
    young = [row for row in waiting if _within_a_day(row, now)]
    if not young:
        print('list older than 24 h: dry run only')
        dry_run = True
    else:
        for row in waiting:
            if row not in young:
                print(f'older than 24 h: not opened: {_name_and_short_id(row)}')
        waiting = young
    extra = _account_window(env)
    failed = False
    for index, row in enumerate(waiting):
        command = ['code', *extra, '--open-url', f'{RESTORE_URI}{row["id"]}']
        if dry_run:
            print(f'would open {_restore_label(row)}: {_shown(command)}')
            continue
        if index:
            sleeper(RESTORE_GAP_SECONDS)
        why = _open_failure(open_one, command, project)
        if why:
            failed = True
            print(f'{_restore_label(row)} did not open: {why}')
        else:
            print(f'opened {_restore_label(row)}')
    return 1 if failed else 0
