"""The run record (machine-local, never committed): runs.jsonl lines, status.json built from them, the passed
record a run may reuse, and the text `status` and `run` print about them. testing.py re-exports every name it or its
tests use (`testing.X` keeps working). Imports nothing from testing.py at run time: a leaf module."""
from __future__ import annotations

import contextlib
import json
import math
import os
import re
import statistics
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Iterator, Mapping, Sequence

import testing_day
import testing_peak_reset
import testing_sandbox
from testing_due import due_line
from testing_fold import (RUNS_FILE, TRIM_DAYS, WRITE_LOCK, WRITE_WAIT_SECONDS, append_chunks, is_marked, marked,
                          one_at_a_time, parsed, tree_lines)
from testing_slots import OVERLAP_FACTOR

if TYPE_CHECKING:
    from testing import Config

# --- record ---------------------------------------------------------------------------------------------------------
# Machine-local, never committed: runs.jsonl (a line per executed target, per executed full tier, per routine check),
# status.json rebuilt from it, logs/<name>-<pid>-<epoch ms>.log, junit/<name>-<pid>-<epoch ms>.xml.

STATUS_FILE = 'status.json'
BEHIND_RUNS = 'behind-runs'  # testing_behind.RUNS_FOLDER: behind's record folder in the project's
WINDOW_DAYS = 30                   # FELL BACK counts forced full runs this far back; CHECK DUE after this long
# past TRIM_DAYS too: what a test caught shields it for good (testing_worth.py), an answer stands (testing_where.py)
KEPT_KINDS = ('caught', 'judged', 'speed-answer')
DUE_MINUTES = 2000                 # CHECK DUE after this many test minutes too: a busy project judges every few days
SLOWER_RATIO = 1.5                 # SLOWER: > 1.5 x the median of the last 10 earlier passed runs, at least 5
SLOWER_HISTORY = 10
SLOWER_MINIMUM = 5
SLOWER_FLOOR_SECONDS = 5.0         # and at least this past it: a small target's ratio is the machine's noise
PROCESS_RATIO, PROCESS_EXTRA = 1.5, 50  # MORE PROCESSES: past the ratio and this many above the median
LOAD_CPU_PERCENT = 60              # a run started at this machine CPU or more: its time says nothing of the tests
CLOCK_SKEW = timedelta(minutes=5)  # a record further ahead than this (the clock went back) is never reused
FLAG_ACTION = '-> testing role, check mode'
PI_RUN = re.compile(r'j[1-9][0-9]*-[1-9][0-9]*')  # sessions_pi_state.RUN; `who.pi` is worker-set: shown only if it fits


def parse_time(value: Any) -> datetime | None:
    """An ISO stamp as an aware datetime (naive = UTC); None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))  # Python 3.10 cannot read `Z`
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def stamp(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def now_utc() -> datetime:
    # SINTER_TESTS_NOW exists for tests only: an ISO stamp used instead of the clock (record times, ages, flags).
    injected = parse_time(os.environ.get('SINTER_TESTS_NOW'))
    return injected if injected is not None else datetime.now(timezone.utc)


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:  # a whole number no float holds
        return None
    return number if math.isfinite(number) else None


BEHIND_ENV = 'SINTER_BEHIND'  # set by `testing.py behind` for the runs it starts
SHARED_ENV = 'SINTER_TESTS_REUSE_FROM'  # set by `behind`: the main record folder, whose passes its runs may reuse


def _who() -> dict[str, str | None]:
    """The record's `who`; a Pi worker's test command (SINTER_PI_RUN set) adds `pi`: its run id; a behind pass's
    run adds `behind`."""
    who = {'session': os.environ.get('CLAUDE_CODE_SESSION_ID') or None, 'pid': os.environ.get('CLAUDE_PID') or None}
    run = os.environ.get('SINTER_PI_RUN')
    if run:
        who['pi'] = run
    if os.environ.get(BEHIND_ENV):
        who['behind'] = '1'
    return who


def with_shared(records: list[dict[str, Any]], env: Mapping[str, str]) -> list[dict[str, Any]]:
    """`behind` records in a folder of its own: with SHARED_ENV set, the main folder's run lines join them (by time,
    never written back), so a target a job run passed on the same content id, command and config is REUSED, not rerun. A
    peak reset counts by the main file's own order, so it is applied before the join."""
    base = env.get(SHARED_ENV)
    if not base:
        return records
    main = testing_peak_reset.counting(read_records(Path(base)))
    joined = [dict(line) for line in main if line.get('kind') == 'run'] + records
    return sorted(joined, key=lambda line: str(line.get('time') or ''))


def read_records(folder: Path) -> list[dict[str, Any]]:
    """The lines that can prove something, in file order: never one a run inside Codex's sandbox wrote (MARK), which its
    chat could forge. What reads the record reads it here; all_records' and joined's few callers are a test's list."""
    return [line for line in all_records(folder) if not is_marked(line)]


