"""Claude Code Stop hook: three web results with no record since, and the turn end asks for one.

Silent unless the project (the git root at or above the input cwd) holds .claude/rules/knowledge.md, checked before any
transcript is opened. Counts WebSearch and WebFetch calls in the transcript bytes added since the last run. The
session's state keeps a byte offset per file (the transcript and its subagents'), because transcripts reach hundreds of
MB (subagents' over 1 GB) and a turn end must never scan them:
- A file not in the state is counted whole when the session already has state (a subagent that started since) or the
  file is under 1 MB (a new session's first turn). Any other restarts at its size, nothing old counted; so a new
  session's transcript already 1 MB or more at its first turn end loses that turn's web calls, a missed nudge only.
- A file shorter than its offset restarts at its size. So does one with over 32 MiB unread: a run has 10 s, and a
  missed nudge is cheap. Lines are iterated, never read whole; an offset stops after the last complete line, so a
  line still being written is read whole next time. The state is saved after each file. State files untouched for
  30 days are deleted.
A record resets the count: a main-transcript assistant text line starting `Recorded:` (a markdown bullet or bold may
come first; a subagent's text only reports to its parent), a Write or Edit under docs/knowledge/, a shell command
running `knowledge.py index` (find, show and check are lookups), or `Recorded:` in last_assistant_message (the
transcript may lag at Stop time). At the threshold it blocks the stop with the reason and resets, so one batch of
research asks once. Every failure is swallowed and exits 0: a hook never breaks a session."""
import json
import os
import re
import sys
import time
from pathlib import Path

THRESHOLD = 3  # web calls without a record that make a turn end ask for one
COUNT_WHOLE_BELOW = 1_000_000  # bytes: a file seen first and smaller than this is a new one, counted from byte 0
MAX_READ_BYTES = 32 * 1024 * 1024  # most unread bytes of one file a run scans: 1 GB took ~6 s and 3 GB of memory
STATE_KEEP_SECONDS = 30 * 86400
WEB_TOOLS = ('WebSearch', 'WebFetch')
FILE_TOOLS = ('Write', 'Edit')
SHELL_TOOLS = ('Bash', 'PowerShell')
# Spaces and tabs only: a class that spans newlines backtracks quadratically on a long run of blank lines.
RECORDED_LINE = re.compile(r'^[ \t*_>-]*Recorded:', re.MULTILINE)
INDEX_COMMAND = re.compile(r'knowledge\.py["\']?[ \t]+index\b')  # capture's post-write step; find/show/check only look
REASON = ('{count} web results since the last record: record what is durable (knowledge skill, capture), then end with '
          'Recorded: <path> or Recorded: nothing durable -- <reason>.')


def project_root(cwd: Path) -> Path:
    """Nearest folder at or above cwd holding .git (a folder, or a file in a linked worktree); none -> cwd."""
    for folder in (cwd, *cwd.parents):
        if (folder / '.git').exists():
            return folder
    return cwd


def transcript_files(transcript: str) -> list:
    """(path, is it the session's own transcript) for the transcript, then its subagents'
    (<transcript without .jsonl>/subagents/*.jsonl)."""
    if not transcript:
        return []
    files = [(Path(transcript), True)]
    if transcript.endswith('.jsonl'):
        try:
            folder = Path(transcript[:-len('.jsonl')]) / 'subagents'
            files += [(path, False) for path in sorted(folder.glob('*.jsonl'))]
        except OSError:
            pass
    return files


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def state_path(session: str, env) -> Path:
    base = Path(env['CLAUDE_CONFIG_DIR']) if env.get('CLAUDE_CONFIG_DIR') else Path.home() / '.claude'
    return state_dir(base) / 'knowledge-nudge' / f'{session}.json'


def load_state(path: Path):
    """{'offsets': {file: byte offset}, 'web': web calls since the last record}, or None when there is no state or it is
    damaged: a damaged one must not pass for a session's, whose unseen files count whole."""
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        offsets, web = saved['offsets'], saved['web']
        if isinstance(web, int) and isinstance(offsets, dict) and all(
                isinstance(offset, int) and offset >= 0 for offset in offsets.values()):
            return {'offsets': offsets, 'web': web}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + '.tmp')
    partial.write_text(json.dumps(state), encoding='utf-8')
    os.replace(partial, path)  # a hook killed at its timeout leaves the old state whole


