"""Whether a command was started by Sinter's VS Code extension after a press (sessions_press): over a made-up process list,
handed in where the system's own is read."""
import os
import subprocess
import sys

import pytest

import outside_hook_privacy
import role_identity as identity
import sessions_press as press
import sessions_seat_start as starts
from helpers import WINDOWS

pytestmark = pytest.mark.skipif(not WINDOWS, reason='the proof reads Windows itself; elsewhere it refuses at once')
LINE = 'seat 0123456789abcdef new-codex'
PLACE = '--type=utility --utility-sub-type=node.mojom.NodeService --lang=en-GB'
MARKS = '--dns-result-order=ipv4first --experimental-network-inspection --inspect-port=0'
SHELL, CHAT = ('powershell.exe', ''), ('claude.exe', '')


class Programs:
    """One chain, nearest first, each row (name, program file, what follows it on its command line); above it explorer, whose
    own parent has ended."""

    def __init__(self, tmp_path):
        self.files = {}
        for name in ('Code.exe', 'Other.exe', 'python.exe', 'sessions.py', 'evil.py'):
            (tmp_path / name).write_bytes(b'MZ')
            self.files[name] = os.path.realpath(tmp_path / name)
        self.roaming = tmp_path / 'Roaming'
        for folder in ('Roaming/Code', 'Roaming/deeper/Code', 'elsewhere'):
            (tmp_path / folder).mkdir(parents=True)
        self.words = f'"{self.files["sessions.py"]}" role claim coordinator'
        data = f'--user-data-dir="{self.roaming / "Code"}"'
        self.host = ('Code.exe', 'Code.exe', f'{PLACE} {data} {MARKS}')
        self.main = ('Code.exe', 'Code.exe', '')
        self.launcher = ('python.exe', 'python.exe', self.words)
        self.top = [('explorer.exe', 'Other.exe', '')]
        self.closed, self.later, self.reads = set(), {}, 0  # rows that cannot be opened; creation times of their own
        self.python = self.files['python.exe']  # this one, by the name it gives itself

    def lay(self, *above):
        """pid 100 the command, 101 what started it, and so on; an older one has the smaller time."""
        rows = [self.launcher, *above, *self.top]
        self.table = {100 + at: (101 + at, name) for at, (name, _, _) in enumerate(rows)}
        self.lines = {100 + at: (self.later.get(at, 1000 - at), f'"{self.files.get(file, file)}" {rest}'.strip())
                      for at, (_, file, rest) in enumerate(rows)}
        self.by_pid = {100 + at: self.files.get(file, self.files['Other.exe']) for at, (_, file, _) in enumerate(rows)}

    def process(self, pid, need_command):
        return None if pid in self.closed or pid not in self.lines else self.lines[pid]


def host(there, old, new):
    return lambda: there.lay(('Code.exe', 'Code.exe', there.host[2].replace(old, new)), there.main)


def store_python(there, *above):
    def lay():
        there.python = there.files['python.exe'] + '.link'
        there.lay(*above)
    return lay


def main(there, rest):
    return lambda: there.lay(there.host, ('Code.exe', 'Code.exe', rest))


