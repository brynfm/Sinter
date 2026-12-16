"""Store honour check (j325 S1 T4; spec D1, plan R3-R5): SDDL rules by role, the Windows and POSIX walks, elevation.

The conftest refuses every seam unless a test sets it (j325 T5): no real ACL, registry, token or sudo is ever read."""
import re
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import outside_hook_honour as honour

SKILL = Path(__file__).resolve().parent.parent / 'skill'
DATA = Path(__file__).resolve().parent / 'data' / 'sddl'
TRUSTED = honour.TRUSTED_SIDS
USER = 'S-1-5-21-1111111111-2222222222-3333333333-1001'  # synthetic, as user_created.txt
DIRECTORY, REPARSE = 0x10, 0x400  # FILE_ATTRIBUTE_*
STORE_FILE = 'O:BAG:SYD:AI(A;ID;FA;;;SY)(A;ID;FA;;;BA)(A;ID;0x1200a9;;;BU)'  # a file inheriting the store ACL
GOOD_STORE_JSON = {'sudoTimestamp': 'tty'}


def _sddl(name):
    """A fixture's SDDL: comment lines dropped; CRLF or LF (worktree checkouts differ, T01 M6)."""
    lines = (DATA / name).read_text(encoding='utf-8').splitlines()
    return ''.join(line.strip() for line in lines if line.strip() and not line.startswith('#'))


def _tree(monkeypatch, store, store_sddl=None, parent_sddl=None, attributes=None):
    """Seams for windows_verdict: the store gets `store_sddl`, every parent `parent_sddl`; attributes by path."""
    store_sddl = store_sddl or _sddl('store_created.txt')
    parent_sddl = parent_sddl or _sddl('programdata.txt')
    attributes = attributes or {}
    monkeypatch.setattr(honour, 'SDDL_OF', lambda path: store_sddl if path == store else parent_sddl)
    monkeypatch.setattr(honour, 'ATTRIBUTES_OF', lambda path: attributes.get(path, DIRECTORY))


def _windows(monkeypatch, elevated=False, builtin=False, **dwords):
    values = {'EnableLUA': 1, 'ConsentPromptBehaviorAdmin': 5, 'FilterAdministratorToken': 0, **dwords}
    monkeypatch.setattr(honour, 'TOKEN_ELEVATED', lambda: elevated)
    monkeypatch.setattr(honour, 'REGISTRY_DWORD', values.get)
    monkeypatch.setattr(honour, 'BUILTIN_ADMIN', lambda: builtin)


def _posix(monkeypatch, elevated=False, probe=1):
    monkeypatch.setattr(honour, 'TOKEN_ELEVATED', lambda: elevated)
    monkeypatch.setattr(honour, 'SUDO_PROBE', lambda: probe)


def _stat(mode, uid=0):
    return SimpleNamespace(st_mode=mode, st_uid=uid)


def _posix_tree(**changes):
    """stat_of for /etc/sinter: root-owned 0755 folders unless `changes` (path -> stat) says otherwise."""
    tree = {'/etc/sinter': _stat(stat.S_IFDIR | 0o755), '/etc': _stat(stat.S_IFDIR | 0o755),
            '/': _stat(stat.S_IFDIR | 0o755)}
    tree.update({path.replace('_', '/'): value for path, value in changes.items()})
    return lambda path: tree[path]


def test_store_created_passes(monkeypatch, tmp_path):
    assert honour.sddl_verdict(_sddl('store_created.txt'), 'store', TRUSTED) is None
    store = tmp_path / 'sinter'
    _tree(monkeypatch, store)
    assert honour.windows_verdict(store) is None


def test_user_created_folder_fails():
    reason = honour.sddl_verdict(_sddl('user_created.txt'), 'store', TRUSTED)
    assert reason and 'owner' in reason and USER in reason


