"""Probe: what Codex sends each hook event, per surface. Never installed. setup_probe.py copies it into
a scratch project and registers it under every event in that project's .codex/hooks.json:
    <python> -I <project>/probe-hook/event_probe.py --project <project> --event <Event> [--sleep N] [--stderr-note]
Each call appends JSON lines to <project>/probe-log.jsonl, and only when <project> holds setup_probe's marker file
(nothing is written anywhere else): event name (payload `hook_event_name`, else --event), sorted payload keys, short
scalar values, session_id, transcript_path, whether CODEX_THREAD_ID is set (never its value), the surface's
originator from line 1 of the rollout at transcript_path (P9).
- PreToolUse naming `sinter-guard-probe` in its tool input -> `probe: refused` on stderr, exit 2 (P7).
- SessionStart -> MARKER line on stdout (P6: stdout = context for the chat).
- --stderr-note -> one line on stderr, exit 0 (P10: the guard-OFF warning's path).
- --sleep N -> a `start` line, sleep N seconds, a `woke` line (P3: no `woke` = Codex killed it at its timeout).
Stdlib only; any own failure exits 0 (a probe never blocks the scratch chat by accident)."""
import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

MARKER_FILE = 'sinter-probe-marker.txt'  # setup_probe.MARKER_FILE: no marker -> no write
LOG_FILE = 'probe-log.jsonl'
MARKER = 'sinter-probe-marker-7Q'  # P6: the chat should be able to repeat it
SESSION_START_TEXT = f'Session probe marker: {MARKER}. If the user asks for the probe marker, reply with it exactly.'
GUARD_WORD = 'sinter-guard-probe'  # P7: a PreToolUse whose tool input names it is refused
REFUSAL = 'probe: refused'
STDERR_NOTE = 'sinter-probe-note: Sinter guard OFF (probe text; the command runs)'  # P10
ROLLOUT_HEAD_BYTES = 64 * 1024  # codex_hook.ROLLOUT_HEAD_BYTES: line 1 must end within these
SCALAR_CAP = 160  # characters kept of each scalar payload value
COMMAND_CAP = 300  # characters kept of a PreToolUse command text
COMMAND_KEYS = ('cmd', 'command', 'argv', 'script', 'chars')  # codex_guard.COMMAND_KEYS


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def _short(value, cap: int):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= cap else text[:cap] + '...'


def originator(transcript_path) -> dict:
    """P9: line 1 of the rollout, first ROLLOUT_HEAD_BYTES only -> originator (`payload.originator`, else top-level
    `originator`, else 'unknown'), where it sat, line 1's keys."""
    found = {'originator': 'unknown', 'originator_at': None}
    if not isinstance(transcript_path, str) or not transcript_path or not os.path.isabs(transcript_path):
        found['originator_note'] = 'no absolute transcript_path'
        return found
    try:
        with open(transcript_path, 'rb') as handle:
            head = handle.read(ROLLOUT_HEAD_BYTES)
    except OSError as error:
        found['originator_note'] = f'rollout unreadable: {type(error).__name__}'
        return found
    line, newline, _ = head.partition(b'\n')
    if not newline and len(head) == ROLLOUT_HEAD_BYTES:
        found['originator_note'] = 'line 1 longer than 64 KB'
        return found
    try:
        first = json.loads(line.decode('utf-8-sig'))
    except ValueError:
        found['originator_note'] = 'line 1 not JSON' if line else 'rollout empty'
        return found
    if not isinstance(first, dict):
        found['originator_note'] = 'line 1 not an object'
        return found
    found['rollout_line1_keys'] = sorted(first)
    inner = first.get('payload')
    if isinstance(inner, dict):
        found['rollout_payload_keys'] = sorted(inner)
    for where, holder in (('payload.originator', inner), ('originator', first)):
        value = holder.get('originator') if isinstance(holder, dict) else None
        if isinstance(value, str) and value:
            found['originator'], found['originator_at'] = _short(value, 64), where
            break
    return found


