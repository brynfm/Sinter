"""Probe evidence (fix pass 4a4, I3): a not-ok guard probe keeps `probe.md` (verdict lines), `probe-stream.jsonl`
(kept_lines) and `probe-guard.jsonl` (<G>/log-probe.jsonl, when present) under report_parent/probe-<stamp>/. Same
scrub + keep check as write_report; keep hit -> nothing written, labels and line numbers printed. Raw events never
written. Stdlib only."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from probe import ProbeOutcome
from report import _clean, _items, keep_hit_lines, write_checked

PROBE_NAME, STREAM_NAME, GUARD_NAME = 'probe.md', 'probe-stream.jsonl', 'probe-guard.jsonl'
EVIDENCE_LINE = 'probe evidence: '


def probe_texts(outcome: ProbeOutcome, guard_log: Path, scrubber: Callable[[str], str]) -> dict[str, str]:
    """Final scrubbed texts by file name; guard log only when the file exists now."""
    result = outcome.result
    lines = ['# Guard probe: not ok', '',
             *_items('cannot_run', result.cannot_run, scrubber), *_items('fail', result.fail, scrubber),
             *_items('notes', result.notes, scrubber), *_items('survivors', outcome.survivors, scrubber),
             *_items('kept', [str(path) for path in outcome.kept], scrubber)]
    texts = {PROBE_NAME: scrubber(_clean('\n'.join(lines) + '\n')),
             STREAM_NAME: scrubber(_clean(''.join(line + '\n' for line in outcome.kept_lines)))}
    try:
        raw = Path(guard_log).read_text(encoding='utf-8', errors='backslashreplace')
    except FileNotFoundError:
        return texts
    texts[GUARD_NAME] = scrubber(_clean(raw))
    return texts


def keep_probe_evidence(folder: Path, outcome: ProbeOutcome, guard_log: Path, scrubber: Callable[[str], str],
                        keep_check: Callable[[str], list[str]]) -> Path | None:
    """Write the texts to folder -> folder; keep hit or any error -> None. Prints one evidence line (stdout) and,
    on a keep hit, 'keep check: <file>: <labels> at lines ...' per hit file; never content. Never raises."""
    texts: dict[str, str] = {}
    try:
        texts = probe_texts(outcome, guard_log, scrubber)
        written = write_checked(Path(folder), texts, keep_check)
    except Exception as error:  # evidence is best effort: the probe's CANNOT RUN must still reach the user
        print(f'{EVIDENCE_LINE}none (write failed: {type(error).__name__})')
        return None
    if written is not None:
        print(f'{EVIDENCE_LINE}{folder}')
        return Path(folder)
    print(f'{EVIDENCE_LINE}none (keep check hit)')
    try:
        hit_lines = keep_hit_lines(texts, keep_check)
    except Exception as error:
        hit_lines = [f'lines unknown: {type(error).__name__}']
    for line in hit_lines:  # labels and line numbers only
        print(f'keep check: {line}')
    return None
