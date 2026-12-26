"""pi models (spec D1, j240): the model list with budgets, month spend per provider and track record per tier, and
the TIER_UP suggestion; add, set, remove, budget, plan-clear and apply from the user's terminal only (v1: the autonomous
coordinator's path is not built). add checks that Pi lists the id and holds the login the entry bills by (API key or,
j484, a ChatGPT plan sign-in), and refuses a key from the environment. Pi is asked through the PI_PROBE seam (tests
always replace it).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import json
import math
import os
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sessions_directory
from program_lookup import find_program
from sessions_base import NO_WINDOW, Refusal
import outside_hook_core as core
import outside_hook_cost as cost
import outside_hook_plan as plans
from sessions_pi_fingerprint import clear_unstable, lowest_only, unstable_entries
from sessions_pi_spend import Spend, display_usage, level, plan_line, refresh_levels
from sessions_pi_state import (BILLINGS, COUNT_KEYS, PLAN_ONLY_PROVIDERS, PLAN_PROVIDERS, TIERS, Budget, ModelEntry,
                               Models, budget_data, budget_from, entry_data, entry_fields, entry_from, load_models,
                               models_from, models_lock, parse_models, read_ledger, read_models_text, runs, save_models)
from sessions_store import sanitize

if TYPE_CHECKING:
    from sessions_pi_local import LocalProvider

PROVIDER_ENV = {'anthropic': ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_OAUTH_TOKEN'),
                'google': ('GEMINI_API_KEY', 'GOOGLE_API_KEY'), 'openai': ('OPENAI_API_KEY',),
                'openai-codex': (),  # j484: OAuth only, pi-ai env-api-keys.js maps no env key for it
                'openrouter': ('OPENROUTER_API_KEY',)}  # provider id -> its key variables
HOME_PROVIDER = 'anthropic'  # code stays with the provider the user already works with: no projects list needed
TIER_UP_ACCEPTED = 5  # spec D6: tier-up suggested at this many accepted, none rejected, at the model's top tier
PROBE_SECONDS = 60
PI_PACKAGE = ('node_modules', '@earendil-works', 'pi-coding-agent')
DETAIL_MOST = 200

NOT_LISTED_LOCAL = '{model}: Pi lists no model {id} under its provider in {path}: rerun pi local setup.'
NOT_LISTED = '{model} is not in `pi --list-models {id}`{detail}: name it as provider/id, as that list prints it.'
NOT_READY = ('{provider} is not ready in Pi (`pi auth check --provider {provider}`: {status}): log in with an API key '
             'first (pi, then /login {provider}).')
NOT_READY_PLAN = ('{provider} is not ready in Pi (`pi auth check --provider {provider}`: {status}): sign in with the '
                  'ChatGPT plan first (pi, then /login {provider}).')
ONE_LOGIN = 'Pi keeps one login per provider at a time (a key and a plan sign-in replace each other).'
LOGIN_KINDS = {'api_key': 'key', 'oauth': 'plan'}  # j484 D2: Pi's authType -> the billing it means
BILLING_NAMES = {'key': 'an API key', 'plan': 'a ChatGPT plan sign-in'}
LOGIN_MISMATCH = ('{name} bills {billing} ({billing_name}), but Pi logs in to {provider} by {login_name} '
                  '({auth_type}). {remedy} Or sign in to {provider} with {billing_name} instead '
                  '(pi, then /login {provider}). ' + ONE_LOGIN)
LOGIN_UNNAMED = ('Pi names no login kind for {provider} (`pi auth check --provider {provider}`: authType {auth_type}), '
                 'so {name} cannot be checked to bill {billing}: sign in again with {billing_name} (pi, then /login '
                 '{provider}). ' + ONE_LOGIN)
LOGIN_UNKNOWN = ('Pi logs in to {provider} by {auth_type}, which Sinter cannot bill, so {name} cannot bill {billing}: '
                 'sign in again with {billing_name} (pi, then /login {provider}). ' + ONE_LOGIN)
PLAN_ONLY = ('{provider} logs in to Pi by an API key, but it bills a ChatGPT plan only: sign in with the plan (pi, '
             'then /login {provider}). ' + ONE_LOGIN)
NOT_PLAN_PROVIDER = ('{provider} logs in to Pi by a plan sign-in (oauth): Pi workers take a plan sign-in only for '
                     '{plans}. Log in to {provider} with an API key instead (pi, then /login {provider}).')
CLAUDE_LOGIN = ('{provider} logs in to Pi by a Claude subscription login (oauth), not an API key: Pi workers never '
                'bill a Claude subscription. Log in with an API key instead (pi, then /login {provider}).')
ENV_KEY = ("{provider}'s key is in the environment ({names}): a Pi worker's key comes from Pi's own login only. Unset "
           'it, then log in to Pi with the key (pi, then /login).')
ENV_KEY_LOCAL = ("{variable} is in the environment: a local provider's key goes from its key file to Pi's process "
                 'only. Unset it, then run again.')
PROJECTS_NEEDED = ('{model} sends code to {provider}, outside Anthropic: name each project it may work on '
                   '(--project PATH, once each).')
ENTRY_REFUSED = 'Model entry refused: {detail}.'
UNKNOWN_PROVIDER = ('{provider} is not a provider Pi workers know ({known}): its key variables are unknown, so a key '
                    'in the environment could not be refused. Its line in PROVIDER_ENV comes first.')
THINKING_NEEDED = ("{model} needs --thinking LEVEL, Pi's thinking level for it: only a local provider's model defaults "
                   'to off.')
MODEL_EXISTS = '{name} is on the list already: change it with sessions.py pi models set {name}.'
NO_SUCH_MODEL = '{name} is not on the list (sessions.py pi models shows it).'
CHANGED_WHILE_CHECKING = '{name} changed while checking (another sessions.py pi models command): run again. Nothing saved.'
PLAN_CAPS_NEEDED = ("{name} bills a ChatGPT plan, so no dollar cap stops its runs: {provider}'s budget needs every "
                    'count cap ({missing} missing). Set them with sessions.py pi models budget {provider} '
                    '--max-turns N --max-minutes N --idle-minutes N{fix}.')
FIX_ROUNDS_NEEDED = 'A new budget for {provider} needs --fix-rounds (how many test-fix rounds a run gets).'
BUDGET_REFUSED = 'Budget refused: {detail}.'
APPLY_DAMAGED = ('{path} cannot be applied ({detail}): it takes {{"entries": [...], "budgets": {{...}}}}, as '
                 'models.json holds them.')
UNKNOWN_LINE = '  unknown: Pi sessions {sessions:.2f} USD this month (no provider named; counts toward every cap)'
NO_MODELS = ('No Pi models yet. From your terminal, run '
             'sessions.py pi models add NAME --model PROVIDER/ID --thinking LEVEL --project PATH. '
             'Use --project once per allowed project for cloud providers outside Anthropic.\n'
             'Billing defaults to key. For a ChatGPT plan, include --billing plan on add. '
             'Only openai and openai-codex support it. openai-codex requires it.\n'
             'Before adding a plan model, set any missing limits with '
             'sessions.py pi models budget PROVIDER --max-turns N --max-minutes N --idle-minutes N. '
             'Include --fix-rounds N for a new budget.')
# `budget`'s USD caps: 0 to this many USD, whole cents. Source of truth; board.ts copies it (a test pins it).
CAP_USD_MOST = 10000
USD_REFUSED = f'{{text}}: a number of USD, 0 to {CAP_USD_MOST}, at most 2 decimals, or none'
CAP_LOCAL = 'Budget refused: {provider} is a local provider: no spend, so no USD cap.'
BUDGET_FLAGS = (('monthly_usd', 'monthlyUsd'), ('max_run_usd', 'maxRunUsd'), ('max_turns', 'maxTurns'),
                ('max_minutes', 'maxMinutes'), ('idle_minutes', 'idleMinutes'), ('fix_rounds', 'fixRounds'))


def pi_command(which: Callable[[str], str | None] = find_program) -> list[str] | None:
    """Pi's entry as Pi workers start it: node + the package's bin.pi script, never pi.cmd. None when pi or node is
    not on PATH or the package cannot be read."""
    found, node = which('pi'), which('node')
    if found is None or node is None:
        return None
    target = Path(found).resolve()
    if target.suffix == '.js':  # POSIX: bin/pi links to the script itself
        return [node, str(target)]
    package = target.parent.joinpath(*PI_PACKAGE)
    try:
        data = json.loads((package / 'package.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    entry = data.get('bin') if isinstance(data, dict) else None
    script = entry.get('pi') if isinstance(entry, dict) else entry
    if not isinstance(script, str) or not (package / script).is_file():
        return None
    return [node, str(package / script)]


def pi_package_version(cli: Path) -> str | None:
    """The version in the package.json named PI_PACKAGE above Pi's entry script `cli`; None when none is found."""
    for folder in cli.parents:
        try:
            data = json.loads((folder / 'package.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get('name') == '/'.join(PI_PACKAGE[1:]):
            version = data.get('version')
            return version if isinstance(version, str) else None
    return None


class LoginNotReady(Refusal):
    """Pi's login for a provider is not ready, or its check gave no usable answer (j484 D2)."""


class LoginMismatch(Refusal):
    """Pi's login for a provider is ready but bills another way than the entry, or is not allowed (j484 D2)."""


def _probe_pi(argv: list[str], timeout: float = PROBE_SECONDS, *, command: list[str] | None = None,
              env: Mapping[str, str] | None = None, preexec: Callable[[], None] | None = None) -> tuple[int, str]:
    """Pi run once with argv: (exit code, stdout, or stderr when stdout is empty). stdin closed (Pi's print mode hangs
    on an inherited one); never `--credentials`. A worker's probe passes its Pi command, Pi's env and its preexec."""
    command = pi_command() if command is None else command
    if command is None:
        return 127, 'pi or node is not on PATH'
    try:
        done = subprocess.run([*command, *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout,
                              env={**os.environ, 'PI_SKIP_VERSION_CHECK': '1'} if env is None else dict(env),
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0, preexec_fn=preexec)
    except (OSError, subprocess.SubprocessError) as error:
        return 127, str(error)
    return done.returncode, done.stdout if done.stdout.strip() else done.stderr


PI_PROBE: Callable[[list[str]], tuple[int, str]] = _probe_pi


def project_path(text: str) -> str:
    """A project root as models.json keeps it: absolute, resolved."""
    return str(Path(text).expanduser().resolve())


def _short(text: str) -> str:
    lines = [line.strip() for line in sanitize(text).split('\n') if line.strip()]
    return lines[-1][:DETAIL_MOST] if lines else 'no output'


def _listed(out: str, provider: str, model_id: str) -> bool:
    """Whether `pi --list-models` printed the model: a table row `<provider> <id> ...`, or provider/id itself."""
    for line in out.splitlines():
        words = line.split()
        if words[:2] == [provider, model_id] or f'{provider}/{model_id}' in words:
            return True
    return False


def _auth_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('duplicate auth field')
    return fields


PLAN_ROUTE_UNVERIFIED = ('Cannot verify the native Pi plan route. Check Pi models.json for an override of '
                         'the selected provider before retrying.')


def native_plan_route(provider: str, env: Mapping[str, str] | None = None) -> bool:
    """A plan login identifies no endpoint. Require the native provider with no custom Pi definition.
    Dispatch uses the worker default home. Each round checks the environment it will pass to Pi.
    Ruling j484 final F-M4: this lstat + models.json read is accepted (money-safe); auth.json never read."""
    if provider not in PLAN_PROVIDERS:
        return False
    try:
        agent = core.pi_agent_dir(env or {})
        path = agent / 'models.json'
        for part in (agent.parent, agent, path):
            try:
                info = part.lstat()
            except FileNotFoundError:
                return True  # no override file
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
            if not (stat.S_ISREG(info.st_mode) if part == path else stat.S_ISDIR(info.st_mode)):
                return False
        data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_auth_fields)
    except (OSError, ValueError, RecursionError):
        return False
    providers = data.get('providers', {}) if isinstance(data, dict) else None
    return isinstance(providers, dict) and providers.get(provider, {}) == {}


def _auth_answer(out: str, provider: str, code: int) -> dict[str, Any]:
    """One auth answer, allowing Pi's diagnostic lines and older replies without a provider field."""
    invalid = {'status': 'invalid auth check response'}
    if not isinstance(out, str) or type(code) is not int:
        return invalid
    try:
        try:
            data = json.loads(out, object_pairs_hook=_auth_fields)
        except json.JSONDecodeError:
            replies = []
            for line in out.splitlines():
                try:
                    reply = json.loads(line, object_pairs_hook=_auth_fields)
                except json.JSONDecodeError:
                    if line.lstrip().startswith(('{', '[')):  # never promote a fragment inside a broken envelope
                        return invalid
                    continue
                if isinstance(reply, dict):
                    replies.append(reply)
            if len(replies) != 1:
                return invalid
            data = replies[0]
    except (ValueError, RecursionError):
        return invalid
    if not isinstance(data, dict) or data.get('provider', provider) != provider:
        return invalid
    if data.get('status') == 'ready':
        if code != 0 or 'reason' in data or 'error' in data or not isinstance(data.get('authType', ''), str):
            return invalid
    return data


def plan_caps_refusal(entry: ModelEntry, budget: Budget | None) -> None:
    """j484 D3: a plan entry's runs stop by counts only (no dollars): its provider's budget must hold maxTurns,
    maxMinutes and idleMinutes, else Refusal PLAN_CAPS_NEEDED. A key entry: nothing to check."""
    if entry.billing == 'plan':
        require_plan_caps(entry.name, entry.provider, budget)


def require_plan_caps(name: str, provider: str, budget: Budget | None) -> None:
    """Also checked at runner startup against the recorded billing and the current provider budget."""
    missing = [key for key, field in COUNT_KEYS if budget is None or getattr(budget, field) is None]
    if missing:
        raise Refusal(PLAN_CAPS_NEEDED.format(name=name, provider=provider, missing=', '.join(missing),
                                              fix=' --fix-rounds N' if budget is None else ''))


def check_entry(entry: ModelEntry, env: Mapping[str, str], local: LocalProvider | None = None, *,
                verb: str = 'set') -> None:
    """Spec D1: projects named for a provider outside Anthropic; no key for the provider in the environment; Pi lists
    the id; Pi's login matches the requested billing. Refusal on the first that fails. `local` (j272): the
    entry's local provider: projects only off this machine, its key not in the env, Pi's models.json lists the id."""
    if local is not None:
        _check_local_entry(entry, env, local)
        return
    if entry.provider not in PROVIDER_ENV:  # fail closed (M2.5)
        raise Refusal(UNKNOWN_PROVIDER.format(provider=entry.provider, known=', '.join(sorted(PROVIDER_ENV))))
    if entry.provider != HOME_PROVIDER and not entry.projects:
        raise Refusal(PROJECTS_NEEDED.format(model=entry.model, provider=entry.provider))
    names = [name for name in PROVIDER_ENV.get(entry.provider, ()) if env.get(name)]
    if names:
        raise Refusal(ENV_KEY.format(provider=entry.provider, names=', '.join(names)))
    model_id = entry.model.split('/', 1)[1]
    code, out = PI_PROBE(['--list-models', model_id])
    if code != 0 or not _listed(out, entry.provider, model_id):
        detail = '' if code == 0 else f' (exit {code}: {_short(out)})'
        raise Refusal(NOT_LISTED.format(model=entry.model, id=model_id, detail=detail))
    auth_check(entry.provider, billing=entry.billing, name=entry.name, verb=verb)


def _check_local_entry(entry: ModelEntry, env: Mapping[str, str], local: LocalProvider) -> None:
    from sessions_pi_local import PI_AGENT_DIR, PI_MODELS_FILE, is_loopback, key_env_name  # lazy: not a part
    if not is_loopback(local.base_url) and not entry.projects:
        raise Refusal(PROJECTS_NEEDED.format(model=entry.model, provider=entry.provider))
    variable = key_env_name(local.name)
    if env.get(variable):
        raise Refusal(ENV_KEY_LOCAL.format(variable=variable))
    auth_check(entry.provider, local)
    model_id = entry.model.split('/', 1)[1]
    pi_file = PI_AGENT_DIR / PI_MODELS_FILE  # auth_check read it whole: its provider entry is there
    models = json.loads(pi_file.read_text(encoding='utf-8'))['providers'][local.name].get('models')
    if not any(isinstance(model, dict) and model.get('id') == model_id for model in models or []):
        raise Refusal(NOT_LISTED_LOCAL.format(model=entry.model, id=model_id, path=pi_file))


def auth_check(provider: str, local: LocalProvider | None = None, billing: str = 'key', name: str = 'NAME',
               probe: Callable[[list[str]], tuple[int, str]] | None = None, *, verb: str = 'set') -> None:
    """Pi's login for `provider` is ready and bills as `billing` says (j484 D2: api_key = key, oauth = plan; oauth only
    for PLAN_PROVIDERS), else LoginNotReady / LoginMismatch: at `add` and `set`, and again at every `pi run` (N8: a
    login changed in Pi later would bill another way). `--no-refresh`: a check never rewrites Pi's tokens. `name`:
    the entry. `verb` selects only the remedy. `probe`: None -> PI_PROBE. `local` (j272 D5): no `pi auth check`: the provider's URL
    rule, its checksum and Pi's models.json baseUrl against Sinter's record."""
    if local is not None:
        from sessions_pi_local import PI_AGENT_DIR, PI_MODELS_FILE, check_unchanged, url_refusal  # lazy: not a part
        refusal = url_refusal(local.base_url, local.private_ok)
        if refusal is not None:
            raise Refusal(refusal)
        check_unchanged(local, PI_AGENT_DIR / PI_MODELS_FILE)
        return
    code, out = (probe or PI_PROBE)(['auth', 'check', '--provider', provider, '--json', '--no-refresh'])
    answer = _auth_answer(out, provider, code)
    if answer.get('status') != 'ready':
        status = answer.get('reason') or answer.get('status') or f'exit {code}: {_short(out)}'
        text = NOT_READY_PLAN if billing == 'plan' else NOT_READY
        raise LoginNotReady(text.format(provider=provider, status=sanitize(str(status))))
    auth_type = sanitize(str(answer.get('authType') or 'none'))
    login = LOGIN_KINDS.get(answer.get('authType', ''))
    fields = {'provider': provider, 'name': name, 'billing': billing, 'auth_type': auth_type,
              'billing_name': BILLING_NAMES.get(billing, billing)}
    if login is None and answer.get('authType'):  # T2-M2: a named kind Sinter cannot bill: the login is not this entry's
        raise LoginMismatch(LOGIN_UNKNOWN.format(**fields))
    if login is None:  # fail closed: no kind named, no billing confirmed
        raise LoginNotReady(LOGIN_UNNAMED.format(**fields))
    if login == 'plan' and provider not in PLAN_PROVIDERS:
        if provider == HOME_PROVIDER:
            raise LoginMismatch(CLAUDE_LOGIN.format(provider=provider))
        raise LoginMismatch(NOT_PLAN_PROVIDER.format(provider=provider, plans=', '.join(PLAN_PROVIDERS)))
    if login == 'key' and provider in PLAN_ONLY_PROVIDERS:
        raise LoginMismatch(PLAN_ONLY.format(provider=provider))
    if login != billing:
        if verb == 'add':
            remedy = (f'Retry sessions.py pi models add {name} with --billing {login} '
                      'and keep your other options.')
        elif verb == 'apply':
            remedy = f'Set "billing": "{login}" for {name} in the input file and retry sessions.py pi models apply FILE.'
        else:
            remedy = f'Retry sessions.py pi models set {name} --billing {login} and keep your other options.'
        raise LoginMismatch(LOGIN_MISMATCH.format(**fields, remedy=remedy, login_name=BILLING_NAMES[login]))


def _entry(data: dict[str, Any]) -> ModelEntry:
    try:
        return entry_from(data)
    except ValueError as error:
        raise Refusal(ENTRY_REFUSED.format(detail=error)) from None


def run_models(state: Path, env: Mapping[str, str], args: argparse.Namespace, now: datetime | None = None) -> int:
    """`pi models [add|set|remove|budget|plan-clear|apply]`. The list reads only, from anywhere; every change from the user's
    terminal only (`_terminal_only`, first: a session is refused before anything is read or probed)."""
    verb = getattr(args, 'models_verb', None)
    now = now or datetime.now(timezone.utc)
    if verb is None:
        return _list(state, now)
    sessions_directory._terminal_only(env)
    if verb == 'plan-clear':
        return _plan_clear(state, args.provider)
    models = load_models(state)  # for refusals and probes only: every save reloads under models_lock (j423)
    if verb == 'add':
        return _add(state, env, models, args, now)
    if verb == 'set':
        return _set(state, env, models, args, now)
    if verb == 'remove':
        with models_lock(state, now):
            models = load_models(state)
            if args.name not in models.entries:
                raise Refusal(NO_SUCH_MODEL.format(name=sanitize(args.name)))
            save_models(state, replace(models, entries={name: entry for name, entry in models.entries.items()
                                                        if name != args.name}))
        print(f'Removed {args.name}.')
        return 0
    if verb == 'budget':
        return _budget(state, models, args, now)
    return _apply(state, env, models, Path(args.file), now)


def _plan_clear(state: Path, provider: str) -> int:
    if provider not in PLAN_PROVIDERS:
        raise Refusal(f"After access returns, run `sessions.py pi models plan-clear PROVIDER` in your terminal "
                      f"with one of {', '.join(PLAN_PROVIDERS)}.")
    retry = f'run `sessions.py pi models plan-clear {provider}` again in your terminal after access returns.'
    try:
        cleared = plans.clear_plan_out(state, provider)
    except core.LockBusy:
        raise Refusal(f'{core.PLAN_STATE_FILE} busy: {retry}') from None
    if not cleared:
        raise Refusal(f'Could not update {core.PLAN_STATE_FILE}. Check the file and {retry}')
    print(f'Local ChatGPT plan limit mark cleared for {provider}.')
    return 0


def _add(state: Path, env: Mapping[str, str], models: Models, args: argparse.Namespace, now: datetime) -> int:
    thinking = args.thinking
    if thinking is None and str(args.model).split('/', 1)[0] in models.local:  # j374 D3: the local recipe runs it off
        thinking = 'off'
    if thinking is None:
        raise Refusal(THINKING_NEEDED.format(model=sanitize(args.model)))
    entry = _entry({'name': args.name, 'model': args.model, 'thinking': thinking, 'tiers': [],
                    'atOnce': args.at_once, 'projects': [project_path(path) for path in args.project or []],
                    'notes': args.notes or '', 'billing': args.billing or 'key'})
    if entry.name in models.entries:
        raise Refusal(MODEL_EXISTS.format(name=entry.name))
    plan_caps_refusal(entry, models.budgets.get(entry.provider))  # R7: before the probe
    check_entry(entry, env, models.local.get(entry.provider), verb='add')  # slow: outside the lock
    with models_lock(state, now):
        models = load_models(state)
        if entry.name in models.entries:  # another writer added it during the probe
            raise Refusal(MODEL_EXISTS.format(name=entry.name))
        plan_caps_refusal(entry, models.budgets.get(entry.provider))  # a budget changed during the probe
        save_models(state, replace(models, entries={**models.entries, entry.name: entry}))
    print(f'Added {entry.name}: {entry.model}, no tiers yet (sessions.py pi models set {entry.name} --tiers TIER,...).')
    return 0


def _set(state: Path, env: Mapping[str, str], models: Models, args: argparse.Namespace, now: datetime) -> int:
    """The options given over the entry, probed outside the lock; then, under it, the same options over the reloaded
    entry: what the probe checked (model, so provider; projects; the local provider) changed meanwhile -> refused."""
    current = models.entries.get(args.name)
    if current is None:
        raise Refusal(NO_SUCH_MODEL.format(name=sanitize(args.name)))
    probed = _with_options(current, args)
    plan_caps_refusal(probed, models.budgets.get(probed.provider))  # R7: before the probe
    local = models.local.get(probed.provider)
    check_entry(probed, env, local)  # slow: outside the lock
    with models_lock(state, now):
        models = load_models(state)
        reloaded = models.entries.get(args.name)
        if reloaded is None:
            raise Refusal(NO_SUCH_MODEL.format(name=sanitize(args.name)))
        entry = _with_options(reloaded, args)
        if (entry.model, entry.projects, models.local.get(entry.provider), entry.billing) \
                != (probed.model, probed.projects, local, probed.billing):
            raise Refusal(CHANGED_WHILE_CHECKING.format(name=entry.name))
        plan_caps_refusal(entry, models.budgets.get(entry.provider))  # a budget changed during the probe
        if args.tiers is not None:
            unstable_entries(state)  # damaged fingerprints.json: refused before anything is written
        save_models(state, replace(models, entries={**models.entries, entry.name: entry}))
        if args.tiers is not None:
            clear_unstable(state, entry.name, now)  # R10: the user's tiers end `unstable`
    print(f'Set {entry.name}: {_entry_line(entry)}')
    return 0


def _with_options(current: ModelEntry, args: argparse.Namespace) -> ModelEntry:
    """`pi models set`'s options over `current`: only the options given change."""
    data = entry_data(current)
    for option, key in (('model', 'model'), ('thinking', 'thinking'), ('at_once', 'atOnce'), ('notes', 'notes'),
                        ('billing', 'billing')):
        if getattr(args, option) is not None:
            data[key] = getattr(args, option)
    if args.tiers is not None:
        data['tiers'] = [tier.strip() for tier in args.tiers.split(',') if tier.strip()]
    if args.project:
        data['projects'] = [project_path(path) for path in args.project]
    if args.no_projects:
        data['projects'] = []
    return _entry(data)


def _budget(state: Path, models: Models, args: argparse.Namespace, now: datetime) -> int:
    changes = {key: getattr(args, option) for option, key in BUDGET_FLAGS
               if hasattr(args, option)}  # SUPPRESS default: absent unless given; `none` clears
    if args.provider in models.local and any(changes.get(key) is not None for key in ('monthlyUsd', 'maxRunUsd')):
        raise Refusal(CAP_LOCAL.format(provider=sanitize(args.provider)))
    budget = set_budget(state, args.provider, changes, now)
    print(f'Budget {args.provider}: {_budget_text(budget)}')
    return 0


def set_budget(state: Path, provider: str, changes: Mapping[str, Any], now: datetime) -> Budget:
    """The one budget writer (`pi models budget`): `changes` (models.json keys) over the provider's budget as
    reloaded under models_lock, checked, saved, the level file refreshed. Refusal on a bad budget."""
    from sessions_pi_local import loopback_of  # lazy: not a part
    with models_lock(state, now):
        models = load_models(state)
        current = models.budgets.get(provider)
        data = {**(budget_data(current) if current is not None else {}), **changes}
        if data.get('fixRounds') is None:
            raise Refusal(FIX_ROUNDS_NEEDED.format(provider=sanitize(str(provider))))
        try:
            budget = budget_from(provider, data, provider in models.local, loopback_of(models.local, provider))
        except ValueError as error:
            raise Refusal(BUDGET_REFUSED.format(detail=error)) from None
        save_models(state, replace(models, budgets={**models.budgets, provider: budget}))
        refresh_levels(state, now)  # the Pi hook reads the cap from it (j402 D2); under the lock: never an older cap
    return budget


def _apply(state: Path, env: Mapping[str, str], models: Models, path: Path, now: datetime) -> int:
    """A file of entries + budgets, all checked as add checks them (outside the lock), then merged into models.json
    as reloaded under models_lock and saved at once: one refusal changes nothing."""
    try:
        given = models_from(json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError) as error:
        raise Refusal(APPLY_DAMAGED.format(path=path, detail=error)) from None
    entries = {name: replace(entry, projects=tuple(project_path(root) for root in entry.projects))
               for name, entry in given.entries.items()}
    merged = {**models.budgets, **given.budgets}
    for entry in entries.values():  # R7: count caps against the budgets as merged, before any probe
        plan_caps_refusal(entry, merged.get(entry.provider))
    for entry in entries.values():
        check_entry(entry, env, models.local.get(entry.provider), verb='apply')
    with models_lock(state, now):
        models, unstable = load_models(state), unstable_entries(state)  # damaged: refused before any write
        entries = {name: replace(entry, tiers=lowest_only(entry.tiers)) if name in unstable else entry
                   for name, entry in entries.items()}  # R10: an unstable entry stays at TIERS[0] at most
        merged = {**models.budgets, **given.budgets}  # as reloaded: the one dict checked and saved (T3-M1)
        for entry in entries.values():  # a budget changed during the checks
            plan_caps_refusal(entry, merged.get(entry.provider))
        save_models(state, replace(models, entries={**models.entries, **entries}, budgets=merged))
        refresh_levels(state, now)
    print(f'Applied {len(entries)} model(s) and {len(given.budgets)} budget(s): '
          + (', '.join(sorted(entries) + sorted(given.budgets)) or 'nothing'))
    return 0


# -- the list ---------------------------------------------------------------------------------------


def _usd(value: float | None) -> str:
    if value is None:
        return 'none'
    return f'{value:.4g}' if 0 < value < 0.01 else f'{value:.2f}'


def _budget_text(budget: Budget) -> str:
    return f'monthly {_usd(budget.monthly_usd)} USD, per run {_usd(budget.max_run_usd)}, ' + _counts(budget)


def _counts(budget: Budget) -> str:
    return (f'turns {budget.max_turns}, minutes {budget.max_minutes}, idle {budget.idle_minutes}, '
            f'fix rounds {budget.fix_rounds}')


def _spend_line(provider: str, spend: Spend, budget: Budget | None) -> str:
    """`anthropic: spent 8.00 USD this month of 10.00 (workers 2.00, Pi sessions 6.00; 80%, warn); <budget>`: the
    month total (workers + Pi sessions) against the monthly cap; cap 0 drops the percent."""
    parts = f'workers {spend.workers:.2f}, Pi sessions {spend.sessions:.2f}'
    head = f'  {provider}: spent {spend.total:.2f} USD this month'
    if budget is None:
        return f'{head} ({parts}), no budget'
    if budget.monthly_usd is None:
        return f'{head} ({parts}), no monthly cap; {_budget_text(budget)}'
    pct = cost.percent(spend.total, budget.monthly_usd)
    shown = ('' if pct is None else f'{pct}%, ') + level(spend.total, budget.monthly_usd)
    return f'{head} of {_usd(budget.monthly_usd)} ({parts}; {shown}); {_budget_text(budget)}'


def _entry_line(entry: ModelEntry) -> str:
    return (f'{entry.model}, thinking {entry.thinking}, tiers {",".join(entry.tiers) or "none"}, at once '
            f'{entry.at_once}, projects {"; ".join(entry.projects) or "any"}'
            + (', bills plan' if entry.billing == 'plan' else ''))


def track_record(lines: list[dict[str, Any]]) -> Counter[tuple[str, str, str]]:
    """(model, tier, verdict) -> runs, from ledger verdict lines; a run's latest verdict counts, once; a model's
    fingerprint line (R10: its model changed) drops its verdicts before it."""
    latest: dict[object, tuple[str, str, str]] = {}
    for index, line in enumerate(lines):
        model, tier, verdict = line.get('model'), line.get('tier'), line.get('verdict')
        if line.get('kind') == 'fingerprint':
            latest = {run: counted for run, counted in latest.items() if counted[0] != model}
        elif line.get('kind') == 'verdict' and isinstance(model, str) and tier in TIERS \
                and verdict in ('accepted', 'rejected'):
            latest[line.get('run') or index] = (model, str(tier), str(verdict))
    return Counter(latest.values())


def _tier_up(entry: ModelEntry, record: Counter[tuple[str, str, str]]) -> str | None:
    """The TIER_UP line (spec D6): enough accepted and none rejected at the model's top tier, a tier above it."""
    if not entry.tiers or entry.tiers[-1] == TIERS[-1]:
        return None
    top = entry.tiers[-1]
    accepted, rejected = record[(entry.name, top, 'accepted')], record[(entry.name, top, 'rejected')]
    if accepted < TIER_UP_ACCEPTED or rejected:
        return None
    upper = TIERS[TIERS.index(top) + 1]
    return (f'TIER_UP {entry.name}: {accepted} accepted, 0 rejected at {top}: trust it with {upper}? '
            f'sessions.py pi models set {entry.name} --tiers {",".join(entry.tiers + (upper,))}')


@dataclass(frozen=True)
class ModelDiagnostic:
    """Display text only. No entries, local metadata, spend or model configuration."""
    budgets: tuple[str, ...]
    warning = ('The local provider name openai-codex is now reserved. Resolve the name conflict before dispatch. '
               'Only unrelated configured limits are shown.')


def _configured_limits(provider: str, budget: Budget) -> str:
    parts = []
    for label, amount in (('monthly', budget.monthly_usd), ('per run', budget.max_run_usd)):
        if amount is not None:
            text = _usd(amount)
            parts.append(f'{label} {text if float(text) == amount else amount} USD')
    for label, count in (('turns', budget.max_turns), ('minutes', budget.max_minutes),
                         ('idle minutes', budget.idle_minutes), ('fix rounds', budget.fix_rounds)):
        if count is not None:
            parts.append(f'{label} {count}')
    return f'{provider}: ' + ', '.join(parts)


def _legacy_limits(text: str) -> ModelDiagnostic | None:
    """Recognize just the pre-j484 local name collision. Validate all fields before showing any caps."""
    from sessions_pi_local import key_env_name, local_from, provider_from

    def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError('duplicate field')
        return fields

    reserved = 'openai-codex'
    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict):
        return None
    local, entries, budgets = data.get('local'), data.get('entries', []), data.get('budgets', {})
    if not isinstance(local, dict) or reserved not in local:
        return None
    if not isinstance(entries, list) or not isinstance(budgets, dict):
        return None
    provider_from(reserved, local[reserved])
    other = local_from({name: item for name, item in local.items() if name != reserved})
    if 'billing' in local[reserved] or any(key_env_name(name) == key_env_name(reserved) for name in other):
        return None
    names: set[str] = set()
    for item in entries:
        name, model = entry_fields(item)[:2]
        if name in names:
            return None
        names.add(name)
        if model.split('/', 1)[0] == reserved:
            if 'billing' in item:
                return None
        else:
            entry = entry_from(item)
            if entry.provider in local and entry.billing == 'plan':
                return None
    limits = []
    for provider, raw in sorted(budgets.items()):
        budget = budget_from(provider, raw, provider in local)
        if provider != reserved:
            limits.append(_configured_limits(provider, budget))
        elif 'billing' in raw:
            return None
    return ModelDiagnostic(tuple(limits))


def models_for_display(state: Path) -> Models | ModelDiagnostic:
    text = read_models_text(state)
    try:
        return parse_models(state, text)
    except Refusal:
        try:
            diagnostic = _legacy_limits(text)
        except (ValueError, OverflowError, RecursionError):
            diagnostic = None
        if diagnostic is None:
            raise
        return diagnostic


def _list(state: Path, now: datetime) -> int:
    models = models_for_display(state)
    if isinstance(models, ModelDiagnostic):
        print(models.warning, *models.budgets, sep='\n')
        return 2
    ledger = read_ledger(state)
    record = track_record(ledger)
    print(f'Pi models ({state}):' if models.entries else NO_MODELS)
    try:
        unstable: set[str] | None = unstable_entries(state)
    except Refusal as error:
        unstable = None  # not known which are unstable: no TIER_UP at all
        print(f'  Model fingerprints unreadable, no TIER_UP: {error}')
    for entry in models.entries.values():
        local = models.local.get(entry.provider)
        print(f'  {entry.name}: {_entry_line(entry)}' + (f' (local, no spend, {local.mode})' if local else ''))
        if entry.notes:
            print(f'    {sanitize(entry.notes)}')
    spends, plan = display_usage(state, now, models, ledger)
    for item in plan:
        print('  ' + plan_line(item))
        budget = models.budgets.get(item['provider'])
        if budget and item['provider'] not in spends:
            print('    ' + _counts(budget))
    if spends:
        print('Spend this local calendar month, by provider:')
    for provider, (spend, _) in spends.items():
        budget = models.budgets.get(provider)
        if provider in models.local:
            print(f'  {provider}: local, no spend ({models.local[provider].mode})'
                  + (f'; {_budget_text(budget)}' if budget is not None else ', no budget'))
        elif provider == cost.UNKNOWN_PROVIDER:  # no provider named: counted in every cap's sessions part, never capped
            print(UNKNOWN_LINE.format(sessions=spend.sessions))
        else:
            print(_spend_line(provider, spend, budget))
    refresh_levels(state, now, spends)
    judged = sorted({model for model, _, _ in record})
    if judged:
        print('Track record (latest verdict per run):')
    for model in judged:
        tiers = [f'{tier} {record[(model, tier, "accepted")]} accepted, {record[(model, tier, "rejected")]} rejected'
                 for tier in TIERS if record[(model, tier, 'accepted')] or record[(model, tier, 'rejected')]]
        print(f'  {model}: ' + '; '.join(tiers))
    for entry in models.entries.values():
        line = _tier_up(entry, record)
        if line is not None and unstable is not None and entry.name not in unstable:  # R10: unstable -> none
            print(line)
    return 0


# -- the parser -------------------------------------------------------------------------------------


def _usd_or_none(text: str) -> float | None:
    """A USD cap: 0 to CAP_USD_MOST, whole cents within float noise, stored rounded; `none` clears. NaN fails the
    range (every comparison is false), inf and 1e400 exceed it."""
    if text.strip().lower() == 'none':
        return None
    refused = argparse.ArgumentTypeError(USD_REFUSED.format(text=sanitize(text)))
    try:
        value = float(text)
    except ValueError:
        raise refused from None
    if not 0 <= value <= CAP_USD_MOST:
        raise refused
    cents = round(value, 2)
    if abs(value - cents) > 1e-9:
        raise refused
    return 0.0 if cents == 0 else cents  # -0 parses to -0.0, which json would write as -0.0


def _count_or_none(text: str) -> int | None:
    return None if text.strip().lower() == 'none' else int(text)


def add_models_parser(verbs: argparse._SubParsersAction) -> None:
    """`pi models` and its verbs, on the pi parser's verbs."""
    models = verbs.add_parser('models', help='models, budgets, month spend, plan use, track record; changes from your '
                                             'terminal only')
    changes = models.add_subparsers(dest='models_verb')
    adding = changes.add_parser('add', help='a model: Pi must list it and hold a login for its provider (an API key; '
                                            '--billing plan: a ChatGPT plan login)')
    adding.add_argument('name', help='lowercase letters, digits and hyphens, 1 to 32')
    adding.add_argument('--model', required=True, help='provider/id, as pi --list-models prints it')
    adding.add_argument('--thinking', help="Pi's thinking level for it; a local provider's model: default off, the "
                                           "level its local recipe runs at")
    adding.add_argument('--at-once', type=int, default=1, help='its runs at once (default 1)')
    adding.add_argument('--project', action='append', help='a project root it may work on; required outside '
                                                           'Anthropic; once each')
    adding.add_argument('--notes', help='a line for the list')
    plan_help = f'plan: a ChatGPT plan login, {", ".join(PLAN_PROVIDERS)} only'
    adding.add_argument('--billing', choices=BILLINGS, help='key (default): an API key, billed per token; ' + plan_help)
    setting = changes.add_parser('set', help="change a model's fields; checked as add checks them")
    setting.add_argument('name')
    setting.add_argument('--model')
    setting.add_argument('--thinking')
    setting.add_argument('--tiers', help=f'the tiers it is trusted with, comma list of {", ".join(TIERS)}; '
                                         '"" for none')
    setting.add_argument('--at-once', type=int)
    projects = setting.add_mutually_exclusive_group()  # M2.6
    projects.add_argument('--project', action='append', help='replaces its projects; once each')
    projects.add_argument('--no-projects', action='store_true', help='clears its projects')
    setting.add_argument('--notes')
    setting.add_argument('--billing', choices=BILLINGS, help='key: an API key, billed per token; ' + plan_help)
    removing = changes.add_parser('remove', help='a model off the list')
    removing.add_argument('name')
    clearing = changes.add_parser('plan-clear', help='clear a local ChatGPT plan limit mark after the limit resets')
    clearing.add_argument('provider', help=', '.join(PLAN_PROVIDERS))
    budget = changes.add_parser('budget', help="a provider credential's caps; none clears a cap")
    budget.add_argument('provider', help='the provider, as before the / in a model id')
    for option, _ in BUDGET_FLAGS:
        flag = '--' + option.replace('_', '-')
        kind = _usd_or_none if option.endswith('usd') else _count_or_none
        budget.add_argument(flag, dest=option, type=kind, default=argparse.SUPPRESS, metavar='N|none')
    applying = changes.add_parser('apply', help='a JSON file of entries + budgets, as models.json holds them, all '
                                                'checked, then saved at once')
    applying.add_argument('file')

