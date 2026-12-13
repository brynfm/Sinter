"""Destination trust (j325 S1; spec D1, plan R7): ranks and identity from the shared privacy module, and the shipped
default a person confirms when a destination is added. Hooks and the Pi side import outside_hook_privacy, never this."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

from outside_hook_privacy import (LEVELS, TRUSTS, DestinationFields, Level, Trust, canonical_url, identity_of,
                                  is_credential_header, level_rank, trust_rank)
from sessions_pi_local import _is_private, is_loopback

__all__ = ['LEVELS', 'TRUSTS', 'Level', 'Trust', 'level_rank', 'trust_rank', 'canonical_url', 'is_credential_header',
           'identity_of', 'default_trust', 'account_fields', 'MACHINE_REFUSED_HARNESSES', 'TRUST_DEFAULTS_FILE',
           'RULES_DEFAULT_FILE']

STORE_DATA = Path(__file__).resolve().parent / 'store'
TRUST_DEFAULTS_FILE = STORE_DATA / 'trust-defaults.json'  # proposals per kind; values only in the file
RULES_DEFAULT_FILE = STORE_DATA / 'privacy-rules.default.json'  # O1 rules `store setup` shows for confirmation
MACHINE_REFUSED_HARNESSES = ('claude', 'antigravity', 'codex')  # their accounts run on a vendor's cloud: never machine
LOCALHOST = 'localhost'
# Ruling F15: an account's fields are fixed per harness (no resolved source); `ag:` and `codex:` have no label source in
# S1 (R23: every AG recipient `open`), so only Claude accounts take an entry.
ACCOUNT_FIELDS = {'claude': ('anthropic', 'https://api.anthropic.com', 'anthropic-messages')}

_TRUST_BY_NAME: dict[str, Trust] = {trust: trust for trust in TRUSTS}


def account_fields(harness: str, account: str) -> DestinationFields:
    """A vendor account's destination (F15; `store setup` T10, `trust set claude:<key>` T11): the harness's fixed
    provider, base URL and API, `account` = the usage registry's account key. ValueError for any other harness."""
    fixed = ACCOUNT_FIELDS.get(harness)
    if fixed is None:
        raise ValueError(f'{harness} accounts take no trust entry yet: only Claude accounts do')
    provider, base_url, api = fixed
    return DestinationFields(harness, provider, base_url, api, (), account)


def default_trust(fields: DestinationFields, plan: str | None, defaults_path: Path) -> Trust | None:
    """The shipped proposal for a new destination; None = no default, ask the person. An account (plan given): its
    plan's row. Else by host: literal loopback IP (j272 is_loopback, unchanged) -> `loopback`; the name `localhost`
    (case-folded, exact; is_loopback says no to a name, M6) -> `localhost`, a proposal only; private address (RFC 1918,
    fc00::/7) -> `private`; a listed router host or a name under it -> its row. Never `machine` for a cloud harness;
    defaults unreadable -> ask."""
    # D7: no host default for subscription use. A Claude account plan is never Pi billing evidence.
    if type(fields.billing) is not str or fields.billing != 'key' or (fields.harness == 'pi' and plan is not None):
        return None
    proposal = _proposal(fields, plan, _defaults(defaults_path))
    if proposal == 'machine' and fields.harness in MACHINE_REFUSED_HARNESSES:
        return None
    return proposal


def _proposal(fields: DestinationFields, plan: str | None, table: dict[str, Any]) -> Trust | None:
    if plan is not None:
        plans = table.get('plans')
        return _trust_value(plans.get(plan)) if isinstance(plans, dict) else None
    url = fields.base_url.strip()
    if is_loopback(url):
        return _trust_value(table.get('loopback'))
    if _is_private(url):
        return _trust_value(table.get('private'))
    host = _plain_host(url)
    if host is None:
        return None
    if host == LOCALHOST:
        return _trust_value(table.get('localhost'))
    routers = table.get('routerHosts')
    if not isinstance(routers, dict):
        return None
    for listed, value in routers.items():
        name = str(listed).casefold()
        if host == name or host.endswith('.' + name):
            return _trust_value(value)
    return None


def _plain_host(url: str) -> str | None:
    """The host, case-folded; None for a URL with user info or one urllib cannot read (no default: ask)."""
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if host is None or '@' in parts.netloc:
        return None
    return host.casefold()


def _defaults(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _trust_value(raw: object) -> Trust | None:
    return _TRUST_BY_NAME.get(raw) if isinstance(raw, str) else None