def all_records(folder: Path) -> list[dict[str, Any]]:
    """runs.jsonl's objects in file order, marked ones too. Torn lines (Windows O_APPEND seeks then writes: two writers
    can tear one), non-JSON lines and non-objects are skipped."""
    try:
        data = (Path(folder) / RUNS_FILE).read_bytes()
    except OSError:
        return []
    return [line for row in data.split(b'\n') if (line := parsed(row)) is not None]


def joined(folder: Path, tree: Path) -> list[dict[str, Any]]:
    """all_records and the tree's own lines, by time: no proof. The tree's come last on a tie: whole, where fold kept
    a part."""
    def time_of(line: Mapping[str, Any]) -> str:  # never str() of what a chat wrote: nested deep, it raises
        return value if isinstance(value := line.get('time'), str) else ''

    return sorted([*all_records(folder), *tree_lines(tree)], key=time_of)


@contextlib.contextmanager
def writing(folder: Path) -> Iterator[bool]:
    """One writer of a record file at a time: on Windows an append seeks, then writes, so two at once lose a line. Never
    keeps a line back: a lock that cannot be had in WRITE_WAIT_SECONDS is done without. False then: what replaces the
    file waits for another time."""
    with one_at_a_time(Path(folder) / WRITE_LOCK, WRITE_WAIT_SECONDS) as mine:
        yield mine is True


def _append_lines(folder: Path, lines: Sequence[Mapping[str, Any]]) -> bool:
    """One os.write per line on an O_APPEND handle; False when the record cannot be written. The one writer of run
    records: from a Codex chat every line is marked, wherever it goes."""
    lines = [marked(line) for line in lines] if testing_sandbox.inside(os.environ) else lines
    try:
        Path(folder).mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    with writing(folder):
        return append_chunks(folder, [json.dumps(line).encode('ascii') + b'\n' for line in lines])


def _replace_file(path: Path, data: bytes) -> bool:
    """Temp file beside path, then os.replace; False on OSError (on Windows a reader holding the file blocks it)."""
    temp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        temp.unlink(missing_ok=True)
        with open(temp, 'xb') as handle:  # its name can be guessed: a link waiting there is not followed
            handle.write(data)
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink()
        except OSError:
            pass
        return False
    return True


def _by_time(records: Sequence[Mapping[str, Any]]) -> list[tuple[datetime, Mapping[str, Any]]]:
    timed = [(moment, record) for record in records if (moment := parse_time(record.get('time'))) is not None]
    timed.sort(key=lambda item: item[0])  # stable: file order breaks ties
    return timed


def _slower_at(passed: Sequence[tuple[datetime, Mapping[str, Any]]], index: int) -> tuple[float, float] | None:
    """(seconds, median) when passed[index] was SLOWER: its test seconds (JUnit sum, else wall) > 1.5 x the median
    of the last 10 earlier passed runs measured the same way, at least 5 of them; a beside line against beside lines
    only, a plain one against plain ones."""
    run = passed[index][1]
    key = 'test_seconds' if _number(run.get('test_seconds')) is not None else 'seconds'
    value = _number(run.get(key))
    earlier: list[float] = []
    for back in range(index - 1, -1, -1):  # newest first, stop at 10: a long record stays cheap
        if _beside(passed[back][1]) is _beside(run) and (seconds := _number(passed[back][1].get(key))) is not None:
            earlier.append(seconds)
            if len(earlier) == SLOWER_HISTORY:
                break
    if value is None or len(earlier) < SLOWER_MINIMUM:
        return None
    median = statistics.median(earlier)
    return (value, median) if value > SLOWER_RATIO * median and value - median >= SLOWER_FLOOR_SECONDS else None


def _recovered(passed: Sequence[tuple[datetime, Mapping[str, Any]]], index: int, median: float) -> bool:
    """passed[index] (the last calm run) was SLOWER, but the newest passed run, loaded so never judged, is back within
    SLOWER_RATIO x that median (same measure): a target run only on a busy machine would keep the flag for ever."""
    moment, run = passed[index]
    newest_moment, newest = passed[-1]
    key = 'test_seconds' if _number(run.get('test_seconds')) is not None else 'seconds'
    value = _number(newest.get(key))
    return (newest_moment > moment and _beside(newest) is _beside(run) and value is not None
            and value <= SLOWER_RATIO * median)  # a beside line is measured against beside lines only


def _files_text(last: Mapping[str, Any]) -> str:
    """A narrowed last run says so: its PASS covers those test files, not the whole target."""
    return f'{last["files"]} test files only, ' if isinstance(last.get('files'), int) else ''


