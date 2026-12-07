"""redact.py: token redaction, path scrub, keep check, spawn and crash hooks (spec install-from-link §5 Token; plan Task 9, I5, I6, M-1..M-3)."""
import base64
import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import warnings
from pathlib import Path

import pytest

import redact

PUBLIC = 'sk-' + 'ant-oat01-'  # split: no tracked file holds a token-shaped literal (scan_tree on a clone)
FAKE_TOKEN = PUBLIC + 'Ab3dEf6hIj9lMn2pQr5tUv8xYz1bCd4fGh7jKl0n'
REAL_HOME = r'C:\Users\real'
STAGE = r'C:\sr\20261205-1'
GUARD = r'C:\sr\20261205-1.guard'
PROGRAMS = {
    '<claude-dir>': r'C:\Users\real\.local\bin',
    '<python-dir>': r'C:\Users\real\AppData\Local\Programs\Python\Python312',
    '<git-dir>': r'C:\Program Files\Git',
}


def _roots(user: str = 'zorbo', machine: str = 'ZORBO-DESK', real_home: str = REAL_HOME) -> redact.ScrubRoots:
    return redact.ScrubRoots(stage=STAGE, guard=GUARD, real_home=real_home, programs=PROGRAMS, user=user,
                             machine=machine)


@pytest.fixture
def redactor() -> redact.Redactor:
    return redact.Redactor(FAKE_TOKEN)


@pytest.fixture
def restored_hooks():
    """Every hook install_redacting_hooks replaces comes back after the test."""
    saved = (sys.excepthook, threading.excepthook, sys.unraisablehook, warnings.showwarning)
    yield
    sys.excepthook, threading.excepthook, sys.unraisablehook, warnings.showwarning = saved


def test_exact_and_window_redacted(redactor):
    text = f'token={FAKE_TOKEN};'
    assert redactor.redact(text) == f'token={redact.MARK};'
    assert 'exact' in redactor.hits(text)
    window = FAKE_TOKEN[20:20 + redact.WINDOW]
    partial = f'tail {window} end'
    assert redactor.redact(partial) == f'tail {redact.MARK} end'
    assert redactor.hits(partial) == ['window']
    assert redactor.hits('nothing here') == []
    assert redactor.hits(FAKE_TOKEN[20:20 + redact.WINDOW - 1]) == []


def test_base64_and_url_forms_redacted(redactor):
    for offset in range(3):
        encoded = base64.b64encode(b'z' * offset + FAKE_TOKEN.encode()).decode()
        text = f'header {encoded} trailer'
        assert f'base64-{offset}' in redactor.hits(text)
        cleaned = redactor.redact(text)
        assert redact.MARK in cleaned
        assert cleaned.startswith('header ') and cleaned.endswith(' trailer')
        assert len(cleaned) < len(text) - 40  # the token's core gone, at most a few edge characters left
    percent = ''.join(f'%{ord(char):02X}' for char in FAKE_TOKEN)
    assert redactor.hits(f'q={percent}') == ['url']
    assert redactor.redact(f'q={percent}') == f'q={redact.MARK}'
    assert redactor.hits(f'q={percent.lower()}') == ['url']
    slashy = redact.Redactor('pass word/with+chars=and&more')
    quoted = 'pass%20word%2Fwith%2Bchars%3Dand%26more'
    assert slashy.hits(f'?p={quoted}') == ['url']
    assert slashy.redact(f'?p={quoted}') == f'?p={redact.MARK}'


def test_sk_ant_prefix_redacted(redactor):
    other = 'sk-' + 'ant-api03-ZZZZzzzz9999'
    assert redactor.redact(f'key {other} end') == f'key {redact.MARK} end'
    assert redactor.hits(f'key {other} end') == []  # another key's shape is no leak of this token
    assert redactor.redact('sk-ant-short') == 'sk-ant-short'  # 5 token characters: below the 8 the rule needs
    assert redactor.hits(FAKE_TOKEN) == ['exact']


def test_public_prefix_windows_masked_but_no_hit(redactor):
    assert redact.PUBLIC_PREFIX == PUBLIC
    for text in (f'docs say {PUBLIC}...', f'docs say {PUBLIC[:-1]} tokens', f'x{PUBLIC}'):
        assert redactor.hits(text) == []
        assert PUBLIC[:redact.WINDOW] not in redactor.redact(text)
    assert redactor.hits(f'{PUBLIC}{FAKE_TOKEN[13:16]}') == ['window']  # a window holding token characters still hits
    assert 'sk-ant' not in redact.LABELS


