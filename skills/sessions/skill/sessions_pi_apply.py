"""`pi apply ID [--yes]` and `pi propose --status ID` (j299 T8; plan R3, R11, R14, R20, R23, R28, R30; ruling FL-3).

apply, owner's terminal only: `_terminal_only` first (a session or Pi refused before anything is read, `--yes` too).
The proposal loaded whole again (load_proposal: hash, every string, steps derived again, machine facts measured again),
printed escaped (R30), then the owner's typed yes from an interactive stdin, or --yes. Nothing reads an ask or its
answer. Steps run in order through their verbs' own code: setup_from with the embedded start and Pi fields (never
re-read from disk), fetch with the proposal's sizes (a size changed since -> fetch's SIZE_CHANGED), pi models through the
real parser. A key step asks the key with getpass and writes only its key file (R3). Trust steps: one change file, one
admin prompt (sessions_trust_floor.run_batch); no trusted store -> skipped with a line (R11). Marker <id>.applied.json
{at, done, trust, why}, rewritten after each step (R28): a re-run resumes at the first step not done; all done ->
ALREADY_APPLIED. apply never touches an ask (R20); --status (any caller) reads the marker and, from a session once
applied, clears the ask (run_ask ran=). Residual: the marker sits beside the proposal, unprotected: a forged one can
only refuse an apply, skip steps the printed proposal shows as done (re-read under the lock: changed since shown ->
MARKER_CHANGED), or make --status report applied (the ask it clears, `ask --ran` clears anyway). Part of sessions.py,
one module per area (j207)."""

from __future__ import annotations

import copy
import getpass
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import sessions_pi_local_cli
import sessions_pi_models
import sessions_pi_propose as propose
from sessions_base import Refusal
from sessions_pi_local import key_path, write_key
from sessions_pi_propose_rules import loads_strict, shown
from sessions_pi_state import _write_atomic, load_models, pi_file_lock, state_dir

__all__ = ['run_apply', 'run_status', 'apply_trust', 'read_marker', 'marker_path', 'Marker']

Step = propose.Step
MARKER_SUFFIX = '.applied.json'
MARKER_KEYS = frozenset({'at', 'done', 'trust', 'why'})
TRUST_STATES = ('recorded', 'none', 'skipped', 'pending')  # R28
YES = 'yes'
QUESTION = 'Apply it? Type yes to apply; anything else stops: '
KEY_QUESTION = 'Key for {name} (typed here, not shown; written to its key file only): '

ALREADY_APPLIED = 'Proposal {id} is applied already ({at}): nothing to do. pi propose --status {id} shows it.'
NEEDS_TTY = ('pi apply {id}: no terminal to type {what} in: nothing applied. Run it in your own terminal (--yes stands '
             'for the yes there, never for a key).')
STORE_NOT_SET = ('Trust not set ({why}): the other steps stand. pi apply {id} again brings one more admin prompt; with no '
                 'trusted store, an administrator runs sessions.py store setup first.')
TRUST_SKIPPED = ('trust: no trusted machine store ({reason}): {destinations} skipped, counting open until an '
                 'administrator runs sessions.py store setup.')
TRUST_CLASH = '{name} and {other} are one destination in the store, proposed at two levels'
TRUST_URL_MOVED = '{name} no longer resolves to the base URL this proposal set up (models.json changed since)'
TRUST_HELD ='trust: the store holds {destinations} at the proposed level already: no admin prompt.'
NOT_APPLIED = 'Not applied: nothing changed. pi apply {id} asks again.'
APPLIED = 'Proposal {id} applied.'
STEP_FAILED = ('Step {number} did not finish ({why}): the steps after it were not run. pi apply {id} again resumes at '
               'step {number}.')
MARKER_DAMAGED = ('{path}: not the record pi apply writes ({why}): nothing applied. Propose it again to start over (a '
                  'new proposal, a new id).')
MARKER_CHANGED = ('pi apply {id}: the apply record changed since it was shown: nothing more applied. pi apply {id} '
                  'shows it again.')
APPLY_BUSY ='Another pi apply runs this proposal ({holder}): run again when it ends. Its lock: {path}.'
REMOVE_STUCK = ('some paths could not be deleted now (kept above); once they are free, run in your own terminal: '
                'sessions.py pi local remove {target}')
REMOVE_STUCK_GONE = ('some paths could not be deleted now (kept above); the entry is gone, so no command finds them '
                     'again: delete them by hand once they are free')
UNKNOWN_STEP ='Step {command}: not a step pi apply runs; nothing more applied.'
TRUST_NOT_LAST = 'Trust steps close a proposal; this one has a step after them: nothing more applied.'
BAD_KEY = ('The key typed is empty, or holds a space or a character outside printable ASCII: not written; nothing more '
           'applied.')