def cases(there):
    """name: (what is laid out, the words of its refusal or None)."""
    def topped(*top, closed=(), later=()):
        def lay():
            there.top, there.closed, there.later = list(top), set(closed), dict(later)
            there.lay(there.host, there.main)
        return lay
    explorer, lay, data = there.top[0], there.lay, f'--user-data-dir="{there.roaming / "Code"}"'
    both, evil = (there.host, there.main), there.words.replace('sessions.py', 'evil.py')
    script = f'"{there.files["evil.py"]}"'
    return {
        'as it is': (topped(explorer), None), 'main alone': (topped(), None),
        'explorer is younger': (topped(explorer, later={3: 5000}), None),
        'above explorer, one that cannot be opened': (topped(explorer, ('svchost.exe', '', ''), closed={104}), press.UNKNOWN_ABOVE),
        'one launcher': (lambda: lay(there.launcher, *both), None),
        "a Python whose link cannot be followed": (store_python(there, *both), None),
        'the same, another Python between': (store_python(there, ('python.exe', 'Other.exe', there.words), *both), press.NOT_VS_CODE),
        'two launchers': (lambda: lay(there.launcher, there.launcher, *both), press.NOT_VS_CODE),
        'a launcher of something else': (lambda: lay(('python.exe', 'python.exe', evil), *both), press.OTHER_COMMAND),
        'another Python between': (lambda: lay(('python.exe', 'Other.exe', there.words), *both), press.NOT_VS_CODE),
        'a chat between': (lambda: lay((*CHAT, ''), *both), press.A_CHAT),
        'a shell between': (lambda: lay((*SHELL, ''), *both), press.NOT_VS_CODE),
        'a shell above': (topped((*SHELL, ''), explorer), press.FROM_A_SHELL),
        'a chat above': (topped((*CHAT, ''), explorer), press.A_CHAT),
        'the terminal host': (host(there, f' {MARKS}', ''), press.NOT_VS_CODE),
        'a script first': (host(there, PLACE, f'{script} {PLACE}'), press.NOT_VS_CODE),
        'marks alone': (host(there, f'{PLACE} ', ''), press.NOT_VS_CODE),
        'a debug port': (host(there, '--inspect-port=0', '--nolazy --inspect=0'), press.OWN_OPTIONS),
        'a debug port beside': (host(there, '--inspect-port=0', '--inspect-port=0 --inspect=0'), press.OWN_OPTIONS),
        'extension tests': (host(there, MARKS, f'{MARKS} --expose-gc'), press.OWN_OPTIONS),
        'no data folder': (host(there, data, ''), press.NOT_VS_CODE), 'two of them': (host(there, data, f'{data} {data}'), press.NOT_VS_CODE),
        'data elsewhere': (host(there, 'Roaming', 'elsewhere\\..\\Roaming\\deeper'), press.OTHER_VS_CODE),
        'a split that differs': (host(there, '--type=utility', '--type=utility\\" "'), press.NOT_VS_CODE),
        'main is another program': (lambda: lay(there.host, ('Code.exe', 'Other.exe', '')), press.NOT_VS_CODE),
        **{f'main with {each}': (main(there, each), press.OWN_OPTIONS) for each in (
            '--type=gpu', '--extensionDevelopmentPath=C:\\x', '--extensionTestsPath C:\\x', '--extensions-dir C:\\x',
            '--user-data-dir C:\\x', '/USER-DATA-DIR=C:\\x', '--builtin-extensions-dir C:\\x', '--remote-debugging-port=9222',
            '--remote-debugging-pipe', '--inspect=9229', '--inspect-brk')},
        'main with a folder': (main(there, '"C:\\my work"'), None),
        'main with a drive': (main(there, '"D:\\"'), press.CANNOT_SPLIT),
        'no VS Code': (lambda: lay(), press.NOT_VS_CODE)}


