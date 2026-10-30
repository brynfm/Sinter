"""Synthetic transcript lines for the token view's tests (j743), shared by its tasks: each builder returns JSON lines,
each ending in a newline, in the shapes Claude Code writes (measured 2026-10-29)."""
import base64
import json
import struct
from datetime import datetime, timedelta, timezone

CWD = '/work/demo'  # project `demo`
MODEL = 'claude-opus-5-5'
BASE = datetime(2026, 10, 28, 10, 0, tzinfo=timezone.utc)  # 10:00 UTC: the same local day from UTC-10 to UTC+13


def at(minutes=0.0, days=0):
    """An ISO timestamp `minutes` (and `days`) after BASE, written as Claude Code writes them."""
    moment = BASE + timedelta(days=days, minutes=minutes)
    return moment.strftime('%Y-%m-%dT%H:%M:%S.') + '%03dZ' % (moment.microsecond // 1000)


def _line(entry):
    return json.dumps(entry) + '\n'


def _base(kind, ts):
    entry = {'type': kind, 'cwd': CWD, 'sessionId': 'session-1'}
    if ts is not None:
        entry['timestamp'] = ts
    return entry


def png(width, height):
    """Base64 of a PNG's signature and IHDR: enough for the reader's dimensions."""
    header = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' + struct.pack('>II', width, height) + b'\x08\x06\x00\x00\x00'
    return base64.b64encode(header + b'\x00' * 40).decode('ascii')


def image(width, height):
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': png(width, height)}}


def response(id, ts, uncached, write, read, outputs, model=MODEL, effort='xhigh', ttl='5m', text='', tool_uses=()):
    """One API call: an assistant entry per output, input fields the same on each. Content parts one per entry, as
    Claude Code writes them (the last entry takes any left); entries beyond the parts carry a redacted thinking part.
    tool_uses: (tool_use id, name, input dict). effort '' or None: no `effort` key."""
    parts = ([{'type': 'text', 'text': text}] if text else []) + [
        {'type': 'tool_use', 'id': use_id, 'name': name, 'input': arguments} for use_id, name, arguments in tool_uses]
    lines = []
    for index, output in enumerate(outputs):
        if index == len(outputs) - 1:
            content = parts[index:]
        else:
            content = parts[index:index + 1]
        if not content:
            content = [{'type': 'thinking', 'thinking': '', 'signature': 'sig'}]
        usage = {'input_tokens': uncached, 'cache_creation_input_tokens': write, 'cache_read_input_tokens': read,
                 'output_tokens': output,
                 'cache_creation': {'ephemeral_5m_input_tokens': write if ttl == '5m' else 0,
                                    'ephemeral_1h_input_tokens': write if ttl == '1h' else 0}}
        entry = _base('assistant', ts)
        entry['message'] = {'model': model, 'id': id, 'type': 'message', 'role': 'assistant', 'content': content,
                            'usage': usage}
        if effort:
            entry['effort'] = effort
        lines.append(_line(entry))
    return ''.join(lines)


def tool_result(tool_use_id, text, ts, images=()):
    """A tool's result; images: (width, height) PNGs after the text, as a content list."""
    entry = _base('user', ts)
    content = text if not images else [{'type': 'text', 'text': text}] + [image(w, h) for w, h in images]
    entry['message'] = {'role': 'user', 'content': [{'tool_use_id': tool_use_id, 'type': 'tool_result',
                                                     'content': content}]}
    return _line(entry)


def user_text(text, ts):
    entry = _base('user', ts)
    entry['message'] = {'role': 'user', 'content': text}
    return _line(entry)


def attachment(type, ts, rendered=None, **fields):
    """rendered: the texts sent for it (the entry's `rendered` parts), when the transcript records them."""
    entry = _base('attachment', ts)
    entry['attachment'] = {'type': type, **fields}
    if rendered is not None:
        entry['rendered'] = [{'content': text} for text in rendered]
    return _line(entry)


def compact(ts, pre, post, summary='s' * 3000, preserved=None):
    """A compaction: the compact_boundary system entry, then the summary the next call starts from.
    preserved: (head uuid, tail uuid) of the messages kept verbatim across it."""
    boundary = _base('system', ts)
    metadata = {'trigger': 'auto', 'preTokens': pre, 'postTokens': post}
    if preserved:
        metadata['preservedSegment'] = {'headUuid': preserved[0], 'anchorUuid': preserved[1],
                                        'tailUuid': preserved[1]}
    boundary.update({'subtype': 'compact_boundary', 'content': 'Conversation compacted', 'level': 'info',
                     'compactMetadata': metadata})
    summary_entry = _base('user', ts)
    summary_entry.update({'message': {'role': 'user', 'content': summary}, 'isVisibleInTranscriptOnly': True,
                          'isCompactSummary': True})
    return _line(boundary) + _line(summary_entry)


def raw(entry):
    return _line(entry)


def with_uuids(text, prefix='u'):
    """Give every line a `uuid` (`u1`, `u2`, ...), as Claude Code does for sent entries."""
    lines = []
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        entry = json.loads(line)
        entry['uuid'] = '%s%d' % (prefix, number)
        lines.append(_line(entry))
    return ''.join(lines)
