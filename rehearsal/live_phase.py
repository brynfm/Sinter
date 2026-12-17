"""Install rehearsal driver, live phase (plan Task 14b2b): after the live spawn -> converse, end the child tree,
survivors, guard identity, post facts, witness, verdict, token scan, report, then stage removal; plus the driver-error
report. One reason to change: the live run after spawn. No witness snapshot is ever written; printed lines pass the
redactor (stage paths shown), report text the scrubber + keep check (write_report)."""
from __future__ import annotations

import json
import ntpath
import os
import sys
import time
from pathlib import Path
from typing import Callable, Sequence

import converse  # module attrs: tests swap converse.converse
import feature
import measure
import pass_check  # module attrs: tests swap pass_check.check
from converse import Conversation
from driver_facts import assemble_facts, clone_folder, post_facts, screen_witness_lines
from guard_log import GuardLine, read_log
from pass_check import Criterion
from persona import PersonaContext
from probe import (ENV_ROOT_NAMES, GUARD_COPY_NAME, HOOK_SHELL_UNKNOWN, LIVE_LOG_NAME, MISSING, SETTINGS_NAME,
                   child_stderr, guard_files, hook_shell_of, identity)
from redact import Redactor, scan_tree
from report import (ReportMeta, keep_hit_lines, permission_denials, report_texts, review_denials, write_checked,
                    write_report)
from stage import Stage, remove_stage, sinter_folders
from witness import WitnessError, changes

CANNOT_RUN, FAIL = 'CANNOT RUN', 'FAIL'
CANNOT_ROWS = frozenset({'no_survivors', 'live_hook_shell', 'witness', 'driver_error'})  # else a failing row = FAIL
FAIL_FIRST = frozenset({'witness_unchanged', 'no_fail_class'})  # pass-check rows outranking CANNOT_ROWS (m5)
NOTE_ROWS = (CANNOT_ROWS - {'driver_error'}) | {'post_facts', 'token_scan', 'stage_removed', 'probe_notes'}  # stderr
HOOK_SHELL_KEY = 'hook_shell'  # probe.identity key
UNKNOWN = 'unknown'
NO_REPORT = 'keep check hit; nothing kept'
FEATURE_STREAM_NAME = 'feature-stream.jsonl'
SCAN_NAMED = 5  # token-scan hits named in the row


def empty_conversation() -> Conversation:
    return Conversation([], [], [], None, [], 0, None, [], [])


def live(staged, checked, ready, the_child, *, first: str, variant: str, wall_minutes: int, keep: bool,
         report_folder: Path, alive: Callable[[], list[str] | None], take: Callable[[], dict[str, str]], run_tool,
         watchdog_factory, spawns: feature.Spawns | None = None) -> str:
    """The live run after spawn -> final verdict (printed with the report line). Any raise -> caller's driver error.
    spawns (run --feature): the benchmark's second child, inside the same witness window."""
    made = staged.made
    hits: list[str] = []

    def scrubber(line: str) -> str:  # every raw stream line: redaction hits for RunFacts
        hits.extend(staged.redactor.hits(line))
        return staged.scrub(line)

    ctx = PersonaContext(variant, stage=made.root, home=made.home, msys_root=str(checked.git_root),
                         env_roots={name: ready.env[name] for name in ENV_ROOT_NAMES if name in ready.env})
    hooks_required = ready.probe.result.ok  # probe ok = its matcher proved hook events present
    started = time.monotonic()
    talk = converse.converse(the_child, ctx, first, made.guard / LIVE_LOG_NAME, scrubber,
                             lambda: [str(path) for path in sinter_folders(made)], wall_minutes * 60.0,
                             watchdog_factory=watchdog_factory, hooks_required=hooks_required,
                             token_hits=staged.redactor.hits)  # lines after a stop: token scan only (M6)
    wall_seconds = time.monotonic() - started
    hits.extend(talk.redaction_hits)
    the_child.terminate_tree()  # whole tree ended before survivors and the after snapshot
    hits.extend(child_stderr(the_child, staged.redactor, staged.scrub, show=not talk.events, what='live child'))
    found = alive()
    rows = [survivor_row(found)]
    if ready.probe.result.notes:  # facts with no verdict weight
        rows.append(Criterion('probe_notes', True, '; '.join(ready.probe.result.notes)))
    rows.append(Criterion('conversation_completed', talk.stopped_for is None, talk.stopped_for or ''))  # M1: FAIL
    guard_lines = read_log(made.guard / LIVE_LOG_NAME)
    problems = _guard_problems(made, ready, guard_lines, rows)
    post = post_facts(python=checked.python, git=checked.git, home=made.home, project=made.project,
                      clone=clone_folder(variant, made.home, talk.answered_path), env=ready.env, run_tool=run_tool)
    rows.append(Criterion('post_facts', not post.problems, '; '.join(post.problems)))
    if spawns is not None:
        rows += _benchmark(staged, checked, ready, talk, guard_lines, wall_seconds, post.status_ok, spawns,
                           ctx=ctx, scrubber=scrubber, hits=hits, report_folder=report_folder,
                           wall_minutes=wall_minutes, watchdog_factory=watchdog_factory)
    witness_lines = _witness(ready.before, take, staged, rows)
    facts = assemble_facts(variant=variant, stage=made, conversation=talk, guard_log=guard_lines, post=post,
                           remote_commit=staged.remote.commit, witness_lines=witness_lines, identity_problems=problems,
                           redaction_hits=list(dict.fromkeys(hits)), hooks_required=hooks_required)
    criteria = pass_check.check(facts)
    checked_verdict = pass_check.verdict(criteria, variant)
    scan = scan_row(made, staged.redactor)
    rows.append(scan)
    found = recheck(found, alive)  # post facts ran programs in <S> after the first listing; report shows the result
    rows[0] = survivor_row(found)
    model, version = _init_fields(talk.kept_lines)
    meta = ReportMeta(variant, model, str(checked.claude), version, wall_seconds, staged.remote.commit,
                      staged.remote.tree, review_denials(guard_lines), permission_denials(talk.kept_lines))
    return finish(staged, report_folder, combine(checked_verdict, rows, criteria), [*criteria, *rows], talk, meta,
                  leave=lambda: leave_stage(made, found, keep=keep and scan.ok))  # token hit: removed despite --keep


