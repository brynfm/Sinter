"""`pi propose VERB ...` (j299 T7; plan R1, R2, R3, R5, R20, R21, R23, R30): a session's item-level proposal, checked
by code and written to {claude}/sinter/pi-proposals/<id>.json; the owner applies it later in a terminal with a typed
yes (`pi apply ID`, T8). Verbs and flags fixed here (PROPOSAL_VERBS), each expanding to fixed steps (sessions.py
commands). Id = first 32 hex of sha256(canonical body without id and ask); the file is created exclusive, never
overwritten. load_proposal re-checks the hash and re-derives every step from the stored flags, embedded files and
facts: a file written past pi propose gains nothing pi propose refuses (R23; no guard protects the folder, owner
decision 2026-12-17 guard cut). Content rules (R2, R3, R5, R30): sessions_pi_propose_rules. Part of sessions.py, one
module per area (j207)."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, NamedTuple, NoReturn

import outside_hook_core as core
import sessions_pi_local_cli
from sessions_base import RUN_MAX, Refusal, config_root
from sessions_pi_local import NAME as LOCAL_NAME, _is_private, is_loopback, key_path, start_refusal
from sessions_pi_propose_rules import (MODEL_FLAGS, StartFlag, allowed_flags, as_fetched, install_argv_refusal,
                                       installed_manifest, loads_strict, pi_fields, read_files, same_path, shown,
                                       start_flags, start_list, text_refusal, with_context)
from sessions_pi_state import JOB

__all__ = ['PROPOSAL_VERBS', 'Step', 'Proposal', 'PROPOSALS_DIR', 'make_proposal', 'body_hash', 'save_proposal',
           'load_proposal', 'ask_command', 'ask_text', 'run_propose', 'add_propose_parser', 'argv_of',
           'install_argv_refusal', 'StartFlag', 'text_refusal', 'shown']

PROPOSALS_FOLDER = 'pi-proposals'
SCHEMA = 1
ID = re.compile(r'[0-9a-f]{32}')
WHOLE = re.compile(r'[0-9]{1,9}')
API = 'openai-completions'
ASK_WORDS = frozenset({'pi', 'apply', 'propose', '--status'})
ASK_TEXT_MOST = 300
WINDOWS_ASK = re.compile(r'& "([^"`$]+)" "([^"`$]+)" (.+)')

UNKNOWN_VERB = '{verb!r} is not a proposal verb: one of {verbs}.'
NO_VERB = 'pi propose needs a verb: one of {verbs}.'
BAD_FLAGS = 'pi propose {verb}: {detail}.'
BAD_NUMBER = '{flag} {value!r}: a whole number, ASCII digits.'
BAD_JOB = '--job {value!r}: a job id, such as j12.'
BAD_PORT = '--port {value}: a port, 1 to 65535.'
CONTEXT_RANGE = '--context {value}: a whole number of tokens from contextFloor ({floor}) to {standard}.'
TRUST_NEEDED = '{destination}: no trust default for {url}: give --trust open, org or machine.'
SIZE_UNKNOWN = ('The server does not say how big {name} is: a proposal shows the size before the yes, so it is not '
                'proposed.')
SIZE_FAILED = 'The size of {name} could not be read ({detail}): not proposed; propose it again later.'
TO_NOT_MODELS = '--to places model files only: a runner zip unzips under <localRoot>/runners/<name>.'
KEY_CHOICE = ('adopt-server needs --keyless (a server here that takes no key) or --key-prompt (pi apply asks the key '
              'in your terminal), one of them.')
MODEL_GROUP_ALONE = '--thinking, --fix-rounds, the caps and --project go with --add-model NAME: the entry they set up.'
ADD_MODEL_NEEDS = '--add-model needs --thinking LEVEL and --fix-rounds N.'
PROJECT_NEEDED = 'add-endpoint carries data off this machine: --add-model NAME with its projects (--project, once each).'
PROJECT_NOT_FULL = '--project {path}: a full path.'
FIX_ROUNDS_NEEDED = 'A budget step sets a new budget: --fix-rounds N with --monthly-usd / --max-run-usd.'
ENTRY_REFUSED = 'The model entry is refused: {detail}.'
BUDGET_REFUSED = 'The budget is refused: {detail}.'
CAP_LOCAL = 'Budget refused: {provider} is a local provider: no spend, so no USD cap (R21).'
NO_PROPOSAL = 'No proposal {id} in {folder}.'
BAD_ID = '{id!r} is not a proposal id: 32 hex digits.'
PROPOSAL_ALTERED = ('Proposal {id} was changed after pi propose wrote it, or does not pass its checks now ({detail}): '
                    'nothing applied. Propose it again.')
FACTS_NOW = 'its recorded context or memory line is not what this machine gives now'
STATUS_ALONE = 'pi propose --status ID takes no verb: it reads one proposal\'s state.'
UNSAFE_ASK_WORD = '{word!r}: an ask command takes fixed verbs, a 32-hex proposal id or a name only.'
UNSAFE_ASK_PATH = ('{path}: an ask command path is printable ASCII only (as an ask is), on Windows with no quote, '
                   'backtick or $.')
ASK_TOO_LONG = 'The ask command would be longer than {most} characters: an ask holds at most that.'
ADOPT_LOCAL_ONLY = ('adopt-server takes a server on this machine or the local network (a loopback or private address): '
                    '{url} is neither. An endpoint elsewhere goes through add-endpoint.')


# -- the verbs ----------------------------------------------------------------------------------------------------------


class Flag(NamedTuple):
    flag: str
    kind: str  # value | switch | many | trust
    required: bool = False

    @property
    def dest(self) -> str:
        return self.flag.lstrip('-').replace('-', '_')


def _value(flag: str, required: bool = False) -> Flag:
    return Flag(flag, 'value', required)


MODEL_GROUP = (_value('--add-model'), _value('--thinking'), _value('--fix-rounds'), _value('--max-turns'),
               _value('--max-minutes'), _value('--idle-minutes'), Flag('--project', 'many'))
COUNT_FLAGS = ('--max-turns', '--max-minutes', '--idle-minutes')
JOB_FLAG = _value('--job')
PROPOSAL_VERBS: dict[str, tuple[Flag, ...]] = {
    'adopt-server': (_value('--name', True), _value('--base-url', True), _value('--alias', True),
                     Flag('--keyless', 'switch'), Flag('--key-prompt', 'switch'), Flag('--trust', 'trust'),
                     *MODEL_GROUP, JOB_FLAG),
    'add-endpoint': (_value('--name', True), _value('--base-url', True), _value('--alias', True),
                     Flag('--private-ok', 'switch'), Flag('--trust', 'trust', True), *MODEL_GROUP, JOB_FLAG),
    'add-model': (_value('--name', True), _value('--model', True), _value('--thinking', True),
                  Flag('--project', 'many'), _value('--at-once'), _value('--monthly-usd'), _value('--max-run-usd'),
                  _value('--fix-rounds'), Flag('--trust', 'trust', True), JOB_FLAG),
    'fetch': (_value('--name', True), _value('--url', True), _value('--sha256', True), _value('--companion-url'),
              _value('--companion-sha256'), _value('--to'), _value('--context'), _value('--memory-gb'), JOB_FLAG),
    'install-model': (_value('--name', True), _value('--alias', True), _value('--port', True),
                      _value('--start-file', True), _value('--pi-file', True), _value('--runner-artefact', True),
                      _value('--model-artefact', True), _value('--context'), _value('--memory-gb'),
                      Flag('--trust', 'trust'), *MODEL_GROUP, JOB_FLAG),
    'remove': (_value('--name'), Flag('--drop-identity', 'switch'), _value('--artefact'), JOB_FLAG),  # T9 (I4)
}
NUMBER_FLAGS = frozenset({'--port', '--context', '--fix-rounds', '--max-turns', '--max-minutes', '--idle-minutes',
                          '--at-once'})
HELP = {'adopt-server': 'a local server found running (always-on): setup, [model, budget], trust',
        'add-endpoint': 'a company OpenAI-compatible endpoint (always-on, key asked at apply): setup, model, budget, '
                        'trust',
        'add-model': 'a model of a provider Pi holds a login for: model, [budget], trust',
        'fetch': 'one artefact (a model file, or a runner build: zip + companion zip) over https, size shown',
        'install-model': 'an on-demand local model from fetched artefacts: setup --fit, [model, budget], trust',
        'remove': "a local entry (--name) or an unused artefact (--artefact): Sinter's own files only, paths and "
                  'sizes shown'}


def _flags_onto(parser: argparse.ArgumentParser, verb: str) -> None:
    from sessions_trust import TRUSTS  # lazy: the privacy module is not needed to list verbs
    for spec in PROPOSAL_VERBS[verb]:
        if spec.kind == 'switch':
            parser.add_argument(spec.flag, action='store_true')
        elif spec.kind == 'many':
            parser.add_argument(spec.flag, action='append', required=spec.required)
        elif spec.kind == 'trust':
            parser.add_argument(spec.flag, choices=TRUSTS, required=spec.required)
        else:
            parser.add_argument(spec.flag, required=spec.required)


def add_propose_parser(verbs: argparse._SubParsersAction) -> None:
    """`pi propose VERB ...` and `pi propose --status ID` on the pi parser's verbs."""
    propose = verbs.add_parser('propose', help='a proposal the owner applies in a terminal (pi apply ID); any caller')
    propose.add_argument('--status', metavar='ID', help="a proposal's state: waiting, partly applied, applied")
    kinds = propose.add_subparsers(dest='propose_verb')
    for verb in PROPOSAL_VERBS:
        _flags_onto(kinds.add_parser(verb, help=HELP[verb], allow_abbrev=False), verb)