def test_default_programdata_parent_passes():
    # R3: default C:\ and C:\ProgramData grant Users create rights; a parent allows them, a store never does.
    assert honour.sddl_verdict(_sddl('programdata.txt'), 'parent', TRUSTED) is None
    assert honour.sddl_verdict(_sddl('drive_root.txt'), 'parent', TRUSTED) is None
    assert honour.sddl_verdict(_sddl('programdata.txt'), 'store', TRUSTED)


@pytest.mark.parametrize('ace', ['(A;;FW;;;BU)', '(A;;0x2;;;BU)', '(A;;DC;;;AU)', '(A;;WD;;;BU)', '(A;;SD;;;WD)',
                                 f'(A;;FA;;;{USER})', '(A;;GA;;;BU)', '(A;;0x2000000;;;BU)'])
def test_users_write_on_file_fails(monkeypatch, tmp_path, ace):
    assert honour.sddl_verdict(STORE_FILE, 'file', TRUSTED) is None
    assert honour.sddl_verdict(STORE_FILE + '(A;;FR;;;BU)', 'file', TRUSTED) is None
    assert honour.sddl_verdict(STORE_FILE + ace, 'file', TRUSTED)
    data = tmp_path / 'sinter' / 'trust.json'
    _tree(monkeypatch, data, store_sddl=STORE_FILE + ace)
    assert 'trust.json' in honour.windows_verdict(data, role='file')


def test_inherit_only_ace_skipped():
    base = _sddl('store_created.txt')
    assert honour.sddl_verdict(base + '(A;OICIIO;FA;;;BU)', 'store', TRUSTED) is None
    assert honour.sddl_verdict(base + '(A;CIOI;FA;;;BU)', 'store', TRUSTED)  # "IO" across two codes is no IO flag


@pytest.mark.parametrize('extra_flags', ['', 'AI'])
def test_unprotected_store_dacl_fails(extra_flags):
    # P dropped from the fixture's own DACL flags (the run recorded `D:P`, the hand copy had `D:PAI`), AI optional
    base = _sddl('store_created.txt')

    def drop_protected(match):
        flags = match[1].replace('P', '')
        return 'D:' + (flags if extra_flags in flags else flags + extra_flags) + '('

    unprotected, count = re.subn(r'D:([A-Z_]*)\(', drop_protected, base, count=1)
    assert count == 1 and unprotected != base and 'D:P' not in unprotected
    reason = honour.sddl_verdict(unprotected, 'store', TRUSTED)
    assert reason and 'D:P' in reason
    assert honour.sddl_verdict(unprotected, 'file', TRUSTED) is None  # files inherit the store ACL


@pytest.mark.parametrize('ace', ['(A;;DT;;;BU)', '(A;;0x40;;;BU)', '(A;;GA;;;BU)', '(A;;GW;;;BU)', '(A;;WD;;;BU)',
                                 '(A;;WO;;;BU)', '(A;;FA;;;AU)', '(A;CI;0x1301bf;;;BU)'])
def test_parent_delete_child_fails(ace):
    parent = _sddl('programdata.txt')
    assert honour.sddl_verdict(parent + '(A;;DCLC;;;BU)', 'parent', TRUSTED) is None  # SDDL DC = 0x2 add file
    assert honour.sddl_verdict(parent + ace, 'parent', TRUSTED)


def test_parent_delete_on_itself_fails():
    parent = _sddl('programdata.txt')
    assert honour.sddl_verdict(parent + '(A;;SD;;;BU)', 'parent', TRUSTED)
    assert honour.sddl_verdict(parent + '(A;OICIIO;SD;;;BU)', 'parent', TRUSTED) is None
    assert honour.sddl_verdict(parent.replace('O:SY', f'O:{USER}'), 'parent', TRUSTED)