def test_base64_windows_of_a_partial_encoding_hit(redactor):
    """Final fix 2 M1: 16-char windows over each encoded form: part of the token encoded still hits."""
    for start in range(20, 23):  # every byte alignment
        part = base64.b64encode(FAKE_TOKEN[start:start + 24].encode()).decode()
        assert any(label.startswith('base64-') for label in redactor.hits(f'x {part} y')), start
        assert part[4:20] not in redactor.redact(f'x {part} y')


def test_wrapped_base64_masked_across_line_breaks(redactor):
    """M1: 76-col wrapped base64 (and its JSON-escaped form): the chars past a break are masked too."""
    core = base64.b64encode(FAKE_TOKEN.encode()[:51]).decode()  # offset 0: whole 3-byte groups
    wrapped = base64.encodebytes(b'z' * 12 + FAKE_TOKEN.encode() + b'z' * 30).decode()  # token at col 16
    assert wrapped.split('\n')[1].startswith(core[60:68])
    for text in (wrapped, json.dumps({'out': wrapped})):
        assert 'base64-0' in redactor.hits(text)
        assert core[60:68] not in redactor.redact(text)
    narrow = '\n'.join(core[index:index + 12] for index in range(0, len(core), 12))
    assert 'base64-0' in redactor.hits(narrow)


def test_nul_interleaved_token_hits_and_is_masked(redactor):
    """M5: UTF-16 or NUL-interleaved token text in a stream line."""
    wide = f'x {FAKE_TOKEN} y'.encode('utf-16-le').decode('latin-1')
    assert 'exact' in redactor.hits(wide)
    cleaned = redactor.redact(wide)
    assert FAKE_TOKEN[20:20 + redact.WINDOW] not in cleaned.replace('\x00', '')
    assert cleaned.replace('\x00', '').startswith('x ')


@pytest.mark.parametrize('tag', ['api03-', 'admin01-'])
def test_any_key_kind_public_prefix_is_no_hit(tag):
    """Ledger T9: `sk-ant-` + a lowercase tag + digits is a public start, whatever the kind."""
    public = 'sk-' + 'ant-' + tag
    secret = public + 'Ab3dEf6hIj9lMn2pQr5tUv8xYz1bCd4fGh7jKl0n'
    active = redact.Redactor(secret)
    assert active.hits(f'docs say {public}...') == []
    assert public[:redact.WINDOW] not in active.redact(f'docs say {public}...')
    assert active.hits(public + secret[len(public):len(public) + 3]) == ['window']
    assert active.hits(secret) == ['exact']


def test_no_tracked_file_holds_a_token_shape():
    """The publish tree reaches the child's clone under <S>: a token-shaped literal there would FAIL scan_tree."""
    git = shutil.which('git')
    if git is None:
        pytest.skip('git missing')
    root = Path(__file__).resolve().parents[2]
    public = PUBLIC[:-2] + '[' + PUBLIC[-2] + ']'  # bracket: this file never holds the prefix text itself
    found = subprocess.run([git, '-C', str(root), 'grep', '-I', '-l', '-E', '-e', redact.SK_ANT.pattern,
                            '-e', public, '--', '.', ':!docs'], capture_output=True, text=True)
    assert found.returncode in (0, 1), found.stderr  # 1 = no match
    assert found.stdout.split() == []


def test_failing_spawner_message_holds_no_token_or_env(redactor):
    env = {'CLAUDE_CODE_OAUTH_TOKEN': FAKE_TOKEN, 'DIRTY_NAME': 'dirty-value-42'}

    def spawner(argv, env_given, cwd):
        raise RuntimeError(f'cannot start {argv[0]} with token {env_given["CLAUDE_CODE_OAUTH_TOKEN"]}')

    with pytest.raises(redact.SpawnFailed) as failed:
        redact.safe_spawn(spawner, ['claude.exe'], env, 'C:/stage', redactor)
    message = str(failed.value)
    assert message.startswith('RuntimeError: cannot start claude.exe with token ')
    assert redact.MARK in message
    assert FAKE_TOKEN not in message
    assert 'DIRTY_NAME' not in message and 'dirty-value-42' not in message
    assert failed.value.__cause__ is None and failed.value.__context__ is None


def test_safe_spawn_returns_the_child(redactor):
    assert redact.safe_spawn(lambda argv, env, cwd: ('child', cwd), ['x'], {}, 'C:/s', redactor) == ('child', 'C:/s')