class _Parser(argparse.ArgumentParser):
    """Errors raise Refusal, never exit: a proposal's flags are checked in process (make and load)."""

    def error(self, message: str) -> NoReturn:
        raise Refusal(BAD_FLAGS.format(verb=self.prog, detail=message))


def _parse(verb: str, argv: Sequence[str]) -> argparse.Namespace:
    if verb not in PROPOSAL_VERBS:
        raise Refusal(UNKNOWN_VERB.format(verb=verb, verbs=', '.join(PROPOSAL_VERBS)))
    parser = _Parser(prog=verb, allow_abbrev=False, add_help=False)
    _flags_onto(parser, verb)
    args = parser.parse_args(list(argv))
    for spec in PROPOSAL_VERBS[verb]:
        value = getattr(args, spec.dest)
        if spec.flag in NUMBER_FLAGS and value is not None and not WHOLE.fullmatch(value):
            raise Refusal(BAD_NUMBER.format(flag=spec.flag, value=value))
    if args.job is not None and not JOB.fullmatch(args.job):
        raise Refusal(BAD_JOB.format(value=args.job))
    return args


def argv_of(verb: str, args: argparse.Namespace) -> list[str]:
    """The verb's flags from a parsed namespace, in PROPOSAL_VERBS order: one item proposed twice = one body."""
    argv: list[str] = []
    for spec in PROPOSAL_VERBS[verb]:
        value = getattr(args, spec.dest, None)
        if spec.kind == 'switch':
            argv.extend([spec.flag] if value else [])
        elif spec.kind == 'many':
            argv.extend(word for item in value or [] for word in (spec.flag, item))
        elif value is not None:
            argv.extend((spec.flag, value))
    return argv