def _line_facts(record: Mapping[str, Any]) -> dict[str, Any]:
    """head, exit and who of a run line, for status.json: the rule quotes record lines by who. sizeFlags (the run's
    touched files past a line limit), shapeFlags and shapeExempt (code shape) and reason (`all skipped`: nothing
    proven) only when the line has them: a reviewer reads them here."""
    head, code, who, sizes = record.get('head'), record.get('exit'), record.get('who'), record.get('sizeFlags')
    reason, files = record.get('reason'), record.get('files')
    return {**({'files': len(files)} if isinstance(files, list) else {}),  # a narrowed run: these test files only
            'head': head if isinstance(head, str) else None,
            'exit': code if isinstance(code, int) and not isinstance(code, bool) else None,
            'who': {key: value if isinstance(value, str) else None for key, value in who.items()}
            if isinstance(who, dict) else None,
            **({'sizeFlags': [flag for flag in sizes if isinstance(flag, dict)]} if isinstance(sizes, list) else {}),
            **{key: [flag for flag in record[key] if isinstance(flag, dict)]
               for key in ('shapeFlags', 'shapeExempt') if isinstance(record.get(key), list)},
            **({'reason': reason} if isinstance(reason, str) else {})}


def _full_by_head(full_runs: Sequence[tuple[datetime, Mapping[str, Any]]]) -> dict[str, Any]:
    """Each head's last full line (time order): push-main and install ask it whether their sha passed the full tier.
    full_id None: the content changed while the tests ran (or had no id), so the line proves no head. covered: the
    targets its covers_ids proves (all-skipped ones are left out of it); 0 proves nothing. committed_tree: the tested
    content was the head's committed tree (absent: false). A clean pass already proved its head: a later line off a
    clean tree replaces it only when it failed on the pass's content or on unknown content (full_id None)."""
    by_head: dict[str, Any] = {}
    for moment, record in full_runs:
        facts, fid, covers = _line_facts(record), record.get('full_id'), record.get('covers_ids')
        if facts['head'] is None:
            continue
        entry = {'time': stamp(moment), 'passed': record.get('passed') is True, 'exit': facts['exit'],
                 'full_id': fid if isinstance(fid, str) else None,
                 'covered': len(covers) if isinstance(covers, dict) else 0,
                 'committed_tree': record.get('committed_tree') is True,
                 **({'reason': facts['reason']} if 'reason' in facts else {})}
        kept = by_head.get(facts['head'])
        if kept is not None and kept['passed'] and kept['committed_tree'] and not entry['committed_tree'] \
                and (entry['passed'] or entry['full_id'] not in (None, kept['full_id'])):
            continue
        by_head[facts['head']] = entry
    return by_head


def proven_heads(records: Sequence[Mapping[str, Any]]) -> frozenset[str]:
    """Heads whose full_by_head entry is already a covering pass on their committed tree: a whole-tier reuse there
    has nothing to add."""
    full_runs = [(moment, record) for moment, record in _by_time(records) if record.get('kind') == 'run'
                 and record.get('target') == 'full' and _number(record.get('seconds')) is not None]
    return frozenset(head for head, entry in _full_by_head(full_runs).items() if entry['passed']
                     and entry['committed_tree'] and entry['covered'] > 0 and entry.get('reason') != 'all skipped')


def entry_id(mode: str, blob: str) -> str:
    """A listed file's part of a content id: its blob, and its mode where that is not the plain one (an executable bit,
    a link), so a changed mode is changed content; bare for 100644, the id most files always had."""
    return blob if mode == '100644' else f'{blob}:{mode}'


def committed_tree(git: Callable[..., str | None], root: Path, tested_id: str | None,
                   hidden: Callable[[Path], Mapping[str, bool] | None],
                   content_id: Callable[[Mapping[str, str]], str],
                   needed: Callable[[str], bool] = lambda path: True) -> tuple[str | None, bool]:
    """HEAD now, and whether the run tested its committed tree (a full line's committed_tree; tested_id None: no full
    line, nothing read). True when the tested full id equals the id of HEAD's tree alone, so no counted path differed
    (a tracked edit or deletion, an untracked file the id counts; ignored and no_tests-only paths are not in the id),
    and no file the id takes from HEAD is missing from the disk: a skip-worktree path absent (sparse checkout) or a
    submodule with no checkout (asked of the `needed` paths alone, a submodule as `path/`). Unknown: False."""
    found = git(root, 'rev-parse', '-q', '--verify', 'HEAD^{commit}')
    text = found.rstrip('\r\n') if found is not None else ''
    head = text if text and '\n' not in text else None
    if head is None or not isinstance(tested_id, str):
        return head, False
    listing, skipped = git(root, 'ls-tree', '-r', '-z', '--full-tree', head), hidden(root)
    if listing is None or skipped is None \
            or any(skip and needed(path) and not os.path.lexists(os.path.join(root, path))
                   for path, skip in skipped.items()):
        return head, False
    tree: dict[str, str] = {}
    for meta, _, path in (item.partition('\t') for item in listing.split('\0') if item):
        mode, kind, object_id = meta.split(' ', 2)
        if kind == 'commit' and needed(f'{path}/') and not os.path.lexists(os.path.join(root, path, '.git')):
            return head, False
        tree[path] = entry_id(mode, object_id)
    return head, content_id(tree) == tested_id


