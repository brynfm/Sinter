"""check: does this work on this machine, for this session? The lines for the records, the agreement, the retention,
the spaces, the sandbox and the lost transcripts (moved out of sessions.py, j277 T7a)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

import sessions_base  # pid_one_shown reads its seams at call time
import sessions_export
import sessions_privacy
import sessions_state_dir
import sessions_store as store
import sessions_style
from sessions_base import (
    AGREEMENT, CLAUDE_DEFAULT_CLEANUP_DAYS, COORDINATOR_PART, FILES_DIR, _int_or_none, load_records,
    NO_SANDBOX_RULE, process_out_of_view, PROJECT_PART, READ_ONLY, Record, _record_data, _record_kind, record_state,
    RecordsForeign,
    RecordsUnavailable, Refusal, SANDBOX_RULE_HEADING, SPACES_PART, State, TERMINAL_ONLY, this_machine_stamp)
from sessions_transcript import find_transcript, read_title
from sessions_files import load_session_files, project_root
from sessions_agreement import (
    _agreement_user, _coordinator_part, _heading_at, _in_order, parse_spaces, _project_at, render_agreement,
    render_coordinator_part, _script_path, _spaces_part, _standard_part, _template, _without_style)
from sessions_seat import project_seat
from sessions_seat_lines import seat_state, seated_name
import sessions_caller_proof
from sessions_accounts import state_dir
from role_identity import SESSION_ENV
from sessions_directory import build_directory, _linked_ids
from sessions_harness import _pool_ids, short_id
from sessions_setup import effective_kept_days, read_settings
from sessions_setup_agents import _block_place
from sessions_claude_md import _imports_agents
from instruction_files import NAMES, _same_file, only_links, shadowing_file


def _spaces_checks(project: Path, text: str) -> list[tuple[bool, str]]:
    """check's lines on the agreement's spaces and the order of its sections."""
    results: list[tuple[bool, str]] = []
    if _spaces_part(text):
        parsed = parse_spaces(_spaces_part(text))
        results.append((not parsed.lost, f'its spaces: {", ".join(space.name for space in parsed.spaces)}'
                        if not parsed.lost else 'its spaces section has lines a space command would drop: '
                        + '; '.join(parsed.lost) + ' (fix them by hand)'))
        if parsed.doubled:
            results.append((False, 'sessions in more than one space (the first wins): ' + ', '.join(parsed.doubled)))
        missing = [f'{folder} ({space.name})' for space in parsed.spaces for folder in space.folders
                   if not (project / folder).is_dir()]
        if missing:
            results.append((False, 'space folders that no longer exist: ' + ', '.join(missing)))
    project_at = _project_at(text)
    for heading in (SPACES_PART, COORDINATOR_PART) if project_at >= 0 else ():
        # Final review I2: appended after `## This project`, a section is that part's text, so nothing reads it.
        if _heading_at(text[project_at:], heading) >= 0:
            results.append((False, f"a {heading} heading sits inside {PROJECT_PART}, which makes it the project's "
                                   'own text: move it above that heading'))
    if not _in_order(text):
        results.append((False, 'its sections are out of order: the next setup --refresh or space write puts them '
                               'back'))
    return results


def _outside_block(text: str) -> str:
    """AGENTS.md without Sinter's block for Codex, which is no guide of the project's; marks setup would refuse: all of
    it is the user's."""
    try:
        place = _block_place(text)
    except Refusal:
        return text
    return text if place is None else text[:place[0]] + text[place[1]:]


def _own_text(path: Path) -> bool:
    """`path` holds more than the line that loads AGENTS.md."""
    try:
        text = path.read_bytes().decode('utf-8-sig', errors='replace').strip()
    except FileNotFoundError:
        return False
    return bool(text) and not only_links(text.replace('@./', '@'))


def _agents_md_checks(project: Path) -> list[tuple[bool, str]]:
    """check's line on the project's AGENTS.md when Claude Code does not read it: it says nothing of that itself. A
    CLAUDE.md with text beside it may be meant so, a fact; without one the project's guide is lost, a failure."""
    agents = project / NAMES[0]
    guides = (project / NAMES[1], project / '.claude' / NAMES[1])
    try:
        if not _outside_block(agents.read_bytes().decode('utf-8-sig', errors='replace')).strip():
            return []
        if any(_same_file(agents, guide) for guide in guides) or _imports_agents(project):
            return []
        if any(_own_text(guide) for guide in guides):
            return [(True, f'Claude Code reads {NAMES[1]} here, other tools {NAMES[0]}')]
    except OSError:  # none there, or unreadable: nothing to say of its text
        return []
    shadow = shadowing_file(project)
    if shadow is None:
        return []
    above = os.path.relpath(shadow, project).replace(os.sep, '/')
    fix = 'delete that empty file' if shadow in guides else (  # own text: said above
        'sessions.py instructions --link adds the CLAUDE.md line that loads it')
    return [(False, f'Claude Code skips {NAMES[0]} because of {above}: {fix}')]


