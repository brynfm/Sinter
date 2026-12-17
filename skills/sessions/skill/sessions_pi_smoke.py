"""`pi smoke NAME` (j299 T10): one chat request to a local model, pass = exactly one add_numbers call {a: 17, b: 25}.
Loopback local providers only (SMOKE_LOCAL_ONLY); a down server -> Refusal naming `pi local start`, never started
here. Result line in the ledger (kind smoke); tiers and track record untouched. Part of sessions.py (j207)."""

from __future__ import annotations

import json
import unicodedata
import urllib.error
from collections.abc import Callable, Mapping
from typing import NamedTuple

import sessions_pi_server_os
from sessions_base import Refusal
from sessions_pi_local import is_loopback, read_key
from sessions_pi_local_fit import local_limit
from sessions_pi_state import Models, append_ledger, load_models, state_dir

Post = Callable[..., 'tuple[int, bytes]']  # (url, key, body, timeout, most=...) as sessions_pi_server_os.http_post
ERROR_MOST = 120  # characters of a server's error message shown

PROMPT = 'Use the add_numbers tool to add 17 and 25.'
TOOL = 'add_numbers'
WANT = {'a': 17, 'b': 25}
SMOKE_LOCAL_ONLY = ('{name} is not a model on this machine (a local provider at 127.0.0.0/8 or ::1): the smoke test '
                    'sends one request to a local server only, never to a paid API or a company endpoint.')
NOT_ON_LIST = '{name} is not on the list (sessions.py pi models shows it). Local models on it: {names}.'
NO_ANSWER = 'no answer within {seconds:g} s (smokeSeconds in pi/local-limits.json); the model may still be loading, try again'
SERVER_DOWN = ('{provider} does not answer. Start it first: sessions.py pi local start {provider}; the smoke test '
               'never starts a server.')


class SmokeResult(NamedTuple):
    passed: bool
    detail: str


def _request(model: str, max_tokens: int) -> bytes:
    return json.dumps({
        'model': model, 'stream': False, 'temperature': 0, 'max_tokens': max_tokens,
        'messages': [{'role': 'user', 'content': PROMPT}],
        'tools': [{'type': 'function', 'function': {
            'name': TOOL, 'description': 'Add two integers.',
            'parameters': {'type': 'object', 'required': ['a', 'b'], 'additionalProperties': False,
                           'properties': {'a': {'type': 'integer'}, 'b': {'type': 'integer'}}}}}],
        'chat_template_kwargs': {'enable_thinking': False}, 'reasoning_effort': 'none'}).encode('utf-8')


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _server_message(body: bytes) -> str:
    """`: <error.message>` of a JSON error body, bounded, control and format characters (R30) dropped; else ''."""
    try:
        error = json.loads(body).get('error')
        message = error.get('message') if isinstance(error, dict) else error
    except (ValueError, AttributeError):
        return ''
    if not isinstance(message, str):
        return ''
    clean = ''.join(char if unicodedata.category(char)[0] != 'C' else ' ' for char in message)
    clean = ' '.join(clean.split())[:ERROR_MOST]
    return f': {clean}' if clean else ''


def _timed_out(error: OSError) -> bool:
    """A deadline hit (the server is up, slow), as against a refused or unreachable connection."""
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    return isinstance(reason, TimeoutError)


def _entry_name(models: Models, name: str) -> str | None:
    """NAME as an entry; else a loopback local provider's name that exactly one entry uses (FP-7)."""
    if name in models.entries:
        return name
    users = [entry.name for entry in models.entries.values() if entry.provider == name and name in models.local]
    return users[0] if len(users) == 1 else None


def judge(status: int, body: bytes) -> SmokeResult:
    """The answer against the pass rule: exactly one call, add_numbers, a 17 and b 25 as integers."""
    if status != 200:
        return SmokeResult(False, f'the server answered HTTP {status}{_server_message(body)}')
    try:
        message = json.loads(body)['choices'][0]['message']
        calls = message.get('tool_calls') or []
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        return SmokeResult(False, 'the answer is not a chat completion')
    if not calls:
        return SmokeResult(False, 'no tool call: the model answered in text')
    if len(calls) != 1:
        return SmokeResult(False, f'{len(calls)} tool calls, expected one')
    try:
        function = calls[0]['function']
        arguments = json.loads(function['arguments']) if isinstance(function['arguments'], str) else function['arguments']
        name = function['name']
    except (ValueError, KeyError, TypeError):
        return SmokeResult(False, 'the tool call is malformed')
    if name != TOOL:
        return SmokeResult(False, f'called {str(name)[:40]!r}, expected {TOOL}')
    if not isinstance(arguments, dict) or set(arguments) != set(WANT) \
            or not all(_is_int(arguments[key]) and arguments[key] == value for key, value in WANT.items()):
        return SmokeResult(False, 'wrong arguments, expected a=17, b=25')
    return SmokeResult(True, 'one add_numbers call with a=17, b=25')


def smoke(env: Mapping[str, str], name: str, post: Post | None = None) -> SmokeResult:
    """Refusal: unknown name, not a loopback local provider, or no answer. Else the result, written to the ledger."""
    models = load_models(state_dir(env))
    found = _entry_name(models, name)
    if found is None:
        local_names = sorted(entry.name for entry in models.entries.values()
                             if entry.provider in models.local and is_loopback(models.local[entry.provider].base_url))
        raise Refusal(NOT_ON_LIST.format(name=name, names=', '.join(local_names) or 'none'))
    name = found
    entry = models.entries[name]
    provider = models.local.get(entry.provider)
    if provider is None or not is_loopback(provider.base_url):
        raise Refusal(SMOKE_LOCAL_ONLY.format(name=name))
    send = post or sessions_pi_server_os.HTTP_POST
    url = provider.base_url.rstrip('/') + '/chat/completions'
    seconds = local_limit('smokeSeconds')
    try:
        status, body = send(url, read_key(provider, env), _request(provider.alias, int(local_limit('smokeMaxTokens'))),
                            seconds, most=seconds)
    except OSError as error:
        if not _timed_out(error):
            raise Refusal(SERVER_DOWN.format(provider=provider.name)) from None
        result = SmokeResult(False, NO_ANSWER.format(seconds=seconds))
    else:
        result = judge(status, body)
    append_ledger(state_dir(env), {'kind': 'smoke', 'model': name, 'passed': result.passed})
    return result


def run_smoke(env: Mapping[str, str], name: str) -> int:
    result = smoke(env, name)
    print(f'smoke {name}: {"PASS" if result.passed else "FAIL"}: {result.detail}')
    return 0 if result.passed else 1