def _loaded(record: Mapping[str, Any]) -> bool:
    """The run started on a loaded machine (the probe's reading), ran fewer pytest workers than asked (`workers`), or
    overlapped another heavy run (`overlap` non-empty) or settled for fewer slots than it asked (`settled`):
    OVER BUDGET and SLOWER never judge it, and it is no baseline for another run. No reading: judged as before."""
    cpu = _number(record.get('cpu_percent'))
    overlap = record.get('overlap')
    return ((cpu is not None and cpu >= LOAD_CPU_PERCENT) or isinstance(record.get('workers'), dict)
            or (isinstance(overlap, list) and bool(overlap)) or bool(record.get('settled')))


def _beside(record: Mapping[str, Any]) -> bool:
    """The unit ran beside own units (a lanes run): still judged, against its own kind and a stretched budget."""
    beside = record.get('beside')
    return isinstance(beside, list) and bool(beside)


def _reuse_counts(record: Mapping[str, Any]) -> dict[str, Any]:
    """A full line that reused targets: how many ran, how many were reused, the oldest reused pass's age at that line.
    Without it a mostly reused tier reads as a seconds-long pass of everything."""
    reused, covers = record.get('reused'), record.get('covers_ids')
    if not isinstance(reused, list) or not reused or not isinstance(covers, dict):
        return {}
    at = parse_time(record.get('time'))
    passes = [moment for name in reused if isinstance(name, str)
              and (entry := _cover(record, name)) is not None and (moment := parse_time(entry.get('time'))) is not None]
    covered = set(covers)
    return {'ran': len(covered - set(reused)), 'reused': len(covered & set(reused)),  # no id: not covered
            **({'oldest_hours': round((at - min(passes)).total_seconds() / 3600, 1)} if at and passes else {})}