def test_failing_spawner_with_unprintable_message(redactor):
    class Broken(Exception):
        def __str__(self):
            raise RuntimeError(FAKE_TOKEN)

    def spawner(argv, env, cwd):
        raise Broken()

    with pytest.raises(redact.SpawnFailed) as failed:
        redact.safe_spawn(spawner, ['x'], {}, 'C:/s', redactor)
    assert str(failed.value) == 'Broken: <unprintable>'


def test_scan_tree_finds_token_in_any_file(tmp_path, redactor):
    (tmp_path / 'clean.txt').write_text('nothing to see', encoding='utf-8')
    deep = tmp_path / 'a' / 'b'
    deep.mkdir(parents=True)
    (deep / 'log.jsonl').write_text(f'{{"t": "{FAKE_TOKEN[5:30]}"}}', encoding='utf-8')
    (tmp_path / 'wide.txt').write_bytes(f'x {FAKE_TOKEN} y'.encode('utf-16-le'))
    (tmp_path / 'blob.bin').write_bytes(b'\x00\xff' + base64.b64encode(FAKE_TOKEN.encode()) + b'\x00')
    found = redact.scan_tree(tmp_path, redactor)
    assert found == sorted([deep / 'log.jsonl', tmp_path / 'wide.txt', tmp_path / 'blob.bin'])


def test_scan_tree_ignores_real_home_in_policy(tmp_path, redactor):
    policy = {'read_allow': [r'C:\Users\real\AppData\Local\Programs\Python\Python312', r'C:\Users\real\.local\bin'],
              'user': 'zorbo'}
    (tmp_path / 'policy.json').write_text(json.dumps(policy), encoding='utf-8')
    assert redact.scan_tree(tmp_path, redactor) == []


def test_scan_tree_reports_a_folder_it_cannot_list(tmp_path, redactor, monkeypatch):
    locked = tmp_path / 'locked'
    locked.mkdir()
    (locked / 'inside.txt').write_text('unseen', encoding='utf-8')
    real_scandir = os.scandir

    def scandir(path='.'):
        if Path(path) == locked:
            raise PermissionError(13, 'Access is denied', str(path))
        return real_scandir(path)

    monkeypatch.setattr(os, 'scandir', scandir)
    assert redact.scan_tree(tmp_path, redactor) == [locked]


def test_scan_tree_reports_folder_links(tmp_path, redactor):
    """Ledger T9: a folder link (junction, symlink) leads outside the tree: a hit, never followed."""
    root, elsewhere = tmp_path / 'root', tmp_path / 'elsewhere'
    root.mkdir()
    elsewhere.mkdir()
    (elsewhere / 'clean.txt').write_text('nothing', encoding='utf-8')
    link = root / 'linked'
    if sys.platform == 'win32':
        import _winapi
        _winapi.CreateJunction(str(elsewhere), str(link))
    else:
        os.symlink(elsewhere, link, target_is_directory=True)
    try:
        assert redact.scan_tree(root, redactor) == [link]
    finally:
        os.rmdir(link) if sys.platform == 'win32' else os.unlink(link)


def test_scan_tree_missing_root_is_a_hit(tmp_path, redactor):
    missing = tmp_path / 'gone'
    assert redact.scan_tree(missing, redactor) == [missing]
    a_file = tmp_path / 'file.txt'
    a_file.write_text('x', encoding='utf-8')
    assert redact.scan_tree(a_file, redactor) == [a_file]


def test_path_forms():
    assert redact.path_forms(r'C:\Users\real') == [
        r'C:\Users\real', 'C:/Users/real', '/c/Users/real', r'C:\\Users\\real', r'C:\\\\Users\\\\real']
    assert redact.path_forms('C:/Users/real') == ['C:/Users/real', '/c/Users/real']


def test_scrub_double_escaped_home(redactor):
    """JSON inside JSON: each `\\` as four; a home folder unlike the user name is caught by its path forms only."""
    roots = _roots(real_home=r'C:\Users\z.qwerty')
    text = json.dumps(json.dumps(r'C:\Users\z.qwerty\notes.txt'))
    assert r'C:\\\\Users' in text
    scrubbed = redact.scrub(text, redactor, roots)
    assert '<home-folder>' in scrubbed
    assert redact.keep_hits(scrubbed, redactor, roots) == []


def test_scrub_user_and_machine_longest_first():
    machine_longer = _roots(user='zorbo', machine='ZORBO-QUUXBOX')
    assert redact.scrub_paths('on ZORBO-QUUXBOX as zorbo', machine_longer) == 'on <machine-name> as <user-name>'
    user_longer = _roots(user='zorbo-admin', machine='ZORBO')
    assert redact.scrub_paths('zorbo-admin on ZORBO', user_longer) == '<user-name> on <machine-name>'