def _benchmark(staged, checked, ready, talk: Conversation, guard_lines, wall_seconds: float, installed: bool,
               spawns: feature.Spawns, *, ctx: PersonaContext, scrubber, hits: list[str],
               report_folder: Path, wall_minutes: int, watchdog_factory) -> list[Criterion]:
    """Feature child, then benchmark.json (numbers of both phases) and the feature stream in the report folder. An
    error here fails the run and leaves the install's facts and report standing (an interrupt propagates)."""
    made = staged.made
    numbers = {'commit': staged.remote.commit, 'tree': staged.remote.tree,
               'install': measure.measure(talk, guard_lines, wall_seconds), 'feature': None}

    def kept(row: str, name: str, text: str) -> Criterion:
        path = write_checked(report_folder, {name: staged.scrub(text)}, staged.keep_check)
        return Criterion(row, path is not None, '' if path else NO_REPORT)

    rows: list[Criterion] = []
    try:
        why = feature.blocked(made, installed)
        if why is not None:
            rows.append(Criterion('feature_works', False, why))
        else:
            run = feature.run_feature(made, spawns, ctx=ctx, python=checked.python, env=ready.env,
                                      log_path=made.guard / LIVE_LOG_NAME, scrubber=scrubber,
                                      wall_seconds=wall_minutes * 60.0, watchdog_factory=watchdog_factory,
                                      token_hits=staged.redactor.hits)
            hits.extend(run.talk.redaction_hits)
            hits.extend(child_stderr(run.child, staged.redactor, staged.scrub, show=not run.talk.events,
                                     what='feature child'))
            rows += feature.rows(run, _shell_problem(made, ready, hook_shell_of(run.guard_lines)))
            numbers['feature'] = {**measure.measure(run.talk, run.guard_lines, run.seconds), 'works': run.trial.works,
                                  'questions': run.questions, 'corrections': run.corrections}
            rows.append(kept('feature_stream', FEATURE_STREAM_NAME,
                             ''.join(line + '\n' for line in run.talk.kept_lines)))
    except Exception as error:  # noqa: BLE001
        rows.append(Criterion('feature_phase', False, staged.redactor.redact(f'{type(error).__name__}: {error}')))
    changed = guard_files(made.guard) != ready.guard_before  # also after an error
    rows.append(Criterion('feature_guard_files', not changed, 'guard file changed' if changed else ''))
    try:
        rows.append(kept('benchmark', measure.BENCHMARK_NAME, json.dumps(numbers, indent=2) + '\n'))
    except OSError as error:
        rows.append(Criterion('benchmark', False, f'not written: {type(error).__name__}'))
    return rows