def test_unknown_ace_type_fails_and_object_aces_judged():
    base = _sddl('store_created.txt')
    assert honour.sddl_verdict(base + '(XA;;FA;;;BU;(WIN://SYSAPPID Contains "a)(A;;FR;;;BU"))', 'store', TRUSTED)
    assert honour.sddl_verdict(base + '(OA;;FA;bf967aba-0de6-11d0-a285-00aa003049e2;;BU)', 'store', TRUSTED)
    assert honour.sddl_verdict(base + '(OA;;FR;bf967aba-0de6-11d0-a285-00aa003049e2;;BU)', 'store', TRUSTED) is None
    # T4 review M2 ruling (spec D1 [P-m3] over R3): a type outside the known ones fails, whatever its mask, flags or SID
    for unknown in ('(ZZ;;0x1200a9;;;BU)', '(ZZ;;FR;;;SY)', '(ZZ;OICIIO;FR;;;BU)'):
        assert 'unknown ACE type' in honour.sddl_verdict(base + unknown, 'store', TRUSTED), unknown
    assert honour.sddl_verdict(base + '(D;;FA;;;BU)(OD;;FA;;;WD)', 'store', TRUSTED) is None  # deny ACEs ignored


def test_reparse_store_or_parent_fails(monkeypatch, tmp_path):
    store = tmp_path / 'sinter'
    _tree(monkeypatch, store)
    assert honour.windows_verdict(store) is None
    _tree(monkeypatch, store, attributes={store: DIRECTORY | REPARSE})
    assert 'reparse' in honour.windows_verdict(store)
    _tree(monkeypatch, store, attributes={store.parent.parent: DIRECTORY | REPARSE})
    assert 'reparse' in honour.windows_verdict(store)


def test_posix_group_writable_parent_fails():
    store = Path('/etc/sinter')
    assert honour.posix_verdict(store, stat_of=_posix_tree()) is None
    assert honour.posix_verdict(store, stat_of=_posix_tree(_etc=_stat(stat.S_IFDIR | 0o775)))
    assert honour.posix_verdict(store, stat_of=_posix_tree(_=_stat(stat.S_IFDIR | 0o757)))
    assert 'root' in honour.posix_verdict(store, stat_of=_posix_tree(_etc=_stat(stat.S_IFDIR | 0o755, uid=1000)))


def test_posix_symlink_store_fails():
    reason = honour.posix_verdict(Path('/etc/sinter'), stat_of=_posix_tree(_etc_sinter=_stat(stat.S_IFLNK | 0o777)))
    assert reason and 'symlink' in reason


def test_consent_admin_zero_untrusted(monkeypatch):
    _windows(monkeypatch)
    assert honour.elevation_verdict('win32', None) is None
    _windows(monkeypatch, ConsentPromptBehaviorAdmin=0)
    assert 'ConsentPromptBehaviorAdmin' in honour.elevation_verdict('win32', None)
    _windows(monkeypatch, ConsentPromptBehaviorAdmin=None)
    assert honour.elevation_verdict('win32', None)


def test_lua_off_untrusted(monkeypatch):
    _windows(monkeypatch, EnableLUA=0)
    assert 'EnableLUA' in honour.elevation_verdict('win32', None)
    _windows(monkeypatch, EnableLUA=None)
    assert honour.elevation_verdict('win32', None)


def test_builtin_admin_filter_off_untrusted(monkeypatch):
    _windows(monkeypatch, builtin=True)
    assert 'FilterAdministratorToken' in honour.elevation_verdict('win32', None)
    _windows(monkeypatch, builtin=True, FilterAdministratorToken=None)  # absent = off
    assert honour.elevation_verdict('win32', None)
    _windows(monkeypatch, builtin=True, FilterAdministratorToken=1)
    assert honour.elevation_verdict('win32', None) is None


@pytest.mark.parametrize('platform', ['win32', 'linux', 'darwin'])
def test_elevated_caller_untrusted(monkeypatch, platform):
    _windows(monkeypatch, elevated=True)
    monkeypatch.setattr(honour, 'SUDO_PROBE', lambda: 1)
    assert 'elevated' in honour.elevation_verdict(platform, GOOD_STORE_JSON)


def test_passwordless_sudo_untrusted(monkeypatch):
    _posix(monkeypatch)
    assert honour.elevation_verdict('linux', GOOD_STORE_JSON) is None
    _posix(monkeypatch, probe=0)
    assert 'sudo' in honour.elevation_verdict('linux', GOOD_STORE_JSON)