def test_scrub_then_keep_check_passes_program_paths_under_real_home(redactor):
    roots = _roots()
    text = '\n'.join([
        r'ran C:\Users\real\.local\bin\claude.exe --version',
        'ran C:/Users/real/AppData/Local/Programs/Python/Python312/python.exe -I',
        json.dumps({'command': r'C:\Users\real\.local\bin\claude.exe -p'}),
        r'git at c:\program files\git\cmd\git.exe',
    ])
    scrubbed = redact.scrub(text, redactor, roots)
    assert r'<claude-dir>\claude.exe --version' in scrubbed
    assert '<python-dir>/python.exe -I' in scrubbed
    assert r'<claude-dir>\\claude.exe -p' in scrubbed
    assert r'<git-dir>\cmd\git.exe' in scrubbed
    assert redact.keep_hits(scrubbed, redactor, roots) == []


def test_keep_hits_real_home_user_machine(redactor):
    roots = _roots()
    assert redact.keep_hits(r'opened C:\Users\real\notes.txt', redactor, roots) == ['real-home']
    assert redact.keep_hits('opened /c/users/REAL/notes.txt', redactor, roots) == ['real-home']
    assert redact.keep_hits('signed in as zorbo', redactor, roots) == ['user']
    assert redact.keep_hits('host zorbo-desk.local', redactor, roots) == ['user', 'machine']
    assert redact.keep_hits(f'all {FAKE_TOKEN}', redactor, roots) == ['exact']


def test_scrub_redacts_token_before_paths(redactor):
    roots = _roots(real_home=r'C:\Users\real')
    glued = REAL_HOME + FAKE_TOKEN  # path scrub first: a letter follows the home, no match, home kept
    text = f'{REAL_HOME}\\x {FAKE_TOKEN} {glued}'
    scrubbed = redact.scrub(text, redactor, roots)
    assert scrubbed == f'<home-folder>\\x {redact.MARK} <home-folder>{redact.MARK}'
    assert redact.keep_hits(scrubbed, redactor, roots) == []


def test_scrub_guard_path_before_stage_path():
    roots = _roots()
    text = '\n'.join([
        r'C:\sr\20261205-1.guard\settings.json',
        r'"C:\\sr\\20261205-1.guard\\settings.json"',
        'C:/sr/20261205-1.guard/settings.json',
        '/c/sr/20261205-1.guard/settings.json',
        r'c:\SR\20261205-1\home dir',
    ])
    scrubbed = redact.scrub_paths(text, roots)
    assert scrubbed.split('\n') == [
        r'<G>\settings.json',
        r'"<G>\\settings.json"',
        '<G>/settings.json',
        '<G>/settings.json',
        r'<S>\home dir',
    ]
    assert '<S>.guard' not in scrubbed


def test_keep_hits_match_whole_words_only(redactor):
    roots = _roots(user='zorbo', machine='')
    assert redact.keep_hits('zorbonaut wrote this', redactor, roots) == []
    assert redact.keep_hits(r'C:\Users\zorbo\x', redactor, roots) == ['user']
    assert redact.keep_hits('ZORBO was here', redactor, roots) == ['user']
    assert redact.scrub_paths('zorbonaut and Zorbo', roots) == 'zorbonaut and <user-name>'


def test_name_collisions_lists_fixed_vocabulary_hits():
    for name in ('dev', 'home', 'some', 'rehearsal'):
        assert redact.name_collisions(_roots(user=name, machine='ZORBO-DESK')) == [name]
    assert redact.name_collisions(_roots(user='zorbo', machine='SINTER')) == ['SINTER']
    assert redact.name_collisions(_roots(user='zorbo')) == []


def test_name_collisions_include_placeholders():
    """A user named like a placeholder would hit the keep check on every scrubbed file."""
    for name in ('user', 'machine', 'claude', 'redacted'):
        assert redact.name_collisions(_roots(user=name)) == [name]


def test_excepthook_writes_redacted_type_and_message(redactor, restored_hooks, capsys):
    redact.install_redacting_hooks(redactor)
    try:
        raise ValueError(f'bad token {FAKE_TOKEN}')
    except ValueError:
        sys.excepthook(*sys.exc_info())
    err = capsys.readouterr().err
    assert err == f'ValueError: bad token {redact.MARK}\n'
    assert 'Traceback' not in err


def test_thread_exception_redacted(redactor, restored_hooks, capsys):
    redact.install_redacting_hooks(redactor)

    def boom():
        raise ValueError(FAKE_TOKEN)

    worker = threading.Thread(target=boom)
    worker.start()
    worker.join()
    err = capsys.readouterr().err
    assert err == f'ValueError: {redact.MARK}\n'


