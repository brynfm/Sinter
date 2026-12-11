"""pi models (spec D1, j240): the model list with budgets, month spend per provider and track record per tier, and
the TIER_UP suggestion; add, set, remove, budget and apply from the user's terminal only (v1: the autonomous
coordinator's path is not built). add checks that Pi lists the id and holds an API-key login for the provider, and
refuses a key from the environment. Pi is asked through the PI_PROBE seam (tests always replace it).
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

import sessions_directory
from sessions_base import NO_WINDOW, Refusal
import outside_hook_cost as cost
from sessions_pi_spend import Spend, level, month_spend, refresh_levels, sessions_by_provider
from sessions_pi_state import (TIERS, Budget, ModelEntry, Models, budget_data, budget_from, entry_data,
                               entry_from, load_models, models_from, models_lock, read_ledger, runs, save_models)
from sessions_store import sanitize

if TYPE_CHECKING:
    from sessions_pi_local import LocalProvider

PROVIDER_ENV = {'anthropic': ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_OAUTH_TOKEN'),
                'google': ('GEMINI_API_KEY', 'GOOGLE_API_KEY'), 'openai': ('OPENAI_API_KEY',)}
HOME_PROVIDER = 'anthropic'  # code stays with the provider the user already works with: no projects list needed
TIER_UP_ACCEPTED = 5  # spec D6: tier-up suggested at this many accepted, none rejected, at the model's top tier
PROBE_SECONDS = 60
PI_PACKAGE = ('node_modules', '@earendil-works', 'pi-coding-agent')
DETAIL_MOST = 200

NOT_LISTED_LOCAL = '{model}: Pi lists no model {id} under its provider in {path}: rerun pi local setup.'
NOT_LISTED = '{model} is not in `pi --list-models {id}`{detail}: name it as provider/id, as that list prints it.'
NOT_READY = ('{provider} is not ready in Pi (`pi auth check --provider {provider}`: {status}): log in with an API key '
             'first (pi, then /login).')
NOT_API_KEY = ('{provider} logs in to Pi by {kind}, not an API key: Pi workers bill an API key only, never a '
               'subscription login.')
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
MODEL_EXISTS = '{name} is on the list already: change it with pi models set {name}.'
NO_SUCH_MODEL = '{name} is not on the list (pi models shows it).'
CHANGED_WHILE_CHECKING = '{name} changed while checking (another pi models command): run again. Nothing saved.'
FIX_ROUNDS_NEEDED = 'A new budget for {provider} needs --fix-rounds (how many test-fix rounds a run gets).'
BUDGET_REFUSED = 'Budget refused: {detail}.'
APPLY_DAMAGED = ('{path} cannot be applied ({detail}): it takes {{"entries": [...], "budgets": {{...}}}}, as '
                 'models.json holds them.')
UNKNOWN_LINE = '  unknown: Pi sessions {sessions:.2f} USD this month (no provider named; counts toward every cap)'
NO_MODELS = 'No Pi models yet: add one from your terminal, pi models add NAME --model PROVIDER/ID --thinking LEVEL.'
# `budget`'s USD caps: 0 to this many USD, whole cents. Source of truth; board.ts copies it (a test pins it).
CAP_USD_MOST = 10000
USD_REFUSED = f'{{text}}: a number of USD, 0 to {CAP_USD_MOST}, at most 2 decimals, or none'
CAP_LOCAL = 'Budget refused: {provider} is a local provider: no spend, so no USD cap.'
BUDGET_FLAGS = (('monthly_usd', 'monthlyUsd'), ('max_run_usd', 'maxRunUsd'), ('max_turns', 'maxTurns'),
                ('max_minutes', 'maxMinutes'), ('idle_minutes', 'idleMinutes'), ('fix_rounds', 'fixRounds'))


def pi_command(which: Callable[[str], str | None] = shutil.which) -> list[str] | None:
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


def _probe_pi(argv: list[str]) -> tuple[int, str]:
    """Pi run once with argv: (exit code, stdout, or stderr when stdout is empty). stdin closed (Pi's print mode hangs
    on an inherited one); never `--credentials`."""
    command = pi_command()
    if command is None:
        return 127, 'pi or node is not on PATH'
    try:
        done = subprocess.run([*command, *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=PROBE_SECONDS,
                              env={**os.environ, 'PI_SKIP_VERSION_CHECK': '1'},
                              creationflags=NO_WINDOW if sys.platform == 'win32' else 0)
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


def _auth_answer(out: str) -> dict[str, Any]:
    """`pi auth check --json`: {status, provider, authType | reason}; {} when it printed no such object."""
    for text in [out, *reversed(out.splitlines())]:
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return {}


def check_entry(entry: ModelEntry, env: Mapping[str, str], local: LocalProvider | None = None) -> None:
    """Spec D1: projects named for a provider outside Anthropic; no key for the provider in the environment; Pi lists
    the id; Pi's login for the provider is ready and an API key. Refusal on the first that fails. `local` (j272): the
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
    auth_check(entry.provider)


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


