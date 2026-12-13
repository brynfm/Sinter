"""Private Pi, D23. Only synthetic settings and in-memory policies, never a live registry, MDM or model."""
import json
import os
import plistlib
from pathlib import Path

import pytest

import privacy_managed as policy
import sessions_pi_private as private
import sessions_setup

NATIVE_LINUX = policy._native_linux  # the suite replaces it before every test
LOCK = {policy.MANAGED_ONLY: True}
MERGE = {policy.BEHAVIOR: 'merge'}
OTHER = {'cleanupPeriodDays': 30}


def rules():
    return {'permissions': {'deny': [private.deny_line(Path(os.environ['SINTER_PI_STATE']))]}}


def arrange(monkeypatch, settings, *, remote=None, machine=None, user=None, files=(), platform='win32'):
    folder = settings.parent / 'policies'
    monkeypatch.setattr(sessions_setup, 'managed_folders', lambda: [folder])
    monkeypatch.setattr(policy, 'PLATFORM', platform)
    if remote is not None:
        (settings.parent / sessions_setup.REMOTE_SETTINGS).write_text(json.dumps(remote), encoding='utf-8')
    for index, item in enumerate(files):
        dest = folder / 'managed-settings.d' / f'{index:03}.json'
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(item) if isinstance(item, dict) else item, encoding='utf-8')
    reads = []

    def read(scope):
        reads.append(scope)
        value = user if scope == 'HKCU' else machine
        if isinstance(value, Exception):
            raise value
        if not isinstance(value, dict):
            return value
        return plistlib.dumps(value) if scope == 'MDM' else json.dumps(value)

    monkeypatch.setattr(policy, 'read_policy', read)
    return reads


def check(settings, *, allowed):
    state = Path(os.environ['SINTER_PI_STATE'])
    if allowed:
        assert private.check_run_folder_denied(settings, state) is None
    else:
        with pytest.raises(private.PrivateRefused) as raised:
            private.check_run_folder_denied(settings, state)
        assert raised.value.reason == 'refused-no-deny'
        assert 'sample-policy-value' not in str(raised.value)


@pytest.mark.parametrize('platform', ['darwin', 'win32'])
@pytest.mark.parametrize('highest,middle,last,allowed', [
    (LOCK, 'merge-deny', 'deny', False),
    ({**LOCK, **MERGE}, None, 'deny', True),
    (MERGE, LOCK, 'deny', False),
    ({policy.BEHAVIOR: 'first-wins'}, {**LOCK, **MERGE}, 'deny', False),
    ({}, LOCK, 'merge-deny', False),
    ({'wslInheritsWindowsSettings': True}, LOCK, 'deny', False),
    (OTHER, LOCK, None, False),
    (LOCK, OTHER, 'merge-deny', False),
    (None, 'locked-deny', None, True),
    (None, None, LOCK, False),
])
def test_admin_source_order(monkeypatch, deny_settings, platform, highest, middle, last, allowed):
    def spec(item):
        if isinstance(item, str):
            return {**rules(), **{'merge-deny': MERGE, 'deny': {}, 'locked-deny': LOCK}[item]}
        return item

    reads = arrange(monkeypatch, deny_settings, remote=highest, machine=spec(middle), platform=platform,
                    files=() if last is None else [spec(last)], user=AssertionError('must not fetch HKCU'))
    check(deny_settings, allowed=allowed)
    assert reads == ['MDM' if platform == 'darwin' else 'HKLM']


def test_user_registry_only_when_no_admin_source(monkeypatch, deny_settings):
    reads = arrange(monkeypatch, deny_settings, remote={}, machine=MERGE, user=LOCK)
    check(deny_settings, allowed=False)
    assert reads == ['HKLM', 'HKCU']
    reads = arrange(monkeypatch, deny_settings, machine={}, user={**LOCK, **rules()})
    check(deny_settings, allowed=True)
    assert reads == ['HKLM', 'HKCU']


@pytest.mark.parametrize('admin', ['remote', 'machine', 'files'])
def test_a_user_deny_never_joins_an_admin_merge(monkeypatch, deny_settings, admin):
    top = {**LOCK, **MERGE}
    reads = arrange(monkeypatch, deny_settings, user=rules(), **{admin: [top] if admin == 'files' else top})
    check(deny_settings, allowed=False)
    assert reads == ['HKLM']


@pytest.mark.parametrize('bad', [
    PermissionError('sample-policy-value'), OSError('sample-policy-value'), 'bad-json', '[]', b'{}',
    '{"allowManagedPermissionRulesOnly":true,"allowManagedPermissionRulesOnly":false}',
    '{"permissions":{"deny":[],"deny":[]}}', '{"number":NaN}', pytest.param(' ' * (policy.MAX_BYTES + 1), id='oversized'),
    {'permissions': 'sample-policy-value'}, {'permissions': {'deny': ['synthetic', 4]}},
    {policy.BEHAVIOR: 'unexpected'}, {policy.MANAGED_ONLY: 'sample-policy-value'},
    {policy.MANAGED_ONLY: 0}, {policy.MANAGED_ONLY: []},
])
def test_ambiguous_machine_cannot_supply_missing_proof(monkeypatch, deny_settings, bad, capsys):
    reads = arrange(monkeypatch, deny_settings, machine=bad, files=[rules()], user=rules())
    check(deny_settings, allowed=False)
    assert reads == ['HKLM']
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('locked,allowed', [('true', False), (True, False), ('false', True), (False, True), (None, True)])
def test_managed_only_typed_values(monkeypatch, deny_settings, locked, allowed):
    arrange(monkeypatch, deny_settings, machine={policy.MANAGED_ONLY: locked})
    check(deny_settings, allowed=allowed)