# -- steps --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """One sessions.py command pi apply runs, as words after `sessions.py`. `start` and `pi` (local setup): the
    embedded start list ({keyFile} unfilled) and Pi provider fields, passed to setup_from, never re-read from disk.
    `uses` (R19): the artefacts the entry runs. `key_prompt` (R3): apply asks the key (getpass), writes
    key_path(env, NAME) and adds `--key-file` that path."""
    command: tuple[str, ...]
    start: tuple[str, ...] | None = None
    pi: dict[str, Any] | None = field(default=None, hash=False)
    uses: tuple[str, ...] = ()
    key_prompt: bool = False

    def data(self) -> dict[str, Any]:
        return {'command': list(self.command), 'start': None if self.start is None else list(self.start),
                'pi': self.pi, 'uses': list(self.uses), 'keyPrompt': self.key_prompt}


def _step_from(data: dict[str, Any]) -> Step:
    """A recorded step, after load_proposal found it equal to the derived one."""
    start = data['start']
    return Step(tuple(data['command']), None if start is None else tuple(start), data['pi'], tuple(data['uses']),
                data['keyPrompt'])


def _strings(value: object, what: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f'{what} is not a list of strings')
    return value


def _step_args(command: Sequence[str]) -> argparse.Namespace:
    """`command` read by the real parsers of pi local, pi models and trust: what apply will run, parsed the same way."""
    import sessions_pi_models
    import sessions_trust_cli
    parser = _Parser(prog='sessions.py', allow_abbrev=False)
    commands = parser.add_subparsers(dest='command')
    verbs = commands.add_parser('pi').add_subparsers(dest='pi_verb')
    sessions_pi_models.add_models_parser(verbs)
    sessions_pi_local_cli.add_local_parser(verbs)
    sessions_trust_cli.add_trust_parser(commands)
    with contextlib.redirect_stderr(io.StringIO()):
        return parser.parse_args(list(command))


def _setup_checked(env: Mapping[str, str], command: Sequence[str], start: Sequence[str] | None,
                   uses: tuple[str, ...], key_prompt: bool) -> None:
    """setup's own refusals on the step (name, URL, mode, keyless, key): the same code apply's setup runs first."""
    args = _step_args(command)
    if key_prompt:
        args.key_file = str(key_path(env, args.name))
    refusal = sessions_pi_local_cli._setup_refusal(args, None if start is None else list(start), uses)
    if refusal is not None:
        raise Refusal(refusal)


def _trust_step(destination: str, given: str | None, url: str | None, keyless: bool) -> Step:
    """`trust set DEST L`: --trust, else the shipped default for the URL (S1 default_trust); none -> TRUST_NEEDED."""
    trust = given
    if trust is None and url is not None:
        from outside_hook_privacy import DestinationFields
        from sessions_trust import TRUST_DEFAULTS_FILE, default_trust
        fields = DestinationFields('pi', destination.split(':', 1)[1], url, API, (), keyless=keyless)
        trust = default_trust(fields, None, TRUST_DEFAULTS_FILE)
    if trust is None:
        raise Refusal(TRUST_NEEDED.format(destination=destination, url=url or 'it'))
    command = ('trust', 'set', destination, trust)
    _step_args(command)
    return Step(command)


def _budget_checked(provider: str, command: Sequence[str], local: bool, loopback: bool) -> Step:
    """budget_from (R21) on the values the budget step's own parser gives."""
    from sessions_pi_models import BUDGET_FLAGS
    from sessions_pi_state import budget_from
    args = _step_args(command)
    data = {key: getattr(args, option) for option, key in BUDGET_FLAGS if hasattr(args, option)}
    try:
        budget_from(provider, data, local=local, loopback=loopback)
    except ValueError as error:
        raise Refusal(BUDGET_REFUSED.format(detail=error)) from None
    return Step(tuple(command))


