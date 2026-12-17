"""`sessions.py store setup` and `store setup --update-helper` (j325 S1 T10; spec D1, D2; plan R19, m6, m18; F15).

setup, owner's terminal only: one helper batch, one admin prompt, holding what the store lacks: the O1 rules from
privacy-rules.default.json for each level without one (shown here, confirmed in the prompt); a trust entry for each
destination without one (local providers, Pi entries, tracked Claude accounts): default_trust's proposal, asked here
where it has none (Enter or three refused answers: no entry, it counts `open`; `machine` refused for a cloud harness's
account); floors and pinned roots for the unconfirmed marks of every known root (this repo, the guard-paths list,
the store's floor roots), one `floor-root` per project pinning all its clones (review I1); a reset for each store file
that fails the helper's parse. A value the store holds stays (`trust set`, `privacy rules set`, `privacy lower` change
those). After the helper applied it: minted markers, guard paths; declined or refused: nothing written. Release hash
null and no honoured store helper -> refused (R19). `old` = what the helper reads: a stored value outside its set =
null (T8 note).

--update-helper: a `helper-update` to the kit helper's full text; kit sha256 != recorded release hash -> refused. An
elevated verb: it offers this repo's unconfirmed marks for its prompt (spec D2, Q-B; review M1).

T11: `trust` (any caller) lists each destination: name, identity's first 12 hex (never a URL or path), the store's
trust, `changed` when its current identity has no entry and one labelled DEST holds other fields (review I1). Owner's
terminal only, a trusted store needed: `trust set DEST LEVEL`, `trust remove DEST`, `privacy rules set LEVEL TRUST`
(F7): `old` the raw stored value; set and remove also remove each entry labelled DEST at another identity (I1, C1
ruling b), remove of a DEST that no longer resolves by label only (M3); the kit's helper-update when R19 picks the kit
over the store's helper (T6 note); this repo's unconfirmed marks offered; one admin prompt; the store re-read after
it. DEST: resolve_destination."""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import urllib.parse
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, cast

import outside_hook_core as core
import outside_hook_privacy as privacy
import outside_hook_store as store_reader
import sessions_trust_change as trust_change
import sessions_trust_floor as floor
from outside_hook_privacy import LEVELS, TRUSTS, ConfigUnreadable, DestinationFields, Trust
from sessions_base import Refusal, config_root
from sessions_trust import MACHINE_REFUSED_HARNESSES, RULES_DEFAULT_FILE, TRUST_DEFAULTS_FILE, account_fields, \
    default_trust

if TYPE_CHECKING:
    from sessions_pi_state import Models

Change = trust_change.Change
Destination = tuple[str, DestinationFields, str | None]  # label, fields, plan (None: no account)
TRIES = 3
NOTHING = ('store setup: nothing to add (rules: held; trust entries: {held} held, {skipped} skipped, counting open; '
           '{projects} project(s) with marks found: each confirmed, or said above why not). A project marked elsewhere is found when store setup or '
           'sessions.py privacy confirm runs in its folder')
ACCOUNT_HARNESSES = {'ag': 'antigravity', 'codex': 'codex'}  # S1: account_fields refuses them (F15)
DEST_FORMS = 'DEST is pi:<entry>, local:<provider>, claude:<account key>, ag:<label> or codex:<label>'
LISTED = 'sessions.py trust lists the destinations'
MACHINE_REFUSED = "machine is refused for a {harness} account: its models run on the vendor's cloud"
NO_STORE = 'store: no trusted machine store ({reason}): an administrator runs sessions.py store setup first'
# review M2: store setup adopts no folder failing the honour check (P-C1), so the untrusted line never points there
NO_STORE_UNTRUSTED = 'store: the machine store fails its honour check (untrusted): sessions.py check says why'
NO_STORE_LIST = 'trust: no trusted machine store ({reason}): every destination counts open'
PRIVATE_LOCAL = ('; pi run --private still counts a pi local setup entry at its recorded local address as machine '
                 '(PRIV S4)')  # review M1: the D23 gate's branch for an absent or untrusted store
