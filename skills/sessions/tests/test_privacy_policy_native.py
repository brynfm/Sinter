"""Run directly with python -I -B -S. Only Python replacements for native APIs are used."""
import sys

if __name__ == '__main__':
    if not (sys.flags.no_site and sys.flags.isolated and sys.dont_write_bytecode and __debug__):
        raise SystemExit('Use python -I -B -S')
    sys.modules['winreg'] = sys.modules['ctypes'] = None
    blocked = []

    def guard(event, args):
        if event.startswith(('winreg.', 'ctypes.', 'socket.', 'subprocess.', 'os.system', 'os.exec',
                             'os.startfile', 'os.spawn', 'os.mkdir', 'os.rename', 'os.remove')):
            blocked.append(event)
            raise AssertionError(event)

    sys.addaudithook(guard)

import plistlib
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

if __name__ == '__main__':
    import os
    source = Path(__file__).resolve().parents[1] / 'skill' / 'privacy_policy_native.py'
    library = Path(os.__file__).resolve().parent

    def confine(event, args):
        if event == 'open' and not isinstance(args[0], int):
            path = Path(args[0]).absolute()
            if (args[2] & (os.O_WRONLY | os.O_RDWR | os.O_TRUNC | os.O_CREAT)
                    or path.resolve() != path
                    or not (path in (source, Path(__file__).resolve()) or path.is_relative_to(library))):
                blocked.append(event)
                raise AssertionError(event)

    sys.addaudithook(confine)
    from types import ModuleType
    policy = ModuleType('privacy_policy_native')
    policy.__file__ = str(source)
    exec(compile(source.read_bytes(), str(source), 'exec'), policy.__dict__)
else:
    import privacy_policy_native as policy


class Function:
    """Stand-in DLL export supporting ctypes signature declarations."""
    def __init__(self, run):
        self.run = run

    def __call__(self, *args):
        return self.run(*args)


def wide(text):
    return (text + '\0').encode('utf-16-le')


class Registry:
    HKEY_LOCAL_MACHINE, HKEY_CURRENT_USER = 41, 42
    REG_SZ, REG_EXPAND_SZ, KEY_QUERY_VALUE = 1, 2, 1

    def __init__(self):
        self.calls = []
        self.closed = self.status = 0
        self.kind = 1
        self.raw = wide('{}')
        self.error = None

    def OpenKey(self, *args):
        self.calls.append(args)
        if self.error:
            raise self.error
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed += 1

    def __int__(self):
        return 713

    def query(self, key, name, reserved, kind, buf, size):
        self.calls.append((key, name, reserved, size.value))
        kind.value, buf.raw, size.value = self.kind, self.raw, len(self.raw)
        return self.status


class Apple:
    def __init__(self):
        self.values = {'permissions': {'deny': ['Read(~/fiction/**)']}, 'allowManagedPermissionRulesOnly': True,
                       'managedSourcesBehavior': 'merge', 'sandbox': {'enabled': True}}
        self.calls = []
        self.refs = {}
        self.serial = self.encodes = 0
        self.fail = ''
        self.lib = NS(
            CFStringCreateWithCString=Function(lambda _, b, enc: self.own(b.decode()) if enc == 0x08000100 else None),
            CFPreferencesAppValueIsForced=Function(self.forced),
            CFPreferencesCopyAppValue=Function(self.copy),
            CFDictionaryCreateMutable=Function(lambda *args: self.own({})),
            CFDictionaryAddValue=Function(self.add),
            CFPropertyListCreateData=Function(self.serialize),
            CFDataGetLength=Function(lambda p: 2**31 if self.fail == 'size' else len(self.refs[p])),
            CFDataGetBytePtr=Function(lambda p: None if self.fail == 'address' else self.refs[p]),
            CFRelease=Function(self.refs.pop))

    def own(self, value):
        self.serial += 1
        self.refs[self.serial] = value
        return self.serial

    def forced(self, key, domain):
        self.calls.append(('forced', self.refs[domain], self.refs[key]))
        if self.fail == 'denied':
            raise PermissionError('SECRET')
        if self.fail == 'lost' and len(self.calls) > 1:
            return 0
        return int(self.refs[key] in self.values)

    def copy(self, key, domain):
        self.calls.append(('copy', self.refs[domain], self.refs[key]))
        return None if self.fail == 'null' else self.own(self.values[self.refs[key]])

    def add(self, obj, key, item):
        self.refs[obj][self.refs[key]] = self.refs[item]

    def serialize(self, allocator, obj, fmt, opts, error):
        if self.fail == 'serialize' or (allocator, fmt, opts, error) != (None, 200, 0, None):
            return None
        self.encodes += 1
        if self.fail == 'drift' and self.encodes > 1:
            self.refs[obj]['sandbox'] = {'enabled': False}
        if self.fail == 'extra':
            self.refs[obj]['other'] = 'SECRET'
        self.encoded = plistlib.dumps(self.refs[obj], fmt=plistlib.FMT_BINARY)
        return self.own(self.encoded)