def _gone_tests(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per job, the tests its `--failed` reruns found renamed or removed, by unit: a vanished test is no pass."""
    last: dict[str, Mapping[str, Any]] = {}
    for record in records:
        if record.get('kind') == 'job-run' and record.get('gone') and isinstance(record.get('job'), str):
            last[record['job']] = record
    return [{'job': job, 'time': r.get('time'), 'head': r.get('head'), 'gone': r['gone']} for job, r in last.items()]


def _minutes_since(runs: Sequence[tuple[datetime, Mapping[str, Any]]], checked: datetime | None,
                   config: Config | None) -> int:
    """Test minutes run since the last check. A full command's line holds the targets beside it; without one, the full
    line only sums its targets' lines."""
    whole = config is not None and bool(config.full.command)
    summed = set(config.beside) if whole else {'full'}
    return round(sum(record['seconds'] for moment, record in runs if (checked is None or moment > checked)
                     and record['target'] not in summed) / 60)


def _status_from(records: Sequence[Mapping[str, Any]], config: Config | None, root: Path,
                 now: datetime) -> dict[str, Any]:
    timed = _by_time(records)
    runs = [(moment, record) for moment, record in timed if record.get('kind') == 'run'
            and isinstance(record.get('target'), str) and _number(record.get('seconds')) is not None]
    checks = [moment for moment, record in timed if record.get('kind') == 'checked']
    checked = checks[-1] if checks else None
    full_runs = [(moment, record) for moment, record in runs if record['target'] == 'full']
    window = now - timedelta(days=WINDOW_DAYS)

    def unseen(moment: datetime) -> bool:  # since the last check, within the window: it raises CHECK DUE
        return moment >= window and (checked is None or moment > checked)

    # OVER BUDGET and SLOWER describe the last run; every spike unseen by a check keeps CHECK DUE raised, named.
    over: list[str] = []
    spikes: list[dict[str, Any]] = []
    raised: list[datetime] = []  # when each raised flag was raised: CHECK DUE when one is after the last check

    def over_budget(name: str, own: Sequence[tuple[datetime, Mapping[str, Any]]], budget: float | None) -> None:
        own = [(moment, record) for moment, record in own if not _loaded(record)]
        if budget is None:
            return

        def limit(record: Mapping[str, Any]) -> float:  # a beside line may take the overlap's stretch
            return round(budget * OVERLAP_FACTOR, 3) if _beside(record) else budget

        for moment, record in own:
            seconds = _number(record['seconds']) or 0.0
            if seconds > limit(record) and unseen(moment):
                spikes.append({'target': name, 'flag': 'over budget', 'time': stamp(moment), 'seconds': seconds,
                               'limit_seconds': limit(record), 'cpu_percent': _number(record.get('cpu_percent'))})
                raised.append(moment)
        if own and (_number(own[-1][1]['seconds']) or 0.0) > limit(own[-1][1]):
            over.append(name)

    executed_full = [(moment, record) for moment, record in full_runs if record.get('whole_reuse') is not True]
    last_full = None  # a whole-tier reuse line ran nothing (0 s): last_full and OVER BUDGET read executed runs only
    if executed_full:
        moment, record = executed_full[-1]
        last_full = {'time': stamp(moment), 'seconds': _number(record['seconds']) or 0.0,
                     'passed': record.get('passed') is True, **_line_facts(record), **_reuse_counts(record)}
    over_budget('full', executed_full, config.full.budget_minutes * 60 if config is not None else None)
    names = [t.name for t in config.targets] if config is not None else \
        sorted({record['target'] for _, record in runs if record['target'] != 'full'})
    targets: dict[str, Any] = {}
    slower: list[str] = []
    over_processes: list[str] = []
    more_processes: list[str] = []
    for name in names:
        every = [(moment, record) for moment, record in runs if record['target'] == name]
        own = [(moment, record) for moment, record in every if not record.get('files')]  # narrowed: part of it,
        passed = [(moment, record) for moment, record in own if record.get('passed') is True]  # never a baseline
        calm = [(moment, record) for moment, record in passed if not _loaded(record)]
        budget = config.target(name).budget_seconds if config is not None else None
        last = None
        if every:
            moment, record = every[-1]
            last = {'time': stamp(moment), 'seconds': _number(record['seconds']) or 0.0,
                    'passed': record.get('passed') is True, **_line_facts(record)}
        over_budget(name, own, budget)
        allowed = config.target(name).budget_processes if config is not None else None
        for index, (moment, record) in enumerate(own):
            last_one = index == len(own) - 1
            count = _number(record.get('processes'))
            if count is None or not (last_one or unseen(moment)):
                continue
            if allowed is not None:
                if count <= allowed:
                    continue
                flag, flagged, bound = 'over processes', over_processes, {'limit_processes': allowed}
            else:
                earlier = [found for _, past in own[:index] if past.get('passed') is True
                           if (found := _number(past.get('processes'))) is not None][-SLOWER_HISTORY:]
                median = statistics.median(earlier) if len(earlier) >= SLOWER_MINIMUM else None
                if record.get('passed') is not True or median is None \
                        or count <= PROCESS_RATIO * median or count - median < PROCESS_EXTRA:
                    continue
                flag, flagged, bound = 'more processes', more_processes, {'median_processes': median}
            if last_one:
                flagged.append(name)
            if unseen(moment):  # judged under load too: a count does not move with it
                spikes.append({'target': name, 'flag': flag, 'time': stamp(moment), 'processes': count, **bound})
                raised.append(moment)
        recent = [_number(record['seconds']) or 0.0 for _, record in passed[-SLOWER_HISTORY:]]
        targets[name] = {'last': last, 'median_seconds': round(statistics.median(recent), 3) if recent else None,
                         'budget_seconds': budget}
        for index, (moment, _) in enumerate(calm):
            last_one = index == len(calm) - 1
            if not (last_one or unseen(moment)):
                continue
            found = _slower_at(calm, index)
            if found is None:
                continue
            if last_one and not _recovered(passed, passed.index(calm[index]), found[1]):
                slower.append(name)
            if unseen(moment):
                spikes.append({'target': name, 'flag': 'slower', 'time': stamp(moment), 'seconds': found[0],
                               'limit_seconds': round(SLOWER_RATIO * found[1], 3), 'median_seconds': found[1],
                               'cpu_percent': _number(calm[index][1].get('cpu_percent'))})
                raised.append(moment)
    spikes.sort(key=lambda spike: spike['time'], reverse=True)  # stable: newest first
    forced = [(moment, [p for p in record['forced_full_by'] if isinstance(p, str)]) for moment, record in full_runs
              if moment >= window and isinstance(record.get('forced_full_by'), list) and record['forced_full_by']]
    counts = Counter(path for _, paths in forced for path in set(paths))
    top = [path for path, _ in sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:3]]
    raised += [moment for moment, _ in forced]
    if checked is None:  # never checked: due 30 days after the first run, or once any flag is raised
        due = bool(raised) or (bool(runs) and now - runs[0][0] > timedelta(days=WINDOW_DAYS))
    else:
        due = now - checked > timedelta(days=WINDOW_DAYS) or any(moment > checked for moment in raised)
    minutes = _minutes_since(runs, checked, config)
    worth = {'check_minutes': minutes} if minutes >= DUE_MINUTES else {}
    return {'version': 1, 'root': Path(os.path.abspath(root)).as_posix(), 'updated': stamp(now),
            'budget_minutes': config.full.budget_minutes if config is not None else None, 'last_full': last_full,
            'full_by_head': _full_by_head(full_runs),
            'gone_tests': _gone_tests(records),
            'checked': stamp(checked) if checked is not None else None, 'targets': targets,
            'flags': {'over_budget': over, 'slower': slower, 'over_processes': over_processes,
                      'more_processes': more_processes, 'fell_back': len(forced), 'fell_back_top': top,
                      'check_due': due or bool(worth), **worth, 'spikes': spikes}}


RUN_FILE_NAME = re.compile(r'.+-\d+-\d+\.(?:log|xml)\Z')  # run_command's <name>-<pid>-<epoch ms>
RUN_FILE_DAYS = 7


def _remove_old_files(folder: Path) -> None:
    """Best effort: the runner's own logs and JUnit files older than 7 days (by the file clock)."""
    cutoff = time.time() - RUN_FILE_DAYS * 86400
    for sub in ('logs', 'junit'):
        try:
            paths = list((folder / sub).iterdir())
        except OSError:
            continue
        for path in paths:
            try:  # one file held by a reader never stops the rest
                if RUN_FILE_NAME.match(path.name) and path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                continue