def _entry_checked(command: Sequence[str]) -> Step:
    from sessions_pi_state import entry_from
    args = _step_args(command)
    try:
        entry_from({'name': args.name, 'model': args.model, 'thinking': args.thinking, 'atOnce': args.at_once,
                    'projects': args.project or [], 'billing': 'key'})
    except ValueError as error:
        raise Refusal(ENTRY_REFUSED.format(detail=error)) from None
    return Step(tuple(command))


def _project_words(args: argparse.Namespace) -> list[str]:
    for path in args.project or []:
        if not os.path.isabs(path):
            raise Refusal(PROJECT_NOT_FULL.format(path=path))
    return [word for path in args.project or [] for word in ('--project', path)]


def _model_steps(args: argparse.Namespace, name: str, alias: str, loopback: bool) -> list[Step]:
    """The model group: `pi models add` and `pi models budget` for a local entry (R21: count caps required on
    loopback, optional off it; no USD flag exists here)."""
    caps = [(flag, getattr(args, flag.lstrip('-').replace('-', '_'))) for flag in COUNT_FLAGS]
    if args.add_model is None:
        if args.thinking or args.fix_rounds or args.project or any(value for _, value in caps):
            raise Refusal(MODEL_GROUP_ALONE)
        return []
    if args.thinking is None or args.fix_rounds is None:
        raise Refusal(ADD_MODEL_NEEDS)
    add = _entry_checked(('pi', 'models', 'add', args.add_model, '--model', f'{name}/{alias}', '--thinking',
                          args.thinking, *_project_words(args)))
    budget = ('pi', 'models', 'budget', name, '--fix-rounds', args.fix_rounds,
              *(word for flag, value in caps if value is not None for word in (flag, value)))
    return [add, _budget_checked(name, budget, True, loopback)]


# -- expansion per verb -------------------------------------------------------------------------------------------------


Facts = dict[str, Any]
Expanded = tuple[Facts, list[Step], list[str]]


def _always_on(env: Mapping[str, str], args: argparse.Namespace, key_prompt: bool, private_ok: bool) -> Expanded:
    """adopt-server and add-endpoint: local setup always-on; [models add, budget]; trust set local:NAME."""
    command = ('pi', 'local', 'setup', args.name, '--mode', 'always-on', '--alias', args.alias, '--base-url',
               args.base_url, *(['--keyless'] if args.keyless else []), *(['--private-ok'] if private_ok else []))
    _setup_checked(env, command, None, (), key_prompt)
    steps = [Step(command, key_prompt=key_prompt)]
    steps += _model_steps(args, args.name, args.alias, is_loopback(args.base_url))
    steps.append(_trust_step(f'local:{args.name}', args.trust, args.base_url, args.keyless))
    return {}, steps, []


def _adopt(env: Mapping[str, str], args: argparse.Namespace) -> Expanded:
    if args.keyless == args.key_prompt:
        raise Refusal(KEY_CHOICE)
    if not (is_loopback(args.base_url) or _is_private(args.base_url)):  # T7-8: no key prompt off-network here
        raise Refusal(ADOPT_LOCAL_ONLY.format(url=args.base_url))
    return _always_on(env, args, args.key_prompt, False)


def _endpoint(env: Mapping[str, str], args: argparse.Namespace) -> Expanded:
    if args.add_model is None or not args.project:
        raise Refusal(PROJECT_NEEDED)
    args.keyless = False
    return _always_on(env, args, True, args.private_ok)


def _add_model(env: Mapping[str, str], args: argparse.Namespace) -> Expanded:
    """add-model: models add; [budget] (a new budget: --fix-rounds with the USD caps); trust set pi:NAME."""
    from sessions_pi_local import loopback_of
    from sessions_pi_state import load_models, state_dir
    steps = [_entry_checked(('pi', 'models', 'add', args.name, '--model', args.model, '--thinking', args.thinking,
                             *(['--at-once', args.at_once] if args.at_once is not None else []),
                             *_project_words(args)))]
    provider = args.model.split('/', 1)[0]
    local = load_models(state_dir(env)).local
    usd = [(flag, value) for flag, value in (('--monthly-usd', args.monthly_usd), ('--max-run-usd', args.max_run_usd))
           if value is not None]
    if usd and provider in local:
        raise Refusal(CAP_LOCAL.format(provider=provider))
    if usd and args.fix_rounds is None:
        raise Refusal(FIX_ROUNDS_NEEDED)
    if args.fix_rounds is not None:
        budget = ('pi', 'models', 'budget', provider, '--fix-rounds', args.fix_rounds,
                  *(word for pair in usd for word in pair))
        steps.append(_budget_checked(provider, budget, provider in local, loopback_of(local, provider)))
    steps.append(_trust_step(f'pi:{args.name}', args.trust, None, False))
    return {}, steps, []