def test_root_without_sudo_untrusted(monkeypatch):
    _posix(monkeypatch, probe=honour.SUDO_MISSING)
    assert 'sudo' in honour.elevation_verdict('darwin', GOOD_STORE_JSON)
    calls = []

    def missing(argv, **kwargs):
        calls.append(argv)
        raise FileNotFoundError(argv[0])
    # Review M3: never real sudo. The probe reaches processes only through the module's own `subprocess` name,
    # replaced here by a namespace holding nothing but `run` and `DEVNULL`; a bare imported `run` would bypass it.
    assert 'run' not in vars(honour) and 'Popen' not in vars(honour)
    monkeypatch.setattr(honour, 'subprocess', SimpleNamespace(run=missing, DEVNULL=subprocess.DEVNULL))
    assert honour._sudo_probe() == honour.SUDO_MISSING
    assert calls == [['/usr/bin/sudo', '-k', '-n', 'true']]


def test_posix_store_json_missing_untrusted(monkeypatch):
    _posix(monkeypatch)
    for store_json in (None, {}, {'sudoTimestamp': 'global'}, {'sudoTimestamp': None}, {'sudoTimestamp': 'TTY'},
                       {'sudoTimestamp': ['tty']}, {'sudoTimestamp': {}}):  # review I1: unhashable values
        assert honour.elevation_verdict('linux', store_json), store_json
    for scope in ('tty', 'ppid', 'kernel'):
        assert honour.elevation_verdict('linux', {'sudoTimestamp': scope}) is None


def test_unreadable_sddl_fails_closed(monkeypatch, tmp_path):
    for broken in ('', 'garbage', 'O:BA', 'D:P(A;;FR;;;BU)', 'O:BAD:P(A;;FA;;;BU', 'O:BAD:P(A;;ZZ;;;BU)',
                   'O:BAD:P(A;;FA;;BU)', 'O:BAD:P(A;;FA;;;BU)x', 'O:BAD:NO_ACCESS_CONTROL', 'O:BAD:PQ',
                   'O:BAO:SYD:P', 'O:BAD:P(A;;0xZZ;;;BU)', 'O:BAD:P(A;;;;;BU)'):
        assert honour.sddl_verdict(broken, 'store', TRUSTED), broken
    store = tmp_path / 'sinter'
    _tree(monkeypatch, store)

    def unreadable(path):
        raise OSError(5, 'Access is denied')
    monkeypatch.setattr(honour, 'SDDL_OF', unreadable)
    assert 'unreadable' in honour.windows_verdict(store)
    _tree(monkeypatch, store)
    monkeypatch.setattr(honour, 'ATTRIBUTES_OF', unreadable)
    assert 'unreadable' in honour.windows_verdict(store)
    assert honour.windows_verdict(Path('relative/sinter'))
    assert 'unreadable' in honour.posix_verdict(Path('/etc/sinter'), stat_of=unreadable)
    _windows(monkeypatch)
    monkeypatch.setattr(honour, 'REGISTRY_DWORD', unreadable)
    assert honour.elevation_verdict('win32', None)

    def timed_out():
        raise subprocess.TimeoutExpired(['/usr/bin/sudo'], 5)
    _posix(monkeypatch)
    monkeypatch.setattr(honour, 'SUDO_PROBE', timed_out)
    assert honour.elevation_verdict('linux', GOOD_STORE_JSON)


def test_honour_module_imports_no_sessions_module():
    code = ('import sys; sys.path.insert(0, sys.argv[1]); before = set(sys.modules); import outside_hook_honour; '
            'print(sorted(m for m in set(sys.modules) - before if m.split(".")[0] not in sys.stdlib_module_names '
            'and not m.startswith("outside_hook_")))')
    ran = subprocess.run([sys.executable, '-I', '-c', code, str(SKILL)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == '[]'