def rebuild_status(folder: Path, config: Config | None, root: Path, now: datetime) -> dict[str, Any]:
    """status.json from runs.jsonl and the config (root = the main repository root); lines older than 90 days
    trimmed. Written only into an existing record folder; a failed write says "status not rewritten" (the next
    rebuild fixes it; the exit code is unchanged)."""
    folder = Path(folder)
    runs_path = folder / RUNS_FILE
    try:
        size = runs_path.stat().st_size
    except OSError:
        size = -1
    records = all_records(folder)  # the trim keeps marked lines; the status is built without them
    cutoff = now - timedelta(days=TRIM_DAYS)
    kept = [r for r in records if (moment := parse_time(r.get('time'))) is not None
            and (moment >= cutoff or r.get('kind') in KEPT_KINDS)]
    if len(kept) < len(records):
        with writing(folder) as mine:
            try:  # a line appended meanwhile, or one that may be under way: trim at the next rebuild
                unchanged = mine and runs_path.stat().st_size == size
            except OSError:
                unchanged = False
            if unchanged:
                _replace_file(runs_path, b''.join(json.dumps(r).encode('ascii') + b'\n' for r in kept))
        if not mine:
            print(f'lines older than {TRIM_DAYS} days stay for now (the record is locked)', file=sys.stderr)
    _remove_old_files(folder)
    kept = [line for line in kept if not is_marked(line)]
    status = _status_from(kept, config, root, now)
    behind_folder = folder / BEHIND_RUNS / folder.name  # behind's own run lines count toward the day's machine time
    budget = config.day_budget if config else None
    today = testing_day.today(budget, [*kept, *read_records(behind_folder)] if budget else kept, now)
    if today is not None:
        status['today'] = today
        status['flags']['over_day'] = today['over']
    if folder.is_dir() and not _replace_file(folder / STATUS_FILE, (json.dumps(status, indent=2) + '\n').encode()):
        print('status not rewritten (status.json is held; the next run rewrites it)', file=sys.stderr)
    return status


# --- reuse: the passed record a run may stand on ---------------------------------------------------------------------

def _young_passes(config: Config, records: Sequence[Mapping[str, Any]], now: datetime) -> list[Mapping[str, Any]]:
    """Passed run lines younger than reuse_max_age_hours, latest first. An all-skipped pass (an optional tool missing)
    proves nothing: never reused, so the tool, once installed, runs."""
    limit = timedelta(hours=config.reuse_max_age_hours)
    return [r for r in reversed(records) if r.get('kind') == 'run' and r.get('passed') is True
            and r.get('reason') != 'all skipped'
            and (moment := parse_time(r.get('time'))) is not None and -CLOCK_SKEW <= now - moment < limit]


def _cover(record: Mapping[str, Any], name: str) -> Mapping[str, Any] | None:
    covers = record.get('covers_ids')
    entry = covers.get(name) if isinstance(covers, dict) else None
    return entry if isinstance(entry, dict) else None


def _entry_young(config: Config, entry: Mapping[str, Any], now: datetime) -> bool:
    """A covers_ids entry that rests on an older pass (a full tier that reused the target) carries that pass's `time`:
    it must itself be inside the age cap. No `time`: the line's own, already checked."""
    if 'time' not in entry:
        return True
    moment = parse_time(entry.get('time'))
    return moment is not None and -CLOCK_SKEW <= now - moment < timedelta(hours=config.reuse_max_age_hours)


def pass_time(record: Mapping[str, Any], name: str) -> Any:
    """When the pass that `record` gives `name` happened: a full line's entry `time` if it reused the target, else
    the line's own time."""
    entry = _cover(record, name) if record.get('target') == 'full' else None
    return entry.get('time') if entry is not None and 'time' in entry else record.get('time')


def _ended(record: Mapping[str, Any]) -> datetime | None:
    start = parse_time(record.get('time'))
    return None if start is None else start + timedelta(seconds=_number(record.get('seconds')) or 0)


def _failed_since(config: Config, records: Sequence[Mapping[str, Any]], name: str, tid: str, since: Any,
                  ever: bool = False) -> bool:  # ever: before the pass too
    """A failed run of `name` on this very id and config that ended after the pass at `since` began (two worktrees may
    run it at once): the pass is not trusted. A tie (one clock second: stamps have whole seconds, a line's time is its
    start) blocks: never reused on doubt."""
    start = parse_time(since)
    for record in records:
        if record.get('kind') == 'run' and record.get('target') == name and record.get('passed') is False \
                and record.get('target_id') == tid and record.get('config') == config.hashes[name]:
            moment = _ended(record)
            if ever or moment is not None and start is not None and moment >= start:
                return True
    return False