def _fetch_namespace(args: argparse.Namespace, sizes: Sequence[int | None]) -> argparse.Namespace:
    companion = sizes[1] if len(sizes) > 1 else None
    return argparse.Namespace(name=args.name, url=args.url, sha256=args.sha256, unzip_to=None, to=args.to,
                              size=None if sizes[0] is None else str(sizes[0]), companion_url=args.companion_url,
                              companion_sha256=args.companion_sha256,
                              companion_size=None if companion is None else str(companion),
                              context=args.context, memory_gb=args.memory_gb, yes=False)


def _fetch(args: argparse.Namespace, facts: Facts | None) -> Expanded:
    """fetch (R4a, R5): one local fetch step with --size (and --companion-size) as shown; a model file
    memory-checked before the proposal (R7, R27)."""
    import sessions_pi_local_estimate as estimate
    import sessions_pi_local_fetch as fetch
    request = fetch._request(_fetch_namespace(args, [None, None]))
    if args.to is not None and not request.model:
        raise Refusal(TO_NOT_MODELS)
    recorded = facts
    sizes = [_size(fetch, source) for source in request.sources] if facts is None else facts.get('sizes')
    if (recorded is not None and set(recorded) != {'sizes', 'memory'}) or not isinstance(sizes, list) \
            or len(sizes) != len(request.sources) or not all(type(size) is int and size >= 0 for size in sizes):
        raise ValueError('facts are not the sizes and memory line pi propose records')
    memory_line = None  # sizes stay as recorded (fetch reads them again); memory measured at every call (T7-3)
    if request.model:
        memory = estimate.machine_memory()
        if request.memory_gb is not None:
            memory = estimate.memory_given(memory, request.memory_gb)
        refusal = estimate.pre_download_refusal(request.source.name, sizes[0], request.context, memory)
        if refusal is not None:
            raise Refusal(refusal)
        memory_line = estimate.summary_line(memory)
    facts = {'sizes': sizes, 'memory': memory_line}
    if recorded is not None and recorded != facts:
        raise ValueError(FACTS_NOW)
    fetch._request(_fetch_namespace(args, sizes))  # the step's own flags, as fetch reads them
    command = ['pi', 'local', 'fetch', *argv_of('fetch', argparse.Namespace(**{**vars(args), 'job': None})),
               '--size', str(sizes[0]), *(['--companion-size', str(sizes[1])] if len(sizes) > 1 else [])]
    lines = [f'{source.name}: {size:,} bytes from {source.url}' for source, size in zip(request.sources, sizes)]
    return facts, [Step(tuple(command))], lines + ([memory_line] if memory_line else [])


def _size(fetch: Any, source: Any) -> int:
    try:
        size = fetch.URL_SIZE(source.url)
    except fetch.NETWORK as error:
        detail = str(error).splitlines()[0] if str(error) else type(error).__name__
        raise Refusal(SIZE_FAILED.format(name=source.name, detail=detail)) from None
    if size is None:
        raise Refusal(SIZE_UNKNOWN.format(name=source.name))
    return int(size)