def auth_check(provider: str, local: LocalProvider | None = None) -> None:
    """Pi's login for `provider` is ready and an API key (spec D1), else Refusal: at `add` and `set`, and again at
    every `pi run` (N8: a subscription login made in Pi later would bill the subscription). `local` (j272 D5): no
    `pi auth check`: the provider's URL rule, its checksum and Pi's models.json baseUrl against Sinter's record."""
    if local is not None:
        from sessions_pi_local import PI_AGENT_DIR, PI_MODELS_FILE, check_unchanged, url_refusal  # lazy: not a part
        refusal = url_refusal(local.base_url, local.private_ok)
        if refusal is not None:
            raise Refusal(refusal)
        check_unchanged(local, PI_AGENT_DIR / PI_MODELS_FILE)
        return
    code, out = PI_PROBE(['auth', 'check', '--provider', provider, '--json'])
    answer = _auth_answer(out)
    if answer.get('status') != 'ready':
        status = answer.get('reason') or answer.get('status') or f'exit {code}: {_short(out)}'
        raise Refusal(NOT_READY.format(provider=provider, status=sanitize(str(status))))
    if answer.get('authType') != 'api_key':
        kind = answer.get('authType') or 'an unnamed login'
        raise Refusal(NOT_API_KEY.format(provider=provider, kind=sanitize(str(kind))))


def _entry(data: dict[str, Any]) -> ModelEntry:
    try:
        return entry_from(data)
    except ValueError as error:
        raise Refusal(ENTRY_REFUSED.format(detail=error)) from None


def run_models(state: Path, env: Mapping[str, str], args: argparse.Namespace, now: datetime | None = None) -> int:
    """`pi models [add|set|remove|budget|apply]`. The list reads only, from anywhere; every change from the user's
    terminal only (`_terminal_only`, first: a session is refused before anything is read or probed)."""
    verb = getattr(args, 'models_verb', None)
    now = now or datetime.now(timezone.utc)
    if verb is None:
        return _list(state, now)
    sessions_directory._terminal_only(env)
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


def _add(state: Path, env: Mapping[str, str], models: Models, args: argparse.Namespace, now: datetime) -> int:
    thinking = args.thinking
    if thinking is None and str(args.model).split('/', 1)[0] in models.local:  # j374 D3: the local recipe runs it off
        thinking = 'off'
    if thinking is None:
        raise Refusal(THINKING_NEEDED.format(model=sanitize(args.model)))
    entry = _entry({'name': args.name, 'model': args.model, 'thinking': thinking, 'tiers': [],
                    'atOnce': args.at_once, 'projects': [project_path(path) for path in args.project or []],
                    'notes': args.notes or ''})
    if entry.name in models.entries:
        raise Refusal(MODEL_EXISTS.format(name=entry.name))
    check_entry(entry, env, models.local.get(entry.provider))  # slow: outside the lock
    with models_lock(state, now):
        models = load_models(state)
        if entry.name in models.entries:  # another writer added it during the probe
            raise Refusal(MODEL_EXISTS.format(name=entry.name))
        save_models(state, replace(models, entries={**models.entries, entry.name: entry}))
    print(f'Added {entry.name}: {entry.model}, no tiers yet (pi models set {entry.name} --tiers TIER,...).')
    return 0


def _set(state: Path, env: Mapping[str, str], models: Models, args: argparse.Namespace, now: datetime) -> int:
    """The options given over the entry, probed outside the lock; then, under it, the same options over the reloaded
    entry: what the probe checked (model, so provider; projects; the local provider) changed meanwhile -> refused."""
    current = models.entries.get(args.name)
    if current is None:
        raise Refusal(NO_SUCH_MODEL.format(name=sanitize(args.name)))
    probed = _with_options(current, args)
    local = models.local.get(probed.provider)
    check_entry(probed, env, local)  # slow: outside the lock
    with models_lock(state, now):
        models = load_models(state)
        reloaded = models.entries.get(args.name)
        if reloaded is None:
            raise Refusal(NO_SUCH_MODEL.format(name=sanitize(args.name)))
        entry = _with_options(reloaded, args)
        if (entry.model, entry.projects, models.local.get(entry.provider)) != (probed.model, probed.projects, local):
            raise Refusal(CHANGED_WHILE_CHECKING.format(name=entry.name))
        save_models(state, replace(models, entries={**models.entries, entry.name: entry}))
    print(f'Set {entry.name}: {_entry_line(entry)}')
    return 0


