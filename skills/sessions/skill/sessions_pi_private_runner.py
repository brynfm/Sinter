"""Pi private run, runner side (j277 T14; spec D23, plan P6, P11, PF11, PF17): Pi reads a private file in place from a
run folder under {pi_state}/private/. Nothing the worker or Pi writes reaches runs/, the record, the ledger or Claude
except enums, counts, sizes and validated names: each round a fresh Pi (no session file, no context files), the gated
model file checked before each start, stderr and test output discarded, no report file, prompts in the run folder;
the hand-over validates the worker's schema (stand-in, headers -> --out) or moves its outputs beside the private file
(result, P6). CLI side: sessions_pi_private. Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from privacy_scan import Lists, ListsProblem, load_lists, matcher, scan_text
from privacy_schema import (SCHEMA_PROMPT, STAND_IN_FILE, Schema, SchemaRefused, _linked, result_status, validate,
                            write_headers, write_stand_in)
from sessions_pi_local import PI_MODELS_FILE
from sessions_pi_private import REASONS, config_path
from sessions_pi_runner import (_NO_WINDOW, GUARD_PY, GUARD_TS, POLL_SECONDS, PRIVATE_FAILED, PRIVATE_WORKER_MD,
                                STOP_ASKED, _Ended, _kill, _Runner)
from sessions_pi_state import _write_atomic

SCHEMA_FILE = 'schema.json'  # the worker's one file in the run folder (stand-in, headers)
OUT_FOLDER = 'out'  # a result run's outputs, under the run folder
BRIEF_FILE = 'brief.md'
FIX_FILE = 'fix-{number}.md'
TESTS_FOLDER = '.tests'  # SINTER_TESTS_DIR of the test command: inside the run folder, never runs/
SCHEMA_BYTES_MAX = 16 * 1024 * 1024  # a full-size schema (privacy_schema MAX_SHEETS x MAX_COLUMNS) stays far below
SOURCE_LINE = 'The private file (or folder): `{source}`. Read it in place, and nothing else.'
RESULT_PROMPT = 'Write the output files the task asks for under `out/` in the current folder, and nothing else anywhere.'
FIX_LINE = ('The runner ran the tests after your last round: they failed (exit {code}). The task again below: fix the '
            'outputs under `out/` so the tests pass.')


def private_prompt(task: str, source: str, want: str, code: int | None) -> str:
    """A round's prompt: the task (Claude's brief), the private path, what to write (stand-in, headers: the schema
    prompt; result: `out/` only, any kind of file). A fix round leads with the test exit code alone, never the test
    output (D23)."""
    parts = [FIX_LINE.format(code=code)] if code is not None else []
    parts += [task.strip(), SOURCE_LINE.format(source=source),
              RESULT_PROMPT if want == 'result' else SCHEMA_PROMPT.strip()]
    return '\n\n'.join(parts) + '\n'


def private_reason(reason: str) -> str:
    """The record's and ledger's reason (D23): a REASONS value kept; the stop file -> `stopped`; any other text (no
    budget, caps, missing files, Pi's own end, a runner error) -> `worker-failed`."""
    if reason in REASONS:
        return reason
    return 'stopped' if reason == STOP_ASKED else PRIVATE_FAILED


def _seed(run: str) -> int:
    return int.from_bytes(hashlib.sha256(run.encode('utf-8')).digest()[:8], 'big')


def _withhold_listed(status: dict[str, Any], project: Path) -> dict[str, Any]:
    """result_status keeps a shape-fitting output name: one a private-names list hits is withheld the same way (name
    None, size and rows kept); lists unreadable -> every name withheld (fail closed). Never refuses the result."""
    try:
        names = matcher(load_lists(project, os.environ, None, required=False))
    except ListsProblem:
        names = None
    for output in status['outputs']:
        name = output['name']
        if name is not None and (names is None or scan_text(name, name.encode('utf-8'), names, ())):
            output['name'] = None
    return status


def _names_listed(schema: Schema, lists: Lists) -> bool:
    """write_stand_in takes no lists (T13): its sheet and column names scanned as write_headers scans its text."""
    names = [name for sheet in schema.sheets for name in (sheet.name, *(column.name for column in sheet.columns))]
    return bool(scan_text(STAND_IN_FILE, '\n'.join(names).encode('utf-8'), matcher(lists), ()))


class PrivateRunner(_Runner):
    """A private run (record `private`): the base loop's budget and caps, its own rounds, tests and hand-over."""

    def __init__(self, state: Path, run: str):
        super().__init__(state, run)
        self.config: dict[str, Any] = {}  # runs/<run>.private.json (T12), read by start()
        self.test_exit: int | None = None  # None: no test ran

    @property
    def folder(self) -> Path:
        return Path(self.config['runFolder'])

    def start(self) -> None:
        self.config = json.loads(config_path(self.state, self.run).read_text(encoding='utf-8'))
        self.env['SINTER_TESTS_DIR'] = str(self.folder / TESTS_FOLDER)
        super().start()

    def session_defaults(self) -> dict[str, str]:
        return {}  # --no-session: no session file, no session fields

    def session_cost(self) -> float:
        return 0.0

    # -- one round (the base pi_round through its seams)

    def guard_private(self) -> None:
        """P11: the agent dir's model file still the one the gate wrote, else model-changed, nothing started."""
        try:
            digest: str | None = hashlib.sha256((Path(self.record['agentDir']) / PI_MODELS_FILE).read_bytes()).hexdigest()
        except (KeyError, OSError):
            digest = None
        if digest is None or digest != self.config.get('modelSha256'):
            raise _Ended('failed', 'model-changed')

    def guard_private_file(self) -> Path:
        """S6: the guard roots the worker at the run folder and the private path from this run's private config."""
        return config_path(self.state, self.run)

    def pi_files(self) -> tuple[Path, ...]:
        return (PRIVATE_WORKER_MD, GUARD_TS, GUARD_PY)

    def pi_cwd(self) -> Path:
        return self.folder  # PF17: under {pi_state}/private/, no context file above it (T12 check); -nc besides

    def error_sink(self) -> contextlib.AbstractContextManager[Any]:
        return contextlib.nullcontext(subprocess.DEVNULL)

    def save_report(self) -> None:
        """No report file (D23): the worker's text stays in memory."""

    # -- the loop

    def loop(self) -> tuple[str, str]:
        refused = self.budget_start()
        if refused is not None:
            return refused
        assert self.budget is not None
        task = Path(self.record['brief']).read_text(encoding='utf-8', errors='replace')
        source, want = str(self.config['source']), str(self.config['want'])
        prompt, fixes = self.folder / BRIEF_FILE, 0
        _write_atomic(prompt, private_prompt(task, source, want, None))
        while True:
            self.pi_round(False, prompt)  # a fresh Pi each round: no session to resume
            code = self.tests()
            if code == 0:
                return self.commit()
            if fixes >= self.budget.fix_rounds:
                self.record['result'] = self.result_status(code, self.folder / OUT_FOLDER)  # nothing moved
                return 'failed', 'test-failed'
            fixes += 1
            prompt = self.folder / FIX_FILE.format(number=fixes)
            _write_atomic(prompt, private_prompt(task, source, want, code))

    def tests(self) -> int:
        """A result run's --test in the run folder, output discarded (D23); no test -> 0 (`test_exit` None)."""
        command = self.record.get('test')
        if self.config.get('want') != 'result' or not command:
            return 0
        process = subprocess.Popen(command, shell=True, cwd=self.folder, env=self.env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW,
                                   preexec_fn=self.preexec)
        try:
            while True:
                try:
                    self.test_exit = process.wait(timeout=POLL_SECONDS)
                    return self.test_exit
                except subprocess.TimeoutExpired:
                    self.check(time.monotonic(), idle=False)
        except BaseException:
            _kill(process)
            raise

    # -- the hand-over

    def commit(self) -> tuple[str, str]:
        """stand-in, headers: the validated schema -> --out (names scanned when lists exist; a hit or unreadable
        lists -> schema-refused, nothing handed over). result: hand_result."""
        if self.config['want'] == 'result':
            return self.hand_result()
        try:
            schema = validate(self.read_schema())
            lists = load_lists(Path(str(self.record.get('project'))), os.environ, None, required=False)
            out = Path(self.config['out'])
            if self.config['want'] == 'headers':
                target = write_headers(schema, out, lists)
            elif _names_listed(schema, lists):
                raise SchemaRefused('names-found')
            else:
                target = write_stand_in(schema, out, _seed(self.run))
        except (SchemaRefused, ListsProblem):
            raise _Ended('failed', 'schema-refused') from None
        self.record['handed'] = {'file': target.name, 'sheets': len(schema.sheets),
                                 'columns': sum(len(sheet.columns) for sheet in schema.sheets),
                                 'rows': sum(sheet.rows for sheet in schema.sheets)}
        return 'done', 'done'

    def read_schema(self) -> object:
        """`<run folder>/schema.json` parsed; None when absent, a link, over SCHEMA_BYTES_MAX or not JSON."""
        path = self.folder / SCHEMA_FILE
        if _linked(path) or not path.is_file():
            return None
        try:
            with open(path, 'rb') as stream:
                data = stream.read(SCHEMA_BYTES_MAX + 1)
            return json.loads(data.decode('utf-8')) if len(data) <= SCHEMA_BYTES_MAX else None
        except (OSError, ValueError, RecursionError):
            return None

    def hand_result(self) -> tuple[str, str]:
        """P6: `<run folder>/out/` moved to the result folder beside the private file (a link stays, never followed;
        a folder already there is never merged into); its code-made status recorded."""
        out, target = self.folder / OUT_FOLDER, Path(self.config['resultDir'])
        if not _linked(out) and out.is_dir():
            if os.path.lexists(target):
                raise _Ended('failed', PRIVATE_FAILED)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(out), str(target))
        status = self.result_status(self.test_exit, target)
        self.record['result'] = status
        return ('done', 'done') if status['error'] == 'none' else ('failed', PRIVATE_FAILED)

    def result_status(self, test_exit: int | None, out_dir: Path) -> dict[str, Any]:
        return _withhold_listed(result_status(test_exit, out_dir), Path(str(self.record.get('project'))))

    def finish(self, status: str, reason: str) -> None:
        super().finish(status, private_reason(reason))