class TestNative(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, policy, '_PLATFORM', policy._PLATFORM)
        for name in ('ctypes', 'winreg'):
            if name in sys.modules:
                self.addCleanup(sys.modules.__setitem__, name, sys.modules[name])
            else:
                self.addCleanup(sys.modules.pop, name, None)
            sys.modules[name] = None
        self.reg, self.mac, self.loads = Registry(), Apple(), []

    def win(self, name, *, winmode):
        self.loads.append((name, winmode))
        return NS(RegQueryValueExW=Function(self.reg.query))

    def cf(self, name):
        self.loads.append(name)
        return self.mac.lib

    def enable(self, platform):
        policy._PLATFORM = platform
        sys.modules['winreg'] = self.reg if platform == 'win32' else None
        sys.modules['ctypes'] = NS(
            WinDLL=self.win, CDLL=self.cf, c_void_p=int, c_long=int, c_char_p=bytes, c_uint32=int,
            c_ubyte=int, c_ulong=int, POINTER=lambda x: x, byref=lambda x: x,
            string_at=lambda p, size: b'bplist00bad' if self.mac.fail == 'invalid' else p[:size],
            create_string_buffer=lambda n: NS(raw=b''),
            wintypes=NS(HKEY=int, LPCWSTR=str, LONG=int, DWORD=lambda n=0: NS(value=n)))

    def refused(self, scope):
        with self.assertRaises((OSError, ValueError)) as exc:
            policy.read_policy(scope)
        self.assertNotIn('SECRET', str(exc.exception))
        self.assertIsNone(exc.exception.__context__)
        self.assertIsNone(exc.exception.__cause__)

    def test_wrong_scope_never_loads_an_api(self):
        for platform, scope in [('linux', 'MDM'), ('darwin', 'HKLM'), ('win32', 'MDM'), ('win32', 'HKCR'),
                                ('win32', 'HKCU/Other'), ('win32', 'hklm'), ('win32', None), ('win32', [])]:
            self.enable(platform)
            self.refused(scope)
        self.assertFalse(self.loads or self.reg.calls or self.mac.calls)

    def test_missing_native_libraries(self):
        for platform, scope in [('win32', 'HKCU'), ('darwin', 'MDM')]:
            policy._PLATFORM = platform
            self.refused(scope)

    def test_exact_win_queries_raw_text_no_cache(self):
        self.enable('win32')
        for n, (scope, hive) in enumerate((('HKLM', 41), ('HKCU', 42), ('HKLM', 41)), 1):
            self.reg.kind = 1 if n == 1 else 2
            text = '  {"fiction": "test \u2601", "change": %d}\n' % n
            self.reg.raw = wide(text)
            self.assertEqual(policy.read_policy(scope), text)
            self.assertEqual(self.loads[-1], ('advapi32.dll', 0x800))
            self.assertEqual(self.reg.calls[-2:], [(hive, r'SOFTWARE\Policies\ClaudeCode', 0, 1),
                                                   (713, 'Settings', None, 1024 * 1024)])
            self.assertEqual(self.reg.closed, n)

    def test_only_confirmed_missing_is_none(self):
        self.enable('win32')
        missing = FileNotFoundError('SECRET')
        missing.winerror = 2
        self.reg.error = missing
        self.assertIsNone(policy.read_policy('HKLM'))
        self.reg.error = None
        self.reg.status = 2
        self.assertIsNone(policy.read_policy('HKCU'))
        self.assertEqual(self.reg.closed, 1)
        missing.winerror = 3
        for error in (missing, FileNotFoundError('SECRET'), PermissionError('SECRET'), OSError('SECRET')):
            self.reg.error = error
            self.refused('HKLM')

    def test_access_errors_wrong_type_and_size(self):
        self.enable('win32')
        for code in (3, 5, 234, 1018):
            self.reg.status = code
            self.refused('HKCU')
        self.reg.status = 0
        self.reg.kind = 7
        self.refused('HKCU')
        self.reg.kind = 1
        for data in (b'x' * (1024 * 1024 + 1), b'', b'\x80', wide('{}')[:-2], wide('{}\0SECRET'), b'\x00\xd8\0\0'):
            self.reg.raw = data
            self.refused('HKCU')
        self.assertEqual(self.reg.closed, 11)

    def test_malformed_or_dynamic_never_expands(self):
        self.enable('win32')
        for kind in (1, 2):
            self.reg.kind = kind
            for text in ('', '[]', 'null', '{SECRET', '{"x":1,"x":2}', '{"n":NaN}', '{"n":1e999}',
                         r'{"x":"\ud888"}', r'{"x":"\u0000"}', r'{"x":"\u0025SECRET\u0025"}',
                         '{"x":"$' + '{SECRET}"}', '{"x":"%SECRET%"}', '{"x":"$(SECRET)"}', '{"x":"!SECRET!"}'):
                self.reg.raw = wide(text)
                self.refused('HKCU')

    def test_forced_only_and_binary_plist(self):
        self.enable('darwin')
        self.mac.values['unrelated'] = 'SECRET'
        got = policy.read_policy('MDM')
        self.assertEqual(self.loads, ['/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation'])
        self.assertEqual(got, self.mac.encoded)
        self.assertEqual(self.mac.encodes, 2)
        self.assertEqual(plistlib.loads(got), {k: v for k, v in self.mac.values.items() if k != 'unrelated'})
        self.assertEqual({app for _, app, _ in self.mac.calls}, {'com.anthropic.claudecode'})
        keys = {'allowManagedPermissionRulesOnly', 'permissions', 'sandbox', 'managedSourcesBehavior', 'policyHelper'}
        self.assertEqual({key for _, _, key in self.mac.calls}, keys)
        self.assertEqual(self.mac.refs, {})
        self.mac.values = {'sandbox': {'enabled': False}}
        self.mac.calls.clear()
        self.assertEqual(plistlib.loads(policy.read_policy('MDM')), self.mac.values)
        self.assertEqual({k for op, _, k in self.mac.calls if op == 'copy'}, {'sandbox'})
        self.assertEqual(self.mac.refs, {})

    def test_unproven_domain(self):
        self.enable('darwin')
        for values in ({}, {'unrelated': 'SECRET'}, {'managedSourcesBehavior': 'merge'},
                       {'permissions': {'deny': ['%SECRET%']}}):
            self.mac.values = values
            self.refused('MDM')
            self.assertEqual(self.mac.refs, {})

    def test_cf_failures_and_drift_release_all_refs(self):
        self.enable('darwin')
        for reason in ('denied', 'lost', 'null', 'serialize', 'size', 'address', 'invalid', 'extra', 'drift'):
            self.mac.fail = reason
            self.mac.calls.clear()
            self.mac.encodes = 0
            self.refused('MDM')
            self.assertEqual(self.mac.refs, {}, reason)


if __name__ == '__main__':
    assert Path(policy.__file__).resolve() == source
    result = unittest.main(verbosity=2, exit=False).result
    if blocked or result.testsRun < 9 or not result.wasSuccessful():
        raise SystemExit(1)
    print('No native policy, subprocess, network or out-of-scope file access attempted.')
