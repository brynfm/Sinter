"""pi local records (j272 Task 2): a local-model provider's record in models.json `local`, the URL and key rules,
the checksum that pins a provider's start command + base URL, the drift check against Pi's own models.json.
Imports nothing from sessions_pi_state at module level: sessions_pi_state calls local_from / local_data lazily.
Part of sessions.py, one module per area (j207)."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from sessions_base import Refusal

PI_AGENT_DIR = Path.home() / '.pi' / 'agent'  # seam: setup writes Pi's models.json here; tests point it at a temp folder
PI_MODELS_FILE = 'models.json'
KEY_ENV_PREFIX = 'PI_LOCAL_KEY_'
MODES = ('on-demand', 'always-on')
NAME = re.compile(r'[a-z0-9][a-z0-9._-]*')  # same shape as sessions_pi_state.PROVIDER_PATTERN (no import: cycle)
LOOPBACK_V4 = ipaddress.ip_network('127.0.0.0/8')
PRIVATE_NETWORKS = tuple(ipaddress.ip_network(text) for text in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
                                                                 'fc00::/7'))
SUPERSCRIPT_DIGITS = ''.join(map(chr, (0xB9, 0xB2, 0xB3)))  # COM1-3, LPT1-3 with a superscript digit: devices too
DEVICE_NAMES = frozenset(('con', 'prn', 'aux', 'nul', 'clock$', 'conin$', 'conout$',
                          *(port + digit for port in ('com', 'lpt') for digit in '0123456789' + SUPERSCRIPT_DIGITS)))
# Windows devices: any folder, any case, any extension
DEVICE_LIST = 'con, prn, aux, nul, clock$, conin$, conout$, com0-9, lpt0-9, com and lpt with a superscript 1-3'

PROVIDER_CHANGED = 'provider {name} changed outside setup: rerun pi local setup {name}.'
NOT_LOOPBACK_HTTP = ('{url} is not a loopback address and not https: plain http goes only to 127.0.0.0/8, ::1, or a '
                     'private address (10.x, 172.16-31.x, 192.168.x, fc00::/7) confirmed with --private-ok.')
BAD_URL = '{url} is not a usable base URL: http or https, a host, no user or password or control character in it.'
KEY_PATH_CHANGED = ('The key file recorded for {name} is not {expected}: rerun pi local setup {name}. Only that file '
                    'is ever read.')
KEY_NAME_CLASH = ('{name} and {other} both map to the key variable {variable}: rename one (a provider name keeps '
                  'letters and digits apart).')
LOCAL_NAME_TAKEN = '{name} is a provider Pi workers already know (PROVIDER_ENV): name the local provider otherwise.'
START_EMPTY = 'The start command is empty: give the server program first, then its arguments.'
START_EMPTY_ARGUMENT = 'The start command holds an empty argument: drop it.'
START_NOT_ABSOLUTE = ('The start command begins with {argv0}, not a full path: the server is started by that path, '
                      'never looked up on PATH.')
START_MISSING = 'The start command begins with {argv0}, which is not a file here.'
BAD_NAME = ('{name} is not a provider name: lowercase letters, digits, . _ -, starting with a letter or digit, not '
            f'ending in a dot, and not a Windows device name ({DEVICE_LIST}, with or without an extension).')
KEY_MISSING = 'The key file for {name} ({path}) is missing or empty: rerun pi local setup {name}.'
KEYLESS_ON_DEMAND = ('--keyless is for an always-on server only: an on-demand server Sinter starts always takes its '
                     'key.')


@dataclass(frozen=True)
class LocalProvider:
    name: str
    mode: Literal['on-demand', 'always-on']
    base_url: str
    alias: str
    key_file: str
    start: tuple[str, ...]
    health_seconds: int
    stop_grace_seconds: int
    vram_gb: float | None
    ram_gb: float | None
    vram_measurable: bool
    private_ok: bool
    checksum: str
    keyless: bool = False  # j299 R26: an adopted always-on loopback server that takes no key; no key file


def local_root(env: Mapping[str, str]) -> Path:
    """R3: <localRoot> beside the Pi state folder, on every OS."""
    from sessions_pi_state import state_dir  # lazy: sessions_pi_state calls this module lazily too
    return state_dir(env).parent / 'llama'


def key_env_name(provider: str) -> str:
    return KEY_ENV_PREFIX + re.sub(r'[^A-Z0-9]', '_', provider.upper())


def key_path(env: Mapping[str, str], provider: str) -> Path:
    """The one place a provider's key lives: <localRoot>/keys/<provider>."""
    return local_root(env) / 'keys' / provider


