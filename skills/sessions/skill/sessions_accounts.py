"""Claude accounts the board tracks, each known by its weekly reset moment: anchors, the machine-wide registry, the
account in use, prompts and requests (spec docs/2026-10-20-usage-accounts-design.md D1-D4, D7; the switch advice
the board carries: sessions_spend.py). Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import dataclasses
import json
import math
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sessions_base import (
    FIVE_HOUR_PLANS, LIMIT_PERCENT, OLD_PLANS, own_root, PLAN_SIZES, _parse_moment, Refusal, _stamp, WINDOW_SLACK)
from sessions_coordination import file_lock
from sessions_files import write_atomic

WEEK_SECONDS = 604800  # seven days: an anchor is a reset's seconds into the week
ACTIVE_ACCOUNT_DAYS = 14  # no reading this long: out of the combined week and prompts until its next reading (D5)
LIMIT = LIMIT_PERCENT  # a window this full is at its limit (D7)
PLANS = tuple(PLAN_SIZES)  # 'pro', 'max', 'ultra', 'teams-standard', 'teams-premium'
PLAN_LABELS = {'pro': 'Pro', 'max': 'Max', 'ultra': 'Ultra', 'teams-standard': 'Teams Standard',
               'teams-premium': 'Teams Premium'}
OLD_PLAN_LABELS = {'max5x': 'Max 5x', 'max20x': 'Max 20x'}  # an old plan's default name, read as the new label
STATES = ('seen', 'tracked', 'ignored')
ACTIONS = ('track', 'set', 'moved', 'notNow', 'never', 'reset', 'retire')
NAME_MAX = 40
REGISTRY_VERSION = 1
REGISTRY_BUSY = 'The accounts registry is busy (another write holds it): try again in a moment.'
DAY_NAMES = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')  # fixed: strftime's %a follows the locale
# j116 M8: a Fable read time this far ahead of now is a clock since set back: stale, and a new reading replaces it.
# Above a probe's run (60 s answer + exit wait), so two probes racing still keep the newer one.
FABLE_CLOCK_SLACK = timedelta(minutes=10)


class RegistryUnreadable(Refusal):
    """The registry exists but does not parse whole: a writer refuses rather than save over it (load_for_write)."""


@dataclasses.dataclass(frozen=True, kw_only=True)
class Account:
    """One weekly reset anchor's entry (D2). `seven_day` and `five_hour` are the newest reading's windows
    ({'percentUsed', 'resetsAt'}), read at `at`; `fable` the Fable weekly window, same shape, read apart
    (`usage --fable`, j74) at `fable_read_at` (j116 I1); `fable` None with a read time = the probe found no Fable
    window. An older record has neither: no read time reads stale."""
    anchor: int
    state: str  # seen | tracked | ignored
    name: str | None
    plan: str | None
    size: float | None  # relative weekly allowance (D4)
    kind: str = 'subscription'  # D11: the only kind so far
    first_seen: str
    last_seen: str
    history: tuple[dict, ...]  # anchors it had before a `moved`: {'anchor', 'until'}
    seven_day: dict | None
    five_hour: dict | None
    at: str
    switched_in_at: str | None  # when it last became the registry's newest account (D7)
    snoozed_at: str | None  # "not now": not prompted again until switched in after it (D3)
    retired: bool = False
    fable: dict | None = None
    fable_read_at: str | None = None


@dataclasses.dataclass(frozen=True)
class Registry:
    accounts: tuple[Account, ...] = ()
    newest_anchor: int | None = None  # the account of the newest reading that took "newest" (D7)
    newest_at: str | None = None
    # config folder -> (level, suggested level) whose hint the user silenced (sessions_level.py)
    level_kept: Mapping[str, tuple[str, str]] = dataclasses.field(default_factory=dict)

    @property
    def tracked(self) -> tuple[Account, ...]:
        return tuple(account for account in self.accounts if account.state == 'tracked' and not account.retired)

    @property
    def tracking(self) -> bool:
        return bool(self.tracked)


def anchor_of(resets_at: str | None) -> int | None:
    """A seven-day reset's seconds into the week (D1): the same each week; None when not a moment."""
    moment = _parse_moment(resets_at)
    return None if moment is None else int(moment.timestamp()) % WEEK_SECONDS