def _sandbox_checks(root: Path, env: Mapping[str, str], project: Path, set_up: bool) -> list[tuple[bool, str]]:
    """CIDE #9: inside Claude Code's Bash sandbox (SANDBOX_RUNTIME=1), which .claude folders it mounts read-only, the
    commands that then need the user's own terminal, whether the global CLAUDE.md holds Sinter's sandbox rules (#21:
    seen only from inside, installed from outside), and, in a set-up project, whether the sessions state can be
    written (a link out of .claude: setup --state-dir). Nothing outside a sandbox."""
    if env.get('SANDBOX_RUNTIME') != '1':
        return []
    writable = sessions_state_dir._writable
    folders = ', '.join(f'{folder.as_posix()} {"writable" if writable(folder) else "read-only"}'
                        for folder in (root, project / '.claude'))
    results = [(True, f'Bash sandboxed (SANDBOX_RUNTIME=1): {folders}; {len(TERMINAL_ONLY)} commands need the '
                      f'user\'s own terminal: {"; ".join(TERMINAL_ONLY)} (Sinter docs/linux-team-sandbox.md)')]
    rules = root / 'CLAUDE.md'
    try:
        has_rules = SANDBOX_RULE_HEADING in rules.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError):
        has_rules = False
    results.append((True, f'sandbox rules in {rules.as_posix()} (Sinter rules/sandbox.md)') if has_rules
                   else (False, NO_SANDBOX_RULE.format(path=rules.as_posix())))
    results.append(_cache_check(root, env))
    if set_up:
        state = project / FILES_DIR
        if writable(state if state.exists() or state.is_symlink() else state.parent):
            link = f' -> {os.readlink(state)}' if state.is_symlink() else ''
            results.append((True, f'sessions state writable: {state.as_posix()}{link}'))
        else:
            results.append((False, READ_ONLY.format(path=state.as_posix())))
    return results


def _installed_cache(root: Path) -> str | None:
    """The tool cache folder Sinter's install set (its record), or None."""
    try:
        record = json.loads((state_dir(root) / 'installed.json').read_text(encoding='utf-8'))
        return str(record['settings']['env.XDG_CACHE_HOME']['value'])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _cache_check(root: Path, env: Mapping[str, str]) -> tuple[bool, str]:
    """Inside the sandbox: a file written, read back and removed where uv and pip keep their cache. The real proof: the
    settings may be right and the policy still lock the folder."""
    installed, named = _installed_cache(root), env.get('XDG_CACHE_HOME')
    if not installed and not named:
        return True, ('no shared tool cache folder set: name one inside the project for a tool that fails (uv: '
                      '`cache-dir`); one for all projects: "cache" in INSTALL.md')
    if not named:
        return False, (f'tool caches should go to {installed}, but XDG_CACHE_HOME is not set here: restart the session; '
                       "still so: `sinter.py install --apply` in the user's own terminal")
    place = Path(named)
    if not place.is_dir():
        return False, (f'the tool cache folder {place.as_posix()} is not there for sandboxed commands: `sinter.py install '
                       '--apply` in the user\'s own terminal makes it; if it exists there already, put "cache_access": '
                       '"folder" in the machine list first (INSTALL.md)')
    try:
        handle, probe = tempfile.mkstemp(prefix='sinter-check-', dir=place)
        try:
            with os.fdopen(handle, 'wb') as file:
                file.write(b'x')
            Path(probe).read_bytes()
        finally:
            os.unlink(probe)
    except OSError as error:
        return False, (f'tool caches cannot be kept in {place.as_posix()} ({error.strerror}), so uv and pip fail or ask: '
                       'put "cache_access": "folder" in the machine list, then `sinter.py install --apply` in the '
                       "user's own terminal and restart (INSTALL.md)")
    return True, f'tool caches work in {place.as_posix()}'


