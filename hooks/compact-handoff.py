"""Claude Code SessionStart hook, matchers "startup", "resume", "compact" and "clear", and SessionEnd hook, matcher
"clear". Replaced a PowerShell hook (retired; settings/shared.json `cide:retire` removes its file and entry).

A session compacts on a bare /compact, or by itself at autoCompactWindow (settings.json). It keeps its post-compact
prompt in handoff.md, rewritten at every task boundary (rules/compacting.md). j143 (d112): Claude Code 2.1.325 lets
cleanup clear the scratchpad, so the note moved to {config root}/cide/handoffs/<session id>/handoff.md: permanent, one
per session, outside any repo. Claude does not know its session id, so every SessionStart prints PATH_LINE + that path
(startup and resume: that line only, no log, no search: it runs on every start). A note still in the scratchpad (a
session started before the move) is read when the new file is absent. Runs on every SessionStart and on SessionEnd
clear; compact and clear feed the note. settings/shared.json allows Edit on ~/.claude/cide/handoffs (the scratchpad's
writes never asked).

Why a subagent's compaction is skipped: it fires this hook with its parent's session id. Until 2026-10-11 the hook fed
the parent's note to the subagent and renamed it, so the parent lost it (8 times in this project's transcripts). The
docs name agent_id for a hook inside a subagent but do not confirm it for SessionStart, so a subagent's transcript path
(`/subagents/`) counts too; each run logs which sign it saw to compact-handoff.log.

On compact: find this session's handoff.md, print it (Claude Code adds it to the fresh context), rename it so no
later compaction feeds it twice. Then (j146, compact and clear only, after the feed) prune: the note's session folder
keeps its KEEP_USED newest used notes; a session folder idle IDLE_DAYS loses its used notes and goes. Skips a
subagent's compaction (it would take the parent's note) when the input says so; when a subagent wrote recently,
feeds the note with a warning and keeps it.
/clear starts a new conversation id in the same process: SessionEnd (reason clear, old id) records the old id under
CLAUDE_PID, then SessionStart (source clear, new id) takes that record and feeds the old conversation's note.
No note: the path line alone. A known subagent (agent_id, `/subagents/` transcript): nothing, not even the line, which
would name its parent's file. Exits 0; every failure is swallowed."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

FRESH_MINUTES = 15
# A subagent wrote this recently: the compaction may be its. Doctrine, 2026-10-14: one compaction path (2.1.300) builds
# the hook input from the session alone, so a subagent's carries no agent_id and the parent's transcript; a subagent's
# last write came 23-139 s before its compaction in 11 cases.
SUBAGENT_MINUTES = 5
SUBAGENT_WARNING = "If you are a subagent, this is your parent session's note: ignore it."
LOG = Path(__file__).resolve().parent / 'compact-handoff.log'
# SessionEnd and SessionStart of one /clear run back to back; an older record is a dead process's, its pid reused.
CLEAR_MINUTES = 10
CLEAR_RECORDS = '.handoff-on-clear'  # <config root>/<this>/<CLAUDE_PID>: the id the process's last conversation had
SESSION_ID = re.compile(r'[0-9A-Za-z-]+')
HANDOFFS = ('cide', 'handoffs')  # <config root>/<these>/<session id>/handoff.md: the user's own folder, outside git;
# settings/shared.json allows Edit on it (a test pins both). The state folder part resolves through state_dir.
PATH_LINE = 'CIDE handoff file for this session: '  # rules/compacting.md quotes it
KEEP_USED = 5  # used notes a session folder keeps: recent notes to look back on; every compaction adds one
IDLE_DAYS = 30  # a session folder untouched this long is over: its used notes go
IDLE_SCAN_LIMIT = 200  # session folders examined per run: a huge handoffs folder cannot stall a compaction
USED_NOTE = re.compile(r'handoff\.used-[0-9]{8}-[0-9]{6}\.md')  # the rename's name in main(), no other file


STATE_NAME = 'cide'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read
ENV_PREFIX = 'CIDE_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_cide_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def config_root(env) -> Path:
    return Path(env['CLAUDE_CONFIG_DIR']) if env.get('CLAUDE_CONFIG_DIR') else Path.home() / '.claude'


def handoffs_root(env) -> Path:
    return state_dir(config_root(env)) / HANDOFFS[-1]


def handoff_file(session: str, env) -> Path:
    return handoffs_root(env) / session / 'handoff.md'


def roots(env) -> list:
    names = [env.get('TEMP'), env.get('TMP'),
             os.path.join(env['LOCALAPPDATA'], 'Temp') if env.get('LOCALAPPDATA') else None]
    if os.name != 'nt':
        names += [env.get('TMPDIR'), tempfile.gettempdir(), '/tmp']
    folders = ['claude']
    if hasattr(os, 'getuid'):  # <temp>/claude-<uid>: where a POSIX host keeps scratchpads (cidelib/settings.py)
        folders.insert(0, f'claude-{os.getuid()}')
    found = []
    for name in names:
        for folder in folders if name else []:
            root = Path(name) / folder
            if root.is_dir() and root not in found:
                found.append(root)
    return found


def is_own_file(info: os.stat_result) -> bool:
    """A regular file of this user: another account can plant a note under a shared /tmp/claude, never own one as us."""
    return stat.S_ISREG(info.st_mode) and (not hasattr(os, 'geteuid') or info.st_uid == os.geteuid())


def find_note(session: str, env):
    """This session's handoff.md: the permanent file, else (written before j143) the scratchpad one under any temp root;
    a folder this user cannot read is skipped, not fatal (before Python 3.13 Path.is_file raises PermissionError for
    another user's folder under a shared /tmp/claude)."""
    permanent = handoff_file(session, env)
    try:
        if permanent.is_file() and is_own_file(permanent.lstat()):
            return permanent
    except OSError:
        pass
    for root in roots(env):
        try:
            projects = sorted(root.iterdir())
        except OSError:
            continue
        for project in projects:
            candidate = project / session / 'scratchpad' / 'handoff.md'
            try:
                if project.is_dir() and candidate.is_file() and is_own_file(candidate.lstat()):
                    return candidate
            except OSError:
                continue
    return None


def read_own_note(note: Path):
    """(text, mtime) through one open, so a file swapped in after find_note is judged too; None when it is not ours."""
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(note, flags), 'rb') as file:
        info = os.fstat(file.fileno())
        return (file.read().decode('utf-8-sig'), info.st_mtime) if is_own_file(info) else None


