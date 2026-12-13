"""pi run --private, CLI side (j277 T12; spec D23, plan P1, P6, P11-P13): the model gate, the run-folder deny check,
the per-run model file, the run folder and private config, the refusals. The runner side: sessions_pi_private_runner.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, NamedTuple

import outside_hook_privacy as privacy
import privacy_sandbox
import sessions_pi_local
import sessions_setup
from outside_hook_privacy import TRUSTS, DestinationFields, Level, Mark, StoreView, Trust
from privacy_schema import ERROR_CLASSES, HEADERS_FILE, STAND_IN_FILE, _shown_name
from sessions_base import AGREEMENT, Refusal, config_root
from sessions_claude_md import CLAUDE_MD
from sessions_files import project_root
from sessions_pi_clone import CONTEXT_ABOVE, CONTEXT_FILES
from sessions_pi_local import PI_MODELS_FILE, PROVIDER_CHANGED, _is_private, check_unchanged_data, is_loopback
from sessions_pi_state import PLAN_PROVIDERS, RUN, RUNS_FOLDER, load_models, read_run
from sessions_privacy_paths import SETTINGS

Reason = Literal['done', 'refused-level', 'refused-local-only', 'refused-store', 'refused-out', 'schema-refused',
                 'model-changed', 'worker-failed', 'test-failed', 'stopped', 'refused-no-deny']
REASONS: tuple[Reason, ...] = ('done', 'refused-level', 'refused-local-only', 'refused-store', 'refused-out',
                               'schema-refused', 'model-changed', 'worker-failed', 'test-failed', 'stopped',
                               'refused-no-deny')  # the record's `reason` of a private run: code-chosen, never text
WANTS = ('stand-in', 'headers', 'result')
TABULAR = ('.csv', '.xlsx')  # suffixes stand-in and headers read (case-folded)
REFUSED_VERBS = ('report', 'diff', 'verdict', 'land')  # D23: verbs that hand a run's work to Claude
PRIVATE_FOLDER = 'private'  # <pi state>/private/<run>/ (run folder), <run>.agent/ (Pi agent dir, P11)
AGENT_SUFFIX = '.agent'
CONFIG_SUFFIX = '.private.json'  # runs/<run>.private.json: not a run record (RUN.fullmatch fails on its stem)
RESULT_FOLDER = 'pi-out'  # P6: <F>/pi-out/<run>/
RUN_FOLDER_DENY = 'Read({pi_state_rule}/private/**)'  # T18's machine line, same text (PF15 placeholder)
DENY_RULE = re.compile(r'Read\((?P<folder>.+)/\*\*\)')
GLOB_CHARS = '*?['

NO_DENY = ("private runs wait for the run-folder deny {line} in {settings}: install this machine's Sinter settings "
           'first')
MANAGED_ONLY = 'allowManagedPermissionRulesOnly'  # Claude Code then ignores user and project permission rules
SOURCES_KEY, MERGE = 'managedSourcesBehavior', 'merge'  # Claude Code: default first-wins; `merge` unites the sources
NO_MANAGED_DENY = ('private runs wait for the run-folder deny {line} in the managed settings ({settings}): one sets '
                   f'{MANAGED_ONLY} or cannot be read, so the deny in your own settings does not count; your '
                   "administrator's managed settings must hold it (Sinter's admin kit lists it)")
STORE_UNJUDGED = ('A machine privacy store is present, and this version cannot judge it yet: no private run goes ahead '
                  'until one can (plan P1).')
LOCAL_ONLY = 'private data goes only to a local model: {why}.'
BELOW_RULE = ('The private path is {level}: it needs a model trusted {rule}, and {model} is trusted {trust}. Give it '
              'to a model trusted for {level}.')
UNKNOWN_MODEL = '{name} is not on the Pi model list (pi models shows it).'
RESOLVE_REFUSED = 'Pi models.json does not resolve {name}: {detail}.'
PRIVATE_RESUME = '--private runs never resume: start a new run.'
WANT_NEEDED = '--private needs --want stand-in, headers or result.'
OUT_NEEDED = '--want {want} needs --out <folder>: where the {want} goes.'
TEST_PRIVATE = ('--private runs take no --test: the test would run files the worker wrote, outside the Pi guard '
                '(j277 T15 M2, until a sandboxed test runner exists). Check the result yourself.')
TABULAR_ONLY = ('--want {want} reads a .csv or .xlsx file; {path} is not one: give its structure in words, or use '
                '--want result.')
SOURCE_MISSING = '{path} is not there: --private takes an existing file or folder.'
OUT_PRIVATE = '--out {out} lies under a private mark: nothing handed over may land there. Pick a folder outside every mark.'
RESULT_NEEDS_FOLDER = ('{path} is marked by file or pattern only: mark its folder first, so the result has a private '
                       'place beside it.')
RESULT_UNMARKED = ('{path} lies in a project under no mark: mark its folder first, so the result has a private place '
                   'beside it.')
MODEL_SWAPPED = ('{name} changed on the Pi model list after the private-run gate judged it: start the run again '
                 '(pi models shows it).')
PROJECT_MARKERS = ('.git', privacy.CONFIG, CLAUDE_MD, SETTINGS, AGREEMENT)  # P9's list + privacy.json: a folder
# holding any is a project (M1, K1 N1: unmarked there -> refused)
CONFIG_UNREADABLE = '{config} cannot be read: fix it first (a private run fails closed on it).'
PRIVATE_VERB = ('pi {verb} refuses {run}: a private run hands back code-made output only (pi status {run} shows it, '
                'pi clean {run} removes its folders).')
_RANK = {trust: rank for rank, trust in enumerate(TRUSTS)}


class PrivateRefused(Refusal):
    """A refusal of the private-run gate: `reason` is one of REASONS (the text is for the caller only)."""

    def __init__(self, reason: Reason, text: str) -> None:
        super().__init__(text)
        self.reason: Reason = reason


class Gate(NamedTuple):
    level: Level
    trust: Trust
    fields: DestinationFields
    provider_object: dict[str, Any]  # what write_model_file writes: the gated provider holding the gated model only
    pi_model: str  # the judged entry's `provider/model`: the claim re-reads the entry against it (review I1)


# -- the run-folder deny (PF15) -------------------------------------------------------------------------------------


def _absolute_rule(path: str) -> str:
    """Claude Code's POSIX form of an absolute path behind `//`: win32 `C:\\a` -> `//c/a` (drive lower-case, colon
    dropped), UNC `\\\\h\\s` -> `//h/s`; POSIX `/a` -> `//a`."""
    if sys.platform != 'win32':
        return '/' + path
    drive, rest = os.path.splitdrive(path)
    rest = rest.replace('\\', '/')
    if len(drive) == 2 and drive[1] == ':':
        return '//' + drive[0].lower() + rest
    return '//' + (drive.replace('\\', '/') + rest).lstrip('/')


def rule_forms(state: Path) -> list[str]:
    """Every rule form of {pi_state}: `~/<rel>` when it lies under the home folder (first: T18's line), then the
    absolute `//` form."""
    path, home = os.path.abspath(state), os.path.abspath(Path.home())
    forms = []
    try:
        inside = os.path.commonpath([os.path.normcase(path), os.path.normcase(home)]) == os.path.normcase(home)
    except ValueError:  # another drive
        inside = False
    if inside:
        relative = os.path.relpath(path, home).replace('\\', '/')
        forms.append('~' if relative == '.' else '~/' + relative)
    return forms + [_absolute_rule(path)]


def pi_state_rule(state: Path) -> str:
    return rule_forms(state)[0]


def deny_line(state: Path) -> str:
    """RUN_FOLDER_DENY expanded for this {pi_state}."""
    return RUN_FOLDER_DENY.format(pi_state_rule=pi_state_rule(state))


def run_folder_denied(settings: Path, state: Path) -> bool:
    """`permissions.deny` of `settings` holds a `Read(<D>/**)` with D = {pi_state}/private or an ancestor, in either
    rule form (win32: case-folded). Missing, unreadable or not JSON -> False (the gate refuses)."""
    try:
        data = json.loads(Path(settings).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    permissions = data.get('permissions') if isinstance(data, dict) else None
    deny = permissions.get('deny') if isinstance(permissions, dict) else None
    if not isinstance(deny, list):
        return False
    fold = (lambda text: text.casefold()) if sys.platform == 'win32' else (lambda text: text)
    targets = [fold(form + '/' + PRIVATE_FOLDER) for form in rule_forms(state)]
    for entry in deny:
        found = DENY_RULE.fullmatch(entry) if isinstance(entry, str) else None
        if found is None or any(char in found['folder'] for char in GLOB_CHARS):
            continue
        folder = fold(found['folder']).rstrip('/') + '/'
        if any(target + '/' == folder or target.startswith(folder) for target in targets):
            return True
    return False


# -- the gate (D23, S3, S4, P1, P12) --------------------------------------------------------------------------------


def _pi_models(provider: str) -> object:
    """Pi's own models.json, read once per gate; unreadable -> refused as check_unchanged does."""
    try:
        return json.loads((sessions_pi_local.PI_AGENT_DIR / PI_MODELS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise PrivateRefused('model-changed', PROVIDER_CHANGED.format(name=provider)) from None


_MISSING_BILLING = object()


def _checked_billing(name: str, provider: str, record: sessions_pi_local.LocalProvider | None, billing: object) -> str:
    # Existing key-only callers are unambiguous. Never infer key for a plan-capable provider.
    if billing is _MISSING_BILLING and provider not in PLAN_PROVIDERS:
        return 'key'
    if (not isinstance(billing, str) or not privacy.valid_billing(billing)
            or (billing == 'plan' and (record is not None or provider not in PLAN_PROVIDERS))
            or (billing == 'key' and provider == 'openai-codex')):
        raise PrivateRefused('model-changed', RESOLVE_REFUSED.format(name=name, detail='unsupported billing'))
    return billing


def resolve_entry(name: str, provider: str, model_id: str, data: object,
                  record: sessions_pi_local.LocalProvider | None, *,
                  billing: object = _MISSING_BILLING) -> tuple[DestinationFields, dict[str, Any]]:
    """One resolve for the gate and `trust set` (j325 R7): Pi's models.json fields, then `start` and `keyless` from the
    j272 local record (Pi's object lacks them); proxy stays `()`, never the terminal's env."""
    checked = _checked_billing(name, provider, record, billing)
    try:
        fields, provider_object = privacy.resolve_fields(provider, model_id, data if isinstance(data, Mapping) else {})
        privacy.canonical_url(fields.base_url)  # j325 T3 M3: an unreadable URL refuses here, never in identity_of
    except privacy.ResolveRefused as error:  # PF1: T2's exception, the CLI's Refusal
        raise PrivateRefused('model-changed', RESOLVE_REFUSED.format(name=name, detail=error)) from None
    if record is not None:  # j272 records carry no `keyless` yet (j299 adoption adds it): absent = keyed
        fields = fields._replace(start=tuple(record.start), keyless=getattr(record, 'keyless', False) is True)
    return fields._replace(billing=checked), provider_object


def _local_only(name: str, provider: str, model_id: str,
                record: sessions_pi_local.LocalProvider | None) -> tuple[DestinationFields, dict[str, Any]]:
    """P12: a `pi local setup` record, unchanged, resolved to the address it recorded, that address loopback (or a
    private one the user confirmed). URLs are never printed: one may carry a key."""
    if record is None:
        raise PrivateRefused('refused-local-only', LOCAL_ONLY.format(why=f'{name} is not a model pi local setup made'))
    data = _pi_models(provider)
    try:
        check_unchanged_data(record, data)
    except Refusal as error:
        raise PrivateRefused('model-changed', str(error)) from None
    fields, provider_object = resolve_entry(name, provider, model_id, data, record, billing='key')
    try:
        same = privacy.canonical_url(fields.base_url) == privacy.canonical_url(record.base_url)
    except privacy.ResolveRefused:
        same = False
    if not same:
        raise PrivateRefused('refused-local-only', LOCAL_ONLY.format(
            why=f'{name} resolves to another address than the one setup recorded'))
    if not (is_loopback(fields.base_url) or (record.private_ok and _is_private(fields.base_url))):
        raise PrivateRefused('refused-local-only', LOCAL_ONLY.format(
            why=f'{name} is neither on loopback nor on a private address confirmed at setup'))
    return fields, provider_object


def _managed_only(path: Path) -> bool:
    """MANAGED_ONLY true in a managed file; present but unreadable, not JSON or not an object counts (fail closed)."""
    if not os.path.lexists(path):
        return False
    try:
        data = json.loads(path.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return True
    return not isinstance(data, dict) or data.get(MANAGED_ONLY) is True


def _managed_data(path: Path) -> dict[str, Any] | None:
    """A present managed file's object; None when unreadable, not JSON or not an object."""
    try:
        data = json.loads(path.read_bytes().decode('utf-8'))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _winning_source(files: list[Path], remote: Path) -> list[Path]:
    """E1 N3: the managed files Claude Code applies (its managed-settings docs, read 2026-12-11): first-wins by
    default, the highest source delivering a key wins alone: the server-managed cache `remote`, then the file tier
    (`files`, merged); `managedSourcesBehavior: merge` in any file -> every source. A file that cannot be read
    delivers (it may hold anything: fail closed). MDM and registry policy (between the two) are not read (j456)."""
    present = [path for path in (remote, *files) if os.path.lexists(path)]
    data = {path: _managed_data(path) for path in present}
    if any(value is not None and value.get(SOURCES_KEY) == MERGE for value in data.values()):
        return present
    for source in ([remote], files):
        held = [path for path in source if path in data]
        if any(data[path] is None or data[path] for path in held):
            return held
    return []


def managed_deny_files(settings: Path) -> list[Path] | None:
    """T18 review I1: None when the user's `settings` deny counts; else the managed files whose deny counts (policy
    on in the managed source Claude Code applies, E1 N3). A drop-in folder that cannot be listed counts as policy on:
    its folder is returned, and run_folder_denied finds no deny there."""
    try:
        *files, remote = privacy_sandbox.managed_scope_files(settings.parent)  # the server-managed cache last
    except OSError:
        return [folder / privacy_sandbox.DROP_INS for folder in sessions_setup.managed_folders()]
    winner = _winning_source(files, remote)
    if not any(_managed_only(path) for path in winner):
        return None
    return winner


def check_run_folder_denied(settings: Path, state: Path) -> None:
    """The gate's first check: the deny in the settings Claude Code applies (managed only under MANAGED_ONLY)."""
    managed = managed_deny_files(settings)
    if managed is None:
        if not run_folder_denied(settings, state):
            raise PrivateRefused('refused-no-deny', NO_DENY.format(line=deny_line(state), settings=settings))
    elif not any(run_folder_denied(path, state) for path in managed):
        raise PrivateRefused('refused-no-deny', NO_MANAGED_DENY.format(
            line=deny_line(state), settings=', '.join(str(path) for path in managed)))


def gate(path: Path, model: str, state: Path, store: StoreView, settings: Path) -> Gate:
    """D23: the run-folder deny first; a store present but unjudged refuses (P1); no trusted store -> S4 (P12, trust
    `machine`); trusted -> the store's trust for the resolved fields, refused below its rule for the path's level."""
    check_run_folder_denied(settings, state)
    trusted = store.trusted
    if not trusted and store.reason not in ('absent', 'untrusted'):
        raise PrivateRefused('refused-store', STORE_UNJUDGED)
    level: Level = privacy.level_of(path, store) or 'restricted'  # S3: under no mark
    models = load_models(state)
    entry = models.entries.get(model)
    if entry is None:
        raise Refusal(UNKNOWN_MODEL.format(name=model))
    provider, model_id = entry.provider, entry.model.split('/', 1)[-1]
    record = models.local.get(provider)
    billing = _checked_billing(model, provider, record, entry.billing)
    if trusted:
        fields, provider_object = resolve_entry(model, provider, model_id, _pi_models(provider),
                                                record, billing=billing)
    else:
        fields, provider_object = _local_only(model, provider, model_id, record)
        fields = fields._replace(billing=billing)
    trust: Trust = store.trust_for_fields(fields) if trusted else 'machine'
    rule = store.rule_for(level)
    if _RANK.get(trust, -1) < _RANK.get(rule, len(TRUSTS)):
        raise PrivateRefused('refused-level', BELOW_RULE.format(level=level, rule=rule, model=model, trust=trust))
    return Gate(level, trust, fields, provider_object, entry.model)


# -- marks above a path: --out, the result folder (D22, P6) ---------------------------------------------------------


def _at_or_below(path: Path, ceiling: Path) -> bool:
    try:
        top = os.path.normcase(os.path.abspath(ceiling))
        return os.path.commonpath([os.path.normcase(str(path)), top]) == top
    except ValueError:
        return False


def _marks(root: Path, store: StoreView) -> list[Mark]:
    try:
        marks = privacy.marks_at(root)
    except privacy.ConfigUnreadable:
        raise PrivateRefused('refused-out', CONFIG_UNREADABLE.format(config=root / privacy.CONFIG)) from None
    floor = store.floor_for_root(root) if store.trusted else None
    return marks + [Mark(root, pattern, privacy.level_value(level)) for pattern, level in
                    (floor.marks.items() if floor is not None else ())]


def _covering(path: str, store: StoreView) -> list[tuple[Mark, str]]:
    """Every written (and, with a trusted store, floor) mark of a root above `path` covering it, with `path`
    relative to that root; the walk stops at privacy.WALK_CEILING (tests)."""
    parts, ceiling = Path(path).parts, privacy.WALK_CEILING
    fold = sys.platform in ('win32', 'darwin')
    found = []
    for depth in range(len(parts) - 1, 0, -1):
        root = Path(*parts[:depth])
        if ceiling is not None and not _at_or_below(root, ceiling):
            break
        relative = '/'.join(parts[depth:])
        found += [(mark, relative) for mark in _marks(root, store) if privacy.matches(mark.pattern, relative, fold)]
    return found


def check_out(out: Path, store: StoreView) -> None:
    """D22: `--out` under a mark (lexical or real path) -> refused-out."""
    for candidate in dict.fromkeys((os.path.abspath(out), os.path.realpath(out))):
        if _covering(candidate, store):
            raise PrivateRefused('refused-out', OUT_PRIVATE.format(out=out))


def _nearest_folder(path: str, store: StoreView) -> tuple[Path | None, bool]:
    """(nearest folder F with F/pi-out under a mark covering `path`, whether any mark covers it)."""
    fold = sys.platform in ('win32', 'darwin')
    best: Path | None = None
    covering = _covering(path, store)
    for mark, relative in covering:
        segments = relative.split('/')
        for count in range(1, len(segments) + (1 if os.path.isdir(path) else 0)):
            prefix = '/'.join(segments[:count])
            if privacy.matches(mark.pattern, f'{prefix}/{RESULT_FOLDER}', fold):
                folder = mark.root / prefix
                best = folder if best is None or len(folder.parts) > len(best.parts) else best
                break
    return best, bool(covering)


def _in_project(path: str) -> bool:
    """A folder above `path` holds a PROJECT_MARKERS entry; the walk stops at privacy.WALK_CEILING (tests) and below
    the home folder (a home kept in git is no project, as sessions_files.project_root)."""
    ceiling, home = privacy.WALK_CEILING, os.path.normcase(os.path.abspath(Path.home()))
    for folder in Path(path).parents:
        if ceiling is not None and not _at_or_below(folder, ceiling):
            return False
        if os.path.normcase(str(folder)) == home:
            return False
        if any(os.path.lexists(folder / marker) for marker in PROJECT_MARKERS):
            return True
    return False


def result_dir(path: Path, run: str, store: StoreView) -> Path:
    """P6: `<F>/pi-out/<run>/`, F = the nearest marked folder covering `path` (the folder a file or glob mark covers
    is not one: refused); under no mark: inside a project (lexical or real path) refused (review M1: fail closed),
    outside every project (private-data rule 5) F = its folder. `store` = the gate's: its floor marks count (R24)."""
    covered = inside = False
    for candidate in dict.fromkeys((os.path.abspath(path), os.path.realpath(path))):
        folder, marked = _nearest_folder(candidate, store)
        if folder is not None:
            return folder / RESULT_FOLDER / run
        covered, inside = covered or marked, inside or _in_project(candidate)
    if covered:
        raise PrivateRefused('refused-out', RESULT_NEEDS_FOLDER.format(path=path))
    if inside:
        raise PrivateRefused('refused-out', RESULT_UNMARKED.format(path=path))
    return Path(os.path.abspath(path)).parent / RESULT_FOLDER / run


# -- the model file, the run prep (P11, P13) ------------------------------------------------------------------------


def write_model_file(agent_dir: Path, gate: Gate) -> tuple[Path, str]:
    """`<agent_dir>/models.json` = the gated provider and model only (P11); (its path, the sha256 of its bytes)."""
    agent_dir.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(gate.provider_object, indent=2, sort_keys=True) + '\n').encode('utf-8')
    path = agent_dir / PI_MODELS_FILE
    path.write_bytes(data)
    return path, hashlib.sha256(data).hexdigest()


def config_path(state: Path, run: str) -> Path:
    return Path(os.path.abspath(state)) / RUNS_FOLDER / f'{run}{CONFIG_SUFFIX}'


class PrivateRunPrep:
    """sessions_pi.RunPrep of a private run: no repo, clone, branch or commit; the run folder (the worker's cwd, PF17)
    and its agent dir under {pi_state}/private/, the private config beside the record."""

    def __init__(self, gate: Gate, args: argparse.Namespace, store: StoreView) -> None:
        self.gate, self.args, self.store = gate, args, store  # the store the gate judged: one per run (R24)
        self.source = Path(os.path.abspath(args.private))
        self.out = Path(os.path.abspath(args.out)) if args.out else None

    def locate(self, cwd: Path, project: Path) -> Path:
        return project  # no repository: the job's project stands for it in the model's project check

    def check(self, state: Path, resumed: dict[str, Any] | None) -> None:
        """Under start.lock: no resume; the model entry still the one the gate judged (review I1); no Pi context file
        above the run folders (Pi loads them from cwd up)."""
        if resumed is not None:
            raise Refusal(PRIVATE_RESUME)
        entry = load_models(state).entries.get(self.args.model)
        judged = self.gate.fields
        if entry is None or (entry.provider, entry.model, entry.billing) != (
                judged.provider, self.gate.pi_model, judged.billing):
            raise PrivateRefused('model-changed', MODEL_SWAPPED.format(name=self.args.model))
        folder = Path(os.path.abspath(state)) / PRIVATE_FOLDER
        for above in (folder, *folder.parents):
            for name in CONTEXT_FILES:
                if (above / name).is_file():
                    raise Refusal(CONTEXT_ABOVE.format(path=above / name))
        if not os.path.lexists(self.source):
            raise Refusal(SOURCE_MISSING.format(path=self.source))

    def fields(self) -> dict[str, Any]:
        """Record fields: code-made and enums only, never the path (spec D23); provider and piModel the gate's, over
        _refusals' re-read (review I1: the runner launches the model the gate judged)."""
        return {'private': True, 'want': self.args.want, 'level': self.gate.level, 'trust': self.gate.trust,
                'provider': self.gate.fields.provider, 'piModel': self.gate.pi_model}

    def prepare(self, state: Path, run: str) -> dict[str, Any]:
        base = Path(os.path.abspath(state)) / PRIVATE_FOLDER
        result = result_dir(self.source, run, self.store) if self.args.want == 'result' else None
        run_folder, agent_dir = base / run, base / f'{run}{AGENT_SUFFIX}'
        run_folder.mkdir(parents=True)  # one already there: OSError, the run never starts
        agent_dir.mkdir()
        _, digest = write_model_file(agent_dir, self.gate)
        config = {'runFolder': str(run_folder), 'source': str(self.source), 'trust': self.gate.trust,
                  'agentDir': str(agent_dir), 'modelSha256': digest, 'want': self.args.want,
                  'out': str(self.out) if self.out is not None else None,
                  'resultDir': str(result) if result is not None else None}
        path = config_path(state, run)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
        return {'agentDir': str(agent_dir)}  # the record's `where`: pi_argv's --agent-dir (PF11)

    def started_line(self, run: str, model: str, tier: str, where: dict[str, Any]) -> str:
        return f'{run}: Pi private run started ({model}, {tier}, --want {self.args.want}).'


def _argument_refusals(args: argparse.Namespace) -> None:
    if args.resume:
        raise Refusal(PRIVATE_RESUME)
    if args.want is None:
        raise Refusal(WANT_NEEDED)
    if args.test is not None:
        raise Refusal(TEST_PRIVATE)
    if args.want in ('stand-in', 'headers'):
        if Path(args.private).suffix.casefold() not in TABULAR:
            raise Refusal(TABULAR_ONLY.format(want=args.want, path=args.private))
        if args.out is None:
            raise Refusal(OUT_NEEDED.format(want=args.want))


def prepare_private(root: Path, env: Mapping[str, str], args: argparse.Namespace, state: Path) -> PrivateRunPrep:
    """`pi run --private`: argument refusals, the gate on this machine's store and installed settings, --out and the
    result folder checked; before any job check. `root` (the config root) finds the session's project; paths are
    cwd-relative."""
    from sessions_directory import find_caller  # lazy: it imports the pi parts after this one
    _argument_refusals(args)
    session_project = find_caller(root, env, need_records=False).root  # its record's cwd: the shell's may have moved
    for project in dict.fromkeys((session_project, project_root(Path.cwd()))):  # final M1: either one on -> refused
        privacy_sandbox.refuse_sandboxed(env, project)  # T19: before 'not there' (a sandbox may hide it)
    source = Path(os.path.abspath(args.private))
    if not os.path.lexists(source):
        raise Refusal(SOURCE_MISSING.format(path=source))
    store = privacy.current_store()
    gated = gate(source, args.model, state, store, config_root(env) / 'settings.json')
    if args.out is not None:
        check_out(Path(args.out), store)
    if args.want == 'result':
        result_dir(source, 'check', store)
    return PrivateRunPrep(gated, args, store)


# -- verbs on a private run -----------------------------------------------------------------------------------------


def is_private(state: Path, run: str) -> bool:
    if not isinstance(run, str) or not RUN.fullmatch(run):
        return False
    view = read_run(state, run)
    return (view is not None and view.record.get('private') is True) or os.path.lexists(config_path(state, run))


def _count(value: object) -> str:
    """A count or size the runner wrote: an int (bool excluded); anything else (a record edited by hand) -> `?`."""
    return str(value) if type(value) is int and value >= 0 else '?'


def _output_line(output: object) -> str:
    entry = output if isinstance(output, dict) else {}
    name, size, rows = entry.get('name'), _count(entry.get('bytes')), entry.get('rows')
    shown = name if isinstance(name, str) and _shown_name(name) == name else '(name withheld)'
    if rows is None:
        counted = 'rows not counted'
    elif isinstance(rows, list) and all(_count(row) != '?' for row in rows):
        counted = 'rows per sheet ' + (', '.join(str(row) for row in rows) or 'none')
    else:
        counted = 'rows per sheet ?'
    return f'Output {shown}: ' + (f'{size} bytes' if size != '?' else 'size ?') + f'; {counted}.'


def status_lines(record: Mapping[str, Any]) -> list[str]:
    """`pi status` lines of a private run (D23, final I1): the hand-over's code-made fields (`handed`, `result`), each
    re-checked against its shape, so a record edited by hand prints no text of its own."""
    lines = []
    handed = record.get('handed')
    if isinstance(handed, dict):
        file = handed.get('file') if handed.get('file') in (STAND_IN_FILE, HEADERS_FILE) else '(file unknown)'
        lines.append(f'Handed {file}: sheets {_count(handed.get("sheets"))}, columns {_count(handed.get("columns"))}, '
                     f'rows {_count(handed.get("rows"))}.')
    result = record.get('result')
    if isinstance(result, dict):
        error = result.get('error') if result.get('error') in ERROR_CLASSES else 'unknown'
        test_exit = result.get('testExit')
        tested = 'none' if test_exit is None else str(test_exit) if type(test_exit) is int else '?'
        lines.append(f'Result: error {error}; test exit {tested}.')
        outputs = result.get('outputs')
        lines.extend(_output_line(output) for output in (outputs if isinstance(outputs, list) else []))
    return lines


def refuse_verb(state: Path, verb: str, run: str) -> None:
    """D23: report, diff, verdict and land hand a run's work to Claude: refused on a private run."""
    if is_private(state, run):
        raise Refusal(PRIVATE_VERB.format(verb=verb, run=run))


def clean_private(state: Path, run: str) -> list[str]:
    """`pi clean`: the run folder, agent dir and private config; what went, for the clean line ([] for a clone run)."""
    if not isinstance(run, str) or not RUN.fullmatch(run):
        return []
    from sessions_pi_land import remove_tree  # lazy: sessions_pi_land imports this module
    base = Path(os.path.abspath(state)) / PRIVATE_FOLDER
    removed = []
    for path, what in ((base / run, 'private run folder'), (base / f'{run}{AGENT_SUFFIX}', 'private agent folder'),
                       (config_path(state, run), 'private config')):
        if os.path.lexists(path):
            remove_tree(str(path))
            removed.append(f'{what} {path.name}')
    return removed