def prune_states(folder: Path, now: float) -> None:
    """Delete state files, and leftovers of a killed write, untouched for 30 days: sessions end without a sign."""
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if entry.name.endswith(('.json', '.json.tmp')) and now - entry.stat().st_mtime > STATE_KEEP_SECONDS:
                        os.unlink(entry.path)
                except OSError:
                    continue
    except OSError:
        pass


def tool_events(block: dict) -> list:
    """Events of one tool_use block: a web call counts; a write under docs/knowledge/ or a knowledge.py index run
    records."""
    name, arguments = block.get('name'), block.get('input')
    if name in WEB_TOOLS:
        return ['web']
    if not isinstance(arguments, dict):
        return []
    file_path, command = arguments.get('file_path'), arguments.get('command')
    if name in FILE_TOOLS and isinstance(file_path, str) and 'docs/knowledge/' in file_path.replace('\\', '/'):
        return ['record']
    if name in SHELL_TOOLS and isinstance(command, str) and INDEX_COMMAND.search(command):
        return ['record']
    return []


def line_events(line: bytes, text_records: bool) -> list:
    """The 'web' and 'record' events one transcript line holds, in order; a damaged line holds none. A `Recorded:`
    text records only in the session's own transcript (text_records): a user line quoting it records nothing, and a
    subagent's text only reports to its parent."""
    try:
        entry = json.loads(line)
    except (ValueError, RecursionError):  # not JSON, not UTF-8, or nested past the interpreter's depth
        return []
    message = entry.get('message') if isinstance(entry, dict) else None
    content = message.get('content') if isinstance(message, dict) else None
    events = []
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get('type') == 'tool_use':
            events += tool_events(block)
        elif text_records and block.get('type') == 'text' and entry.get('type') == 'assistant':
            if isinstance(block.get('text'), str) and RECORDED_LINE.search(block['text']):
                events.append('record')
    return events


def scan(path: Path, offset, session_has_state: bool, text_records: bool) -> tuple:
    """(offset to store, events) for what was added to one file since `offset`; None = never seen. A file never seen is
    new, so counted whole, when the session already has state or the file is small; else it is an old transcript. With
    over MAX_READ_BYTES unread it is skipped to its end, nothing counted."""
    size = path.stat().st_size
    if offset is not None and offset > size:  # shrunk: start at the end, so whatever is old stays uncounted
        return size, []
    if offset is None:
        if size >= COUNT_WHOLE_BELOW and not session_has_state:
            return size, []
        offset = 0
    if size - offset > MAX_READ_BYTES:
        return size, []
    consumed, events = offset, []
    if consumed < size:
        with open(path, 'rb') as handle:
            handle.seek(offset)
            for line in handle:
                if not line.endswith(b'\n'):  # unfinished: the next run reads it whole
                    break
                consumed += len(line)
                events += line_events(line, text_records)
                if consumed >= size:  # what was written after the stat is the next run's
                    break
    return consumed, events


def main() -> int:
    try:
        payload = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
        session = str(payload.get('session_id') or '')
        cwd = payload.get('cwd')
        if payload.get('stop_hook_active') or not cwd or not re.fullmatch(r'[0-9A-Za-z-]+', session):
            return 0
        if not (project_root(Path(cwd)) / '.claude' / 'rules' / 'knowledge.md').is_file():
            return 0
        path = state_path(session, os.environ)
        state = load_state(path)
        session_has_state = state is not None
        state = state or {'offsets': {}, 'web': 0}
        for transcript, is_session_transcript in transcript_files(str(payload.get('transcript_path') or '')):
            name = transcript.as_posix()
            seen = state['offsets'].get(name)
            try:
                offset, events = scan(transcript, seen, session_has_state, is_session_transcript)
            except OSError:  # gone or locked: its offset stays as it was
                continue
            state['offsets'][name] = offset
            for event in events:
                state['web'] = state['web'] + 1 if event == 'web' else 0
            if offset != seen:
                save_state(path, state)  # per file: a run killed at the timeout keeps what it finished
        if RECORDED_LINE.search(str(payload.get('last_assistant_message') or '')):
            state['web'] = 0
        count = state['web']
        if count >= THRESHOLD:
            state['web'] = 0
        save_state(path, state)  # before printing: a state that cannot be saved must not nudge every turn
        prune_states(path.parent, time.time())
        if count >= THRESHOLD:
            reason = REASON.format(count=count)
            sys.stdout.buffer.write(json.dumps({'decision': 'block', 'reason': reason}).encode('utf-8'))
            sys.stdout.buffer.flush()
    except Exception:
        pass
    return 0


if __name__ == '__main__':
    sys.exit(main())