def subagent_folders(session: str, transcript: str, env) -> list:
    """Where this session's subagents write: <transcript without .jsonl>/subagents, else that folder under every project
    of the config root."""
    if transcript.endswith('.jsonl'):
        return [Path(transcript[:-len('.jsonl')]) / 'subagents']
    try:
        return [project / session / 'subagents' for project in sorted((config_root(env) / 'projects').iterdir())]
    except OSError:
        return []


def recent_subagent(session: str, transcript: str, env, now: float) -> bool:
    for folder in subagent_folders(session, transcript, env):
        try:
            if any(now - path.stat().st_mtime <= SUBAGENT_MINUTES * 60 for path in folder.glob('agent-*.jsonl')):
                return True
        except OSError:
            continue
    return False


def clear_record(env):
    """Where this Claude process records its conversation id across a /clear; None without CLAUDE_PID. In the user's own
    config root: a shared temp lets another account plant a record, or a symlink the write would follow."""
    pid = str(env.get('CLAUDE_PID') or '')
    return config_root(env) / CLEAR_RECORDS / pid if pid.isdigit() else None


def remember_clear(session: str, env) -> None:
    record = clear_record(env)
    if record is not None:
        record.parent.mkdir(parents=True, exist_ok=True)
        record.write_bytes(session.encode('ascii'))


def recall_clear(env, now: float):
    """The id the conversation before this /clear had; the record is spent either way."""
    record = clear_record(env)
    if record is None or not record.is_file():
        return None
    previous = record.read_bytes().decode('ascii', 'replace').strip()
    fresh = now - record.stat().st_mtime <= CLEAR_MINUTES * 60
    record.unlink()
    return previous if fresh and SESSION_ID.fullmatch(previous) else None


def age_text(minutes: float) -> str:
    if minutes < 90:
        return f'{round(minutes)} minute(s)'
    if minutes < 48 * 60:
        return f'{round(minutes / 60)} hour(s)'
    return f'{round(minutes / 1440)} day(s)'


def is_own_folder(info: os.stat_result) -> bool:
    """A real folder of this user (lstat): no symlink, no junction, so pruning never follows a link out of the root."""
    return (stat.S_ISDIR(info.st_mode)
            and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (not hasattr(os, 'geteuid') or info.st_uid == os.geteuid()))


def own_used_notes(folder: Path) -> list:
    """Names in folder the hook may delete: exactly its rename's name, a regular file of this user (lstat)."""
    names = []
    with os.scandir(folder) as entries:
        for entry in entries:
            try:
                if USED_NOTE.fullmatch(entry.name) and is_own_file(entry.stat(follow_symlinks=False)):
                    names.append(entry.name)
            except OSError:
                continue
    return names


def delete_files(folder: Path, names) -> None:
    for name in names:
        try:
            os.unlink(folder / name)  # unlink removes a link itself, never its target
        except OSError:
            continue


def prune_idle(folder: Path, now: float) -> None:
    """A session folder whose newest entry is IDLE_DAYS old: its used notes go, then the folder by rmdir, which fails
    while anything else is left (a handoff.md is Claude's file, not the hook's): the folder then stays."""
    info = folder.lstat()
    if not is_own_folder(info):
        return
    with os.scandir(folder) as entries:
        times = [entry.stat(follow_symlinks=False).st_mtime for entry in entries]
    if max([*times, info.st_mtime]) > now - IDLE_DAYS * 86400:  # the folder's own mtime moves on a rename in it
        return
    delete_files(folder, own_used_notes(folder))
    os.rmdir(folder)


