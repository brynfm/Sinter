"""G11 in the Python guards (harness/antigravity/guard_toolfiles.py): mods/guard/tests/toolfiles_cases.ts, which
toolfiles.test.ts runs on the mod. Text only: no path is opened."""
import dataclasses
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

from growth import GROWTH_BOUND, growth
from helpers import ROOT

HOME, WORK = 'C:/Users/Robin', 'C:/Work/App'
AG, CODEX = ROOT / 'harness' / 'antigravity', ROOT / 'harness' / 'codex'
CASES = json.loads((ROOT / 'mods' / 'guard' / 'tests' / 'toolfiles_cases.ts').read_text(encoding='utf-8').removeprefix(
    'export default '))  # JSON after that: the mod's test runner loads code only


def _load(name, folder):
    spec = importlib.util.spec_from_file_location(name, folder / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


guard = _load('guard', AG)
toolfiles = sys.modules['guard_toolfiles']
codex = [_load(name, CODEX) for name in ('guard_codex_never', 'guard_codex_forms', 'guard_codex_probe',
                                         'guard_codex_fable', 'guard_codex')][-1]
adapter = _load('codex_guard', CODEX)
EVERY_TOOL = dataclasses.replace(guard.AG, own_records=())


def judge(command, profile=EVERY_TOOL, cwd=WORK, windows=True):
    payload = {'toolCall': {'args': {'command': command, 'cwd': cwd}}}
    return guard.judge(payload, HOME, 'win32' if windows else 'linux', profile=profile)


def told(wanted):
    tool, what = next((wanted.removesuffix(f' {end}'), end) for end in ('login', 'chat records', 'search')
                      if wanted.endswith(end))
    text = toolfiles.tool_search_refusal('', tool) if what == 'search' else toolfiles.tool_file_refusal(
        '', tool, 'login' if what == 'login' else 'records')
    return text.partition('``')[2]


def test_the_mods_cases():
    """A path the mod refuses and Python lets by, or the other way round."""
    for command, wanted, cwd, shell in ([*row, None, None][:4] for row in CASES):
        for windows in (True,) if shell else (True, False):
            said = judge(command, cwd=cwd or WORK, windows=windows)
            if wanted is None:
                assert said is None, (command, windows, said)
            else:
                assert said and said.startswith('guard G11: ') and said.endswith(told(wanted)), (command, windows, said)


def file_tool(path, tool='read_file', key='Path', cwd=WORK):
    call = {'toolCall': {'name': tool, 'args': {key: path}}, 'cwd': cwd}
    said = guard.hook_output(json.dumps(call).encode(), Path(HOME), 'win32')
    return json.loads(said)['reason'] if said else None


def test_a_file_tools_path_is_judged_as_a_commands_word():
    """Antigravity's own read tool opens what its shell is refused; or its work folder and a project's files are shut."""
    plain = [(command[4:], wanted, cwd or WORK) for command, wanted, cwd, _ in ([*row, None, None][:4] for row in CASES)
             if re.fullmatch(r'cat [^\s\'"$`*?{}\[\];,|&<>()^%]+', command)]
    refused = [row for row in plain if row[1] and not row[1].startswith('Antigravity')]
    assert len(refused) >= 5
    for path, wanted, cwd in plain:
        if wanted is None:
            assert file_tool(path, cwd=cwd) is None, path
    for path, wanted, cwd in refused:
        for tool in guard.FILE_TOOLS:
            key = 'TargetFile' if 'replace' in tool else 'SearchPath' if tool == guard.FILE_SEARCH else 'Path'
            said = file_tool(path, tool, key, cwd)
            assert said and said.startswith('guard G11: ') and (tool == guard.FILE_SEARCH or said.endswith(told(wanted))), (path, tool, said)
    for path, what in ((f'{HOME}/.claude/.credentials.json', 'login'), ('~/.claude/history.jsonl', 'history'),
                       (f'//localhost/C$/{HOME[3:]}/.claude.json', 'account'), ('../../Users/Robin/.claude.json', 'account')):
        assert (file_tool(path) or '').endswith(guard.CLAUDE_FILE_TEXTS[what]), path
    for path in (f'{HOME}/.gemini/antigravity/brain/a/plan.md', f'{HOME}/.claude/skills/testing/SKILL.md',
                 'app/[id]/page.tsx', 'docs/history.md', f'{WORK}/.codex/config.toml'):
        assert file_tool(path) is None, path
    assert file_tool('~/.codex/auth.json', 'ask_question') is None  # another tool's argument is no path
    for key in ('path', 'file_path', 'AbsolutePath'):  # a key renamed by a later agy
        assert file_tool('~/.codex/auth.json' + chr(10), key=key), key


def test_a_search_by_antigravitys_own_tool():
    """grep_search prints what it finds: a folder above a login, or the whole home, is refused as `rg` is."""
    for folder, rule in (('~/.codex', 'G11'), (f'{HOME}/.claude', 'G10'), (HOME, 'G'), ('C:/', 'G5')):
        assert (file_tool(folder, guard.FILE_SEARCH, 'SearchPath') or '').startswith(f'guard {rule}'), folder
    for folder in (WORK, 'src', f'{HOME}/.gemini/antigravity/brain/a', f'{HOME}/.claude/skills'):
        assert file_tool(folder, guard.FILE_SEARCH, 'SearchPath') is None, folder


def test_a_file_call_is_refused_with_a_broken_rule_or_no_time(monkeypatch):
    """The words' rule breaks, or the machine is slow: the file opens."""
    def broken(*_):
        raise RuntimeError
    with monkeypatch.context() as patched:
        patched.setattr(guard, 'claude_words_refusal', broken)
        assert (file_tool(f'{HOME}/.claude/.credentials.json') or '').startswith('guard G10')
    monkeypatch.setattr(guard, 'AG', dataclasses.replace(guard.AG, judge_seconds=-1.0))
    assert file_tool(f'{WORK}/a.md') == guard.TIME_TEXT


def test_a_file_tools_call_stays_out_of_the_optional_log(tmp_path):
    """The user turned the log on to learn the calls' shape: a written file's text lands in it."""
    log = tmp_path / '.gemini' / 'sinter' / 'guard-log'
    log.parent.mkdir(parents=True)
    log.touch()
    for args in ({'Path': 'a.md', 'Content': 'private'}, {'Where': 'a.md', 'Content': 'private'}, ['private']):
        call = {'toolCall': {'name': 'write_file', 'args': args}}
        assert guard.hook_output(json.dumps(call).encode(), tmp_path, 'win32') == ''
    assert [path.name for path in log.parent.iterdir()] == ['guard-log']


def test_the_table_is_the_mods():
    """A tool or name added on one side alone."""
    source = (ROOT / 'mods' / 'guard' / 'hooks' / 'toolfiles.ts').read_text(encoding='utf-8')
    table = source.partition('export const TOOLS: readonly Tool[] = ')[2].partition('\n]\n')[0] + '\n]'
    assert json.loads(table) == list(toolfiles.TOOLS)


def test_own_tool():
    """Antigravity kept from its own work folder, or let at its login; a name of Codex's own missing from C10."""
    for command in ('cat ~/.gemini/antigravity/brain/a/plan.md', 'rg x ~/.gemini/antigravity/brain'):
        assert judge(command, guard.AG) is None, command
    for command in ('cat ~/.gemini/antigravity/antigravity-oauth-token', 'rg x ~/.gemini/antigravity',
                    'cat ~/.gemini/antigravity/conversations/a.pb', 'cat ~/.codex/auth.json'):
        assert judge(command, guard.AG).startswith('guard G11'), command
    for name in ('.credentials.json', '.sandbox-secrets/a', 'state_5.sqlite', 'auth.json'):
        assert judge(f'cat ~/.codex/{name}', codex.CODEX).startswith('guard C10'), name


def test_the_other_rules_keep_their_time(monkeypatch):
    """G11's work on a long line using up the time G10 has, for the line as written (its last parse) or for the names a
    path may open; G11's refusal given in place of G10's."""
    def spends_it(*_):
        guard._deadline = 0.0
        return 'guard G11: a login'

    monkeypatch.setattr(guard, 'tool_text_refusal', spends_it)
    for reached in (lambda: guard._pass == 'j668', guard.names_on):
        monkeypatch.setattr(guard, 'claude_words_refusal', lambda *_: 'guard G10: a name' if reached() else None)
        assert judge('echo a', windows=False) == 'guard G10: a name'
    monkeypatch.setattr(guard, 'claude_words_refusal', lambda *_: None)
    assert judge('echo a', windows=False) == 'guard G11: a login'


def test_codex_with_a_broken_guard(tmp_path):
    """The other tools' files open while Codex's guard is broken; C10's names lost with the table file."""
    for file in ('guard_toolfiles.py', 'guard_codex_never.py'):
        shutil.copy((AG if file == 'guard_toolfiles.py' else CODEX) / file, tmp_path / file)
    part, function = next(judge[:2] for judge in adapter.LONE_JUDGES if judge[0] == 'guard_toolfiles')
    loaded = {name: sys.modules.pop(name) for name in list(sys.modules) if name.startswith('guard')}
    try:
        alone = adapter.lone_judge(tmp_path, part, function)
        for command in ('cat ~/.pi/agent/auth.json', 'cd ~/.pi/agent && cat a*th.json auth.json',
                        'cat ~/.gemini/oauth_c*', 'cat ~/.gemini/tmp/a/chats/b'):
            assert alone(command, HOME, WORK).startswith('guard G11'), command
        assert alone('cat ~/.pi/agent/models.json', HOME, WORK) is None
        never = adapter.lone_judge(tmp_path, 'guard_codex_never', 'never_text_refusal')
        assert never('cat ~/.codex/state_5.sqlite', HOME, WORK)
        for damaged in ('def (', 'raise SystemExit(2)', 'names_in = None', None):
            (tmp_path / 'guard_toolfiles.py').unlink()
            if damaged:
                (tmp_path / 'guard_toolfiles.py').write_text(damaged, encoding='utf-8')
            never = adapter.lone_judge(tmp_path, 'guard_codex_never', 'never_text_refusal')
            for name in ('auth.json', 'history.jsonl', 'sessions/a', 'archived_sessions'):
                assert never(f'cat ~/.codex/{name}', HOME, WORK).startswith('guard C10'), (damaged, name)
            (tmp_path / 'guard_toolfiles.py').touch()
    finally:
        sys.modules.update(loaded)


def test_a_long_command_is_judged_in_linear_time():
    """A command long enough to outlast the hook's time, and so run unjudged."""
    def raw(text):
        return toolfiles.tool_text_refusal(text, HOME)

    def walked(text):
        folder = f'{HOME}/.codex'
        for step in text:  # each command one folder deeper
            folder += f'/{step}'
            toolfiles.tool_words_refusal(['show', 'b'], folder, HOME)

    for shape, judged in ((lambda size: 'cat ' + '~/.codex/' * int(25600 * size), raw),
                          (lambda size: 'cat $CODEX_HOME ' + ' '.join(
                              f'a{at}/auth.json' for at in range(int(8000 * size))), raw),
                          (lambda size: 'a' * int(3200 * size), walked)):
        assert growth(shape, judged)[2] < GROWTH_BOUND