def driver_error(staged, text: str, *, alive: Callable[[], list[str] | None], keep: bool, variant: str,
                 claude: Path, report_folder: Path,
                 witness: tuple[dict[str, str], Callable[[], dict[str, str]]] | None = None) -> str:
    """A raise after the live spawn (child tree already ended): CANNOT RUN report, empty conversation; the stage left
    as the live phase would, unless that phase removed it already (no second removal). witness = (before, take):
    after-witness row in the report (I1); verdict stays CANNOT RUN."""
    made, remote = staged.made, staged.remote
    found = alive()
    rows = [Criterion('driver_error', False, staged.redactor.redact(text)), survivor_row(found)]
    if witness is not None:
        rows.append(witness_after(staged, *witness))
    leave = None
    if os.path.lexists(made.root) or os.path.lexists(made.guard):
        scan = scan_row(made, staged.redactor)
        rows.append(scan)
        found = recheck(found, alive)
        rows[1] = survivor_row(found)
        leave = lambda: leave_stage(made, found, keep=keep and scan.ok)  # noqa: E731  after the report
    print(f'CANNOT RUN: driver error: {staged.redactor.redact(text)}', file=sys.stderr)
    meta = ReportMeta(variant, UNKNOWN, str(claude), UNKNOWN, 0.0, remote.commit if remote else UNKNOWN,
                      remote.tree if remote else UNKNOWN, [], [])
    return finish(staged, report_folder, CANNOT_RUN, rows, empty_conversation(), meta, leave=leave)


def recheck(found: list[str] | None, alive: Callable[[], list[str] | None]) -> list[str] | None:
    """Survivors listed again right before removal, merged with the first list; either failed -> None."""
    again = alive()
    if found is None or again is None:
        return None
    return list(dict.fromkeys([*found, *again]))


def survivor_row(found: list[str] | None) -> Criterion:
    if found is None:
        return Criterion('no_survivors', False, 'process list failed')
    return Criterion('no_survivors', not found, '; '.join(found))


def scan_row(made: Stage, redactor: Redactor) -> Criterion:
    """Token rule over every file in <S> and <G>; unreadable = hit (scan_tree fails closed)."""
    found = scan_tree(made.root, redactor) + scan_tree(made.guard, redactor)
    named = ', '.join(str(path) for path in found[:SCAN_NAMED])
    more = f' (+{len(found) - SCAN_NAMED} more)' if len(found) > SCAN_NAMED else ''
    return Criterion('token_scan', not found, f'token or unreadable: {named}{more}' if found else '')


def leave_stage(made: Stage, found: list[str] | None, *, keep: bool) -> Criterion:
    """Survivors or a failed process list keep the stage; else the keep flag; else remove (failure fails the run)."""
    if found is None or found:
        return Criterion('stage_removed', False, f'kept ({"survivors" if found else "process list failed"}): '
                                                 f'{made.root}, {made.guard}')
    if keep:
        return Criterion('stage_removed', True, f'kept on --keep: {made.root}, {made.guard}')
    removed = remove_live_stage(made)
    return Criterion('stage_removed', removed, '' if removed else f'stage not removed: {made.root}, {made.guard}')


def remove_live_stage(made: Stage) -> bool:
    """remove_stage, then <S> and <G> both gone: remove_stage says True with <G> left when <G> is no plain folder
    of its own; a raise (rmtree failure) = not removed."""
    try:
        remove_stage(made)
    except OSError:
        return False
    return not os.path.lexists(made.root) and not os.path.lexists(made.guard)


def combine(checked_verdict: str, rows: Sequence[Criterion], criteria: Sequence[Criterion] = ()) -> str:
    """FAIL when a FAIL_FIRST criterion fails (real machine changed / real-root hit), else CANNOT RUN when a
    CANNOT_ROWS row fails, else FAIL when any driver row fails, else the check's verdict."""
    if any(not row.ok and row.name in FAIL_FIRST for row in criteria):
        return FAIL
    failing = {row.name for row in rows if not row.ok}
    if failing & CANNOT_ROWS:
        return CANNOT_RUN
    return FAIL if failing else checked_verdict


