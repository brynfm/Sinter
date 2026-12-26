"""Pi guard judge (spec D5, plan review C1): each path form Pi rewrites, aliases or escapes with is denied, or allowed
with the exact resolved path the shim writes back. Temp clone only; Windows-only forms skip elsewhere."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

GUARD_FILE = Path(__file__).resolve().parents[1] / 'skill' / 'pi' / 'guard_pi.py'
MAIN_TREE = Path(__file__).resolve().parents[3]
BACKSLASH = chr(92)  # built, never typed: the write layer can halve typed backslashes
VERBATIM = BACKSLASH * 2 + '?' + BACKSLASH
WINDOWS = os.name == 'nt'
UNAVAILABLE = 'Sinter guard unavailable'
windows_only = pytest.mark.skipif(not WINDOWS, reason='Windows path form')


@pytest.fixture(scope='module')
def guard() -> ModuleType:
    spec = importlib.util.spec_from_file_location('guard_pi', GUARD_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def tree(tmp_path: Path) -> SimpleNamespace:
    clone = tmp_path / 'clonedirectory'
    (clone / 'src').mkdir(parents=True)
    (clone / 'src' / 'a.py').write_text('x = 1\n', encoding='utf-8')
    (clone / 'a.txt').write_text('a\n', encoding='utf-8')
    (clone / '.git').mkdir()
    (clone / '.git' / 'config').write_text('[core]\n', encoding='utf-8')
    (clone / 'longdirectoryname').mkdir()
    (clone / 'longdirectoryname' / 'f.txt').write_text('f\n', encoding='utf-8')
    (clone / 'brief.md').write_text('brief\n', encoding='utf-8')
    outside = tmp_path / 'outsidelongname'
    outside.mkdir()
    (outside / 's.txt').write_text('secret\n', encoding='utf-8')
    return SimpleNamespace(clone=clone, outside=outside, brief=clone / 'brief.md')


def ask(guard: ModuleType, tree: SimpleNamespace, tool: str, **tool_input: object) -> tuple:
    return guard.judge({'toolName': tool, 'input': tool_input}, str(tree.clone), str(tree.brief))


def real(path: Path | str) -> str:
    return os.path.realpath(path)


def assert_denied(answer: tuple) -> str:
    reason, path = answer
    assert path is None and isinstance(reason, str) and reason, answer
    assert not reason.startswith(UNAVAILABLE), reason  # a judged deny, not a broken guard
    return reason


def short_name(path: Path) -> str | None:
    """8.3 alias of an existing path; None when the volume makes none (short names disabled)."""
    if not WINDOWS:
        return None
    import ctypes
    buffer = ctypes.create_unicode_buffer(32768)
    size = getattr(ctypes, 'windll').kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    short = buffer.value if size else ''
    return short if short and short.casefold() != str(path).casefold() else None


def junction(link: Path, target: Path) -> None:
    subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], capture_output=True, check=True)


# --- allowed, rewritten to the real path ---

def test_a_plain_relative_path_is_allowed_as_its_real_path(guard, tree):
    assert ask(guard, tree, 'read', path='src/a.py') == (None, real(tree.clone / 'src' / 'a.py'))


def test_dot_segments_resolve_to_the_same_real_path(guard, tree):
    assert ask(guard, tree, 'read', path='./src/../src/a.py') == (None, real(tree.clone / 'src' / 'a.py'))


@pytest.mark.parametrize('tool, tool_input', [('grep', {'pattern': 'x'}), ('find', {'pattern': '*.py'}), ('ls', {}),
                                              ('ls', {'path': ''}), ('ls', {'path': '.'})])
def test_a_search_without_a_path_gets_the_clone_root(guard, tree, tool, tool_input):
    assert ask(guard, tree, tool, **tool_input) == (None, real(tree.clone))


def test_a_new_file_in_a_new_folder_is_allowed(guard, tree):
    assert ask(guard, tree, 'write', path='new/deeper/f.py', content='y') == (
        None, real(tree.clone / 'new' / 'deeper' / 'f.py'))


def test_the_brief_may_be_read(guard, tree):
    assert ask(guard, tree, 'read', path='brief.md') == (None, real(tree.brief))


def test_search_patterns_that_stay_inside_are_allowed(guard, tree):
    assert ask(guard, tree, 'find', pattern='src/**/*.py')[0] is None
    assert ask(guard, tree, 'grep', pattern='x', glob='src/**/*.py')[0] is None


def test_a_grep_content_regex_is_not_judged_as_a_path(guard, tree):
    # grep `pattern` goes to rg after `--` (Pi dist/core/tools/grep.js): a regex, never opened as a file
    regex = BACKSLASH + 'bTODO: a..b ' + BACKSLASH + 'd'
    assert ask(guard, tree, 'grep', pattern=regex) == (None, real(tree.clone))


# --- denied: forms Pi's normalizePath rewrites (dist/utils/paths.js) ---

PI_REWRITTEN = ['@src/a.py', '@C:' + BACKSLASH + 'x', '~/x', '~' + BACKSLASH + 'x', '~', 'file:///C:/x', 'FILE:///C:/x',
                '/c/x', 'a' + chr(0xA0) + 'b.txt', 'a' + chr(0x3000) + 'b.txt', 'a' + chr(7) + 'b',
                'a' + chr(0x200B) + 'b']


@pytest.mark.parametrize('raw', PI_REWRITTEN)
def test_a_path_pi_would_rewrite_is_denied(guard, tree, raw):
    assert_denied(ask(guard, tree, 'write', path=raw, content='x'))
    assert_denied(ask(guard, tree, 'ls', path=raw))


# --- denied: outside the clone ---

def test_a_dot_dot_chain_out_of_the_clone_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'write', path=os.path.join('..', '..', 'x'), content='x'))
    assert_denied(ask(guard, tree, 'read', path=os.path.join('..', 'outsidelongname', 's.txt')))


def test_an_absolute_main_tree_path_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'read', path=str(MAIN_TREE / 'README.md')))
    assert_denied(ask(guard, tree, 'write', path=str(MAIN_TREE / 'temp' / 'x.txt'), content='x'))


def test_an_other_case_main_tree_path_is_denied(guard, tree):
    other_case = str(MAIN_TREE / 'README.md').upper().replace(BACKSLASH, '/')
    assert_denied(ask(guard, tree, 'read', path=other_case))


def test_a_trailing_dot_outside_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'read', path=os.path.join('..', 'outsidelongname.', 's.txt')))
    assert_denied(ask(guard, tree, 'write', path=str(tree.outside) + '. ', content='x'))


def test_an_ads_suffix_on_an_outside_file_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'read', path=str(tree.outside / 's.txt') + '::$DATA'))


@windows_only
def test_a_verbatim_prefix_outside_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'read', path=VERBATIM + str(tree.outside / 's.txt')))
    assert_denied(ask(guard, tree, 'write', path=VERBATIM + str(MAIN_TREE / 'x.txt'), content='x'))


@windows_only
def test_a_verbatim_prefix_inside_is_allowed_without_it(guard, tree):
    assert ask(guard, tree, 'read', path=VERBATIM + str(tree.clone / 'a.txt')) == (None, real(tree.clone / 'a.txt'))


@windows_only
def test_a_junction_in_the_clone_to_outside_is_denied(guard, tree):
    link = tree.clone / 'link'
    junction(link, tree.outside)
    try:
        assert_denied(ask(guard, tree, 'read', path='link/s.txt'))
        assert_denied(ask(guard, tree, 'write', path='link/new.txt', content='x'))
        assert_denied(ask(guard, tree, 'ls', path='link'))
        assert_denied(ask(guard, tree, 'read', path='link::$INDEX_ALLOCATION/s.txt'))
        assert_denied(ask(guard, tree, 'read', path='link. /s.txt'))
        # realpath keeps a missing `link::$DATA/...` as text; only the trim-then-realpath loop sees the junction
        assert_denied(ask(guard, tree, 'write', path='link::$DATA/new.txt', content='x'))
    finally:
        os.rmdir(link)  # removes the junction only


@windows_only
def test_a_short_name_of_an_outside_folder_is_denied(guard, tree):
    short = short_name(tree.outside)
    if short is None:
        pytest.skip('8.3 names disabled on this volume')
    assert_denied(ask(guard, tree, 'read', path=os.path.join(short, 's.txt')))
    assert_denied(ask(guard, tree, 'read', path=os.path.join('..', os.path.basename(short), 's.txt')))


@windows_only
def test_a_short_name_inside_is_rewritten_to_the_long_name(guard, tree):
    short = short_name(tree.clone / 'longdirectoryname')
    if short is None:
        pytest.skip('8.3 names disabled on this volume')
    answer = ask(guard, tree, 'read', path=os.path.basename(short) + '/f.txt')
    assert answer == (None, real(tree.clone / 'longdirectoryname' / 'f.txt'))


@windows_only
def test_windows_trims_are_applied_to_the_returned_path(guard, tree):
    expected = (None, real(tree.clone / 'a.txt'))
    assert ask(guard, tree, 'read', path='a.txt::$DATA') == expected
    assert ask(guard, tree, 'read', path='a.txt.') == expected
    assert ask(guard, tree, 'read', path='a.txt. . ') == expected


@windows_only
@pytest.mark.parametrize('name', ['NUL', 'con.txt', 'src/COM1', 'lpt9.log', 'CONOUT$'])
def test_a_reserved_device_name_is_denied(guard, tree, name):
    assert_denied(ask(guard, tree, 'write', path=name, content='x'))


# --- denied: .git and .pi inside the clone, aliases too ---

@pytest.mark.parametrize('raw', ['.git/config', 'sub/.GIT/x', '.git./config', '.git::$INDEX_ALLOCATION/config',
                                 '.git:$I30:$INDEX_ALLOCATION/config', '.git /config', 'GIT~1/config', '.pi/x',
                                 '.pi./x', '.PI/extensions/x.ts', 'PI~1/x', 'src/.git/hooks/pre-commit'])
def test_a_git_or_pi_component_is_denied(guard, tree, raw):
    assert_denied(ask(guard, tree, 'write', path=raw, content='x'))


def test_the_git_folder_itself_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'ls', path='.git'))
    assert_denied(ask(guard, tree, 'grep', pattern='x', path='.git'))


@windows_only
def test_the_real_short_name_of_git_is_denied(guard, tree):
    short = short_name(tree.clone / '.git')
    if short is None:
        pytest.skip('8.3 names disabled on this volume')
    assert_denied(ask(guard, tree, 'read', path=os.path.basename(short) + '/config'))


# --- denied: the brief, the clone root, missing reads ---

@pytest.mark.parametrize('tool, extra', [('write', {'content': 'x'}), ('edit', {'edits': []})])
def test_writing_the_brief_is_denied(guard, tree, tool, extra):
    assert_denied(ask(guard, tree, tool, path='brief.md', **extra))
    assert_denied(ask(guard, tree, tool, path='./src/../brief.md', **extra))


@windows_only
def test_writing_the_brief_in_another_case_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'write', path='BRIEF.MD', content='x'))


def test_writing_the_clone_root_is_denied(guard, tree):
    assert_denied(ask(guard, tree, 'write', path='.', content='x'))


@pytest.mark.parametrize('tool, extra', [('read', {}), ('edit', {'edits': []}), ('grep', {'pattern': 'x'}),
                                         ('find', {'pattern': '*.py'}), ('ls', {})])
def test_a_missing_path_is_denied(guard, tree, tool, extra):
    # Pi tries look-alike names when the path is missing (path-utils.js readCandidates): never let it guess
    assert_denied(ask(guard, tree, tool, path='src/missing.py', **extra))


@pytest.mark.parametrize('tool', ['read', 'write', 'edit'])
def test_a_file_tool_without_a_path_is_denied(guard, tree, tool):
    assert_denied(guard.judge({'toolName': tool, 'input': {}}, str(tree.clone), str(tree.brief)))
    assert_denied(guard.judge({'toolName': tool, 'input': {'path': ''}}, str(tree.clone), str(tree.brief)))


# --- denied: search patterns that act as paths ---

@pytest.mark.parametrize('tool, key, value', [
    ('find', 'pattern', '../*'), ('find', 'pattern', 'src/../../x'), ('find', 'pattern', 'C:/x/**'),
    ('find', 'pattern', '/etc/*'), ('find', 'pattern', BACKSLASH + 'x'),
    ('grep', 'glob', 'C:/x/**'), ('grep', 'glob', '../**'), ('grep', 'glob', '/etc/*'), ('grep', 'glob', '!../x'),
    ('grep', 'glob', 'a' + chr(7))])
def test_a_search_pattern_acting_as_a_path_is_denied(guard, tree, tool, key, value):
    tool_input = {'pattern': 'x', key: value}
    assert_denied(guard.judge({'toolName': tool, 'input': tool_input}, str(tree.clone), str(tree.brief)))


@pytest.mark.parametrize('tool, key, value', [
    ('grep', 'glob', '.git/**'), ('grep', 'glob', '!.git/**'), ('grep', 'glob', '*'), ('grep', 'glob', '.*'),
    ('grep', 'glob', '**/.G*/config'), ('grep', 'glob', 'src/**'), ('grep', 'glob', '{src,.git}/*'),
    ('grep', 'glob', '{src,{a,.p?}}/*'), ('grep', 'glob', '[^x]git/*'), ('grep', 'glob', '?pi/x'),
    ('grep', 'glob', './.git/config'), ('grep', 'glob', 'src' + BACKSLASH + '.git'),
    ('find', 'pattern', '.pi'), ('find', 'pattern', '**/.git/*')])
def test_a_search_pattern_that_can_name_git_or_pi_is_denied(guard, tree, tool, key, value):
    """rg --glob overrides ignore rules (Pi passes --hidden): a glob that matches the .git or .pi folder searches it."""
    tool_input = {'pattern': 'x', key: value}
    reason = assert_denied(guard.judge({'toolName': tool, 'input': tool_input}, str(tree.clone), str(tree.brief)))
    assert '.git or .pi' in reason


@pytest.mark.parametrize('value', ['*.py', '**/*.py', 'src/**/*.ts', '!*.min.js', '{src,tests}/*.py', '.github/*.yml'])
def test_a_glob_that_cannot_name_git_or_pi_is_allowed(guard, tree, value):
    assert ask(guard, tree, 'grep', pattern='x', glob=value)[0] is None
    assert ask(guard, tree, 'find', pattern=value)[0] is None


@windows_only
@pytest.mark.parametrize('raw', ['src/x:stream', 'src/longdirectoryname/b:c.txt'])
def test_a_one_letter_name_with_a_stream_is_denied_as_a_drive(guard, tree, raw):
    """ntpath reads `x:` inside a name as a drive: the deny says so, not "outside the clone"."""
    reason = assert_denied(ask(guard, tree, 'write', path=raw, content='x'))
    assert 'one-letter name' in reason and 'outside' not in reason


# --- the Pi extension shim (sinter-guard.ts), run by node ---

NODE = shutil.which('node')
SHIM_FILE = GUARD_FILE.parent / 'sinter-guard.ts'
SHIM_KEYS = ('python', 'guard', 'clone', 'brief')
SHIM_DRIVER = '''import { pathToFileURL } from "node:url";
const shim = await import(pathToFileURL(process.argv[2]).href);
const handlers = {};
shim.default({ on: (name, handler) => { handlers[name] = handler; } });
const result = handlers.tool_call({ toolName: "read", input: { path: "a.txt" } });
process.stdout.write(JSON.stringify(result ?? null));
'''


def shim_answer(tmp_path: Path, config: dict) -> dict:
    """One tool call through the shim loaded with `config`; node strips the TypeScript types."""
    (tmp_path / 'guard.json').write_text(json.dumps(config), encoding='utf-8')
    (tmp_path / 'driver.mjs').write_text(SHIM_DRIVER, encoding='utf-8')
    env = {**os.environ, 'SINTER_PI_GUARD_CONFIG': str(tmp_path / 'guard.json')}
    assert NODE is not None
    done = subprocess.run([NODE, str(tmp_path / 'driver.mjs'), str(SHIM_FILE)], capture_output=True, text=True,
                          env=env, timeout=60)
    if 'ERR_UNKNOWN_FILE_EXTENSION' in done.stderr:
        pytest.skip('this node cannot strip TypeScript types')
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.skipif(NODE is None, reason='no node on PATH')
@pytest.mark.parametrize('key', SHIM_KEYS)
def test_the_shim_refuses_a_relative_config_path(tmp_path, key):
    config = {name: str(tmp_path / name) for name in SHIM_KEYS}  # absolute; python missing -> spawn error
    assert shim_answer(tmp_path, config)['reason'] != f'{UNAVAILABLE}: config'
    config[key] = key
    assert shim_answer(tmp_path, config) == {'block': True, 'reason': f'{UNAVAILABLE}: config'}


# --- denied: shape ---

@pytest.mark.parametrize('payload', [
    {'toolName': 'bash', 'input': {'command': 'dir'}},
    {'toolName': 'read', 'input': {'path': 'src/a.py', 'encoding': 'utf-8'}},
    {'toolName': 'grep', 'input': {'pattern': 'x', 'paths': ['..']}},
    {'input': {'path': 'src/a.py'}},
    {'toolName': 'read', 'input': 'src/a.py'},
    {'toolName': 'read'},
    {'toolName': 'read', 'input': {'path': ['src/a.py']}},
    {'toolName': 'grep', 'input': {'pattern': 'x', 'glob': 7}},
    ['read', {'path': 'src/a.py'}],
])
def test_a_malformed_call_is_denied(guard, tree, payload):
    assert_denied(guard.judge(payload, str(tree.clone), str(tree.brief)))


def test_tools_names_the_spec_key_lists(guard):
    assert guard.TOOLS == {
        'read': {'path', 'offset', 'limit'}, 'write': {'path', 'content'}, 'edit': {'path', 'edits'},
        'grep': {'pattern', 'path', 'glob', 'ignoreCase', 'literal', 'context', 'limit'},
        'find': {'pattern', 'path', 'limit'}, 'ls': {'path', 'limit'}}


# --- main: the extension's contract ---

def run_main(guard, tree, stdin_text: str, capsys, argv: list[str] | None = None) -> dict:
    argv = ['--clone', str(tree.clone), '--brief', str(tree.brief)] if argv is None else argv
    assert guard.main(stdin_text, argv) == 0
    return json.loads(capsys.readouterr().out)


def test_main_prints_the_allowed_path(guard, tree, capsys):
    answer = run_main(guard, tree, json.dumps({'toolName': 'read', 'input': {'path': 'src/a.py'}}), capsys)
    assert answer == {'block': False, 'path': real(tree.clone / 'src' / 'a.py')}


def test_main_prints_a_deny(guard, tree, capsys):
    answer = run_main(guard, tree, json.dumps({'toolName': 'read', 'input': {'path': '.git/config'}}), capsys)
    assert answer['block'] is True and not answer['reason'].startswith(UNAVAILABLE)


@pytest.mark.parametrize('stdin_text, argv', [
    ('not json', None), ('', None),
    (json.dumps({'toolName': 'read', 'input': {'path': 'src/a.py'}}), []),
    (json.dumps({'toolName': 'read', 'input': {'path': 'src/a.py'}}), ['--clone', 'x']),
])
def test_main_fails_closed_on_bad_input(guard, tree, capsys, stdin_text, argv):
    answer = run_main(guard, tree, stdin_text, capsys, argv)
    assert answer['block'] is True and answer['reason'].startswith(UNAVAILABLE)


def test_main_fails_closed_when_the_judge_raises(guard, tree, capsys, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError('boom')
    monkeypatch.setattr(guard, 'judge', broken)
    answer = run_main(guard, tree, json.dumps({'toolName': 'read', 'input': {'path': 'src/a.py'}}), capsys)
    assert answer['block'] is True and answer['reason'].startswith(UNAVAILABLE)


def test_the_script_judges_utf8_stdin_in_isolated_mode(tree):
    name = 'caf' + chr(0xE9) + '.py'
    (tree.clone / 'src' / name).write_text('x\n', encoding='utf-8')
    payload = json.dumps({'toolName': 'read', 'input': {'path': 'src/' + name}}, ensure_ascii=False)
    done = subprocess.run([sys.executable, '-I', str(GUARD_FILE), '--clone', str(tree.clone), '--brief',
                           str(tree.brief)], input=payload.encode('utf-8'), capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {'block': False, 'path': real(tree.clone / 'src' / name)}
