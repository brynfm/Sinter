"""Benchmark numbers of one practice conversation, and before/after comparison of benchmark files.

`python rehearsal/measure.py --before <benchmark.json> ... --after <benchmark.json> ...` prints a markdown table;
several files a side -> median. Stdlib only."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Sequence

from converse import Conversation
from guard import LOG_DECISION, LOG_DENY
from guard_log import GuardLine

BENCHMARK_NAME = 'benchmark.json'
PHASES = ('install', 'feature')
TOKEN_KEYS = {'input': 'inputTokens', 'output': 'outputTokens', 'cache_read': 'cacheReadInputTokens',
              'cache_write': 'cacheCreationInputTokens'}
CONDITIONS = ('model', 'claude_version', 'plugins')  # must match to compare; skills may be Sinter's own change
ROWS = ('seconds', 'person_replies', 'tool_calls', 'tool_errors', 'guard_denials', 'tokens_input', 'tokens_output',
        'tokens_cache_read', 'tokens_cache_write')


def token_totals(kept_lines: Sequence[str]) -> dict[str, int | None]:
    """All models summed, from the last result line: `modelUsage` adds up over a session's turns (checked on Claude
    Code 2.1.348; `usage` is one turn's). None = no such line."""
    usage = None
    for line in kept_lines:
        try:
            raw = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(raw, dict) and raw.get('type') == 'result' and isinstance(raw.get('modelUsage'), dict):
            usage = raw['modelUsage']
    if usage is None:
        return {f'tokens_{name}': None for name in TOKEN_KEYS}
    models = [model for model in usage.values() if isinstance(model, dict)]
    return {f'tokens_{name}': sum(int(model.get(key) or 0) for model in models) for name, key in TOKEN_KEYS.items()}


def conditions(kept_lines: Sequence[str]) -> dict:
    """What the session ran with, from its init line; None/[] when absent."""
    for line in kept_lines:
        try:
            raw = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(raw, dict) and raw.get('type') == 'system' and raw.get('subtype') == 'init':
            plugins = [item.get('name') if isinstance(item, dict) else item for item in raw.get('plugins') or []]
            return {'model': raw.get('model'), 'claude_version': raw.get('claude_code_version'),
                    'plugins': sorted(map(str, plugins)), 'skills': sorted(map(str, raw.get('skills') or []))}
    return {'model': None, 'claude_version': None, 'plugins': [], 'skills': []}


def measure(talk: Conversation, guard_lines: Sequence[GuardLine], seconds: float) -> dict:
    """One phase's numbers. tool_errors holds guard denials too (a denied call returns an error).
    stopped_for set -> the run was cut short: its tokens miss the last turn."""
    return {'seconds': round(seconds, 1), 'person_replies': len(talk.persona_turns),
            'tool_calls': sum(event.kind == 'tool_use' for event in talk.events),
            'tool_errors': sum(event.kind == 'tool_result' and event.is_error for event in talk.events),
            'guard_denials': sum(line.phase == LOG_DECISION and line.decision == LOG_DENY for line in guard_lines),
            **token_totals(talk.kept_lines), **conditions(talk.kept_lines), 'stopped_for': talk.stopped_for}


def _counted(runs: Sequence[dict], phase: str) -> list[dict]:
    """Runs whose numbers compare: not cut short; a feature that works (giving up early looks cheap)."""
    found = [run[phase] for run in runs if run.get(phase)]
    return [item for item in found if not item.get('stopped_for') and (phase == 'install' or item.get('works') is True)]


def _unlike(runs: Sequence[dict]) -> list[str]:
    out = []
    for phase in PHASES:
        for name in CONDITIONS:
            values = {json.dumps(run[phase].get(name)) for run in runs if run.get(phase)}
            if len(values) > 1:
                out.append(f'NOT COMPARABLE: {phase} runs differ in {name}: {", ".join(sorted(values))}.')
    return out


def _median(items: Sequence[dict], row: str) -> float | None:
    known = [item[row] for item in items if item.get(row) is not None]
    return statistics.median(known) if known else None


def _shown(value: float | None) -> str:
    return 'none' if value is None else f'{value:,.10g}'


def compare(before: Sequence[dict], after: Sequence[dict]) -> str:
    lines = [*_unlike([*before, *after]), f'Runs: {len(before)} before, {len(after)} after (medians).', '',
             '| Phase | Measure | Before | After | Change |', '|---|---|---|---|---|']
    counts = []
    for phase in PHASES:
        olds, news = _counted(before, phase), _counted(after, phase)
        counts.append(f'{phase} {len(olds)} before, {len(news)} after')
        for row in ROWS:
            old, new = _median(olds, row), _median(news, row)
            change = f'{(new - old) / old:+.0%}' if old and new is not None else '-'
            lines.append(f'| {phase} | {row} | {_shown(old)} | {_shown(new)} | {change} |')
    lines.append(f'\nCounted (whole runs; feature only where it worked): {"; ".join(counts)}.')
    for name, runs in (('before', before), ('after', after)):
        works = sum((run.get('feature') or {}).get('works') is True for run in runs)
        lines.append(f'\nFeature worked, {name}: {works} of {len(runs)}.')
    return '\n'.join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Compare benchmark runs.')
    parser.add_argument('--before', type=Path, nargs='+', required=True)
    parser.add_argument('--after', type=Path, nargs='+', required=True)
    args = parser.parse_args(argv)
    before, after = ([json.loads(path.read_text(encoding='utf-8')) for path in paths]
                     for paths in (args.before, args.after))
    print(compare(before, after))
    return 0


if __name__ == '__main__':
    sys.exit(main())