def _install(env: Mapping[str, str], args: argparse.Namespace, files: Facts, facts: Facts | None) -> Expanded:
    """install-model (R2, R5): local setup on-demand --fit from the embedded start (its -c set by the R2 rule) and Pi
    fields; uses runner + model; [models add, budget]; trust set local:NAME."""
    import sessions_pi_local_estimate as estimate
    import sessions_pi_local_fit as fit
    start, fields = start_list(files.get('start'), args.start_file), pi_fields(files.get('pi'), args.pi_file)
    if set(files) != {'start', 'pi'}:
        raise ValueError('files are not the start list and Pi fields')
    port = int(args.port)
    if not 1 <= port <= 65535:
        raise Refusal(BAD_PORT.format(value=args.port))
    runner = installed_manifest(env, args.runner_artefact, 'runner', '--runner-artefact')
    model = installed_manifest(env, args.model_artefact, 'model', '--model-artefact')
    flags = allowed_flags()
    refusal = install_argv_refusal(start, runner.files, model.files, port, flags) or start_refusal(start)
    if refusal is not None:
        raise Refusal(refusal)
    model_path = next(item.value or '' for item in start_flags(start, flags) if item.name in MODEL_FLAGS)
    runner_file = next(each for each in runner.files if same_path(start[0], each.path))
    model_file = next(each for each in model.files if same_path(model_path, each.path))
    for item in (runner_file, model_file):
        as_fetched(item)
    floor, standard = int(fit.local_limit('contextFloor')), estimate.STANDARD_CONTEXT
    asked = int(args.context) if args.context is not None else standard
    if not floor <= asked <= standard:
        raise Refusal(CONTEXT_RANGE.format(value=asked, floor=floor, standard=standard))
    memory = estimate.machine_memory()  # T7-3: measured at every call (propose and load), never read from the file
    if args.memory_gb is not None:
        import sessions_pi_local_fetch as fetch
        memory = estimate.memory_given(memory, fetch._memory_gb(args.memory_gb) or 0.0)
    context = standard if memory.fit_measures else asked  # R2 [d335 I1]: never forced where --fit cannot measure
    refusal = estimate.pre_download_refusal(args.model_artefact, model_file.size, context, memory)
    if refusal is not None:
        raise Refusal(refusal)
    measured: Facts = {'context': context, 'memory': estimate.summary_line(memory)}
    if facts is not None and facts != measured:
        raise ValueError(FACTS_NOW)
    facts = measured
    base_url = f'http://127.0.0.1:{port}/v1'
    command = ('pi', 'local', 'setup', args.name, '--mode', 'on-demand', '--alias', args.alias, '--base-url', base_url,
               '--fit', *(['--memory-gb', args.memory_gb] if args.memory_gb is not None else []))
    sized = tuple(with_context(start, context, flags))
    uses = (args.runner_artefact, args.model_artefact)
    _setup_checked(env, command, sized, uses, False)
    setup_args = _step_args(command)
    sessions_pi_local_cli._pi_entry(setup_args, args.name, fields)  # setup's own Pi entry rules
    steps = [Step(command, start=sized, pi=fields, uses=uses)]
    steps += _model_steps(args, args.name, args.alias, True)
    steps.append(_trust_step(f'local:{args.name}', args.trust, base_url, False))
    lines = [f'runner {args.runner_artefact}: {runner_file.path} ({runner_file.size:,} bytes, sha256 as fetched)',
             f'model {args.model_artefact}: {model_file.path} ({model_file.size:,} bytes, sha256 as fetched)',
             f'start -c {context}', facts['memory']]
    return facts, steps, lines


def _expand(env: Mapping[str, str], verb: str, args: argparse.Namespace, files: dict[str, Any],
            facts: Facts | None) -> Expanded:
    """The verb's steps and shown lines; `facts` None = measured now; else recorded URL sizes kept and memory, context
    measured again: a recorded fact differing -> ValueError (FACTS_NOW)."""
    if verb == 'fetch':
        if files != {}:
            raise ValueError('fetch records no files')
        return _fetch(args, facts)
    if verb == 'install-model':
        return _install(env, args, files, facts)
    if verb == 'remove':  # T9: the list as shown recorded; apply deletes only paths on it and in the rules then
        import sessions_pi_remove  # call time: it imports the propose rules
        if files != {}:
            raise ValueError('remove records no files')
        recorded, command, lines = sessions_pi_remove.proposal_row(env, args.name, args.artefact,
                                                                   args.drop_identity, facts)
        return recorded, [Step(command)], lines
    if facts not in (None, {}) or files != {}:
        raise ValueError(f'{verb} records no files or facts')
    return {'adopt-server': _adopt, 'add-endpoint': _endpoint, 'add-model': _add_model}[verb](env, args)


# -- the proposal -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Proposal:
    id: str
    verb: str
    argv: tuple[str, ...]
    files: dict[str, Any] = field(hash=False)
    facts: dict[str, Any] = field(hash=False)
    steps: tuple[Step, ...]
    lines: tuple[str, ...]
    root: str
    job: str | None
    ask: str

    def body(self) -> dict[str, Any]:
        return {'schema': SCHEMA, 'verb': self.verb, 'argv': list(self.argv), 'files': self.files, 'facts': self.facts,
                'steps': [step.data() for step in self.steps], 'lines': list(self.lines), 'root': self.root,
                'job': self.job}

    def text(self) -> str:
        return json.dumps({**self.body(), 'id': self.id, 'ask': self.ask}, indent=2, sort_keys=True,
                          ensure_ascii=True) + '\n'


BODY_KEYS = frozenset({'schema', 'verb', 'argv', 'files', 'facts', 'steps', 'lines', 'root', 'job'})


def PROPOSALS_DIR(env: Mapping[str, str]) -> Path:  # noqa: N802 -- the plan's name (R23)
    """{claude}/sinter/pi-proposals (R23): the Sinter state folder under Claude Code's config folder."""
    return core.state_dir(config_root(env)) / PROPOSALS_FOLDER


def body_hash(body: Mapping[str, Any]) -> str:
    """First 32 hex of sha256 over the canonical JSON of the body without `id` and `ask` (the ask names the id)."""
    data = {key: value for key, value in body.items() if key not in ('id', 'ask')}
    canonical = json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(canonical.encode('ascii')).hexdigest()[:32]