def _has_control(text: str) -> bool:
    return any(ord(char) < 0x20 or ord(char) == 0x7F for char in text)


def _without_userinfo(url: str) -> str:
    """The URL as a refusal text may show it: no user or password, even one holding an unencoded / ? or # (T2-M1b):
    all up to the last @ goes, the scheme stays."""
    if '@' not in url:
        return url
    head, separator, _ = url.partition('//')
    return (head + separator if separator else '') + url.rpartition('@')[2]


def device_name(name: str) -> bool:
    """Windows opens these names as devices in any folder, any case, with any extension (con, con.json, NUL.x)."""
    return name.split('.', 1)[0].rstrip(' ').casefold() in DEVICE_NAMES


def is_local_name(name: str) -> bool:
    """A name a local provider can have, so a file stem Sinter may build a path from: NAME, no device name (C1), no
    trailing dot (Windows drops it: `qwen.` would share `qwen`'s key and record files)."""
    return bool(NAME.fullmatch(name)) and not device_name(name) and not name.endswith('.')


def name_refusal(name: str) -> str | None:
    """Why `name` cannot name a local provider, else None: checked before any path is built from it (T2-R1)."""
    if not is_local_name(name):
        return BAD_NAME.format(name=repr(name))
    from sessions_pi_models import PROVIDER_ENV  # lazy: that module imports sessions_pi_state
    return LOCAL_NAME_TAKEN.format(name=name) if name in PROVIDER_ENV else None


