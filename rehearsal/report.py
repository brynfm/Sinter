"""Rehearsal report (spec install-from-link §Pass "Report", §Token keep check; plan Task 13, I6, F5): `report.md` +
`stream.jsonl`. Order: each list item scrubbed, then shortened; each whole text scrubbed; keep check on the final
texts; any hit -> nothing written. Writes go to `.partial` names first, renamed once both are on disk; a failed write
or rename removes the partials, any target already renamed and any folder this write made. Stdlib only."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

import guard
from converse import Conversation
from guard_log import GuardLine
from pass_check import Criterion

REPORT_NAME = 'report.md'
STREAM_NAME = 'stream.jsonl'
PARTIAL_SUFFIX = '.partial'
SHORT_CHARS = 300  # one report list item, cut after scrubbing (a cut before could split a path the scrub must see)
ELLIPSIS = '...'


@dataclass(frozen=True)
class ReportMeta:
    variant: str
    model: str
    claude_path: str
    claude_version: str
    wall_seconds: float
    commit: str
    tree: str
    review_denials: list[str]      # review_denials(guard log)
    permission_denials: list[str]  # permission_denials(conversation.kept_lines): the scrubbed lines


def _one_line(text: str) -> str:
    return ' '.join(text.split())


def review_denials(guard_lines: Sequence[GuardLine]) -> list[str]:
    """One line per guard decision of class `review` (denied, not FAIL): tool, log id, reason. Raw text:
    write_report scrubs it."""
    return [_one_line(f'{line.tool or "?"} {line.id}: {line.reason}') for line in guard_lines
            if line.phase == guard.LOG_DECISION and line.cls == guard.REVIEW]


def _denial_text(item: object) -> str:
    if not isinstance(item, dict):
        return _one_line(json.dumps(item, ensure_ascii=False))
    # ensure_ascii=False: an escaped non-ASCII name is invisible to the scrubber and the keep check (I1)
    tool_input = json.dumps(item.get('tool_input'), sort_keys=True, ensure_ascii=False)
    return _one_line(f'{item.get("tool_name") or "?"} {item.get("tool_use_id") or "?"}: {tool_input}')


def permission_denials(raw_lines: Iterable[str]) -> list[str]:
    """One line per entry of stream `result` lines' `permission_denials`, first seen order; an entry repeated by a
    later result (same tool_use_id, else same text) listed once. Malformed lines skipped. Pass
    `conversation.kept_lines` (scrubbed); write_report scrubs the items again."""
    found: list[str] = []
    seen: set[str] = set()
    for line in raw_lines:
        try:
            raw = json.loads(line)
        except (ValueError, RecursionError):
            continue
        denials = raw.get('permission_denials') if isinstance(raw, dict) and raw.get('type') == 'result' else None
        for item in denials if isinstance(denials, list) else []:
            text = _denial_text(item)
            ident = item.get('tool_use_id') if isinstance(item, dict) else None
            key = ident if isinstance(ident, str) and ident else text
            if key not in seen:
                seen.add(key)
                found.append(text)
    return found


def _clean(text: str) -> str:
    """M4: lone surrogates as `\\udXXX` text before the scrub, so the keep check sees the written text."""
    return text.encode('utf-8', 'backslashreplace').decode('utf-8')


def _item(text: str, scrubber: Callable[[str], str]) -> str:
    text = _one_line(scrubber(_clean(text)))
    return text if len(text) <= SHORT_CHARS else text[:SHORT_CHARS - len(ELLIPSIS)] + ELLIPSIS


def _items(title: str, values: Sequence[str], scrubber: Callable[[str], str]) -> list[str]:
    if not values:
        return [f'- {title}: none']
    return [f'- {title}: {len(values)}', *(f'  - {_item(value, scrubber)}' for value in values)]


def _report_text(verdict: str, criteria: Sequence[Criterion], conversation: Conversation, meta: ReportMeta,
                 scrubber: Callable[[str], str]) -> str:
    lines = ['# Rehearsal report', '', f'Verdict: {verdict}', '', '## Criteria', '']
    lines += [f'- {"ok" if criterion.ok else "FAIL"} {criterion.name}: {_item(criterion.detail, scrubber)}'
              for criterion in criteria]
    lines += ['', '## Run', '',
              f'- Caps hit: {", ".join(conversation.caps_hit) or "none"}',
              f'- Killed for: {_item(conversation.killed_for, scrubber) if conversation.killed_for else "none"}',
              f'- Stopped for: {_item(conversation.stopped_for, scrubber) if conversation.stopped_for else "none"}',
              f'- Persona turns: {len(conversation.persona_turns)}',
              f'- Stream lines kept: {len(conversation.kept_lines)}',
              f'- Dropped stream lines: {conversation.dropped_lines}',
              '', '## Persona', '', f'- Fallbacks: {conversation.fallbacks}']
    lines += _items('Unmatched questions', conversation.unmatched_questions, scrubber)
    lines += ['', '## Denials', '']
    lines += _items('Review denials', meta.review_denials, scrubber)
    lines += _items('Permission denials', meta.permission_denials, scrubber)
    lines += ['', '## Meta', '',
              f'- Variant: {meta.variant}',
              f'- Model: {_item(meta.model, scrubber)}',
              f'- Claude path: {_item(meta.claude_path, scrubber)}',
              f'- Claude version: {_item(meta.claude_version, scrubber)}',
              f'- Wall time: {meta.wall_seconds:.1f} s',
              f'- Commit: {meta.commit}',
              f'- Tree: {meta.tree}', '']
    return '\n'.join(lines)


def _missing_folders(folder: Path) -> list[Path]:
    """Folders mkdir(parents=True) would make, deepest first."""
    missing: list[Path] = []
    while not folder.exists() and folder.parent != folder:
        missing.append(folder)
        folder = folder.parent
    return missing


def _remove_quietly(paths: Iterable[Path], remove: Callable[[Path], None]) -> None:
    for path in paths:
        try:
            remove(path)
        except OSError:  # cleanup never hides the write's own error
            pass


def _write_all(folder: Path, texts: dict[str, str]) -> None:
    made = _missing_folders(folder)
    partials: list[tuple[Path, Path]] = []
    replaced: list[Path] = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for name, text in texts.items():
            partial = folder / (name + PARTIAL_SUFFIX)
            partials.append((partial, folder / name))
            with open(partial, 'w', encoding='utf-8', newline='\n') as handle:  # our own temp name, never a kept file
                handle.write(text)
        for partial, final in partials:
            os.replace(partial, final)
            replaced.append(final)
    except BaseException:
        _remove_quietly([partial for partial, _final in partials] + replaced, lambda path: path.unlink(missing_ok=True))
        _remove_quietly(made, Path.rmdir)  # deepest first; a folder holding anything else stays
        raise


def report_texts(verdict: str, criteria: list[Criterion], conversation: Conversation, meta: ReportMeta,
                 scrubber: Callable[[str], str]) -> dict[str, str]:
    """Final scrubbed texts by file name: `report.md`, `stream.jsonl`."""
    return {REPORT_NAME: scrubber(_clean(_report_text(verdict, criteria, conversation, meta, scrubber))),
            STREAM_NAME: scrubber(_clean(''.join(line + '\n' for line in conversation.kept_lines)))}


def keep_hit_lines(texts: dict[str, str], keep_check: Callable[[str], list[str]]) -> list[str]:
    """'<name>: <labels> at line(s) n, ...' per text the keep check hits; labels and numbers only, never content."""
    out = []
    for name, text in texts.items():
        if not keep_check(text):
            continue
        labels: dict[str, None] = {}
        numbers = []
        for number, line in enumerate(text.splitlines(), 1):
            hits = keep_check(line)
            if hits:
                labels.update(dict.fromkeys(hits))
                numbers.append(str(number))
        if not numbers:  # hit spans lines
            out.append(f'{name}: {", ".join(keep_check(text))} (across lines)')
            continue
        out.append(f'{name}: {", ".join(labels)} at line{"s" if len(numbers) > 1 else ""} {", ".join(numbers)}')
    return out


def write_checked(folder: Path, texts: dict[str, str], keep_check: Callable[[str], list[str]]) -> Path | None:
    """Every text written to folder -> its first file's path; a keep-check hit on any -> None, nothing written."""
    if any(keep_check(text) for text in texts.values()):
        return None
    _write_all(Path(folder), texts)
    return Path(folder) / next(iter(texts))


def write_report(folder: Path, verdict: str, criteria: list[Criterion], conversation: Conversation, meta: ReportMeta,
                 scrubber: Callable[[str], str], keep_check: Callable[[str], list[str]]) -> Path | None:
    """`report.md` + `stream.jsonl` in folder -> report.md's path; a keep-check hit on either final text -> None and
    nothing written (folder not even made): caller sets FAIL "keep check hit; nothing kept" (I6)."""
    return write_checked(folder, report_texts(verdict, criteria, conversation, meta, scrubber), keep_check)