def installed_script(env: Mapping[str, str]) -> str:
    return str(config_root(env) / 'skills' / 'sessions' / 'sessions.py')


def ask_command(*words: str, python: str | None = None, script: str | None = None,
                windows: bool | None = None) -> str:
    """R20: `& "<python>" "<script>" words` on Windows (PowerShell 5.1 too), POSIX shlex-quoted; words fixed verbs, a
    32-hex id or a NAME only, else ValueError."""
    python = sys.executable if python is None else python
    script = installed_script(os.environ) if script is None else script
    windows = sys.platform == 'win32' if windows is None else windows
    for word in words:
        if word not in ASK_WORDS and not ID.fullmatch(word) and not LOCAL_NAME.fullmatch(word):
            raise ValueError(UNSAFE_ASK_WORD.format(word=word))
    for path in (python, script):  # T7-6: run_ask's printable-ASCII rule (PowerShell reads U+2018-201E as quotes)
        if not all(' ' <= char <= '~' for char in path) or (windows and any(char in path for char in '"`$')):
            raise ValueError(UNSAFE_ASK_PATH.format(path=ascii(path)))
    command = ' '.join([f'& "{python}" "{script}"', *words]) if windows else shlex.join([python, script, *words])
    if len(command) > RUN_MAX:
        raise ValueError(ASK_TOO_LONG.format(most=RUN_MAX))
    return command


def _ask_matches(ask: object, proposal_id: str) -> bool:
    """The recorded ask is ask_command('pi', 'apply', id) with some python and sessions.py: nothing else."""
    if not isinstance(ask, str):
        return False
    words = ['pi', 'apply', proposal_id]
    found = WINDOWS_ASK.fullmatch(ask)
    try:
        if found is not None and found.group(3).split(' ') == words:
            python, script, windows = found.group(1), found.group(2), True
        else:
            parts = shlex.split(ask)
            if len(parts) != 5 or parts[2:] != words:
                return False
            python, script, windows = parts[0], parts[1], False
        return script.endswith('sessions.py') and ask_command(*words, python=python, script=script,
                                                              windows=windows) == ask
    except ValueError:
        return False


def make_proposal(env: Mapping[str, str], verb: str, argv: Sequence[str], now: datetime, root: Path) -> Proposal:
    """A checked proposal (not yet saved): flags parsed, every string R30-checked, files embedded, sizes and memory
    measured, steps expanded. `now` stays out of the body: one item proposed twice is one proposal."""
    del now  # T8 records its own times in the apply marker
    if verb not in PROPOSAL_VERBS:
        raise Refusal(UNKNOWN_VERB.format(verb=verb, verbs=', '.join(PROPOSAL_VERBS)))
    refusal = text_refusal('pi propose ' + verb, list(argv)) or text_refusal('project root', str(root))
    if refusal is not None:
        raise Refusal(refusal)
    args = _parse(verb, argv)
    files = read_files(args.start_file, args.pi_file) if verb == 'install-model' else {}
    refusal = text_refusal('--start-file / --pi-file', files)
    if refusal is not None:
        raise Refusal(refusal)
    facts, steps, lines = _expand(env, verb, args, files, None)
    refusal = text_refusal('a shown line', lines)
    if refusal is not None:
        raise Refusal(refusal)
    draft = Proposal('', verb, tuple(argv_of(verb, args)), files, facts, tuple(steps), tuple(lines),
                     str(Path(root).absolute()), args.job, '')
    proposal_id = body_hash(draft.body())
    try:  # T7-6: before the save, so an unusable ask leaves no proposal behind
        ask = ask_command('pi', 'apply', proposal_id, script=installed_script(env))
    except ValueError as error:
        raise Refusal(str(error)) from None
    return Proposal(proposal_id, verb, draft.argv, files, facts, draft.steps, draft.lines, draft.root, args.job, ask)


def save_proposal(env: Mapping[str, str], proposal: Proposal) -> Path:
    """Written whole to a temp file, then hard-linked to <id>.json: exclusive, never overwritten, never half there (a
    killed write leaves only a temp file, T7-10). The same body there already = reused; anything else under its id ->
    PROPOSAL_ALTERED."""
    folder = PROPOSALS_DIR(env)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{proposal.id}.json'
    handle, temporary = tempfile.mkstemp(prefix=f'.{proposal.id}.', suffix='.tmp', dir=folder)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(proposal.text())
        os.link(temporary, path)
        return path
    except FileExistsError:
        pass
    finally:
        Path(temporary).unlink(missing_ok=True)
    try:
        there = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise Refusal(PROPOSAL_ALTERED.format(id=proposal.id, detail=error)) from None
    if isinstance(there, dict) and {key: value for key, value in there.items() if key != 'ask'} == \
            {**proposal.body(), 'id': proposal.id}:
        return path
    raise Refusal(PROPOSAL_ALTERED.format(id=proposal.id, detail='another file holds its id'))