def _retention_check(root: Path, path: Path, settings: dict | None, problem: str | None) -> tuple[bool, str]:
    """The check line for how long Claude Code keeps an unused conversation: the effective value, managed policy first
    (GitHub #42), and the risk and fix when it is the default or less."""
    found = effective_kept_days(root, settings or {})
    if settings is None and not found.managed:
        return False, f'could not read {path.as_posix()} ({problem})'
    days = found.days
    where = f' (managed: {found.source})' if found.managed else ''
    ignored = ''
    if found.managed and settings and 'cleanupPeriodDays' in settings:
        ignored = f"; the user's cleanupPeriodDays {settings['cleanupPeriodDays']} in settings.json does not apply"
    if days > CLAUDE_DEFAULT_CLEANUP_DAYS:
        return True, f'Claude Code keeps conversations {days} days{where}{ignored}'
    if not found.managed:
        return False, (f'Claude Code deletes a conversation left unused {days} days: keep them longer with the '
                       "user's OK (/sessions setup --refresh)")
    return False, (f'Claude Code deletes a conversation left unused {days} days{where}{ignored}: idle sessions lose '
                   f'their transcript after {days} days unused. The policy owner raises it, or keep each session in '
                   f'use: touch it within {days} days')


LOST_LINES_MAX = 3  # check: lost transcripts named one line each up to this many, else one summary line
LOST_INDENT = ' ' * len('FAIL  ')  # a lost session's commands: their own line, under its prose


def _transcripts_gone(root: Path, env: Mapping[str, str]) -> list[tuple[bool, str]]:
    """A failing line per closed session here whose transcript is gone (GitHub #43): its role survives in its file,
    its context does not. Over LOST_LINES_MAX of them: one summary line (a mass loss is not N near-identical lines)."""
    try:
        directory = build_directory(root, env, datetime.now(timezone.utc))
    except (RecordsUnavailable, store.StoreError):
        return []  # the records line above says why; the database's own trouble shows in every other command
    lost = [entry for entry in (*directory.dormant, *directory.old) if entry.transcript_gone]
    # Names are quoted prose on a line of their own; commands carry the id key resolve_session finds (spec G4).
    commands = (f'{LOST_INDENT}recover it in a new session: sessions.py recover-prompt {{key}}; or, closed by choice, '
                "sessions.py forget {key} on the user's word")
    pool = _pool_ids(directory, load_session_files(directory.root))
    keyed = [(entry, short_id(entry.session_id, pool)) for entry in lost]
    if len(lost) > LOST_LINES_MAX:
        names = ', '.join(_shown(entry, key) for entry, key in keyed[:LOST_LINES_MAX])
        return [(False, f'{len(lost)} closed sessions lost their transcript: {names} '
                        f'(+{len(lost) - LOST_LINES_MAX} more; the listing names them; <id> = its id there)\n'
                        + commands.format(key='<id>'))]
    return [(False, f'closed session {_shown(entry, key)}: its transcript is gone.\n' + commands.format(key=key))
            for entry, key in keyed]


def _shown(entry, key: str) -> str:
    """A closed session in check's prose: its name quoted, one line, then its pool-aware id key."""
    return f'"{" ".join(entry.name.split())}" ({key})' if entry.name else key


IDENTITY_VERB = 'job'  # j726: one identity verb `check` proves dry, never runs


def _identity_row(env: Mapping[str, str], records: list[Record]) -> tuple[bool, str]:
    """j726: would an identity verb take this session's id (env SESSION_ENV set)? The caller proof as `job` runs it,
    nothing written."""
    command = sessions_caller_proof.COMMAND
    sessions_caller_proof.COMMAND = IDENTITY_VERB
    try:
        proof = sessions_caller_proof.PROVE(env, records, True, _linked_ids)
    except Refusal as refusal:
        return False, f'identity verbs ({IDENTITY_VERB}, status, go) refuse this session: {refusal}'
    finally:
        sessions_caller_proof.COMMAND = command
    verbs = f'identity verbs ({IDENTITY_VERB}, status, go)'
    if not proof.session_id:
        return False, f'{verbs} refuse this session: {sessions_caller_proof.FORGED}'
    return True, f'{verbs} take this session\'s id'