def finish(staged, folder: Path, verdict: str, criteria: list[Criterion], conversation: Conversation,
           meta: ReportMeta, *, leave: Callable[[], Criterion] | None = None) -> str:
    """Write the report, then leave() (stage removal: not in the report). No report or a failed leave -> FAIL (never
    over CANNOT RUN). Prints keep-check hit labels and lines, driver notes, verdict, report line."""
    why = NO_REPORT
    try:
        path = write_report(folder, verdict, criteria, conversation, meta, staged.scrub, staged.keep_check)
    except Exception as error:
        path, why = None, f'report not written: {type(error).__name__}'
    redact = staged.redactor.redact
    if path is None and why == NO_REPORT:
        try:
            hit_lines = keep_hit_lines(report_texts(verdict, criteria, conversation, meta, staged.scrub),
                                       staged.keep_check)
        except Exception as error:  # never skips leave()
            hit_lines = [f'lines unknown: {type(error).__name__}']
        for line in hit_lines:  # labels and line numbers only
            print(f'keep check: {line}', file=sys.stderr)
    left = leave() if leave is not None else None
    notes = [*criteria, left] if left is not None else criteria
    if (path is None or (left is not None and not left.ok)) and verdict != CANNOT_RUN:
        verdict = FAIL
    for row in notes:
        if row.name in NOTE_ROWS and (not row.ok or row.detail):
            print(redact(f'{row.name}: {row.detail}'), file=sys.stderr)
    print(f'verdict: {verdict}')
    print(redact(f'report: {path}' if path is not None else f'report: none ({why})'))
    return verdict


def _guard_problems(made: Stage, ready, guard_lines: Sequence[GuardLine], rows: list[Criterion]) -> list[str]:
    """Guard files before vs after; live hook shell (None -> CANNOT RUN row) vs the probe's path and digest."""
    after = guard_files(made.guard)
    problems = [f'guard file changed during the run: {name}' for name in sorted(set(ready.guard_before) | set(after))
                if MISSING in (ready.guard_before.get(name), after.get(name))
                or ready.guard_before.get(name) != after.get(name)]  # MISSING never matches
    shell = hook_shell_of(guard_lines)
    rows.append(Criterion('live_hook_shell', shell is not None, '' if shell else f'live log: {HOOK_SHELL_UNKNOWN}'))
    problem = _shell_problem(made, ready, shell) if shell is not None else None
    return [*problems, problem] if problem else problems


def _shell_problem(made: Stage, ready, shell: Path | None) -> str | None:
    """A live child's hook shell vs the probe's, path and digest; None shell (unnamed or several) differs too."""
    probed = ready.probe.hook_shell
    if shell is not None and probed is not None and ntpath.normcase(str(shell)) == ntpath.normcase(str(probed)):  # I13
        digest = identity(made.guard / SETTINGS_NAME, made.guard / GUARD_COPY_NAME, shell).get(HOOK_SHELL_KEY)
        if digest != MISSING and digest == ready.probe.identity.get(HOOK_SHELL_KEY):
            return None
    return "hook shell of the live run differs from the probe's (path or digest)"


def _witness(before: dict[str, str], take: Callable[[], dict[str, str]], staged, rows: list[Criterion]) -> list[str]:
    """After snapshot (tree ended) vs before -> screened change lines; neither snapshot is kept past this call."""
    try:
        lines = changes(before, take())
    except WitnessError as error:
        rows.append(Criterion('witness', False, f'witness failed: {error}'))
        return []
    rows.append(Criterion('witness', True))
    return screen_witness_lines(lines, staged.redactor, staged.roots)


def witness_after(staged, before: dict[str, str], take: Callable[[], dict[str, str]]) -> Criterion:
    """I1: after snapshot on an exit with a before snapshot (tree ended). Changes -> count + screened lines on stderr,
    row 'witness_unchanged'; take raised -> row 'witness' not ok, named (caller prints it)."""
    try:
        lines = changes(before, take())
    except Exception as error:  # noqa: BLE001  any snapshot failure: named, never fatal on an exit path
        named = str(error) if isinstance(error, WitnessError) else f'{type(error).__name__}: {error}'
        return Criterion('witness', False, staged.redactor.redact(f'witness failed: {named}'))
    screened = screen_witness_lines(lines, staged.redactor, staged.roots)
    print(f'witness: {len(screened)} change(s) since the before snapshot', file=sys.stderr)
    for line in screened:
        print(line, file=sys.stderr)
    return Criterion('witness_unchanged', not screened, '; '.join(screened))


def _init_fields(kept_lines: Sequence[str]) -> tuple[str, str]:
    """model and claude_code_version from the kept stream's system/init line, else UNKNOWN."""
    for line in kept_lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get('type') == 'system' and item.get('subtype') == 'init':
            return str(item.get('model') or UNKNOWN), str(item.get('claude_code_version') or UNKNOWN)
    return UNKNOWN, UNKNOWN