def _with_options(current: ModelEntry, args: argparse.Namespace) -> ModelEntry:
    """`pi models set`'s options over `current`: only the options given change."""
    data = entry_data(current)
    for option, key in (('model', 'model'), ('thinking', 'thinking'), ('at_once', 'atOnce'), ('notes', 'notes')):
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
    with models_lock(state, now):
        models = load_models(state)
        current = models.budgets.get(provider)
        data = {**(budget_data(current) if current is not None else {}), **changes}
        if data.get('fixRounds') is None:
            raise Refusal(FIX_ROUNDS_NEEDED.format(provider=sanitize(str(provider))))
        try:
            budget = budget_from(provider, data, provider in models.local)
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
    for entry in entries.values():
        check_entry(entry, env, models.local.get(entry.provider))
    with models_lock(state, now):
        models = load_models(state)
        save_models(state, replace(models, entries={**models.entries, **entries},
                                   budgets={**models.budgets, **given.budgets}))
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
    return (f'monthly {_usd(budget.monthly_usd)} USD, per run {_usd(budget.max_run_usd)}, turns {budget.max_turns}, '
            f'minutes {budget.max_minutes}, idle {budget.idle_minutes}, fix rounds {budget.fix_rounds}')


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
            f'{entry.at_once}, projects {"; ".join(entry.projects) or "any"}')


def track_record(lines: list[dict[str, Any]]) -> Counter[tuple[str, str, str]]:
    """(model, tier, verdict) -> runs, from ledger verdict lines; a run's latest verdict counts, once."""
    latest: dict[object, tuple[str, str, str]] = {}
    for index, line in enumerate(lines):
        model, tier, verdict = line.get('model'), line.get('tier'), line.get('verdict')
        if line.get('kind') == 'verdict' and isinstance(model, str) and tier in TIERS \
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
            f'pi models set {entry.name} --tiers {",".join(entry.tiers + (upper,))}')


def _list(state: Path, now: datetime) -> int:
    models = load_models(state)
    ledger = read_ledger(state)
    record = track_record(ledger)
    print(f'Pi models ({state}):' if models.entries else NO_MODELS)
    for entry in models.entries.values():
        local = models.local.get(entry.provider)
        print(f'  {entry.name}: {_entry_line(entry)}' + (f' (local, no spend, {local.mode})' if local else ''))
        if entry.notes:
            print(f'    {sanitize(entry.notes)}')
    sessions = sessions_by_provider(state, now)  # one read for every provider
    providers = sorted({entry.provider for entry in models.entries.values()} | set(models.budgets) | set(sessions))
    if providers:
        print('Spend this local calendar month, by provider:')
    views = runs(state) if providers else None
    for provider in providers:
        budget = models.budgets.get(provider)
        if provider in models.local:
            print(f'  {provider}: local, no spend ({models.local[provider].mode})'
                  + (f'; {_budget_text(budget)}' if budget is not None else ', no budget'))
        elif provider == cost.UNKNOWN_PROVIDER:  # no provider named: counted in every cap's sessions part, never capped
            print(UNKNOWN_LINE.format(sessions=sessions.get(provider, 0.0)))
        else:
            print(_spend_line(provider, month_spend(state, provider, now, views, ledger, sessions), budget))
    refresh_levels(state, now)
    judged = sorted({model for model, _, _ in record})
    if judged:
        print('Track record (latest verdict per run):')
    for model in judged:
        tiers = [f'{tier} {record[(model, tier, "accepted")]} accepted, {record[(model, tier, "rejected")]} rejected'
                 for tier in TIERS if record[(model, tier, 'accepted')] or record[(model, tier, 'rejected')]]
        print(f'  {model}: ' + '; '.join(tiers))
    for entry in models.entries.values():
        line = _tier_up(entry, record)
        if line is not None:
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
    models = verbs.add_parser('models', help='the model list, budgets, month spend, track record; changes from your '
                                             'terminal only')
    changes = models.add_subparsers(dest='models_verb')
    adding = changes.add_parser('add', help='a model: Pi must list it and hold an API-key login for its provider')
    adding.add_argument('name', help='lowercase letters, digits and hyphens, 1 to 32')
    adding.add_argument('--model', required=True, help='provider/id, as pi --list-models prints it')
    adding.add_argument('--thinking', help="Pi's thinking level for it; a local provider's model: default off, the "
                                           "level its local recipe runs at")
    adding.add_argument('--at-once', type=int, default=1, help='its runs at once (default 1)')
    adding.add_argument('--project', action='append', help='a project root it may work on; required outside '
                                                           'Anthropic; once each')
    adding.add_argument('--notes', help='a line for the list')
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
    removing = changes.add_parser('remove', help='a model off the list')
    removing.add_argument('name')
    budget = changes.add_parser('budget', help="a provider credential's caps; none clears a cap")
    budget.add_argument('provider', help='the provider, as before the / in a model id')
    for option, _ in BUDGET_FLAGS:
        flag = '--' + option.replace('_', '-')
        kind = _usd_or_none if option.endswith('usd') else _count_or_none
        budget.add_argument(flag, dest=option, type=kind, default=argparse.SUPPRESS, metavar='N|none')
    applying = changes.add_parser('apply', help='a JSON file of entries + budgets, as models.json holds them, all '
                                                'checked, then saved at once')
    applying.add_argument('file')