UNPARSEABLE = 'store: {name} does not parse; sessions.py store setup resets it (its entries are lost)'
IDENTITY_FORM = 'identity:'  # j299 T9: trust remove identity:<hex>
IDENTITY_HEX = re.compile(r'[0-9a-f]{12,64}')


def add_store_parser(commands: argparse._SubParsersAction) -> None:
    store = commands.add_parser('store', help='the admin-protected machine store: setup (your own terminal)')
    verbs = store.add_subparsers(dest='store_verb', required=True)
    setup = verbs.add_parser('setup', help='one admin prompt: default rules, first trust entries, floors for existing '
                                           'marks, resets of unparseable store files')
    setup.add_argument('--update-helper', action='store_true',
                       help="the store's helper replaced by this release's kit helper (the prompt shows its text)")


def add_trust_parser(commands: argparse._SubParsersAction) -> None:
    trust = commands.add_parser('trust', help='destination trust in the machine store: no verb lists it; set, remove '
                                              '(your own terminal, one admin prompt)')
    verbs = trust.add_subparsers(dest='trust_verb')
    put = verbs.add_parser('set', help="a destination's trust through the admin prompt")
    put.add_argument('destination', metavar='DEST', help=DEST_FORMS)
    put.add_argument('level', metavar='LEVEL', choices=TRUSTS, help=' | '.join(TRUSTS))
    remove = verbs.add_parser('remove', help="a destination's entry out through the admin prompt (it counts open)")
    remove.add_argument('destination', metavar='DEST', help=DEST_FORMS + '; or identity:<12+ hex> (sessions.py check)')


def add_rules_parser(verbs: argparse._SubParsersAction) -> None:
    """`rules set LEVEL TRUST` on the `privacy` verbs parser (Ruling F7)."""
    rules = verbs.add_parser('rules', help='the machine store rules: lowest trust each level of data may go to')
    words = rules.add_subparsers(dest='rules_verb', required=True)
    put = words.add_parser('set', help="a level's rule through the admin prompt (your own terminal)")
    put.add_argument('level', metavar='LEVEL', choices=LEVELS, help=' | '.join(LEVELS))
    put.add_argument('trust', metavar='TRUST', choices=TRUSTS, help=' | '.join(TRUSTS))