def _distance(first: int, second: int) -> int:
    difference = abs(first - second) % WEEK_SECONDS
    return min(difference, WEEK_SECONDS - difference)  # circular: resets either side of the week's origin


def anchors_match(first: int, second: int) -> bool:
    return _distance(first, second) < WINDOW_SLACK.total_seconds()


def account_key(anchor: int) -> str:
    """The anchor as weekday and time in UTC, like `thu-1000` (the epoch's week began on a Thursday)."""
    moment = datetime.fromtimestamp(anchor % WEEK_SECONDS, timezone.utc)
    return f'{DAY_NAMES[moment.weekday()].lower()}-{moment:%H%M}'


def plan_key(value: object) -> object:
    """`value` with an old plan key (max5x, max20x) read as its new one (j74); anything else unchanged."""
    return OLD_PLANS.get(value, value) if isinstance(value, str) else value


def account_label(account: Account) -> str:
    return account.name or PLAN_LABELS.get(account.plan or '') or account_key(account.anchor)


STATE_NAME = 'sinter'  # the product's state folder name under <claude>, ~/.gemini, %LOCALAPPDATA%, ~/.local/state
OLD_STATE_NAME = 'cide'  # reader: an old install's folder, used until its state is moved
MIGRATED_MARK = '.migrated'  # in the new folder: the state move finished, the old folder is no longer read
ENV_PREFIX = 'SINTER_'
OLD_ENV_PREFIX = 'CIDE_'  # reader: a setting an old install's user set by hand keeps working
_NOTED_OLD_ENV: set[str] = set()  # old names already reported on stderr in this process


def state_dir(parent: Path, name: str = STATE_NAME, old: str = OLD_STATE_NAME) -> Path:
    """The state folder under `parent`: `name` once it holds installed.json or MIGRATED_MARK (an install or the state
    move wrote it), else an old install's `old` while that folder exists, else `name` (a fresh machine). Copied into
    every script that needs it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    current = parent / name
    if (current / 'installed.json').is_file() or (current / MIGRATED_MARK).exists():
        return current
    previous = parent / old
    return previous if previous.is_dir() else current


def env_value(env: Mapping[str, str], suffix: str, prefix: str = ENV_PREFIX, old: str = OLD_ENV_PREFIX) -> str | None:
    """A setting a person sets by hand: `prefix`+`suffix`, else an old install's `old`+`suffix` (one stderr line per
    process per name). Runner-internal and test-only names are read directly, never through here."""
    def find(name: str) -> str | None:
        if name in env:
            return env[name]
        if os.name == 'nt':  # Windows names are case-insensitive; a plain dict may hold `Path` for `PATH`
            for key, found in env.items():
                if key.upper() == name.upper():
                    return found
        return None

    value = find(prefix + suffix)
    if value is not None or old == prefix:
        return value
    value = find(old + suffix)
    if value is not None and old + suffix not in _NOTED_OLD_ENV:
        _NOTED_OLD_ENV.add(old + suffix)
        print(f'{old}{suffix} is the old name of {prefix}{suffix}: set {prefix}{suffix} instead.', file=sys.stderr)
    return value


def antigravity_data_dir(here: Path | None = None) -> Path | None:
    """Sinter's data folder when this script runs inside an Antigravity plugin
    (<home>/.gemini/config/plugins/sinter/skills/<skill>/<script>): <home>/.gemini/sinter; else None (a Claude install).
    Absolute, never resolved: a linked skills folder must not hide the layout. Copied into every script that needs
    it (a script runs alone); tests/test_sinter_data_dir.py keeps the copies equal."""
    here = Path(__file__).absolute() if here is None else here
    if len(here.parents) < 6:
        return None
    if tuple(here.parents[index].name for index in range(1, 6)) == ('skills', 'sinter', 'plugins', 'config', '.gemini'):
        return state_dir(here.parents[5])
    return None


def accounts_path(env: Mapping[str, str] | None = None) -> Path:
    """The machine-wide registry (D2): never under config_root, so a config folder per account cannot split it:
    under `~/.claude`, or Sinter's own root where no Claude folder holds an install (none named by CLAUDE_CONFIG_DIR
    either: that may be Claude's in any place). `SINTER_ACCOUNTS` moves it (tests set it); inside an Antigravity plugin:
    ~/.gemini/sinter/accounts.json."""
    chosen = env_value(env or {}, 'ACCOUNTS') or env_value(os.environ, 'ACCOUNTS')
    if chosen:
        return Path(chosen)
    home = Path.home()
    named = (env or {}).get('CLAUDE_CONFIG_DIR') or os.environ.get('CLAUDE_CONFIG_DIR')
    own = None if named else own_root(home)
    return (antigravity_data_dir() or state_dir(own or home / '.claude')) / 'accounts.json'


def _anchor(value: object) -> int | None:
    """`value` when it is an anchor (whole seconds into the week), else None."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value < WEEK_SECONDS:
        return value
    return None