def load_proposal(env: Mapping[str, str], proposal_id: str) -> Proposal:
    """The proposal as pi propose wrote it, re-checked whole (R23): hash, every string (R30), the flags parsed again,
    the steps and lines derived again from the flags and embedded files (manifests and files on disk checked again, R2,
    R5; memory measured and the R2 context derived again, only URL sizes kept as recorded). Any difference or refusal
    -> PROPOSAL_ALTERED with the cause."""
    if not isinstance(proposal_id, str) or not ID.fullmatch(proposal_id):
        raise Refusal(BAD_ID.format(id=proposal_id))
    path = PROPOSALS_DIR(env) / f'{proposal_id}.json'
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise Refusal(NO_PROPOSAL.format(id=proposal_id, folder=PROPOSALS_DIR(env))) from None
    except OSError as error:
        raise Refusal(PROPOSAL_ALTERED.format(id=proposal_id, detail=error.strerror or error)) from None
    try:
        return _revalidated(env, proposal_id, loads_strict(text))
    except (Refusal, ValueError, TypeError, KeyError) as error:
        raise Refusal(PROPOSAL_ALTERED.format(id=proposal_id, detail=error)) from None


def _revalidated(env: Mapping[str, str], proposal_id: str, data: object) -> Proposal:
    if not isinstance(data, dict) or set(data) != BODY_KEYS | {'id', 'ask'}:
        raise ValueError('not the fields pi propose writes')
    if data['id'] != proposal_id or body_hash(data) != proposal_id:
        raise ValueError('its content does not match its id')
    refusal = text_refusal('the proposal', data)
    if refusal is not None:
        raise ValueError(refusal)
    verb, argv, root, job = data['verb'], _strings(data['argv'], 'argv'), data['root'], data['job']
    if data['schema'] != SCHEMA or not isinstance(root, str) or not os.path.isabs(root):
        raise ValueError('schema or project root not as pi propose writes them')
    args = _parse(verb, argv)
    if argv != argv_of(verb, args) or job != args.job:
        raise ValueError('flags not as pi propose writes them')
    if not isinstance(data['files'], dict) or not isinstance(data['facts'], dict):
        raise ValueError('files or facts not objects')
    facts, steps, lines = _expand(env, verb, args, data['files'], data['facts'])
    if [step.data() for step in steps] != data['steps'] or lines != data['lines'] or facts != data['facts']:
        raise ValueError('its steps are not what its flags give')
    if not _ask_matches(data['ask'], proposal_id):
        raise ValueError('its ask is not pi apply ID')
    ask = ask_command('pi', 'apply', proposal_id, script=installed_script(env))  # T7-5: stored ask is outside the hash
    return Proposal(proposal_id, verb, tuple(argv), data['files'], facts,
                    tuple(_step_from(step) for step in data['steps']), tuple(lines), root, job, ask)


def _flag_value(argv: Sequence[str], flag: str) -> str | None:
    return next((argv[index + 1] for index in range(len(argv) - 1) if argv[index] == flag), None)


def ask_text(proposal: Proposal) -> str:
    """The ask's line, from the proposal's fields only (never a session's words), ASCII, at most 300 characters."""
    name = _flag_value(proposal.argv, '--name') or ''
    text = (f'Pi proposal {proposal.id}: {proposal.verb} {name}, {len(proposal.steps)} step(s). Run the command in '
            'your own terminal: it shows the whole proposal and asks yes.')
    return shown(text)[:ASK_TEXT_MOST]


def run_propose(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`pi propose VERB ...` (any caller; sender_gate refused a tainted caller's free text before this): the proposal
    saved, shown, and the ask filed from a session (run_ask); with no session, the command printed."""
    if getattr(args, 'status', None) is not None:
        if getattr(args, 'propose_verb', None) is not None:
            raise Refusal(STATUS_ALONE)
        import sessions_pi_apply  # lazy: it imports this module
        return sessions_pi_apply.run_status(root, env, now, args.status)
    verb = getattr(args, 'propose_verb', None)
    if verb is None:
        raise Refusal(NO_VERB.format(verbs=', '.join(PROPOSAL_VERBS)))
    proposal = make_proposal(env, verb, argv_of(verb, args), now, root)
    path = save_proposal(env, proposal)
    print(shown(f'Proposal {proposal.id} ({proposal.verb}), {path}:'))
    for line in proposal.lines:
        print(shown('  ' + line))
    for step in proposal.steps:
        print(shown('  step: sessions.py ' + ' '.join(step.command)))
    if env.get('CLAUDE_CODE_SESSION_ID'):
        import sessions_ask
        return sessions_ask.run_ask(root, env, now, run=proposal.ask, why=ask_text(proposal), done=None,
                                    job=proposal.job)
    print('Run it in your own terminal:')
    print(shown(proposal.ask))
    return 0