def command_text(tool_input) -> str | None:
    """The first command key's value as text (argv lists joined), capped."""
    if not isinstance(tool_input, dict):
        return None
    for key in COMMAND_KEYS:
        value = tool_input.get(key)
        if isinstance(value, list):
            value = ' '.join(str(part) for part in value)
        if isinstance(value, str) and value:
            return _short(value, COMMAND_CAP)
    return None


def record(payload, raw_error, argv_event: str, args) -> dict:
    """One log entry for this call."""
    payload_event = payload.get('hook_event_name') if isinstance(payload, dict) else None
    entry = {'at': _now(), 'pid': os.getpid(),
             'event': payload_event if isinstance(payload_event, str) and payload_event else argv_event,
             'event_source': 'payload' if isinstance(payload_event, str) and payload_event else 'argv',
             'argv_event': argv_event, 'has_hook_event_name': isinstance(payload, dict) and 'hook_event_name' in payload,
             'mode': ('sleep %s' % args.sleep) if args.sleep else ('stderr-note' if args.stderr_note else 'base'),
             'script_sha12': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:12]}
    if raw_error:
        entry['stdin_error'] = raw_error
    thread = os.environ.get('CODEX_THREAD_ID')
    session = payload.get('session_id') if isinstance(payload, dict) else None
    entry['codex_thread_id_set'] = bool(thread)
    entry['codex_thread_id_equals_session_id'] = (thread == session) if thread and session else None
    entry['codex_env_names'] = sorted(name for name in os.environ if name.upper().startswith('CODEX'))
    if isinstance(payload, dict):
        entry['keys'] = sorted(payload)
        entry['session_id'] = session
        entry['transcript_path'] = payload.get('transcript_path')
        entry['scalars'] = {key: _short(value, SCALAR_CAP) for key, value in sorted(payload.items())
                            if isinstance(value, (str, int, float, bool)) and key not in ('session_id', 'transcript_path')}
        tool_input = payload.get('tool_input')
        if isinstance(tool_input, dict):
            entry['tool_input_keys'] = sorted(tool_input)
            entry['command_text'] = command_text(tool_input)
            for key in ('sandbox_permissions', 'justification', 'with_escalated_permissions'):
                if key in tool_input:
                    entry[f'tool_input.{key}'] = _short(tool_input[key], SCALAR_CAP)
        entry.update(originator(payload.get('transcript_path')))
    return entry


def refused(entry: dict, payload) -> bool:
    """P7: PreToolUse whose tool input names GUARD_WORD."""
    if entry['event'] != 'PreToolUse' or not isinstance(payload, dict):
        return False
    return GUARD_WORD in json.dumps(payload.get('tool_input'), ensure_ascii=False)


def append(project: Path, entry: dict) -> None:
    """One JSON line to <project>/LOG_FILE; nothing when the marker is missing (never writes outside the project)."""
    if not (project / MARKER_FILE).is_file():
        return
    with open(project / LOG_FILE, 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(entry, ensure_ascii=False, sort_keys=True) + '\n')


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', required=True)
    parser.add_argument('--event', default='unknown')
    parser.add_argument('--sleep', type=float, default=0)
    parser.add_argument('--stderr-note', action='store_true')
    args = parser.parse_args()
    project = Path(args.project).resolve()
    raw = sys.stdin.buffer.read()
    payload, raw_error = None, None
    try:
        payload = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raw_error = f'{type(error).__name__}: {len(raw)} bytes'
    entry = record(payload, raw_error, args.event, args)
    deny = refused(entry, payload)
    entry['verdict'] = 'refused' if deny else 'allowed'
    if args.sleep:
        entry['phase'] = 'start'
        append(project, entry)
        time.sleep(args.sleep)
        append(project, {'at': _now(), 'pid': os.getpid(), 'event': entry['event'], 'phase': 'woke'})
    else:
        append(project, entry)
    if deny:
        sys.stderr.write(REFUSAL + '\n')
        return 2
    if entry['event'] == 'SessionStart':
        sys.stdout.write(SESSION_START_TEXT + '\n')
    if args.stderr_note:
        sys.stderr.write(STDERR_NOTE + '\n')
    return 0


if __name__ == '__main__':
    try:
        code = main()
    except BaseException:  # a probe fault (argparse's exit 2 included) never blocks the chat
        code = 0
    sys.exit(code)
