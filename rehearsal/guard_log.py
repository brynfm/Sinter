"""Guard log reader (plan Task 8, I8). guard.py main writes one JSON object per line (LOG_FIELDS); each line -> one
GuardLine. A line that is not a whole log object (bad JSON or UTF-8, a field missing or of the wrong type, unknown
phase) -> phase 'corrupt', which matches nothing."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from guard import LOG_ALLOW, LOG_DECISION, LOG_DENY, LOG_FIELDS, LOG_START

CORRUPT = 'corrupt'
_TEXT_FIELDS = ('tool', 'cwd', 'decision', 'class', 'reason', 'shell_exe')  # str or null


@dataclass(frozen=True)
class GuardLine:
    phase: str                        # LOG_START | LOG_DECISION | CORRUPT
    id: str
    tool: str
    cwd: str
    decision: str | None              # decision lines: LOG_ALLOW | LOG_DENY
    cls: str | None                   # log field `class`
    paths: tuple[str | None, ...]     # normalised; None = unplaceable
    reason: str                       # corrupt lines: the raw text
    shell_exe: str | None             # start lines: exe of the hook shell


def _corrupt(text: str) -> GuardLine:
    return GuardLine(CORRUPT, '', '', '', None, None, (), text, None)


def _optional_text(value) -> bool:
    return value is None or isinstance(value, str)


def _parse(text: str) -> GuardLine:
    try:
        entry = json.loads(text)
    except (ValueError, RecursionError):
        return _corrupt(text)
    if not isinstance(entry, dict) or set(entry) != set(LOG_FIELDS) or entry['phase'] not in (LOG_START, LOG_DECISION) \
            or not isinstance(entry['id'], str) or not all(_optional_text(entry[name]) for name in _TEXT_FIELDS):
        return _corrupt(text)
    paths = entry['paths']
    if paths is not None and not (isinstance(paths, list) and all(_optional_text(path) for path in paths)):
        return _corrupt(text)
    if entry['phase'] == LOG_DECISION and (entry['decision'] not in (LOG_ALLOW, LOG_DENY) or not entry['class']):
        return _corrupt(text)
    return GuardLine(phase=entry['phase'], id=entry['id'], tool=entry['tool'] or '', cwd=entry['cwd'] or '',
                     decision=entry['decision'], cls=entry['class'], paths=tuple(paths or ()),
                     reason=entry['reason'] or '', shell_exe=entry['shell_exe'])


def read_log(path: Path) -> list[GuardLine]:
    """Every non-blank line in order; missing file -> []."""
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return []
    lines: list[GuardLine] = []
    for raw in data.split(b'\n'):
        if not raw.strip():
            continue
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            lines.append(_corrupt(raw.decode('utf-8', 'replace')))
            continue
        lines.append(_parse(text.rstrip('\r')))
    return lines