@pytest.mark.parametrize('fmt', [plistlib.FMT_BINARY, plistlib.FMT_XML])
def test_mdm_plist(monkeypatch, deny_settings, fmt):
    reads = arrange(monkeypatch, deny_settings, platform='darwin', machine=plistlib.dumps({**LOCK, **rules()}, fmt=fmt))
    check(deny_settings, allowed=True)
    assert reads == ['MDM']


@pytest.mark.parametrize('bad', [b'not-a-plist', 'wrong type', b'<plist><dict><key>k</key><true/>'
                                 b'<key>k</key><false/></dict></plist>', {'sandbox': {'enabled': True}},
                                 {'sandbox': {'enabled': 'unknown'}}, {'sandbox': []}])
def test_bad_or_sandboxed_mdm_stops_private_work(monkeypatch, deny_settings, bad):
    arrange(monkeypatch, deny_settings, platform='darwin', machine=bad)
    check(deny_settings, allowed=False)


@pytest.mark.parametrize('bad', ['[1]', '{"a":1,"a":2}', {policy.MANAGED_ONLY: 'maybe'},
                                 {'permissions': {'deny': False}}, '{'])
def test_bad_fragment_cannot_borrow_a_deny_from_another_fragment(monkeypatch, deny_settings, bad):
    arrange(monkeypatch, deny_settings, files=[bad, rules()])
    check(deny_settings, allowed=False)


def test_no_native_lookup_on_linux_and_one_read_per_file(monkeypatch, deny_settings):
    reads = arrange(monkeypatch, deny_settings, platform='linux', files=[LOCK, rules()])
    monkeypatch.setattr(policy, '_native_linux', lambda: True)
    original = policy._file
    requests = []

    def once(path):
        requests.append(path)
        return original(path)

    monkeypatch.setattr(policy, '_file', once)
    check(deny_settings, allowed=True)
    assert not reads and len(set(requests)) == len(requests) == 4


def test_ambiguous_user_settings_cannot_prove_the_deny(monkeypatch, deny_settings):
    arrange(monkeypatch, deny_settings)
    raw = json.dumps(rules())
    deny_settings.write_text('{"permissions":{},' + raw[1:], encoding='utf-8')
    check(deny_settings, allowed=False)

@pytest.mark.parametrize('location', ['remote', 'machine', 'files'])
def test_never_implicitly_run_or_ignore_a_policy_helper(monkeypatch, deny_settings, location):
    dynamic = {'policyHelper': {'path': 'synthetic-only'}}
    arrange(monkeypatch, deny_settings, **{location: [dynamic] if location == 'files' else dynamic})
    check(deny_settings, allowed=False)


def test_mdm_helper_is_not_static_evidence(monkeypatch, deny_settings):
    arrange(monkeypatch, deny_settings, platform='darwin', machine={'policyHelper': {'path': 'synthetic'}})
    check(deny_settings, allowed=False)


def test_user_registry_cannot_be_the_only_evidence(monkeypatch, deny_settings):
    arrange(monkeypatch, deny_settings, user={**LOCK, **rules()})
    deny_settings.write_text('{}', encoding='utf-8')
    check(deny_settings, allowed=False)


@pytest.mark.parametrize('platform_key', ['kernel', 'WSL_INTEROP', 'WSL_DISTRO_NAME'])
def test_unproven_wsl_inheritance_refuses(monkeypatch, deny_settings, platform_key):
    from types import SimpleNamespace
    for name in ('WSL_DISTRO_NAME', 'WSL_INTEROP'):
        monkeypatch.delenv(name, raising=False)
    if platform_key != 'kernel':
        monkeypatch.setenv(platform_key, 'synthetic')
    monkeypatch.setattr(policy, '_native_linux', NATIVE_LINUX)
    info = SimpleNamespace(sysname='Linux', version='test', release='Microsoft-standard-WSL2'
                           if platform_key == 'kernel' else 'synthetic')
    monkeypatch.setattr(os, 'uname', lambda: info, raising=False)
    reads = arrange(monkeypatch, deny_settings, platform='linux')
    check(deny_settings, allowed=False)
    assert not reads

def test_plain_linux_uses_the_local_policy_chain(monkeypatch, deny_settings):
    from types import SimpleNamespace
    monkeypatch.delenv('WSL_INTEROP', raising=False)
    monkeypatch.delenv('WSL_DISTRO_NAME', raising=False)
    monkeypatch.setattr(policy, '_native_linux', NATIVE_LINUX)
    info = SimpleNamespace(sysname='Linux', version='fixture', release='synthetic')
    monkeypatch.setattr(os, 'uname', lambda: info, raising=False)
    reads = arrange(monkeypatch, deny_settings, platform='linux')
    check(deny_settings, allowed=True)
    assert not reads


def test_missing_kernel_identity_is_not_positive_evidence(monkeypatch):
    monkeypatch.delenv('WSL_INTEROP', raising=False)
    monkeypatch.delenv('WSL_DISTRO_NAME', raising=False)
    monkeypatch.delattr(os, 'uname', raising=False)
    assert not NATIVE_LINUX()