def run_check(root: Path, env: Mapping[str, str]) -> int:
    """`check`: does this work on this machine, for this session?"""
    results: list[tuple[bool, str]] = []
    results.append((True, f'platform {sys.platform}, Python {sys.version.split()[0]}'))
    stamp, stamp_from = this_machine_stamp(root, env)
    records = None
    try:
        records, _ = load_records(root, stamp)
        census = Counter('unreadable' if data is None else _record_kind(data, stamp)
                         for data in map(_record_data, sorted((root / 'sessions').glob('*.json'))))
        out_of_view = census['out of view']
        results.append((True, f'{sum(census.values())} session record(s): {census["listed"]} this machine\'s '
                              + (f'sessions, {out_of_view} this machine\'s from another PID namespace (the Bash '
                                 'sandbox), ' if out_of_view else 'sessions, ')
                              + f'{census["hidden"]} spare or background, {census["foreign"]} another '
                              f'machine\'s, {census["unreadable"]} unreadable (stamp {stamp}, {stamp_from})'))
    except RecordsForeign as error:
        results.append((False, f'{error.foreign} session record(s), none carrying this machine\'s stamp ({stamp})'))
    except RecordsUnavailable:
        results.append((False, f'no readable session records in {(root / "sessions").as_posix()}'))
    own = None
    if records is not None:
        own_pid = _int_or_none(env.get('CLAUDE_PID'))
        own = next((record for record in records if record.pid == own_pid), None)
        if own is None:
            results.append((False, 'this session\'s own record was not found (run check from inside a session)'))
        else:
            pid_one = f'pid 1 here: {sessions_base.pid_one_shown()}' if own.out_of_view else ''
            if process_out_of_view(own):  # CIDE #5: no process outside the sandbox can be checked from inside it
                results.append((True, f'this session (pid {own.pid}) runs outside this command\'s PID namespace '
                                      f'(the Bash sandbox, {pid_one}): its record is trusted, its process not checked'))
            else:
                state = record_state(own)
                timed = own.proc_start is not None
                results.append((state is State.RUNNING and timed,
                                f'this session (pid {own.pid}) is judged {state.value}'
                                + ('' if timed else ', with no start time to check it by')
                                + (f' (its record names another PID namespace, but this command runs in no Bash '
                                   f'sandbox, {pid_one}: judged by its process)' if pid_one else '')))
            if env.get(SESSION_ENV):  # no env id: nothing claimed, nothing to prove
                results.append(_identity_row(env, records))
            transcript = find_transcript(root, own.session_id)
            title = read_title(transcript, own.session_id) if transcript else None
            results.append((transcript is not None,
                            'its transcript ' + ('was found' if transcript else 'was not found')
                            + (f', name "{title}"' if title else ', no name yet' if transcript else '')))
    folder = Path(own.cwd) if own is not None and own.cwd else Path(os.getcwd())
    project = project_root(folder)
    agreement = project / AGREEMENT
    if agreement.is_file():
        text = agreement.read_text(encoding='utf-8')
        changed = datetime.fromtimestamp(agreement.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
        owner = _agreement_user(text)
        results.append((True, f'project {project.as_posix()} is set up: agreement {len(text.split())} words, '
                              f'last changed {changed}'))
        try:
            current = owner is not None and _without_style(_standard_part(text)) == render_agreement(
                _template(), owner, _script_path(root), '').strip()
            results.append((current, 'its standard part matches the installed agreement.md' if current else
                            'its standard part differs from the installed agreement.md: refresh it with the user\'s '
                            'OK (/sessions setup --refresh)'))
            section = _coordinator_part(text)
            if section:
                same = owner is not None and section == render_coordinator_part(owner, _script_path(root))
                results.append((same, 'its coordinator section matches the installed coordinator-rules.md' if same
                                else 'its coordinator section differs from the installed coordinator-rules.md: '
                                     'refresh it with the user\'s OK (/sessions setup --refresh)'))
        except Refusal as missing:  # a skill folder copied in part
            results.append((False, str(missing)))
        results += sessions_style.style_checks(project, text) + sessions_style.split_board_checks(project, text)
        results += _spaces_checks(project, text)
        path, settings, problem = read_settings(root)
        results.append(_retention_check(root, path, settings, problem))
        results += sessions_export.snapshot_check(env, project)
        seated = project_seat(project)
        if seated is None:
            results.append((True, 'no coordinator: sessions.py ready says what the full setup lacks'))
        else:
            results.append((True, f'coordinator: {seated_name(root, project, seated, records or [])}, '
                                  + seat_state(project, seated, records or [])))
        if records is not None:
            results += _transcripts_gone(root, env)
    else:
        results += sessions_style.unset_checks(project)  # inside a workspace: the folder to open, not setup
    results += _agents_md_checks(project)
    results += _sandbox_checks(root, env, project, agreement.is_file())
    results.extend(sessions_privacy.check_lines(project, env))
    for ok, line in results:
        print(('ok    ' if ok else 'FAIL  ') + line)
    failed = sum(1 for ok, _ in results if not ok)
    print('All checks passed.' if not failed else f'{failed} check(s) failed.')
    return 0 if not failed else 1