def target_reuse(config: Config, records: Sequence[Mapping[str, Any]], name: str, tid: str | None,
                 now: datetime, files: Sequence[str] | None = None) -> Mapping[str, Any] | None:
    """The passed record a targeted run reuses for `name`: its own line (same command, config hash, target id) or a
    full line on the current full config whose covers_ids gives it that id and config hash. files: the run is narrowed
    to these; a narrowed line that ran them all counts too, unless the target ever failed on this content."""
    if tid is None:
        return None
    command = list(config.target(name).command)
    for record in _young_passes(config, records, now):
        found = None
        if ran := record.get('files'):  # a narrowed run proved its files only, never the whole target
            if files and isinstance(ran, list) and set(files) <= set(ran) and record.get('target') == name \
                    and record.get('target_id') == tid and record.get('config') == config.hashes[name]:
                found = record
        elif record.get('target') == name and record.get('target_id') == tid \
                and record.get('config') == config.hashes[name] and record.get('command') == command:
            found = record
        else:
            full_line = record.get('target') == 'full' and record.get('config') == config.hashes['full']
            entry = _cover(record, name) if full_line else None
            if entry is not None and entry.get('id') == tid and entry.get('config') == config.hashes[name] \
                    and _entry_young(config, entry, now):
                found = record
        if found is not None and not _failed_since(config, records, name, tid, pass_time(found, name), bool(ran)):
            return found
    return None


def full_reuse(config: Config, records: Sequence[Mapping[str, Any]], fid: str | None,
               tids: Mapping[str, str | None], now: datetime) -> Mapping[str, Any] | None:
    """The passed full line the full tier reuses whole: same full id and full config hash, and every target the tier
    runs itself (beside the command, or all without one) on its current config hash and id, and every always target:
    the full id leaves its inputs out (docs), so only its own id shows a change. Nothing inside the tier is reused by
    target id."""
    if fid is None:
        return None
    own = config.beside if config.full.command is not None else tuple(t.name for t in config.targets)
    own += tuple(t.name for t in config.targets if t.always and t.name not in own)
    for record in _young_passes(config, records, now):
        if record.get('target') != 'full' or record.get('full_id') != fid \
                or record.get('config') != config.hashes['full']:
            continue
        entries = [_cover(record, name) for name in own]
        if all(e is not None and e.get('config') == config.hashes[n] and e.get('id') == tids.get(n)
               and _entry_young(config, e, now) for n, e in zip(own, entries)) \
                and not _full_failed_since(config, records, record, own, tids):
            return record
    return None


def _full_failed_since(config: Config, records: Sequence[Mapping[str, Any]], record: Mapping[str, Any],
                       own: Sequence[str], tids: Mapping[str, str | None]) -> bool:
    """A failed run on the content `record` proved, after its earliest pass (a flaky test): a failed full line with its
    full id and config, or a failed own-target line on its id. No readable pass time: failed (never reused on doubt)."""
    texts = (record.get('time'), *(pass_time(record, name) for name in own))
    parsed = [(moment, text) for text in texts if (moment := parse_time(text)) is not None]
    if len(parsed) != len(texts):
        return True
    since, since_text = min(parsed, key=lambda pair: pair[0])
    for other in records:
        moment = _ended(other)
        if other.get('kind') == 'run' and other.get('target') == 'full' and other.get('passed') is False \
                and other.get('full_id') == record.get('full_id') and other.get('config') == config.hashes['full'] \
                and (moment is None or moment >= since):  # a tie (one clock second) refuses: never reused on doubt
            return True
    return any(tids.get(name) is not None and _failed_since(config, records, name, tids[name], since_text)
               for name in own)


# --- text: what status and run say about the record -----------------------------------------------------------------

def _seconds_text(value: Any) -> str:
    seconds = _number(value)
    if seconds is None:
        return '?'
    return f'{seconds:.1f} s' if seconds < 120 else f'{seconds / 60:.1f} min'


def _reuse_text(record: Mapping[str, Any], now: datetime) -> str:
    moment = parse_time(record.get('time'))
    age = (now - moment).total_seconds() if moment is not None else None
    when = 'age unknown' if age is None else 'under a minute ago' if age < 60 else \
        f'{int(age // 60)} min ago' if age < 3600 else f'{age / 3600:.1f} h ago'
    head = record.get('head')
    return f'({when}, {_by_text(record.get("who"))}, head {head[:12] if isinstance(head, str) else "none"})'


def _by_text(who: Any) -> str:
    who = who if isinstance(who, dict) else {}
    session, pid, run = who.get('session'), who.get('pid'), who.get('pi')
    if isinstance(run, str) and run:
        return f'pi {run}' if PI_RUN.fullmatch(run) else 'pi ?'
    return f'session {session[:8]}' if isinstance(session, str) and session else \
        f'pid {pid}' if isinstance(pid, str) and pid else 'who unknown'


SHOWN_SPIKES = 3  # CHECK DUE names the newest three spikes; status.json keeps them all