def _host_address(url: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """The URL's host as an IP literal (an IPv4-mapped IPv6 one unwrapped); None for a name, a short or decimal form,
    a URL with userinfo, or one that does not parse."""
    if _has_control(url):  # urlsplit drops tab, CR and LF: the judged URL would differ from the stored one
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        parts.port  # noqa: B018 -- a bad port raises ValueError
    except ValueError:
        return None
    if parts.scheme not in ('http', 'https') or not host or '@' in parts.netloc or '%' in host:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


def is_loopback(url: str) -> bool:
    """Literal 127.0.0.0/8 or ::1 only; "localhost" is a name, so not."""
    address = _host_address(url)
    if address is None:
        return False
    if isinstance(address, ipaddress.IPv4Address):
        return address in LOOPBACK_V4
    return address == ipaddress.IPv6Address('::1')


def _is_private(url: str) -> bool:
    address = _host_address(url)
    return address is not None and any(address in network for network in PRIVATE_NETWORKS
                                       if network.version == address.version)


def url_refusal(url: str, private_ok: bool) -> str | None:
    """None when the base URL may be used: https anywhere, http to loopback, http to a private address once the user
    confirmed it at setup (private_ok). A URL with userinfo is never usable."""
    shown = _without_userinfo(url)
    if _has_control(url):
        return BAD_URL.format(url=repr(shown))
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018
    except ValueError:
        return BAD_URL.format(url=shown)
    if parts.scheme not in ('http', 'https') or not parts.hostname or '@' in parts.netloc:
        return BAD_URL.format(url=shown)
    if parts.scheme == 'https' or is_loopback(url) or (private_ok and _is_private(url)):
        return None
    return NOT_LOOPBACK_HTTP.format(url=shown)


def start_refusal(start: Sequence[str]) -> str | None:
    """Setup's check of an on-demand start command (no recipe: every one is the user's, its checksum pins it): the
    program a full path to a file here, never looked up on PATH; no empty argument."""
    if not start:
        return START_EMPTY
    if not all(start):
        return START_EMPTY_ARGUMENT
    argv0 = start[0]
    if not os.path.isabs(argv0):
        return START_NOT_ABSOLUTE.format(argv0=argv0)
    return None if os.path.isfile(argv0) else START_MISSING.format(argv0=argv0)


def provider_checksum(provider: LocalProvider) -> str:
    """sha256 of the canonical JSON of the start command + base URL: the two things that decide what runs and where
    the key goes."""
    canonical = json.dumps({'start': list(provider.start), 'baseUrl': provider.base_url}, sort_keys=True,
                           separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def check_unchanged(provider: LocalProvider, pi_models_json: Path) -> None:
    """Refusal(PROVIDER_CHANGED) when the record's checksum no longer matches its start + base URL, or Pi's own
    models.json holds another baseUrl (or no entry) for the provider: something edited them outside setup."""
    try:
        data: object = json.loads(pi_models_json.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = None  # unreadable: no entry, so changed (after the checksum check, as before)
    check_unchanged_data(provider, data)


def check_unchanged_data(provider: LocalProvider, data: object) -> None:
    """check_unchanged's checks on Pi's models.json already parsed (the private-run gate reads it once, j277 T12)."""
    changed = Refusal(PROVIDER_CHANGED.format(name=provider.name))
    if provider_checksum(provider) != provider.checksum:
        raise changed
    providers = data.get('providers') if isinstance(data, dict) else None
    entry = providers.get(provider.name) if isinstance(providers, dict) else None
    if not isinstance(entry, dict) or entry.get('baseUrl') != provider.base_url:
        raise changed


def read_key(provider: LocalProvider, env: Mapping[str, str]) -> str | None:
    """The provider's key from <localRoot>/keys/<provider>, the path derived from its name; None for a keyless one
    (R26: no file read). A stored keyFile that is any other file is refused, never read (a hand-edited record cannot
    point Pi's key at another secret)."""
    if provider.keyless:
        return None
    path = key_path(env, provider.name)
    if os.path.normcase(os.path.realpath(provider.key_file)) != os.path.normcase(os.path.realpath(path)):
        raise Refusal(KEY_PATH_CHANGED.format(name=provider.name, expected=path))
    try:
        value = path.read_text(encoding='utf-8').strip()
    except OSError:
        value = ''
    if not value:
        raise Refusal(KEY_MISSING.format(name=provider.name, path=path))
    return value


def required_key(provider: LocalProvider, env: Mapping[str, str]) -> str:
    """read_key where a key must exist (a server Sinter starts, M3): a keyless record -> Refusal(KEYLESS_ON_DEMAND)."""
    key = read_key(provider, env)
    if key is None:
        raise Refusal(KEYLESS_ON_DEMAND)
    return key


def loopback_of(local: Mapping[str, LocalProvider], provider: str) -> bool:
    """R21: False only for a local provider off this machine (a company endpoint): its count caps are optional."""
    found = local.get(provider)
    return found is None or is_loopback(found.base_url)


def write_key(path: Path, value: str) -> None:
    """The key file, owner-only: created 0600 (POSIX) before any text goes in, then moved over the old one. Windows
    keeps the folder's own access list (the user's profile)."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)  # mode counts on POSIX only
    temp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    temp.unlink(missing_ok=True)  # a leftover of a crashed run; O_EXCL below still refuses a file planted after this
    descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8', newline='\n') as handle:
            handle.write(value)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


# -- models.json `local` ----------------------------------------------------------------------------


def _text(data: dict[str, Any], key: str, name: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:  # never echo the value: a URL or argument may hold a secret
        raise ValueError(f'local {name}: {key}: non-empty text')
    return value


def _count(data: dict[str, Any], key: str, name: str, least: int) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < least:
        raise ValueError(f'local {name}: {key} {value!r}: a whole number, {least} or more')
    return value


def _gigabytes(data: dict[str, Any], key: str, name: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f'local {name}: {key} {value!r}: a number of GB, 0 or more, or none')
    return float(value)


def _flag(data: dict[str, Any], key: str, name: str) -> bool:
    value = data.get(key)
    if not isinstance(value, bool):
        raise ValueError(f'local {name}: {key} {value!r}: true or false')
    return value


def provider_from(name: object, data: object) -> LocalProvider:
    if not isinstance(name, str) or not NAME.fullmatch(name) or name.endswith('.'):
        raise ValueError(f'local {name!r}: a provider name, lowercase letters, digits, . _ -, no trailing dot')
    if device_name(name):
        raise ValueError(f'local {name!r}: a Windows device name ({DEVICE_LIST}), not a provider')
    if not isinstance(data, dict):
        raise ValueError(f'local {name}: not an object')
    mode = data.get('mode')
    if mode not in MODES:
        raise ValueError(f'local {name}: mode {mode!r}: one of {", ".join(MODES)}')
    start = data.get('start')
    if not isinstance(start, list) or not all(isinstance(item, str) and item for item in start):
        raise ValueError(f'local {name}: start: a list of non-empty arguments, the program first (values not shown)')
    keyless = _flag({'keyless': False, **data}, 'keyless', name)  # absent (a record from before R26): keyed
    if keyless and (mode != 'always-on' or not is_loopback(_text(data, 'baseUrl', name))):
        raise ValueError(f'local {name}: keyless: only an always-on server on 127.0.0.0/8 or ::1')
    return LocalProvider(
        name=name, mode=mode, base_url=_text(data, 'baseUrl', name), alias=_text(data, 'alias', name),
        key_file=_text(data, 'keyFile', name), start=tuple(start),
        health_seconds=_count(data, 'healthSeconds', name, 1),
        stop_grace_seconds=_count(data, 'stopGraceSeconds', name, 0),
        vram_gb=_gigabytes(data, 'vramGb', name), ram_gb=_gigabytes(data, 'ramGb', name),
        vram_measurable=_flag(data, 'vramMeasurable', name), private_ok=_flag(data, 'privateOk', name),
        checksum=_text(data, 'checksum', name), keyless=keyless)


def local_from(data: object) -> dict[str, LocalProvider]:
    """models.json's `local` object; ValueError on the first bad part. A name Pi workers already know, or two names
    sharing one key variable, are refused."""
    if not isinstance(data, dict):
        raise ValueError('local: not an object')
    from sessions_pi_models import PROVIDER_ENV  # lazy: that module imports sessions_pi_state
    providers: dict[str, LocalProvider] = {}
    variables: dict[str, str] = {}
    for name, item in data.items():
        provider = provider_from(name, item)
        if provider.name in PROVIDER_ENV:
            raise ValueError(LOCAL_NAME_TAKEN.format(name=provider.name))
        variable = key_env_name(provider.name)
        if variable in variables:
            raise ValueError(KEY_NAME_CLASH.format(name=provider.name, other=variables[variable], variable=variable))
        variables[variable] = provider.name
        providers[provider.name] = provider
    return providers


def local_data(providers: Mapping[str, LocalProvider]) -> dict[str, Any]:
    return {name: {'mode': p.mode, 'baseUrl': p.base_url, 'alias': p.alias, 'keyFile': p.key_file,
                   'start': list(p.start), 'healthSeconds': p.health_seconds,
                   'stopGraceSeconds': p.stop_grace_seconds, 'vramGb': p.vram_gb, 'ramGb': p.ram_gb,
                   'vramMeasurable': p.vram_measurable, 'privateOk': p.private_ok, 'checksum': p.checksum,
                   **({'keyless': True} if p.keyless else {})}  # written only when true: older readers see no change
            for name, p in sorted(providers.items())}