def test_unraisable_hook_redacted(redactor, restored_hooks, capsys):
    redact.install_redacting_hooks(redactor)

    class Leaky:
        def __del__(self):
            raise RuntimeError(f'del failed {FAKE_TOKEN}')

    leaky = Leaky()
    del leaky
    gc.collect()
    err = capsys.readouterr().err
    assert err == f'RuntimeError: del failed {redact.MARK}\n'


def test_warning_redacted(redactor, restored_hooks, capsys):
    with warnings.catch_warnings():
        warnings.simplefilter('always')
        redact.install_redacting_hooks(redactor)
        warnings.warn(f'careful {FAKE_TOKEN}')
    err = capsys.readouterr().err
    assert err == f'UserWarning: careful {redact.MARK}\n'


def test_hook_survives_a_failing_str(redactor, restored_hooks, capsys):
    class Broken(Exception):
        def __str__(self):
            raise RuntimeError(FAKE_TOKEN)

    redact.install_redacting_hooks(redactor)
    sys.excepthook(Broken, Broken(), None)
    assert capsys.readouterr().err == 'Broken: <unprintable>\n'


def test_hooks_write_to_a_given_stream(redactor, restored_hooks, capsys):
    import io
    stream = io.StringIO()
    redact.install_redacting_hooks(redactor, stream)
    sys.excepthook(KeyError, KeyError(FAKE_TOKEN), None)
    assert stream.getvalue() == f"KeyError: '{redact.MARK}'\n"
    assert capsys.readouterr().err == ''


def test_keep_hits_json_escaped_non_ascii_names(redactor):
    """M5: stream.jsonl keeps raw JSON lines, where a non-ASCII name may sit as `\u00f8`, escaped once or twice."""
    user, machine = 'bj' + chr(0xf8) + 'rk', 'V' + chr(0xc6) + 'RK-9'
    home = 'C:\\Users\\' + user
    roots = _roots(user=user, machine=machine, real_home=home)
    once = json.dumps(home)[1:-1]
    twice = json.dumps(once)[1:-1]
    for text in (once, twice):
        assert redact.keep_hits(f'cwd {text} here', redactor, roots) == ['real-home', 'user'], text
    for name in (machine, machine.lower()):
        assert redact.keep_hits('host ' + json.dumps(name)[1:-1], redactor, roots) == ['machine'], name


def test_scrub_paths_outside_stage_and_home():
    """Spec §Token: paths outside <S> scrubbed before kept; root placeholders stay."""
    roots, out = _roots(), redact.OUTSIDE_PLACEHOLDER
    cases = {
        r'opened D:\zorbo\x.txt now': f'opened {out} now',
        'opened D:/zorbo/x.txt': f'opened {out}',
        'cd /d/zorbo/x && ls': f'cd {out} && ls',
        r'ran C:\quux\tool.exe -v': f'ran {out} -v',
        r'C:\quux dir\notes.txt then more': f'{out} then more',
        r'C:\sr\20261205-1\home dir\x': r'<S>\home dir\x',
        r'C:\Program Files\Git\cmd\git.exe': r'<git-dir>\cmd\git.exe',
        'see https://x/y and http://quux.example/a/b': 'see https://x/y and http://quux.example/a/b',
        'file:///C:/quux/a.txt': f'file:///{out}',
        'drive C:' + BACKSLASH + ' alone': 'drive C:' + BACKSLASH + ' alone',
    }
    for text, scrubbed in cases.items():
        assert redact.scrub_paths(text, roots) == scrubbed, text


BACKSLASH = chr(92)  # built, never typed: tool layers halve typed backslashes


def test_scrub_outside_path_keeps_json_valid():
    """Trailing backslashes stay outside the match: a JSON escape is never cut in half."""
    roots, out = _roots(), redact.OUTSIDE_PLACEHOLDER
    line = json.dumps({'command': 'type "' + r'D:\zorbo\x' + BACKSLASH + '"', 'cwd': r'E:\quux' + BACKSLASH,
                       'home': REAL_HOME + r'\x'})
    scrubbed = redact.scrub_paths(line, roots)
    assert json.loads(scrubbed) == {'command': 'type "' + out + BACKSLASH + '"', 'cwd': out + BACKSLASH,
                                    'home': '<home-folder>' + r'\x'}
    assert 'zorbo' not in scrubbed and 'quux' not in scrubbed


def test_name_collisions_include_the_outside_placeholder():
    assert redact.name_collisions(_roots(user='outside', machine='ZORBO-DESK')) == ['outside']