def _number(value: object) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def _size(value: object) -> float | None:
    """`value` when it is a size (D4: above 0, at most 100), else None."""
    number = _number(value)
    return number if number is not None and 0 < number <= 100 else None


def _string(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _window(value: object) -> dict | None:
    """A reading's window, {'percentUsed', 'resetsAt'}; None when absent or malformed."""
    if not isinstance(value, Mapping):
        return None
    percent = _number(value.get('percentUsed'))
    if percent is None or not 0 <= percent <= 100:
        return None
    return {'percentUsed': percent, 'resetsAt': _string(value.get('resetsAt'))}


def _history(value: object) -> tuple[dict, ...]:
    if not isinstance(value, list):
        return ()
    return tuple({'anchor': entry['anchor'], 'until': entry['until']} for entry in value
                 if isinstance(entry, Mapping) and _anchor(entry.get('anchor')) is not None
                 and isinstance(entry.get('until'), str))


def _account(item: object) -> Account | None:
    """One stored entry; None when it does not parse (skipped, never fatal)."""
    if not isinstance(item, Mapping):
        return None
    anchor, state = _anchor(item.get('anchor')), item.get('state')
    first_seen, last_seen, at = (_string(item.get(key)) for key in ('firstSeen', 'lastSeen', 'at'))
    if anchor is None or state not in STATES or first_seen is None or last_seen is None or at is None:
        return None
    stored_plan, name, size = item.get('plan'), _string(item.get('name')), _size(item.get('size'))
    plan = plan_key(stored_plan)
    if isinstance(stored_plan, str) and stored_plan in OLD_PLAN_LABELS and name == OLD_PLAN_LABELS[stored_plan]:
        name = PLAN_LABELS[OLD_PLANS[stored_plan]]  # the old plan's default name follows the rename
    return Account(anchor=anchor, state=state, name=name, plan=plan if isinstance(plan, str) and plan in PLANS else None,
                   size=None if size is None else float(size), kind=_string(item.get('kind')) or 'subscription',
                   first_seen=first_seen, last_seen=last_seen, history=_history(item.get('history')),
                   seven_day=_window(item.get('sevenDay')), five_hour=_window(item.get('fiveHour')), at=at,
                   switched_in_at=_string(item.get('switchedInAt')), snoozed_at=_string(item.get('snoozedAt')),
                   retired=item.get('retired') is True, fable=_window(item.get('fable')),
                   fable_read_at=_string(item.get('fableReadAt')))


def load(path: Path) -> Registry:
    """The registry to read; missing, unreadable or corrupt -> empty, never raises. Writers use load_for_write."""
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        return Registry()
    if not isinstance(data, dict) or not isinstance(data.get('accounts'), list):
        return Registry()
    return _registry(data, tuple(account for account in map(_account, data['accounts']) if account is not None))


def load_for_write(path: Path) -> Registry:
    """The registry a writer saves back whole (review C-F5): missing -> empty; unreadable, not JSON, the wrong
    shape or any entry _account cannot parse (a newer Sinter's) -> Refusal, so the file and every tracked account in
    it stay as they are."""
    def unreadable(why: str) -> RegistryUnreadable:
        return RegistryUnreadable(f'The accounts registry {path} cannot be read ({why}): nothing written; fix or delete it.')
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return Registry()
    except OSError as error:
        raise unreadable(str(error)) from error
    except (ValueError, RecursionError):  # UnicodeDecodeError is a ValueError
        raise unreadable('not JSON') from None
    if not isinstance(data, dict) or not isinstance(data.get('accounts'), list):
        raise unreadable('no account list')
    accounts = tuple(map(_account, data['accounts']))
    if None in accounts:
        raise unreadable(f'entry {accounts.index(None) + 1} is not one this version reads')
    return _registry(data, tuple(account for account in accounts if account is not None))


def _registry(data: dict, accounts: tuple[Account, ...]) -> Registry:
    newest = data.get('newest')
    if not isinstance(newest, dict):
        newest = {}
    anchor, at = _anchor(newest.get('anchor')), _string(newest.get('at'))
    if anchor is None or at is None:
        anchor, at = None, None
    return Registry(accounts, anchor, at, _level_kept(data.get('levelKept')))


def _level_kept(value: object) -> dict[str, tuple[str, str]]:
    """A malformed entry is dropped: that hint shows again."""
    return {folder: (pair[0], pair[1]) for folder, pair in (value.items() if isinstance(value, dict) else ())
            if isinstance(pair, list) and len(pair) == 2 and all(isinstance(item, str) for item in pair)}


def _entry(account: Account) -> dict:
    return {'anchor': account.anchor, 'state': account.state, 'name': account.name, 'plan': account.plan,
            'size': account.size, 'kind': account.kind, 'firstSeen': account.first_seen,
            'lastSeen': account.last_seen, 'history': list(account.history), 'sevenDay': account.seven_day,
            'fiveHour': account.five_hour, 'at': account.at, 'switchedInAt': account.switched_in_at,
            'snoozedAt': account.snoozed_at, 'retired': account.retired, 'fable': account.fable,
            'fableReadAt': account.fable_read_at}


def _save(path: Path, registry: Registry) -> None:
    newest = None if registry.newest_anchor is None else {'anchor': registry.newest_anchor, 'at': registry.newest_at}
    document: dict[str, object] = {'version': REGISTRY_VERSION, 'newest': newest,
                                  'accounts': [_entry(item) for item in registry.accounts]}
    if registry.level_kept:
        document['levelKept'] = {folder: list(pair) for folder, pair in registry.level_kept.items()}
    write_atomic(path, json.dumps(document, indent=2) + '\n')


def _find(accounts: Sequence[Account], anchor: int) -> int | None:
    """The index of the account whose anchor matches, the nearest when several do (D1 accepts the overlap)."""
    matches = [(_distance(item.anchor, anchor), index) for index, item in enumerate(accounts)
               if anchors_match(item.anchor, anchor)]
    return min(matches)[1] if matches else None


def _after(moment: datetime, text: str | None) -> bool:
    """`moment` is later than the stamp `text`; anything is later than no stamp."""
    other = _parse_moment(text)
    return other is None or moment > other


def _later(text: str | None, other: str | None) -> bool:
    """The stamp `text` is later than `other` (or `other` is none)."""
    moment = _parse_moment(text)
    return moment is not None and _after(moment, other)


def _latest(first: str | None, second: str | None) -> str | None:
    return second if _later(second, first) else first


def _earliest(first: str, second: str) -> str:
    earlier, other = _parse_moment(second), _parse_moment(first)
    return second if earlier is not None and (other is None or earlier < other) else first


def _with_reading(account: Account, seven_day: dict | None, five_hour: dict | None, at: str,
                  moment: datetime) -> Account:
    """A reading older than the account's never regresses it (sessions' clocks disagree); a window the reading lacks
    keeps its last value."""
    seen = dataclasses.replace(account, first_seen=_earliest(account.first_seen, at),
                               last_seen=at if _later(at, account.last_seen) else account.last_seen)
    if not _after(moment, account.at):
        return seen
    return dataclasses.replace(seen, at=at, seven_day=seven_day or account.seven_day,
                               five_hour=five_hour or account.five_hour)


def _window_at_limit(window: dict | None, now: datetime) -> bool:
    if not window or window['percentUsed'] < LIMIT:
        return False
    resets = _parse_moment(window.get('resetsAt'))
    return resets is not None and resets > now


def has_five_hour_limit(plan: str | None) -> bool:
    """Ultra has weekly limits only (j74); an unknown plan keeps the five-hour window."""
    return plan not in PLANS or plan in FIVE_HOUR_PLANS


def _limit_windows(account: Account) -> tuple[dict | None, ...]:
    return (account.seven_day, account.five_hour) if has_five_hour_limit(account.plan) else (account.seven_day,)


def at_limit(account: Account, now: datetime) -> bool:
    """A window at its limit with its reset still ahead; a passed reset counts as under (D7)."""
    return any(_window_at_limit(window, now) for window in _limit_windows(account))


def _frees_at(account: Account, now: datetime) -> datetime | None:
    """When an account at its limit is free again: the latest reset among its windows at their limit."""
    resets = [_parse_moment(window['resetsAt']) for window in _limit_windows(account)
              if window is not None and _window_at_limit(window, now)]
    return max((reset for reset in resets if reset is not None), default=None)


def _takes_newest(accounts: Sequence[Account], registry: Registry, account: Account, moment: datetime) -> bool:
    """D7: the newest reading names the account in use, except an at-limit reading never takes it from an account
    whose own newest reading is under its limits (a session left on an exhausted account), nor, both at a limit,
    from one free sooner: the hold that follows the account in use never outlasts the first account free."""
    if not _after(moment, registry.newest_at):
        return False
    current = next((item for item in accounts if item.anchor == registry.newest_anchor), None)
    if current is None or current.anchor == account.anchor or not at_limit(account, moment):
        return True
    if not at_limit(current, moment):
        return False
    frees, current_frees = _frees_at(account, moment), _frees_at(current, moment)
    return frees is None or current_frees is None or frees <= current_frees


def record_reading(path: Path, seven_day: dict | None, five_hour: dict | None, at: str,
                   previous_resets: str | None) -> Account | None:
    """Record a session's rate-limit reading against its account (D1, D2, D7) and return the account; None when
    no weekly reset is known (the seven-day window's, else the session's previous one) or `at` is no moment.
    Match and insert are one locked step: two sessions' first readings of one new anchor make one entry. Raises
    Refusal when the registry stays locked, RegistryUnreadable when it cannot be read, OSError when it cannot be
    written."""
    seven_day, five_hour, moment = _window(seven_day), _window(five_hour), _parse_moment(at)
    anchor = anchor_of(seven_day['resetsAt'] if seven_day else None)
    if anchor is None:
        anchor = anchor_of(previous_resets)
    if anchor is None or moment is None:
        return None
    with file_lock(path.with_suffix('.lock'), REGISTRY_BUSY):
        registry = load_for_write(path)
        accounts = list(registry.accounts)
        index = _find(accounts, anchor)
        if index is None:
            accounts.append(Account(anchor=anchor, state='seen', name=None, plan=None, size=None, first_seen=at,
                                    last_seen=at, history=(), seven_day=seven_day, five_hour=five_hour, at=at,
                                    switched_in_at=None, snoozed_at=None))
            index = len(accounts) - 1
        else:
            accounts[index] = _with_reading(accounts[index], seven_day, five_hour, at, moment)
        newest_anchor, newest_at = registry.newest_anchor, registry.newest_at
        if _takes_newest(accounts, registry, accounts[index], moment):
            if newest_anchor != accounts[index].anchor:
                accounts[index] = dataclasses.replace(accounts[index], switched_in_at=at)
            newest_anchor, newest_at = accounts[index].anchor, at
        _save(path, dataclasses.replace(registry, accounts=tuple(accounts), newest_anchor=newest_anchor,
                                        newest_at=newest_at))
        return accounts[index]


def _clock_set_back(moment: datetime, read_at: str | None) -> bool:
    """j116 M8: a stored read time further ahead of `moment` than FABLE_CLOCK_SLACK: a clock since set back."""
    stored = _parse_moment(read_at)
    return stored is not None and stored - moment > FABLE_CLOCK_SLACK


def record_fable(path: Path, fable: dict | None, week_resets: str | None, at: str) -> Account | None:
    """Put the Fable weekly window, read at `at`, on the probed account (`usage --fable`, j74; read time j116 I1):
    the one whose anchor matches the reply's seven-day reset, else the registry's newest. `fable` None: the probe
    found no Fable window, recorded as such, unless the account holds a window whose reset is still ahead (j116 I3:
    a degraded reply never hands a held week back). A reading older than the account's is dropped, unless that read
    time is past the slack ahead (M8). Never names the account in use: the reading is not the session's. None when
    no account matches, `fable` is malformed or `at` is no moment. Raises Refusal when the registry stays locked,
    RegistryUnreadable when it cannot be read, OSError when it cannot be written."""
    window, anchor, moment = _window(fable), anchor_of(week_resets), _parse_moment(at)
    if (fable is not None and window is None) or moment is None:
        return None
    with file_lock(path.with_suffix('.lock'), REGISTRY_BUSY):
        registry = load_for_write(path)
        accounts = list(registry.accounts)
        index = _find(accounts, anchor) if anchor is not None else next(
            (place for place, item in enumerate(accounts) if item.anchor == registry.newest_anchor), None)
        if index is None:
            return None
        current = accounts[index]
        if not _after(moment, current.fable_read_at) and not _clock_set_back(moment, current.fable_read_at):
            return current  # another probe's newer reading stands
        held_until = _parse_moment(current.fable.get('resetsAt')) if current.fable is not None else None
        if window is None and held_until is not None and held_until > moment:
            return current  # I3: the window in force stays, with its read time
        accounts[index] = dataclasses.replace(accounts[index], fable=window, fable_read_at=at)
        _save(path, dataclasses.replace(registry, accounts=tuple(accounts)))
        return accounts[index]


def active(account: Account, now: datetime) -> bool:
    seen = _parse_moment(account.last_seen)
    return not account.retired and seen is not None and now - seen <= timedelta(days=ACTIVE_ACCOUNT_DAYS)


def in_use(registry: Registry, now: datetime) -> Account | None:
    """D7: the registry's newest account when it is tracked and active; None when the newest is untracked or there
    is none (D10: the coordinator's own meter stands in)."""
    account = next((item for item in registry.accounts if item.anchor == registry.newest_anchor), None)
    return account if account is not None and account.state == 'tracked' and active(account, now) else None


def _day_time(moment: datetime) -> str:
    local = moment.astimezone()
    return f'{DAY_NAMES[local.weekday()]} {local:%H:%M}'


def _resets(account: Account) -> str:
    """When its week resets: the newest reading's reset in local time, else the anchor in UTC."""
    reset = _parse_moment(account.seven_day['resetsAt']) if account.seven_day else None
    if reset is not None:
        return _day_time(reset)
    moment = datetime.fromtimestamp(account.anchor, timezone.utc)
    return f'{DAY_NAMES[moment.weekday()]} {moment:%H:%M} UTC'


def _unsnoozed(account: Account) -> bool:
    snoozed = _parse_moment(account.snoozed_at)
    if snoozed is None:
        return True
    switched = _parse_moment(account.switched_in_at)
    return switched is not None and switched > snoozed


def prompted(registry: Registry, now: datetime) -> tuple[Account, ...]:
    """D3: the seen accounts to offer for tracking, once tracking has begun or two accounts have reported; "not
    now" holds until the account is switched in again."""
    current = [item for item in registry.accounts if item.state in ('seen', 'tracked') and active(item, now)]
    if not registry.tracking and len(current) < 2:
        return ()
    return tuple(item for item in current if item.state == 'seen' and _unsnoozed(item))


def board_entries(registry: Registry, now: datetime,
                  advice: Mapping[int, Mapping[str, str]] | None = None) -> list[dict]:
    """D8: the board JSON's `accounts`: tracked accounts by label, then the prompted ones by when they were
    switched in. Each carries its newest reading, so the side bar paces it (D5) without reading the registry, and a
    tracked one its switch advice by anchor ({'kind', 'text'}: sessions_spend.spend_advice, j497 D5); plain mappings,
    as sessions_spend imports this module."""
    using = in_use(registry, now)
    asked = {item.anchor for item in prompted(registry, now)}
    advised: Mapping[int, Mapping[str, str]] = advice or {}

    def entry(account: Account) -> dict:
        tracked = account.state == 'tracked'
        given = advised.get(account.anchor) if tracked else None
        return {'key': account_key(account.anchor), 'anchor': account.anchor, 'state': account.state,
                'name': account.name, 'plan': account.plan, 'size': account.size,
                'sevenDay': account.seven_day, 'fiveHour': account.five_hour, 'fable': account.fable,
                'at': account.at, 'active': active(account, now), 'inUse': using is not None and using.anchor == account.anchor,
                'advice': None if given is None else {'kind': given['kind'], 'text': given['text']},
                'prompt': not tracked,
                'promptSince': None if tracked else account.switched_in_at or account.first_seen}

    tracked = sorted(registry.tracked, key=lambda item: (account_label(item).casefold(), item.anchor))
    offered = sorted((item for item in registry.accounts if item.anchor in asked),
                     key=lambda item: (item.switched_in_at or item.first_seen, item.anchor))
    return [entry(item) for item in (*tracked, *offered)]


def _settings(account: Account, plan: str | None, size: float | None, name: str | None) -> Account:
    """`set`: a size or name left at its plan's default follows a new plan; one set by hand is kept (D4)."""
    new_size, new_name = account.size, account.name
    if plan is not None:
        if account.size is None or account.size == PLAN_SIZES.get(account.plan or ''):
            new_size = float(PLAN_SIZES[plan])
        if account.name is None or account.name == PLAN_LABELS.get(account.plan or ''):
            new_name = PLAN_LABELS[plan]
    return dataclasses.replace(account, plan=plan or account.plan,
                               size=float(size) if size is not None else new_size,
                               name=name if name is not None else new_name)


def _fable_source(newer: Account, older: Account) -> Account:
    """Of two accounts merged, the one whose Fable reading is newer: by read time; else (older records) the one
    holding a window."""
    if _later(older.fable_read_at, newer.fable_read_at) or (newer.fable is None and newer.fable_read_at is None):
        return older
    return newer


def _merged(into: Account, seen: Account, now: datetime) -> Account:
    """`moved`: the tracked account takes the seen anchor and keeps its name, plan and size; its old anchor goes to
    history; the newer of the two readings is kept."""
    newer = seen if _later(seen.at, into.at) else into
    fable_from = _fable_source(newer, into if newer is seen else seen)
    return dataclasses.replace(
        into, anchor=seen.anchor, history=into.history + ({'anchor': into.anchor, 'until': _stamp(now)},),
        seven_day=newer.seven_day, five_hour=newer.five_hour, at=newer.at,
        fable=fable_from.fable, fable_read_at=fable_from.fable_read_at,
        first_seen=_earliest(into.first_seen, seen.first_seen),
        last_seen=seen.last_seen if _later(seen.last_seen, into.last_seen) else into.last_seen,
        switched_in_at=_latest(into.switched_in_at, seen.switched_in_at))


def _checked(body: object) -> tuple[dict | None, str]:
    """The request's fields, or None and the one-sentence refusal."""
    if not isinstance(body, Mapping):
        return None, 'An account request must be a JSON object.'
    action, plan, size, name = body.get('action'), plan_key(body.get('plan')), body.get('size'), body.get('name')
    if action not in ACTIONS:
        return None, f'Unknown account action: use {", ".join(ACTIONS[:-1])} or {ACTIONS[-1]}.'
    if _anchor(body.get('anchor')) is None:
        return None, 'An account request needs the weekly reset anchor of an account the registry holds.'
    if plan is not None and plan not in PLANS:
        return None, f'A plan is one of {", ".join(PLANS)}.'
    if size is not None and _size(size) is None:
        return None, 'A size is a number above 0 and at most 100.'
    if name is not None and (not isinstance(name, str) or not 0 < len(name.strip()) <= NAME_MAX):
        return None, f'A name is 1 to {NAME_MAX} characters.'
    if action == 'track' and plan is None:
        return None, f'track needs a plan: {", ".join(PLANS)}.'
    if action == 'set' and plan is None and size is None and name is None:
        return None, 'set needs a plan, a size or a name.'
    return {'action': action, 'anchor': body['anchor'], 'plan': plan, 'size': size,
            'name': name.strip() if isinstance(name, str) else None, 'into': body.get('into')}, ''


def apply_request(path: Path, body: dict, now: datetime) -> tuple[bool, str]:
    """Apply one account request (D3): track, set, moved, notNow, never, reset or retire. Returns whether it applied
    and one sentence. A refusal is (False, why), never a raise: a request can be applied twice when the
    coordinator's save after it fails. Raises Refusal when the registry stays locked, RegistryUnreadable when it
    cannot be read."""
    request, refusal = _checked(body)
    if request is None:
        return False, refusal
    with file_lock(path.with_suffix('.lock'), REGISTRY_BUSY):
        registry = load_for_write(path)
        accounts = list(registry.accounts)
        index = _find(accounts, request['anchor'])
        if index is None:
            return False, 'No account in the registry has that weekly reset.'
        account, action, newest_anchor = accounts[index], request['action'], registry.newest_anchor
        if action == 'track':
            if account.state == 'tracked':
                return False, f'{account_label(account)} is already tracked: change it with set.'
            plan = request['plan']
            size = request['size'] if request['size'] is not None else PLAN_SIZES[plan]
            account = dataclasses.replace(account, state='tracked', plan=plan, size=float(size),
                                          name=request['name'] or PLAN_LABELS[plan], retired=False)
            said = f'Tracking {account_label(account)}, whose week resets {_resets(account)}.'
        elif action == 'set':
            if account.state != 'tracked':
                return False, 'That account is not tracked: track it first.'
            account = _settings(account, request['plan'], request['size'], request['name'])
            plan = PLAN_LABELS.get(account.plan or '', 'none')
            size = 'none' if account.size is None else f'{account.size:g}'
            said = f'{account_label(account)}: plan {plan}, size {size}.'
        elif action == 'moved':
            into_anchor = _anchor(request['into'])
            into = None if into_anchor is None else _find(accounts, into_anchor)
            if account.state != 'seen':
                return False, 'That weekly reset is no longer a new account: it was merged or answered already.'
            if into is None or accounts[into].state != 'tracked':
                return False, 'moved needs the anchor of a tracked account to merge into.'
            merged = _merged(accounts[into], account, now)
            if newest_anchor in (account.anchor, accounts[into].anchor):
                newest_anchor = merged.anchor
            accounts[into] = merged
            del accounts[index]
            _save(path, dataclasses.replace(registry, accounts=tuple(accounts), newest_anchor=newest_anchor))
            return True, f'{account_label(merged)} now resets {_resets(merged)}; its old reset is in its history.'
        elif action == 'notNow':
            account = dataclasses.replace(account, snoozed_at=_stamp(now))
            said = f'Not asking about the account whose week resets {_resets(account)} until it is switched to again.'
        elif action == 'never':
            account = dataclasses.replace(account, state='ignored')
            said = f'Never asking about the account whose week resets {_resets(account)} (reset undoes it).'
        elif action == 'reset':
            account = dataclasses.replace(account, state='seen', retired=False, snoozed_at=None)
            said = f'The account whose week resets {_resets(account)} is untracked and will be offered again.'
        else:  # retire
            account = dataclasses.replace(account, retired=True)
            said = f'{account_label(account)} is retired: out of the combined week until reset.'
        accounts[index] = account
        _save(path, dataclasses.replace(registry, accounts=tuple(accounts), newest_anchor=newest_anchor))
        return True, said