def run_store(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`store setup [--update-helper]`; `root` (the Claude config) and `now` unused (the dispatch's order)."""
    import sessions_directory  # deferred: large
    sessions_directory._terminal_only(env)
    return _update_helper(env) if args.update_helper else _setup(env)


def run_trust(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`trust [set DEST LEVEL | remove DEST]`; `root` and `now` unused (the dispatch's order)."""
    if args.trust_verb is None:
        return _list(env)
    import sessions_directory  # deferred: large
    sessions_directory._terminal_only(env)
    return _set_trust(env, args.destination, args.level if args.trust_verb == 'set' else None)


def run_rules(root: Path, env: Mapping[str, str], now: datetime, args: argparse.Namespace) -> int:
    """`privacy rules set LEVEL TRUST`; `root` and `now` unused (the dispatch's order)."""
    import sessions_directory  # deferred: large
    sessions_directory._terminal_only(env)
    store, documents = changing_store(store_reader.RULES_JSON)
    level, new = args.level, args.trust
    old = _held(documents, store_reader.RULES_JSON, 'rules', level, TRUSTS)
    if old == new and store.rule_for(level) == new:
        print(f'privacy rules: {level} data already needs {new}: nothing to change')
        return 0
    change: Change = {'kind': 'rule', 'level': level, 'old': old, 'new': new}
    effect = trust_change.effect(change)
    print(f'privacy rules: {level} data needs {old or "(none: machine)"} -> {new} ({effect})')
    if effect == trust_change.LOWERS:
        print(f'privacy rules: {level} data may then go to {new} destinations; the admin prompt lists lowerings first')
    code = _apply(env, [change], store)
    if code == 1:
        return 1
    reads = store_reader.open_store(store.root, floor.PLATFORM).rule_for(level)
    return _reread('privacy rules', [(f'the {level} rule', reads, new)], code)


def resolve_destination(name: str, env: Mapping[str, str]) -> DestinationFields:
    """DEST -> its fields: the name looked up, then the D23 gate's own resolve (sessions_pi_private.resolve_entry, T3;
    never a second resolve); `claude:<account key>` of a tracked account -> account_fields (F15). Refusal: an unknown
    name, a resolve the gate refuses, `ag:` and `codex:` (no entry in S1)."""
    kind, _, key = name.partition(':')
    if kind in ('pi', 'local') and key:
        import sessions_pi_state as pi_state
        return _pi_fields(name, pi_state.load_models(pi_state.state_dir(env)))
    if kind == 'claude' and key:
        if key not in _account_keys(env):
            raise Refusal(f'trust: {name}: no tracked Claude account {key} ({LISTED})')
        return account_fields('claude', key)
    if kind in ACCOUNT_HARNESSES and key:
        try:
            return account_fields(ACCOUNT_HARNESSES[kind], key)
        except ValueError as why:
            raise Refusal(f'trust: {name}: {why}') from None
    raise Refusal(f'trust: {name!r} names no destination: {DEST_FORMS}')


def _pi_fields(label: str, models: Models) -> DestinationFields:
    """`pi:<entry>` or `local:<provider>` looked up in Sinter's models.json, then resolve_entry as the gate calls it
    (Pi's models.json, the j272 record of the provider)."""
    import sessions_pi_private as private
    kind, _, name = label.partition(':')
    billing: object
    if kind == 'local':
        record = models.local.get(name)
        if record is None:
            raise Refusal(f'trust: {label}: no local provider {name} ({LISTED})')
        provider, model_id, billing = name, record.alias, 'key'
    else:
        entry = models.entries.get(name)
        if entry is None:
            raise Refusal(f'trust: {label}: no Pi entry {name} ({LISTED})')
        provider, model_id = entry.provider, entry.model.split('/', 1)[-1]
        billing = getattr(entry, 'billing', None)
    fields, _ = private.resolve_entry(label, provider, model_id, private._pi_models(provider),
                                      models.local.get(provider), billing=billing)
    return fields


def _account_keys(env: Mapping[str, str]) -> list[str]:
    import sessions_accounts as accounts
    return [accounts.account_key(account.anchor) for account in accounts.load(accounts.accounts_path(env)).tracked]


def _store_root() -> Path:
    try:
        return privacy.STORE_ROOT_OF(floor.PLATFORM)
    except Exception as error:  # noqa: BLE001 - a known-folder failure: no store path, nothing launched
        raise Refusal(f'store: the store folder cannot be found ({type(error).__name__})') from None


def _release(env: Mapping[str, str]) -> str | None:
    state = core.state_dir(config_root(env))
    return trust_change.recorded_helper_hash(state / 'installed.json', floor.PLATFORM)


def _setup(env: Mapping[str, str]) -> int:
    root = _store_root()
    try:  # R19 before any question: no release hash and no honoured store helper -> refused
        trust_change.choose_helper(root, floor.KIT / trust_change.helper_name(floor.PLATFORM), _release(env),
                                   floor.PLATFORM)
    except ValueError as error:
        raise Refusal(f'store: {error}') from None
    store = store_reader.open_store(root, floor.PLATFORM) if privacy.is_present(root) else None
    files = store.files() if store is not None else {}
    documents = {name: trust_change.shaped(name, raw) for name, raw in files.items()}
    trusts, held, skipped = _trusts(env, documents)
    batch = [*_resets(files, documents), *_rules(documents), *trusts]
    floors, roots, projects = _floors(env, store)
    batch += floors
    if not batch:
        print(NOTHING.format(held=held, skipped=skipped, projects=projects))
        return 0
    return floor.apply_batch(env, batch, roots)


def _resets(files: Mapping[str, bytes], documents: Mapping[str, object]) -> list[Change]:
    found: list[Change] = []
    for name, raw in files.items():
        if documents[name] is not None:
            continue
        if trust_change.STORE_FILE.fullmatch(name) is None:
            print(f'store: {name} does not parse and cannot be named in a reset: an administrator removes it')
            continue
        found.append({'kind': 'reset', 'file': name, 'oldSha256': hashlib.sha256(raw).hexdigest()})
    if found:
        print(f'store setup: {len(found)} store file(s) do not parse: reset (emptied; a floor file deleted), their '
              f'entries lost: {", ".join(change["file"] for change in found)}')
    return found


def _held(documents: Mapping[str, object], name: str, key: str, item: str, allowed: tuple[str, ...]) -> str | None:
    """The stored value the helper reads: outside `allowed` (or no such file, key or item) = None."""
    document = documents.get(name)
    table = document.get(key) if isinstance(document, dict) else None
    value = table.get(item) if isinstance(table, dict) else None
    if key == 'destinations':
        value = value.get('level') if isinstance(value, dict) else None
    return value if isinstance(value, str) and value in allowed else None


def _rules(documents: Mapping[str, object]) -> list[Change]:
    try:
        defaults = trust_change.load_json(RULES_DEFAULT_FILE.read_text(encoding='utf-8'))['rules']  # type: ignore
    except (OSError, ValueError, KeyError, TypeError):
        raise Refusal(f'store setup: {RULES_DEFAULT_FILE.name} unreadable: install the release again') from None
    found: list[Change] = []
    for level in LEVELS:
        new = defaults.get(level) if isinstance(defaults, dict) else None
        if new in TRUSTS and _held(documents, store_reader.RULES_JSON, 'rules', level, TRUSTS) is None:
            found.append({'kind': 'rule', 'level': level, 'old': None, 'new': new})
    if found:
        print('store setup: rules (privacy-rules.default.json), confirm them in the admin prompt: ' +
              ', '.join(f'{change["level"]} -> {change["new"]}' for change in found))
    return found


def _destinations(env: Mapping[str, str]) -> tuple[list[Destination], list[tuple[str | None, str]]]:
    """(label, fields, plan) per destination: local providers, Pi entries (the gate's resolve), tracked Claude
    accounts (plan '' when none: the account row, never a URL default); and the unresolved: (label, why), label None
    when Sinter's models.json cannot be read."""
    import sessions_accounts as accounts
    import sessions_pi_state as pi_state
    found: list[Destination] = []
    failed: list[tuple[str | None, str]] = []
    try:
        models = pi_state.load_models(pi_state.state_dir(env))
    except Refusal as why:
        failed.append((None, str(why)))
        models = None
    if models is not None:
        labels = [f'local:{name}' for name in sorted(models.local)] + [f'pi:{name}' for name in sorted(models.entries)]
        for label in labels:
            try:
                found.append((label, _pi_fields(label, models), None))
            except (Refusal, ValueError) as why:  # PrivateRefused is a Refusal
                failed.append((label, str(why)))
    registry = accounts.load(accounts.accounts_path(env))
    for account in registry.tracked:
        key = accounts.account_key(account.anchor)
        found.append((f'claude:{key}', account_fields('claude', key), account.plan or ''))
    return found, failed


def _trusts(env: Mapping[str, str], documents: Mapping[str, object]) -> tuple[list[Change], int, int]:
    """Trust changes for destinations the store lacks; how many it holds; how many stay without one (skipped at the
    question, or unstorable: they count open)."""
    found: list[Change] = []
    seen: set[str] = set()
    held = skipped = 0
    destinations, failed = _destinations(env)
    for label_or_none, why in failed:
        print(f'store setup: {why}; no Pi destination added' if label_or_none is None else
              f'store setup: {label_or_none} not resolved ({why}); no trust entry')
    for label, fields, plan in destinations:
        try:
            identity = privacy.identity_of(fields)
        except privacy.ResolveRefused as why:
            print(f'store setup: {label}: {why}; no trust entry')
            continue
        if identity in seen:
            continue
        seen.add(identity)
        if _held(documents, store_reader.TRUST_JSON, 'destinations', identity, TRUSTS):
            held += 1
            continue
        new = default_trust(fields, plan, TRUST_DEFAULTS_FILE) or _asked(label, fields)
        if new is None:
            skipped += 1
            continue
        change = trust_change.trust_change(fields, label, None, new)
        try:
            trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': [change]})
        except ValueError as why:
            print(f'store setup: {label} cannot be stored ({why}); no trust entry')
            skipped += 1
            continue
        found.append(change)
    if found:
        print(f'store setup: {len(found)} trust entr(ies): ' +
              ', '.join(f'{change["label"]} {change["new"]}' for change in found))
    return found, held, skipped


def _asked(label: str, fields: DestinationFields) -> Trust | None:
    """The owner's trust for a destination with no default; None: skipped (Enter, or three refused answers)."""
    account = fields.harness in MACHINE_REFUSED_HARNESSES
    allowed: tuple[Trust, ...] = ('open', 'org') if account else TRUSTS
    where = f'account {fields.account}' if account else _host(fields.base_url)
    if fields.harness == 'pi':
        where += f', billing {fields.billing}'
    for _ in range(TRIES):
        said = floor.ANSWER(f'trust for {label} ({where}): {" / ".join(allowed)}, Enter = no entry (counts open)? ')
        answer = said.strip().lower()
        if not answer:
            break
        if answer in allowed:
            return next(trust for trust in allowed if trust == answer)
        if answer == 'machine':
            print(MACHINE_REFUSED.format(harness=fields.harness))
        else:
            print(f'answer one of {", ".join(allowed)}')
    print(f'store setup: {label}: no trust entry (counts open); sessions.py trust set adds one later')
    return None


def _host(url: str) -> str:
    """Host and port only: a URL's path or query may carry a key."""
    try:
        parts = urllib.parse.urlsplit(url)
        return f'{parts.hostname}:{parts.port}' if parts.port else str(parts.hostname)
    except ValueError:
        return 'an unreadable address'


def _floors(env: Mapping[str, str], store: store_reader.TrustedStore | None) -> tuple[list[Change], list[Path], int]:
    """Floor and floor-root changes for every known root's unconfirmed marks (one minted id per root), merged: one
    floor-root per project, its clones' roots folded in (review I1); the roots; how many held a privacy.json."""
    view: privacy.StoreView = store if store is not None else privacy.NoTrustedStore('absent')
    minted: dict[str, str] = {}
    found: list[Change] = []
    roots = floor.known_roots(env, view)
    projects = 0
    for root in roots:
        if not root.is_dir() or os.path.isfile(root / '.git') or not privacy.is_present(root / privacy.CONFIG):
            continue
        projects += 1
        try:
            waiting = floor.unconfirmed(root, view)
            levels = floor.file_levels(root)
            changes = floor.floor_batch(root, view, {pattern: levels[pattern] for pattern in waiting}, minted)
            if changes:
                trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': changes})
        except (ConfigUnreadable, Refusal, ValueError) as why:
            print(f'store setup: project {root.name}: marks stay unconfirmed ({why})')
            continue
        if changes:
            print(f'store setup: project {root.name}: {len(waiting)} unconfirmed mark(s) join the admin prompt')
        found += changes
    return floor.merged(found), roots, projects


def _update_helper(env: Mapping[str, str]) -> int:
    name = trust_change.helper_name(floor.PLATFORM)
    if floor.helper_not_built():
        raise Refusal(f'store: {trust_change.HELPER_NOT_BUILT}')
    release = _release(env)
    if release is None:
        raise Refusal(f'store: no release hash recorded for {name}: publish, install, then store setup')
    change = floor.helper_update(release, _store_root())
    if change['oldSha256'] == release:
        print('store: the store helper is already this release\'s helper; nothing to update')
        return 0
    print(f'store: helper {change["oldSha256"] or "(none)"} -> {release}; the admin prompt shows the new helper\'s '
          f'full text')
    roots = floor.here()
    return floor.apply_batch(env, floor.merged([change, *_offered(roots)]), roots)


def _offered(roots: list[Path], store: privacy.StoreView | None = None) -> list[Change]:
    try:  # spec D2: the next elevated verb offers the unconfirmed marks (skippable)
        return floor.offer_unconfirmed(roots, store)
    except Refusal as why:  # the offer only: the verb's own change goes on alone
        print(f'{why}; unconfirmed marks not offered')
        return []


# -- trust, trust set|remove, privacy rules set (T11) ----------------------------------------------------------------

def changing_store(name: str) -> tuple[store_reader.TrustedStore, dict[str, object]]:
    """The trusted store a change verb edits and its files as the helper parses them; `name`, the file it edits,
    unparseable -> refused here (the helper would refuse it: setup resets it)."""
    view = privacy.current_store(floor.PLATFORM)
    if not isinstance(view, store_reader.TrustedStore):
        if view.reason == 'untrusted':
            raise Refusal(NO_STORE_UNTRUSTED)
        raise Refusal(f'store: {trust_change.HELPER_NOT_BUILT}' if floor.helper_not_built() else
                      NO_STORE.format(reason=view.reason))
    documents: dict[str, object] = {file: trust_change.shaped(file, raw) for file, raw in view.files().items()}
    if name in documents and documents[name] is None:
        raise Refusal(UNPARSEABLE.format(name=name))
    return view, documents


def trust_changes(env: Mapping[str, str], name: str, new: Trust | None,
                  changing: Callable[[], tuple[store_reader.TrustedStore, dict[str, object]]]
                  ) -> tuple[store_reader.TrustedStore, str | None, list[Change]]:
    """DEST's changes as `trust set` (new) or `trust remove` (None) build them, before any prompt; `pi apply` uses it
    too (j299 T8-3). (store, DEST's identity, changes). `changing` gives the store and its parsed files (changing_store),
    called after DEST resolves: a bad DEST is refused first. Each also removes the entries labelled DEST at other
    identities (review I1, C1 ruling b): `changed` clears, nothing stays silent under DEST's name."""
    if name.startswith(IDENTITY_FORM):
        return _identity_changes(name, new, changing)
    fields = resolve_destination(name, env) if new is not None else _removed_fields(name, env)
    if new == 'machine' and fields is not None and fields.harness in MACHINE_REFUSED_HARNESSES:
        raise Refusal('trust: ' + MACHINE_REFUSED.format(harness=fields.harness))
    identity = _identity(name, fields, new is None)
    store, documents = changing()
    batch: list[Change] = []
    if fields is not None and identity is not None:
        old = cast('Trust | None', _held(documents, store_reader.TRUST_JSON, 'destinations', identity, TRUSTS))
        if (old is not None) if new is None else (old != new or store.trust_for_identity(identity) != new):
            batch.append(trust_change.trust_change(fields, name, old, new))
    return store, identity, batch + _labelled(documents, name, identity)


def _identity_changes(name: str, new: Trust | None,
                      changing: Callable[[], tuple[store_reader.TrustedStore, dict[str, object]]]
                      ) -> tuple[store_reader.TrustedStore, str | None, list[Change]]:
    """`trust remove identity:<hex>` (j299 T9: an orphan identity, sessions.py check): the one entry the store reads
    whose key starts with <hex> (12 to 64 lowercase hex), removed under its own label."""
    prefix = name[len(IDENTITY_FORM):]
    if new is not None:
        raise Refusal(f'trust: {IDENTITY_FORM}<hex> takes remove only: trust set names a destination')
    if not IDENTITY_HEX.fullmatch(prefix):
        raise Refusal(f'trust: {name!r}: {IDENTITY_FORM} takes 12 to 64 lowercase hex digits')
    store, documents = changing()
    document = documents.get(store_reader.TRUST_JSON)
    entries = document.get('destinations') if isinstance(document, dict) else None
    keys = [key for key in sorted(entries) if key.startswith(prefix)] if isinstance(entries, dict) else []
    if len(keys) != 1:
        raise Refusal(f'trust: {name}: ' + ('no store entry has it' if not keys else
                                           f'{len(keys)} store entries start with it: give more hex'))
    assert isinstance(entries, dict)
    entry, read = entries[keys[0]], _store_reads(keys[0], entries[keys[0]])
    if read is None:
        raise Refusal(f'trust: {name}: ' + _unlisted_note('', True, False))
    label = entry.get('label') if isinstance(entry.get('label'), str) else name
    return store, keys[0], [trust_change.trust_change(read[0], label, read[1], None)]


def _set_trust(env: Mapping[str, str], name: str, new: Trust | None) -> int:
    """`trust set` (new) or `trust remove` (None): trust_changes, one admin prompt, the store read back."""
    store, identity, batch = trust_changes(env, name, new, lambda: changing_store(store_reader.TRUST_JSON))
    if not batch:
        subject = f'trust: {name}' + (f' {identity[:12]}' if identity is not None else '')
        print(f'{subject}: no entry the store reads (it counts open): nothing to remove' if new is None else
              f'{subject} is already {new}: nothing to change')
        return 0
    try:
        trust_change.validate_change({'schema': trust_change.SCHEMA, 'changes': batch})
    except ValueError as why:
        raise Refusal(f'trust: {name}: cannot be stored ({why})') from None
    for change in batch:  # each identity's 12 hex before the prompt
        older = f'; fields {name} no longer resolves to' if identity not in (None, change['identity']) else ''
        print(f'trust: {name} {change["identity"][:12]}: {change["old"] or "(no entry)"} -> '
              f'{change.get("new") or "(no entry)"} ({trust_change.effect(change)}{older})')
    code = _apply(env, batch, store)
    if code == 1:
        return 1
    reader = store_reader.open_store(store.root, floor.PLATFORM)
    return _reread('trust', [(f'{name} {change["identity"][:12]}', reader.trust_for_identity(change['identity']),
                              change.get('new', 'open')) for change in batch], code)


def _removed_fields(name: str, env: Mapping[str, str]) -> DestinationFields | None:
    """`trust remove`'s DEST (review M3): `claude:<key>` = account_fields, no tracked account needed (fixed fields); a
    Pi entry or local provider that no longer resolves -> None: its entries go by label only."""
    kind, _, key = name.partition(':')
    if kind == 'claude' and key:
        return account_fields('claude', key)
    if kind in ('pi', 'local') and key:
        try:
            return resolve_destination(name, env)
        except (Refusal, ValueError) as why:  # PrivateRefused is a Refusal; texts carry names only
            print(f'{why}; removing the entries labelled {name}')
            return None
    return resolve_destination(name, env)  # ag:, codex:, an unknown form: refused


def _identity(name: str, fields: DestinationFields | None, removing: bool) -> str | None:
    if fields is None:
        return None
    try:
        return privacy.identity_of(fields)
    except privacy.ResolveRefused as why:
        if not removing:
            raise Refusal(f'trust: {name}: {why}') from None
        print(f'trust: {name}: {why}; removing the entries labelled {name}')
        return None


def _labelled(documents: Mapping[str, object], name: str, identity: str | None) -> list[Change]:
    """A `trust-remove` per entry labelled `name` at another identity that the store reads (key = identity_of its
    fields, level in its set: outside_hook_store's rule). Any other grants nothing, and no change can name it (the
    helper keys by identity and matches `old`): left."""
    document = documents.get(store_reader.TRUST_JSON)
    entries = document.get('destinations') if isinstance(document, dict) else None
    found: list[Change] = []
    for key, entry in sorted(entries.items()) if isinstance(entries, dict) else ():
        if key == identity or not isinstance(entry, dict) or entry.get('label') != name:
            continue
        read = _store_reads(key, entry)
        if read is not None:
            found.append(trust_change.trust_change(read[0], name, read[1], None))
    return found


def _store_reads(key: str, entry: object) -> tuple[privacy.DestinationFields, Trust] | None:
    """outside_hook_store's rule: the entry's fields and level when the store reads it (level in its set, key =
    identity_of its fields); None: it grants nothing and no change can name it."""
    if not isinstance(entry, dict):
        return None
    level, fields = entry.get('level'), store_reader.fields_from_record(entry.get('fields'))
    if fields is None or level not in TRUSTS:
        return None
    try:
        return (fields, cast(Trust, level)) if privacy.identity_of(fields) == key else None
    except privacy.ResolveRefused:
        return None


def _apply(env: Mapping[str, str], changes: list[Change], store: store_reader.TrustedStore) -> int:
    """`changes` and this repo's offered marks: one admin prompt (apply_batch; run_batch adds the kit's
    helper-update when needed)."""
    roots = floor.here()
    return floor.apply_batch(env, floor.merged([*changes, *_offered(roots, store)]), roots)


def _reread(verb: str, read: list[tuple[str, str, str]], code: int) -> int:
    """After the helper said applied: per (subject, what the store reads now (open_store: uncached), wanted); one not
    `wanted` -> 1. `subject` bare (`pi:box 0123abcd4567`): no doubled `trust:` (review M5)."""
    wrong = [(subject, now) for subject, now, wanted in read if now != wanted]
    for subject, now in wrong:
        print(f'store: applied, but the store reads {subject} as {now}' +
              (': sessions.py trust shows what holds' if verb == 'trust' else ''))
    for subject, now, _ in [] if wrong else read:
        print(f'{verb}: {subject}: the store holds {now}')
    return 1 if wrong else code


def _unlisted_note(label: str, unread: bool, named: bool) -> str:
    """A store entry no destination here resolves to: ignored (no verb names it), older fields of a destination here
    (its verbs clear it), or neither."""
    if unread:
        return ('(ignored: the store cannot read this entry, so it grants nothing; no verb can name it: an '
                'administrator removes it from trust.json by hand)')
    if named:
        return (f'(older fields of {label}: sessions.py trust set {label} LEVEL clears it; trust remove {label} '
                f'removes every {label} entry)')
    return '(no destination here resolves to it)'


def _list(env: Mapping[str, str]) -> int:
    view = privacy.current_store(floor.PLATFORM)
    labels: dict[str, str] = {}  # identity -> the label its trust.json entry holds
    unread: set[str] = set()  # keys the store does not read (_store_reads): no verb can name them
    if isinstance(view, store_reader.TrustedStore):
        raw = view.files().get(store_reader.TRUST_JSON)
        document = trust_change.shaped(store_reader.TRUST_JSON, raw) if raw is not None else None
        if raw is not None and document is None:  # review M4
            print(UNPARSEABLE.format(name=store_reader.TRUST_JSON) + '; until then every destination counts open')
        entries = document.get('destinations') if document is not None else None
        for key, entry in (entries.items() if isinstance(entries, dict) else ()):
            label = entry.get('label') if isinstance(entry, dict) else None
            labels[key] = label if isinstance(label, str) else ''
            if _store_reads(key, entry) is None:
                unread.add(key)
    else:
        local = PRIVATE_LOCAL if view.reason in ('absent', 'untrusted') else ''
        print(NO_STORE_LIST.format(reason=view.reason) + local)
    destinations, failed = _destinations(env)
    rows: list[tuple[str, str, str]] = []
    listed: set[str] = set()
    for label, fields, _plan in destinations:
        try:
            identity = privacy.identity_of(fields)
        except privacy.ResolveRefused as why:
            rows.append((label, '-' * 12, f'not resolved ({why})'))
            continue
        confirmed = identity in labels  # review I1: confirmed -> never `changed`; older entries get their own rows
        level = view.trust_for_identity(identity) + ('' if confirmed else ' (no entry)')
        if fields.harness == 'pi':
            level += f' (billing {fields.billing})'
        moved = [] if confirmed else [key for key, held in labels.items() if held == label]
        if moved:
            level += (f'  changed: confirmed {view.trust_for_identity(moved[0])} for other fields ({moved[0][:12]}); '
                      f'sessions.py trust set {label} LEVEL confirms these')
        listed.update([identity, *moved[:1]])
        rows.append((label, identity[:12], level))
    for label_or_none, reason in failed:  # models.json unreadable: its text names a path, so not printed
        rows.append((label_or_none, '-' * 12, f'not resolved ({reason})') if label_or_none is not None else
                    ('pi:*', '-' * 12, "not listed: Sinter's Pi model list cannot be read (sessions.py pi models)"))
    names = {label for label, _fields, _plan in destinations}
    rows += [(trust_change.shown(labels[key]), key[:12], f'{view.trust_for_identity(key)} '
              + _unlisted_note(labels[key], key in unread, labels[key] in names))
             for key in sorted(labels) if key not in listed]
    if not rows:
        print('trust: no destination (Pi entry, local provider, tracked Claude account) and no store entry')
        return 0
    width = max(len('destination'), *(len(label) for label, _, _ in rows))
    print(f'{"destination":<{width}}  {"identity":<12}  trust')
    for label, identity, level in rows:
        print(f'{label:<{width}}  {identity:<12}  {level}')
    return 0
