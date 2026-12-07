"""Claude Code `--output-format stream-json --verbose` lines -> ordered Event list (spec install-from-link §Pass).

Stdlib only. Never raises on input: a malformed or unknown line gives no events."""
from __future__ import annotations

import dataclasses
import json
import re
from dataclasses import dataclass
from typing import Iterable

KINDS = ('init', 'text', 'tool_use', 'tool_result', 'hook_start', 'hook_end', 'result')
HOOK_KINDS = {'hook_started': 'hook_start', 'hook_response': 'hook_end'}
LINE_TYPES = ('system', 'assistant', 'user', 'result')  # a line of another `type` counts as dropped
_EXIT_CODE = re.compile(r'Exit code (-?\d+)')  # Claude Code's shell tools open a failing result with this line


@dataclass(frozen=True)
class Event:
    index: int
    kind: str
    tool_use_id: str | None = None
    name: str | None = None
    input: dict | None = None
    text: str = ''
    is_error: bool = False
    exit_code: int | None = None


def _text(value) -> str:
    return value if isinstance(value, str) else ''


def _optional_text(value) -> str | None:
    return value if isinstance(value, str) else None


def _integer(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _content(message) -> list:
    content = message.get('content') if isinstance(message, dict) else None
    return content if isinstance(content, list) else []


def _result_text(content) -> str:
    """tool_result content: a string, or a list of `{type: text, text}` blocks (others, such as images, skipped)."""
    if isinstance(content, list):
        return '\n'.join(item['text'] for item in content
                         if isinstance(item, dict) and item.get('type') == 'text' and isinstance(item.get('text'), str))
    return _text(content)


def _exit_code(text: str) -> int | None:
    """`Exit code N` as the result's first line, else None. A line carries no tool name: any tool's result counts."""
    hit = _EXIT_CODE.match(text)
    return int(hit.group(1)) if hit else None


def hook_event_of(raw: dict) -> Event | None:
    """Sole place knowing the hook-event shape. UNVERIFIED until the T14 probe; fixtures follow it. Assumed:
    `{"type": "system", "subtype": "hook_started" | "hook_response", "hook_event" (or "hook_event_name"):
    "PreToolUse", "tool_use_id": ..., "exit_code": int (response only)}`. name = hook event name. Index 0:
    parse_line sets the real one."""
    if not isinstance(raw, dict) or raw.get('type') != 'system':
        return None
    kind = HOOK_KINDS.get(raw.get('subtype'))
    if kind is None:
        return None
    hook_event = raw.get('hook_event', raw.get('hook_event_name'))
    return Event(0, kind, tool_use_id=_optional_text(raw.get('tool_use_id')), name=_optional_text(hook_event),
                 exit_code=_integer(raw.get('exit_code')))


def _assistant(message) -> list[Event]:
    events = []
    for item in _content(message):
        if not isinstance(item, dict):
            continue
        if item.get('type') == 'text' and isinstance(item.get('text'), str):
            events.append(Event(0, 'text', text=item['text']))
        elif item.get('type') == 'tool_use':
            tool_input = item.get('input')
            events.append(Event(0, 'tool_use', tool_use_id=_optional_text(item.get('id')),
                                name=_optional_text(item.get('name')),
                                input=tool_input if isinstance(tool_input, dict) else {}))
    return events


def _user(message) -> list[Event]:
    events = []
    for item in _content(message):
        if isinstance(item, dict) and item.get('type') == 'tool_result':
            text = _result_text(item.get('content'))
            events.append(Event(0, 'tool_result', tool_use_id=_optional_text(item.get('tool_use_id')), text=text,
                                is_error=item.get('is_error') is True, exit_code=_exit_code(text)))
    return events


def _events(raw: dict) -> list[Event]:
    kind = raw.get('type')
    if kind == 'system':
        if raw.get('subtype') == 'init':
            return [Event(0, 'init')]
        hook = hook_event_of(raw)
        return [hook] if hook else []
    if kind == 'assistant':
        return _assistant(raw.get('message'))
    if kind == 'user':
        return _user(raw.get('message'))
    if kind == 'result':
        return [Event(0, 'result', text=_text(raw.get('result')), is_error=raw.get('is_error') is True)]
    return []


def _parse(line: str, index: int) -> tuple[list[Event], bool]:
    """(events, read): read False = malformed JSON, not an object, or an unknown `type`."""
    try:
        raw = json.loads(line)
    except (TypeError, ValueError, RecursionError):
        return [], False
    if not isinstance(raw, dict):
        return [], False
    events = [dataclasses.replace(event, index=index + offset) for offset, event in enumerate(_events(raw))]
    return events, raw.get('type') in LINE_TYPES


def parse_line(line: str, index: int) -> list[Event]:
    """Events of one stream line, numbered from index (one line can hold text and several tool_use blocks)."""
    return _parse(line, index)[0]


def parse_lines_counted(lines: Iterable[str]) -> tuple[list[Event], int]:
    """All events in stream order (Event.index = position in the list), and the count of non-blank lines dropped as
    malformed or unknown; a known line with no event (user plain text, thinking) is no drop."""
    events: list[Event] = []
    dropped = 0
    for line in lines:
        if not line.strip():
            continue
        found, read = _parse(line, len(events))
        events.extend(found)
        dropped += 0 if read or found else 1
    return events, dropped


def parse_lines(lines: Iterable[str]) -> list[Event]:
    """All events in stream order; Event.index = position in the returned list."""
    return parse_lines_counted(lines)[0]