WAITING = 'Proposal {id}: waiting: nothing applied yet{last}. pi apply {id} in your own terminal shows it and asks yes.'
PARTLY = ('Proposal {id}: partly applied: {done} of {steps} steps ({at}; trust {trust}){last}. pi apply {id} in your own '
          'terminal resumes it.')
WHOLE = 'Proposal {id}: applied ({at}; trust {trust}).'


@dataclass(frozen=True)
class Marker:
    at: str
    done: tuple[int, ...]
    trust: str
    why: str

    def text(self) -> str:
        return json.dumps({'at': self.at, 'done': list(self.done), 'trust': self.trust, 'why': self.why}, indent=2,
                          sort_keys=True, ensure_ascii=True) + '\n'


def marker_path(env: Mapping[str, str], proposal_id: str) -> Path:
    return propose.PROPOSALS_DIR(env) / f'{proposal_id}{MARKER_SUFFIX}'


def read_marker(env: Mapping[str, str], proposal_id: str, steps: int) -> Marker | None:
    """The apply record; None when there is none. Any other shape -> MARKER_DAMAGED (nothing guessed)."""
    path = marker_path(env, proposal_id)
    try:
        data = loads_strict(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise Refusal(MARKER_DAMAGED.format(path=path, why=type(error).__name__)) from None
    done = data.get('done') if isinstance(data, dict) else None
    if not isinstance(data, dict) or set(data) != MARKER_KEYS or not isinstance(done, list) \
            or not all(type(index) is int and 0 <= index < steps for index in done) or len(set(done)) != len(done) \
            or data['trust'] not in TRUST_STATES or not isinstance(data['at'], str) or not isinstance(data['why'], str):
        raise Refusal(MARKER_DAMAGED.format(path=path, why='fields or step numbers not as written'))
    return Marker(data['at'], tuple(sorted(done)), data['trust'], data['why'])


def _recorded_steps(env: Mapping[str, str], proposal_id: str) -> int:
    """The saved proposal's step count, its hash checked (no machine facts measured: status and the applied check)."""
    if not isinstance(proposal_id, str) or not propose.ID.fullmatch(proposal_id):
        raise Refusal(propose.BAD_ID.format(id=proposal_id))
    folder = propose.PROPOSALS_DIR(env)
    try:
        data = loads_strict((folder / f'{proposal_id}.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        raise Refusal(propose.NO_PROPOSAL.format(id=proposal_id, folder=folder)) from None
    except (OSError, ValueError) as error:
        raise Refusal(propose.PROPOSAL_ALTERED.format(id=proposal_id, detail=type(error).__name__)) from None
    steps = data.get('steps') if isinstance(data, dict) else None
    if not isinstance(steps, list) or data.get('id') != proposal_id or propose.body_hash(data) != proposal_id:
        raise Refusal(propose.PROPOSAL_ALTERED.format(id=proposal_id, detail='its content does not match its id'))
    return len(steps)


def _stamp(now: datetime) -> str:
    return now.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _is_trust(step: Step) -> bool:
    return len(step.command) == 4 and step.command[:2] == ('trust', 'set')


# -- apply --------------------------------------------------------------------------------------------------------------


def run_apply(root: Path, env: Mapping[str, str], now: datetime, proposal_id: str, yes: bool,
              read_line: Callable[[str], str] = input, is_tty: Callable[[], bool] = lambda: sys.stdin.isatty(),
              ask_key: Callable[[str], str] = getpass.getpass) -> int:
    """`pi apply ID [--yes]`: 0 applied; 1 not applied or stopped at a step (said why, marker kept); a step's own exit
    (75: machine busy) passed on."""
    import sessions_directory  # deferred: large
    sessions_directory._terminal_only(env)  # R14: first, so --yes counts only past it
    steps = _recorded_steps(env, proposal_id)
    recorded = read_marker(env, proposal_id, steps)
    if recorded is not None and len(recorded.done) == steps:
        raise Refusal(ALREADY_APPLIED.format(id=proposal_id, at=recorded.at))
    proposal = propose.load_proposal(env, proposal_id)  # R23: every field checked again; PROPOSAL_ALTERED otherwise
    marker = recorded or Marker('', (), 'pending' if any(map(_is_trust, proposal.steps)) else 'none', '')
    _show(proposal, marker)
    keyed = any(step.key_prompt for index, step in enumerate(proposal.steps) if index not in marker.done)
    if (not yes or keyed) and not is_tty():
        raise Refusal(NEEDS_TTY.format(id=proposal_id, what='the key' if yes else 'yes'))
    if not yes and read_line(QUESTION).strip().lower() != YES:
        print(NOT_APPLIED.format(id=proposal_id))
        return 1

    def typed_key(prompt: str) -> str:  # a key asked only at a terminal, whatever the marker said
        if not is_tty():
            raise Refusal(NEEDS_TTY.format(id=proposal_id, what='the key'))
        return ask_key(prompt)
    folder = propose.PROPOSALS_DIR(env)
    with pi_file_lock(folder / f'{proposal_id}.lock', now, APPLY_BUSY, 0.0):
        if read_marker(env, proposal_id, steps) != recorded:  # T8-1: the yes covers the steps shown as to-do only
            raise Refusal(MARKER_CHANGED.format(id=proposal_id))
        return _run_steps(root, env, now, proposal, marker, typed_key)


def _show(proposal: propose.Proposal, marker: Marker) -> None:
    """R23, R30: the resolved proposal as it will run, every string escaped."""
    print(shown(f'Proposal {proposal.id} ({proposal.verb}), proposed in {proposal.root}:'))
    for line in proposal.lines:
        print(shown('  ' + line))
    for index, step in enumerate(proposal.steps):
        notes = [' (done)'] if index in marker.done else []
        notes += [' (asks its key here: typed, not shown, written to its key file only)'] if step.key_prompt else []
        notes += [' (one admin prompt for every trust step)'] if _is_trust(step) else []
        print(shown(f'  step {index + 1}: sessions.py {" ".join(step.command)}{"".join(notes)}'))
        if step.start is not None:
            print(shown('    start: ' + json.dumps(list(step.start), ensure_ascii=False)))
        if step.pi is not None:
            print(shown('    Pi fields: ' + json.dumps(step.pi, ensure_ascii=False, sort_keys=True)))
    if marker.why:
        print(shown(f'  last try: {marker.why}'))


def _save(env: Mapping[str, str], proposal_id: str, now: datetime, done: Sequence[int], trust: str, why: str) -> None:
    _write_atomic(marker_path(env, proposal_id), Marker(_stamp(now), tuple(sorted(done)), trust, why).text())


def _run_steps(root: Path, env: Mapping[str, str], now: datetime, proposal: propose.Proposal, marker: Marker,
               ask_key: Callable[[str], str]) -> int:
    done, trust = list(marker.done), marker.trust
    steps = proposal.steps
    for index, step in enumerate(steps):
        if index in done:
            continue
        if _is_trust(step):
            rest = [later for later in range(index, len(steps)) if later not in done]
            if not all(_is_trust(steps[later]) for later in rest):
                raise Refusal(TRUST_NOT_LAST)
            trust, why = apply_trust(env, [steps[later] for later in rest], _proposed_urls(steps))
            if trust != 'pending':
                done += rest
            _save(env, proposal.id, now, done, trust, why)
            if trust == 'pending':
                print(shown(STORE_NOT_SET.format(why=why, id=proposal.id)))
                return 1
            break
        try:
            code, why = _run_step(root, env, now, proposal, index, ask_key), ''
        except Refusal as refusal:
            print(shown(str(refusal)))
            code, why = 1, str(refusal)
        if code != 0:
            why = why or f'exit {code}'
            _save(env, proposal.id, now, done, trust, f'step {index + 1}: {why}')
            print(shown(STEP_FAILED.format(number=index + 1, why=why if len(why) < 200 else 'said above',
                                           id=proposal.id)))
            return code
        done.append(index)
        _save(env, proposal.id, now, done, trust, '')
    print(APPLIED.format(id=proposal.id))
    return 0


def _run_step(root: Path, env: Mapping[str, str], now: datetime, proposal: propose.Proposal, index: int,
              ask_key: Callable[[str], str]) -> int:
    """One step through its verb's own code, its flags read by the real parser (propose._step_args)."""
    step = proposal.steps[index]
    words = step.command
    if words[:3] == ('pi', 'local', 'remove'):  # j299 T9: only paths the proposal showed, the owner's yes stands
        import sessions_pi_remove
        args = propose._step_args(words)
        only = [item[0] for item in proposal.facts.get('delete', [])]
        import sessions_pi_run_local  # deferred: it imports the run parts
        print(shown(f'step {index + 1}: sessions.py {" ".join(words)}'))
        if args.artefact is not None:
            result = sessions_pi_remove.remove_artefact(env, args.artefact, now, confirm=lambda _prompt: YES,
                                                        only=only)
        else:  # F-5: wake lines name the project, not the shell's folder
            result = sessions_pi_remove.remove_local(env, args.name, now, args.drop_identity,
                                                     confirm=lambda _prompt: YES, only=only,
                                                     project=sessions_pi_run_local.project_of(root, env))
        stuck = sessions_pi_remove.STUCK.split('{', 1)[0]
        if any(why.startswith(stuck) for _path, _size, why in result.kept):  # F-4: not done; the marker says why
            if args.artefact is not None:  # its manifest stays while a file is stuck
                raise Refusal(REMOVE_STUCK.format(target=f'--artefact {args.artefact}'))
            if any(why == sessions_pi_remove.USES_KEPT for _path, _size, why in result.kept):  # entry still named
                raise Refusal(REMOVE_STUCK.format(target=args.name))
            raise Refusal(REMOVE_STUCK_GONE)
        return 0
    if words[:3] not in (('pi', 'local', 'setup'), ('pi', 'local', 'fetch'), ('pi', 'models', 'add'),
                         ('pi', 'models', 'budget')):
        raise Refusal(UNKNOWN_STEP.format(command=' '.join(words)))
    args = propose._step_args(words)
    print(shown(f'step {index + 1}: sessions.py {" ".join(words)}'))
    if words[2] == 'setup':
        import sessions_gpu
        import sessions_pi_run_local  # deferred: it imports the run parts
        import sessions_pi_server
        project = sessions_pi_run_local.project_of(root, env)
        # T8-5: stale server records and claims settled first, as `pi local setup` does before its own setup
        for line in sessions_gpu.wake_lines(sessions_pi_server.reconcile_local(env, now, sessions_gpu.job_not_closed),
                                            project):
            print(line)
        typed = _asked_key(env, args.name, ask_key) if step.key_prompt else None
        try:
            if typed is not None:
                args.key_file = str(typed)
            start = None if step.start is None else list(step.start)  # embedded, never re-read (M2)
            return sessions_pi_local_cli.setup_from(project, env, now, args, start, copy.deepcopy(step.pi), step.uses)
        finally:
            if typed is not None:
                typed.unlink(missing_ok=True)
    if words[2] == 'fetch':
        args.yes = True  # the owner's yes to the proposal, which showed each size; a size changed since is refused
        return sessions_pi_local_cli.run_local(root, env, now, args)
    code = sessions_pi_models.run_models(state_dir(env), env, args, now)
    if code == 0 and words[2] == 'add':
        _baseline(env, now, proposal)
    return code


def _asked_key(env: Mapping[str, str], name: str, ask_key: Callable[[str], str]) -> Path:
    """R3: the key typed (getpass), checked as setup checks a key file, written to a file beside key_path only (T8-2:
    setup writes key_path itself once the provider is saved; a refused setup leaves the old key); never printed. The
    caller removes the file."""
    value = ask_key(KEY_QUESTION.format(name=name)).strip()
    if not value or not all('!' <= char <= '~' for char in value):
        raise Refusal(BAD_KEY)
    final = key_path(env, name)
    path = final.with_name(final.name + '.apply.tmp')
    write_key(path, value)
    return path


def _baseline(env: Mapping[str, str], now: datetime, proposal: propose.Proposal) -> None:
    """FL-3: an always-on server set up by this proposal: its fingerprint recorded once its models are added (setup's
    own at_adopt finds no entry on it yet), so the baseline is the adopt, not the first health check."""
    setup = proposal.steps[0].command
    if setup[:3] != ('pi', 'local', 'setup') or propose._step_args(setup).mode != 'always-on':
        return
    import sessions_pi_fingerprint
    import sessions_pi_server
    from sessions_pi_local import read_key
    state, name = state_dir(env), setup[3]
    try:
        local = load_models(state).local.get(name)
        if local is not None and local.mode == 'always-on':
            sessions_pi_fingerprint.at_adopt(state, local, read_key(local, env), sessions_pi_server.HTTP_GET, now)
    except (OSError, Refusal) as error:  # set up already; the first run's health check records it then
        print(shown(sessions_pi_local_cli.BASELINE_NOT_RECORDED.format(name=name, detail=error)))


def _proposed_urls(steps: Sequence[Step]) -> dict[str, str]:
    """Each provider this proposal sets up -> its --base-url as proposed (T8-4)."""
    urls: dict[str, str] = {}
    for step in steps:
        if step.command[:3] == ('pi', 'local', 'setup'):
            args = propose._step_args(step.command)
            urls[args.name] = args.base_url
    return urls


def _same_url(env: Mapping[str, str], name: str, urls: Mapping[str, str]) -> None:
    """T8-4: a destination on a provider this proposal set up resolves now to the URL proposed, else refused (models.json
    rewritten since setup: the yes was for the printed URL). URLs never named in the text."""
    import outside_hook_privacy as privacy
    import sessions_trust_cli as cli
    fields = cli.resolve_destination(name, env)
    proposed = urls.get(fields.provider)
    if proposed is not None and privacy.canonical_url(fields.base_url) != privacy.canonical_url(proposed):
        raise Refusal(TRUST_URL_MOVED.format(name=name))


def apply_trust(env: Mapping[str, str], steps: Sequence[Step], urls: Mapping[str, str] | None = None
                ) -> tuple[str, str]:
    """The trust steps as `trust set` builds them (sessions_trust_cli.trust_changes), all in one change file and one
    admin prompt (run_batch: one write_change_file, one launch_helper). `urls`: _proposed_urls, checked by _same_url.
    (trust, why): recorded | none (held already) | skipped (no trusted store, R11) | pending (refused, declined, stale
    or not read back: STORE_NOT_SET)."""
    import outside_hook_privacy as privacy
    import outside_hook_store as store_reader
    import sessions_trust_change as trust_change
    import sessions_trust_cli as cli
    import sessions_trust_floor as floor
    names = ', '.join(step.command[2] for step in steps)
    view = privacy.current_store(floor.PLATFORM)
    if not isinstance(view, store_reader.TrustedStore):
        print(TRUST_SKIPPED.format(reason=view.reason, destinations=names))
        return 'skipped', f'no trusted machine store ({view.reason})'
    batch: list[trust_change.Change] = []
    wanted: list[tuple[str, str, str]] = []
    try:
        opened = cli.changing_store(store_reader.TRUST_JSON)  # one view for every step
        for step in steps:
            name, level = step.command[2], step.command[3]
            if level not in privacy.TRUSTS:
                raise Refusal(f'{name}: {level!r} is no trust level')
            _same_url(env, name, urls or {})
            _, identity, changes = cli.trust_changes(env, name, level, lambda: opened)  # type: ignore[arg-type]
            assert identity is not None  # not removing: resolve_destination or identity_of refused instead
            same = next(((other, held) for other, known, held in wanted if known == identity), None)
            if same is not None and same[1] != level:  # an entry on a local provider can be its destination
                raise Refusal(TRUST_CLASH.format(name=name, other=same[0]))
            seen = {(change['identity'], change['kind']) for change in batch}
            batch += [change for change in changes if (change['identity'], change['kind']) not in seen]
            if same is None:
                wanted.append((name, identity, level))
        if not batch:
            print(TRUST_HELD.format(destinations=names))
            return 'none', ''
        trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': batch})
        for change in batch:
            print(f'trust: {change["label"]} {change["identity"][:12]}: {change["old"] or "(no entry)"} -> '
                  f'{change.get("new") or "(no entry)"} ({trust_change.effect(change)})')
        if not floor.run_batch(batch, env):
            return 'pending', 'the admin prompt did not apply it'
    except (Refusal, ValueError, privacy.ResolveRefused) as why:
        return 'pending', str(why)
    reader = store_reader.open_store(opened[0].root, floor.PLATFORM)
    wrong = [name for name, identity, level in wanted if reader.trust_for_identity(identity) != level]
    if wrong:
        return 'pending', f'applied, but the store does not read {", ".join(wrong)} at the proposed level'
    return 'recorded', ''


# -- status -------------------------------------------------------------------------------------------------------------


def run_status(root: Path, env: Mapping[str, str], now: datetime, proposal_id: str) -> int:
    """`pi propose --status ID`, any caller (R20): waiting, partly applied or applied, from the marker; from a session,
    once applied, the ask for `pi apply ID` cleared (run_ask ran=, the command rebuilt as propose builds it)."""
    steps = _recorded_steps(env, proposal_id)
    marker = read_marker(env, proposal_id, steps)
    last = f' (last try: {marker.why})' if marker is not None and marker.why else ''
    if marker is None or not marker.done:
        print(shown(WAITING.format(id=proposal_id, last=last)))
        return 0
    if len(marker.done) < steps:
        print(shown(PARTLY.format(id=proposal_id, done=len(marker.done), steps=steps, at=marker.at, trust=marker.trust,
                                  last=last)))
        return 0
    print(shown(WHOLE.format(id=proposal_id, at=marker.at, trust=marker.trust)))
    if not env.get('CLAUDE_CODE_SESSION_ID'):
        return 0
    import sessions_ask  # deferred: large
    ask = propose.ask_command('pi', 'apply', proposal_id, script=propose.installed_script(env))
    return sessions_ask.run_ask(root, env, now, run=None, why=None, done=None, ran=ask)