def prune(note: Path, owner: str, current: str, env, now: float, used_name: str = '') -> None:
    """After the feed. Only unlink and rmdir, only under the handoffs root; every failure swallowed per file or folder.
    owner = the session whose note was fed (the previous one after a clear); neither it nor current is ever idle.
    used_name = the name just renamed to: never deleted, whatever its stamp sorts to (a clock moved back)."""
    root = handoffs_root(env)
    try:
        if not is_own_folder(root.lstat()):
            return
    except OSError:
        return
    folder = note.parent
    if folder == handoff_file(owner, env).parent:  # a note fed from the old scratchpad prunes nothing there
        try:
            if is_own_folder(folder.lstat()):
                others = sorted((name for name in own_used_notes(folder) if name != used_name), reverse=True)
                delete_files(folder, others[KEEP_USED - 1:])  # the renamed one is kept, plus the newest four
        except OSError:
            pass
    keep = {owner.lower(), current.lower()}
    try:
        with os.scandir(root) as entries:
            names = [entry.name for entry in entries
                     if SESSION_ID.fullmatch(entry.name) and entry.name.lower() not in keep]
    except OSError:
        return
    if len(names) > IDLE_SCAN_LIMIT:
        import random  # here alone: every session start imports this file
        names = random.sample(names, IDLE_SCAN_LIMIT)
    for name in names:
        try:
            prune_idle(root / name, now)
        except OSError:
            continue


def say(text: str) -> None:
    sys.stdout.buffer.write(text.encode('utf-8'))  # bytes: the code page mangles ≠ → ×
    sys.stdout.buffer.flush()


def main() -> int:
    if env_value(os.environ, 'USAGE_PROBE') == '1':
        return 0  # j74: `sessions.py usage --fable`'s headless claude, no session of the user's: nothing to feed
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
        session = str(payload.get('session_id') or '')
        if not SESSION_ID.fullmatch(session):
            return 0
        if payload.get('hook_event_name') == 'SessionEnd':
            if payload.get('reason') == 'clear':
                remember_clear(session, os.environ)
            return 0
        source = str(payload.get('source') or '')
        cleared = source == 'clear'
        transcript = str(payload.get('transcript_path') or '')
        has_agent = bool(payload.get('agent_id'))
        subagent_path = bool(re.search(r'[\\/]subagents[\\/]', transcript))
        subagent = has_agent or subagent_path
        named = PATH_LINE + str(handoff_file(session, os.environ))  # after a clear: the new conversation's own file
        if source not in ('compact', 'clear'):  # startup, resume: every start pays this, so the line alone
            if not subagent:  # a subagent would take its parent's file for its own
                say(named + '\n')
            return 0
        previous = recall_clear(os.environ, time.time()) if cleared else None
        if cleared and previous is None:
            if not subagent:
                say(named + '\n')
            return 0
        maybe_subagent = not cleared and recent_subagent(session, transcript, os.environ, time.time())
        try:
            line = (f'{datetime.now():%Y-%m-%d %H:%M:%S} session={session[:8]} source={payload.get("source") or ""} '
                    f'{f"previous={previous[:8]} " if cleared else ""}'
                    f'agent_id={has_agent} subagent_path={subagent_path}'
                    f'{" recent_subagent=True" if maybe_subagent else ""}')
            with open(LOG, 'ab') as log:
                log.write((line + ('\r\n' if os.name == 'nt' else '\n')).encode('utf-8'))
        except OSError:
            pass
        if subagent:
            return 0
        # The parent may be the one compacting: the warning covers the path line and the note alike.
        opening = (SUBAGENT_WARNING + '\n\n' if maybe_subagent else '') + named
        note = find_note(previous or session, os.environ)
        own = read_own_note(note) if note is not None else None
        if own is None:
            say(opening + '\n')
            return 0
        text, written = own
        minutes = (datetime.now().timestamp() - written) / 60
        if cleared:  # no summary follows a clear: the note is all that carries over
            message = (f'POST-CLEAR HANDOFF NOTE. The user cleared the conversation; the previous one wrote this '
                       f'note {age_text(minutes)} before. It is all that carries over: carry on from it when the user '
                       'next writes. Work done after it is not in it: check git log before redoing anything it lists.')
        elif minutes <= FRESH_MINUTES:
            message = (f'POST-COMPACT HANDOFF NOTE. This session wrote it {age_text(minutes)} before this '
                       'compaction, which the user typed or which ran by itself at the auto-compact window. '
                       'It is current: carry on from it, when the user next writes if they compacted by hand, or '
                       'straight away if the compaction came in the middle of work.')
        else:
            message = (f'POST-COMPACT HANDOFF NOTE. This session wrote it {age_text(minutes)} before this '
                       'compaction, which the user typed or which ran by itself at the auto-compact window. '
                       'It is NOT FRESH. If the summary describes work done after the note was written, the '
                       'summary is the newer account: carry on from the summary, and use the note only for '
                       'details the summary lacks.')
        say(opening + '\n\n' + message + '\n\n' + text)
        if not maybe_subagent:  # else feed it, keep it for the next compaction
            used = note.with_name(f'handoff.used-{datetime.now():%Y%m%d-%H%M%S}.md')
            os.replace(note, used)
            try:
                prune(note, previous or session, session, os.environ, time.time(), used.name)
            except Exception:
                pass  # the note is fed and renamed: pruning is housekeeping
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