def _spike_text(spike: Any) -> str:
    """`a over budget 2026-10-28 (40.5 s > 10 s, CPU 92%)`, `b slower 2026-10-27 (16.0 s > 1.5 x median 10.0 s)`."""
    spike = spike if isinstance(spike, dict) else {}
    head = f'{spike.get("target")} {spike.get("flag")} {str(spike.get("time"))[:10]}'
    count, allowed = _number(spike.get('processes')), _number(spike.get('limit_processes'))
    if count is not None:
        most = f'{allowed:g}' if allowed is not None \
            else f'{PROCESS_RATIO:g} x median {_number(spike.get("median_processes")) or 0:g}'
        return f'{head} ({count:g} processes > {most})'
    limit, median = _number(spike.get('limit_seconds')), _number(spike.get('median_seconds'))
    if spike.get('flag') == 'slower' and median is not None:
        bound = f'{SLOWER_RATIO:g} x median {_seconds_text(median)}'
    elif spike.get('target') == 'full' and limit is not None:
        bound = f'{limit / 60:g} min'
    else:
        bound = f'{limit:g} s' if limit is not None else '?'
    cpu = _number(spike.get('cpu_percent'))
    load = f', CPU {cpu:.0f}%' if cpu is not None else ''
    return f'{head} ({_seconds_text(spike.get("seconds"))} > {bound}{load})'


def _flag_texts(flags: Any) -> list[str]:
    flags = flags if isinstance(flags, dict) else {}
    named = [(word, name) for word, key in (('OVER BUDGET', 'over_budget'), ('SLOWER', 'slower'),
                                            ('OVER PROCESSES', 'over_processes'), ('MORE PROCESSES', 'more_processes'))
             for name in (flags.get(key) if isinstance(flags.get(key), list) else [])]
    texts = [f'{word} {name}' for word, name in named]
    if flags.get('over_day') is True:
        texts.append('OVER DAY BUDGET')
    if flags.get('fell_back'):
        top = flags.get('fell_back_top') if isinstance(flags.get('fell_back_top'), list) else []
        texts.append(f'FELL BACK {flags["fell_back"]} full run(s) in {WINDOW_DAYS} days'
                     + (f' ({", ".join(map(str, top))})' if top else ''))
    if flags.get('check_due') is True:
        spikes = flags.get('spikes') if isinstance(flags.get('spikes'), list) else []  # absent: an older runner
        shown = [_spike_text(spike) for spike in spikes[:SHOWN_SPIKES]]
        more = f', +{len(spikes) - SHOWN_SPIKES} more' if len(spikes) > SHOWN_SPIKES else ''
        if minutes := _number(flags.get('check_minutes')):
            shown.insert(0, f'{minutes:g} test minutes since the last check')
        texts.append('CHECK DUE' + (f': {", ".join(shown)}{more}' if shown else ''))
    return [f'{text} {FLAG_ACTION}' for text in texts]


def _counts_text(full: Mapping[str, Any]) -> str:
    ran, reused, oldest = _number(full.get('ran')), _number(full.get('reused')), _number(full.get('oldest_hours'))
    if ran is None or reused is None:
        return ''
    return f' ({ran:g} ran, {reused:g} reused' + (f', oldest {oldest:g} h' if oldest is not None else '') + ')'


def _status_lines(status: Mapping[str, Any]) -> list[str]:
    lines = [f'status {status.get("root")}  (updated {status.get("updated")})']
    budget = _number(status.get('budget_minutes'))
    full = status.get('last_full')
    if isinstance(full, dict):
        lines.append(f'  full tier  last {full.get("time")} {"PASS" if full.get("passed") is True else "FAIL"} '
                     f'{_seconds_text(full.get("seconds"))}{_counts_text(full)}, {_by_text(full.get("who"))}, '
                     f'head {str(full.get("head") or "none")[:12]}'
                     + (f'; budget {budget:g} min' if budget is not None else ''))
        due = due_line(Path(str(status.get('root'))), full.get('head'))
        if due:
            lines.append(f'  {due}')
    else:
        lines.append('  full tier  no full run recorded')
    targets = status.get('targets')
    targets = targets if isinstance(targets, dict) else {}
    for name, entry in targets.items():
        entry = entry if isinstance(entry, dict) else {}
        last = entry.get('last')
        text = f'last {last.get("time")} {"PASS" if last.get("passed") is True else "FAIL"} ' \
               f'{_seconds_text(last.get("seconds"))}, {_files_text(last)}{_by_text(last.get("who"))}, ' \
               f'head {str(last.get("head") or "none")[:12]}' if isinstance(last, dict) else 'no run recorded'
        median, limit = _number(entry.get('median_seconds')), _number(entry.get('budget_seconds'))
        lines.append(f'  {name:<10} {text}' + (f'; median {_seconds_text(median)}' if median is not None else '')
                     + (f'; budget {limit:g} s' if limit is not None else ''))
    for entry in status.get('gone_tests') or []:
        ids = [f'{unit}: {", ".join(tests)}' for unit, tests in (entry.get('gone') or {}).items()]
        lines.append(f'  GONE tests {entry.get("job")}: ' + '; '.join(ids))
    if isinstance(status.get('today'), dict):
        lines.append(testing_day.line(status['today']))
    lines.append(f'  checked    {status.get("checked") or "never"}')
    flags = _flag_texts(status.get('flags'))
    lines.append('flags: ' + ('; '.join(flags) if flags else 'none'))
    return lines