def test_only_the_extension_of_an_ordinary_vs_code_passes(tmp_path, monkeypatch):
    """Faults: a chat, a terminal, a script or a VS Code with folders of its own passes for the user's press; a parent that cannot
    be looked at reads as gone; the reading of a moment ago stands for now; the press of another question is taken."""
    names = list(cases(Programs(tmp_path / 'names'))) if (tmp_path / 'names').mkdir() is None else []
    for number, name in enumerate(names):
        (tmp_path / str(number)).mkdir()
        there = Programs(tmp_path / str(number))
        with monkeypatch.context() as patched:
            patched.setattr(press, 'SCRIPT', there.files['sessions.py'])
            patched.setattr(press.os, 'getpid', lambda: 100)
            patched.setattr(sys, 'orig_argv', ['python', there.files['sessions.py'], 'role', 'claim', 'coordinator'])
            patched.setattr(outside_hook_privacy, 'KNOWN_FOLDER', lambda _: there.roaming)  # noqa: B023
            patched.setattr(starts, 'program_file', lambda pid: there.by_pid[pid])  # noqa: B023
            patched.setattr(identity, '_windows_table', lambda: dict(there.table))  # noqa: B023
            patched.setattr(identity, '_windows_process', there.process)
            patched.setattr(identity, 'read_walk', lambda pid=None: walked())
            written = {'text': f'{LINE}\n'.encode()}
            patched.setattr(press, 'written', lambda *_: written['text'])  # noqa: B023

            def walked():
                try:
                    return identity.walk_from(100, identity._windows_hop())
                except identity.WalkUnreadable:
                    return None
            lay, expected = cases(there)[name]
            lay()
            patched.setattr(sys, 'executable', there.python)
            judged = press.why_not_by_extension(100, sys.orig_argv[1:], there.files['sessions.py'])
            said = press.why_not_pressed({}, LINE)
            assert said == expected and (judged is None) == (expected is None), (name, said, judged)
            if name != 'one launcher':
                continue
            assert press.why_not_pressed({}, None) is None
            for text in (None, b'', LINE.encode(), b'seat 0123456789abcdef 12\n', b'{"method": "initialize"}\n', f'{LINE}\n\n'.encode()):
                written['text'] = text
                assert press.why_not_pressed({}, LINE) == press.NO_LINE and press.why_not_pressed({}, None) is None, text
            written['text'] = f'{LINE}\n'.encode()
            for name_of, why in (('VSCODE_EXTENSIONS', press.OTHER_VS_CODE), ('VSCODE_PORTABLE', press.OTHER_VS_CODE),
                                 ('VSCODE_APPDATA', press.OTHER_VS_CODE), ('CLAUDE_CODE_SESSION_ID', press.A_CHAT)):
                assert press.why_not_pressed({name_of: ''}, LINE) == why
            for argv in (['python', there.files['evil.py']], ['python', '-I', there.files['sessions.py']], ['python']):
                patched.setattr(sys, 'orig_argv', argv)
                assert press.why_not_pressed({}, LINE) == press.OTHER_COMMAND, argv
            patched.setattr(sys, 'orig_argv', ['python', there.files['sessions.py'], 'role', 'claim', 'coordinator'])
            now, seen = identity.read_walk(), []
            patched.setattr(identity, 'read_walk', lambda pid=None: now if pid is None else seen.append(1) or now[:len(now) - len(seen) + 1])
            assert press.why_not_by_extension(100, sys.orig_argv[1:], there.files['sessions.py']) == press.CHANGED
            patched.setattr(press, 'PLATFORM', 'linux')
            assert press.why_not_pressed({}, LINE) == press.NOT_HERE_YET


def test_the_line_of_a_press_is_read_whole_or_not_at_all(tmp_path):
    """Faults: the command hangs where nobody writes; a file or half a line passes for the press."""
    script = f'import sys; sys.path.insert(0, {str(press.SCRIPT.parent)!r}); import sessions_press as p; print(p.written(0, 1))'

    def read(text, **given):
        ran = subprocess.Popen([sys.executable, '-c', script], stdin=given.get('stdin', subprocess.PIPE), stdout=subprocess.PIPE)
        if text is not None:
            ran.stdin.write(text)
            ran.stdin.close()
        said = ran.stdout.read().decode().strip()
        ran.wait(30)
        ran.stdout.close()
        return said
    assert read(b'start 1\n') == repr(b'start 1\n') and read(b'x' * 300) == 'None'
    assert read(None) == 'None'  # nobody writes, and the pipe stays open
    (tmp_path / 'line').write_bytes(b'start 1\n')
    with open(tmp_path / 'line', 'rb') as file:
        assert read(None, stdin=file) == 'None'
