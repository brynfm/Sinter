"""Sinter's tool in Codex: the entry `codex mcp add` makes, at install, status and uninstall.

Confined as test_codex_main: every home root and CODEX_HOME under tmp_path; no test starts `codex` (FakeCodex)."""
import json
import sys
from pathlib import Path

import pytest

from sinterlib import codex, codex_checks, codex_mcp, codex_uninstall, store_handover
from sinterlib import plan as planning
from sinterlib.process import Ran
from test_codex_install import NOW, codex_world, context, install, live, plant, snapshot
from test_codex_main import confined  # noqa: F401 (autouse here too)

CONFIG = '.codex/config.toml'
MINE = 'model = "x"\n\n[mcp_servers.docs]\ncommand = "docs"\n'
real_program = codex_mcp.program  # before conftest stands in its own


class FakeCodex:
    """codex.exe as measured: `add` writes the table new, `remove` takes it out; or `how` it goes wrong."""

    def __init__(self, monkeypatch, how='works'):
        self.calls, self.how = [], how
        monkeypatch.setattr(codex_mcp, 'program', lambda: None if self.how == 'missing' else ['/bin/codex'])
        monkeypatch.setattr(codex_mcp, 'run_codex', self)

    def __call__(self, argv, *, timeout, env, cwd):
        self.calls.append(argv)
        assert argv[:2] == ['/bin/codex', 'mcp'] and argv[3] == 'sinter' and timeout == codex_mcp.SECONDS
        path = Path(env['CODEX_HOME']) / 'config.toml'
        assert path.parent.parent == cwd and not any(name.startswith('CLAUDE') for name in env)
        if self.how != 'works':
            return {'hangs': None, 'lies': Ran(0, '', ''),
                    'fails': Ran(1, '', 'one\nError: no \x1b[31mroom\x07 in C:\\x for api_key: "hunter2"\n')}[self.how]
        text = without_ours(path.read_text(encoding='utf-8') if path.is_file() else '')
        path.write_text(text + (entry(argv[5], argv[6:]) if argv[2] == 'add' else ''), encoding='utf-8')
        return Ran(0, '', '')


def without_ours(text):
    kept, ours = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith('['):
            ours = line.startswith('[mcp_servers.sinter')
        kept += [] if ours else [line]
    return ''.join(kept)


def entry(command, args, more=''):
    return f'[mcp_servers.sinter]\ncommand = {json.dumps(command)}\nargs = {json.dumps(args)}\n{more}'


def ours(world, python=None, more=''):
    return entry(python or world.python, ['-I', f'{world.home.as_posix()}/.codex/sinter/run.py', 'server'], more)


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = codex_world(tmp_path)
    made.python = (tmp_path / 'python' / 'python.exe').as_posix()
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: made.python)
    plant(made, CONFIG, MINE.encode())
    for name in codex_mcp.FILES:
        made.live_file(f'skills/sessions/{name}', '')
    return made


def config_text(world):
    return live(world, CONFIG).read_text(encoding='utf-8')


def uninstall(world, *more):
    return world.run('uninstall', '--harness', 'codex', *more, now=NOW)


def status(world):
    code, out = world.run('status', '--harness', 'codex')
    return code, [line.removeprefix('Tool in Codex: ') for line in out.splitlines()
                  if line.startswith(('Tool in Codex: ', 'Codex sends', 'Codex has Sinter'))]


def test_plan_shows_the_tool_and_writes_nothing(world, monkeypatch):
    """Its words say what each verb does: a new verb in either list needs new words in ABOUT. Without a Codex install
    nothing asks about the tool."""
    fake = FakeCodex(monkeypatch)
    plain = world.run('install', '--machine', 'home', '--harness', 'claude', now=NOW)
    with monkeypatch.context() as patch:
        for name in ('state', 'program', 'step', 'status_lines'):
            patch.setattr(codex_mcp, name, None)
        assert world.run('install', '--machine', 'home', '--harness', 'claude', now=NOW) == plain
        assert 'Tool in Codex' not in world.run('status', '--harness', 'claude')[1]
    before = snapshot(world.home)
    code, out = install(world)
    about = codex_mcp.ABOUT.format(free='role show, msg inbox, msg read, msg done, msg sent, msg members, role work, take_seat, '
                                        'join_started',
                                   asked='msg join, msg send')
    command = (f'codex mcp add sinter "--" {world.python} -I {world.home.as_posix()}/.codex/sinter/run.py server')
    assert code == 0 and about in out.splitlines() and codex_mcp.WILL_ADD.format(command=command) in out, out
    assert snapshot(world.home) == before and fake.calls == []
    assert install(world, '--apply')[0] == 0
    plant(world, CONFIG, ours(world, 'C:/old/python.exe').encode())
    out = install(world)[1]
    assert planning.NOTHING in out and '\nDo it: ' in out and about in out, out  # the tool alone is left to change


def test_the_first_apply_alone_adds_the_tool(world, monkeypatch):
    fake = FakeCodex(monkeypatch)
    code, out = install(world, '--apply')
    assert code == 0 and codex_mcp.ADDED in out and out.rstrip().endswith('Check: pass'), out
    assert config_text(world) == MINE + ours(world) and len(fake.calls) == 1
    code, out = install(world, '--apply')
    assert code == 0 and codex_mcp.STANDS in out and 'outside Codex' not in out and len(fake.calls) == 1, out
    plant(world, CONFIG, ours(world, 'C:/old/python.exe').encode())
    assert install(world, '--apply')[0] == 0 and config_text(world) == ours(world) and len(fake.calls) == 2
    yours = ours(world, 'C:/old/python.exe', 'enabled = false\n').encode()
    plant(world, CONFIG, yours)
    code, out = install(world, '--apply')
    assert code == 0 and 'settings of yours (enabled)' in out and len(fake.calls) == 2, out
    assert live(world, CONFIG).read_bytes() == yours
    plant(world, CONFIG, ours(world, more='"e\\u001b[31m\\u202ed" = 1\n[mcp_servers.sinter.env]\nX = "secret"\n').encode())
    out = install(world, '--apply')[1]  # named, as a terminal may show them, no value with them
    assert codex_mcp.STANDS + codex_mcp.YOURS_STAY.format(keys='ed, env') in out and 'secret' not in out, out
    wrapped = ['run', '--with', 'x', 'ghp_' + 'a1' * 18, '-I', f'{world.home}/.codex/sinter/run.py', 'server']
    plant(world, CONFIG, entry('uv', wrapped).encode())
    out = install(world, '--apply')[1]
    assert 'settings of yours (args run --with x ' in out and 'a1a1a1' not in out and len(fake.calls) == 2, out
    plant(world, CONFIG, ours(world, more='enabled = false\n').encode())
    assert codex_mcp.STAYS_OFF in install(world, '--apply')[1]
    plant(world, CONFIG, ours(world, 'C:/old/python.exe').encode())
    change = codex_mcp.STARTS_OTHER + codex_mcp.TO_CHANGE.format(command=codex_mcp.add_command(context(world)))
    said = store_handover._codex_again(world.sinter, world.env, NOW, world.claude)[0]  # starts no codex, whatever it finds
    assert change in said, said
    fake.how = 'missing'  # it is there: neither missing nor "not added"
    out = install(world, '--apply')[1]
    assert codex_mcp.STARTS_OTHER in out and 'command = ' in out and codex_mcp.TO_ADD.split('{')[0] not in out, out
    fake.how = 'works'
    plant(world, CONFIG, MINE.encode())  # taken out by the user: it stays out
    to_add = codex_mcp.TO_ADD.split('{')[0]
    code, out = install(world, '--apply')
    assert code == 0 and to_add in out and 'outside Codex' in out and 'Do it: ' not in install(world)[1], out
    said, cause = store_handover._codex_again(world.sinter, world.env, NOW, world.claude)
    assert not codex_mcp.step(context(world), world.env, is_first=True, may_start=False, before_files=False).adds
    assert cause == '' and any(line.startswith(to_add) for line in said) and len(fake.calls) == 2, said


@pytest.mark.parametrize('text, why', [(entry('mine', ['x', 'server']), "is not Sinter's"),
                                       ('[mcp_servers]\nsinter = 3\n', 'cannot read'),
                                       ('[mcp_servers.sinter\n', 'cannot read')])
def test_an_entry_of_the_users_is_left(world, monkeypatch, text, why):
    fake = FakeCodex(monkeypatch)
    assert install(world, '--apply')[0] == 0 and len(fake.calls) == 1
    plant(world, CONFIG, text.encode())
    before = snapshot(world.home)
    code, out = install(world, '--apply')
    assert code == 1 and why in out and 'Nothing was written.' in out and snapshot(world.home) == before, out
    code, out = uninstall(world, '--apply')
    is_foreign = 'mine' in text
    assert (code == 0) is is_foreign and why in out, out
    assert config_text(world) == text and len(fake.calls) == 1
    assert live(world, '.codex/sinter/run.py').exists() is not is_foreign


@pytest.mark.parametrize('how, said, code', [('missing', 'No codex command that Sinter can start was found here', 0),
                                             ('fails', 'codex ended with code 1: no room in C:\\x for api_key. ', 1),
                                             ('hangs', codex_mcp.NO_ANSWER, 1),
                                             ('lies', 'does not have the entry', 1)])
def test_codex_that_does_not_add_it(world, monkeypatch, how, said, code):
    fake = FakeCodex(monkeypatch, how)
    found, out = install(world, '--apply')
    assert found == code and said in out and 'codex mcp add sinter' in out and codex_mcp.ADDED not in out, out
    assert out.rstrip().endswith('Check: FAIL' if code else 'Check: pass') and not {'\x1b', '\x07'} & set(out)
    assert live(world, codex.HOOKS).is_file() and config_text(world) == MINE
    fake.how, tried = 'works', len(fake.calls)
    code, out = install(world, '--apply')
    assert code == 0 and codex_mcp.TO_ADD.split('{')[0] in out and len(fake.calls) == tried, out


@pytest.mark.parametrize('word, shown', [('C:/a b/x', '"C:/a b/x"'), ('C:/a/x', 'C:/a/x'), ('--', '"--"'),
                                         ("C:/$a/o'b", "'C:/$a/o''b'"), ('C:/a`b\u2019', "'C:/a`b\u2019\u2019'")])
def test_a_printed_path_is_what_powershell_hands_on(word, shown):
    assert codex_mcp._for_windows(word) == shown


HELD = {'sinter': {'command': 'c', 'args': ['x']}}
TABLE = '[mcp_servers.sinter]\ncommand = "c"\nargs = ["x"]\n'
LISTED = '[[a]]\nb = 1\n'


@pytest.mark.parametrize('config_text, servers, is_sure', [
    (TABLE, HELD, True), ('\ufeff' + TABLE, HELD, True), (LISTED * 2 + TABLE, HELD, True),
    ('a = [\n 1, # see [2\n "[" ]\n' + TABLE, HELD, True),
    ('a = """\n[b]\n"""\n' + TABLE, HELD, True),
    ('[mcp_servers]\nsinter = {command = "c", args = ["x"]}\n', HELD, True),
    ('# [mcp_servers.sinter]\n', None, True), ('a = "\\u0041" # ]\r\n' + TABLE, HELD, True),
    ('a.b.c = 1\n[a.b.d]\n[a.d]\n[[e]]\ne.f = 1\n[e.g]\n' + TABLE, HELD, True),  # a dotted key bars its own tables alone
    ('a = {b.c = 1, b.d = 2}\n' + TABLE, HELD, True), ('a = {}\na.b = 1\n', None, False),
    ('a = {b = {}, b.c = 1}\n', None, False), ('[a]\nb = {}\n[a.b.c]\n', None, False), ('a.b.c = 1\n[a.b]\n', None, False),
    ('a = [{}]\n[[a]]\n', None, False), ('[a]\n[a]\n', None, False), ('a.b = 1\n[a]\n', None, False), ('a = 1 b = 2\n', None, False),
    (TABLE + 'a = [1\n', None, False), (TABLE + TABLE, None, False), (TABLE + 'junk\n', None, False),
    (TABLE + 'a = """x\n', None, False), (TABLE + 'a = 1\na = 2\n', None, False), (TABLE + 'a = 1 b\n', None, False),
    (LISTED + 'b = 2\n', None, False), ('a = 1\na.b = 1\n', None, False), ('a = 01\n', None, False),
    ('a = "\\/"\n', None, False), ('a = "\x01"\n', None, False), ('a = {b = 1,\n}\n', None, False)])
def test_both_readers_see_the_same_or_say_they_cannot(tmp_path, config_text, servers, is_sure):
    path = tmp_path / CONFIG
    path.parent.mkdir()
    path.write_bytes(config_text.encode())
    read = codex_mcp.codex_config.text(tmp_path)
    for has_tomllib in (True, False):
        if is_sure:
            assert codex_mcp.codex_config.tree(read, has_tomllib).get('mcp_servers') == servers
            continue
        with pytest.raises(ValueError):
            codex_mcp.codex_config.tree(read, has_tomllib)


def test_no_codex_from_the_working_folder(tmp_path, monkeypatch):
    names = ('codex.exe', 'codex.cmd', 'node.exe') if sys.platform == 'win32' else ('codex',)
    for folder in ('bin', '.'):
        (tmp_path / folder).mkdir(exist_ok=True)
        for name in names:
            (tmp_path / folder / name).write_bytes(b'')
            (tmp_path / folder / name).chmod(0o755)
    monkeypatch.chdir(tmp_path)
    carried = tmp_path / '.vscode/extensions/openai.chatgpt-26.1.1-any/bin/any' / names[0]  # no command the user could type
    carried.parent.mkdir(parents=True)
    carried.write_bytes(b'')
    carried.chmod(0o755)
    monkeypatch.setattr(Path, 'home', classmethod(lambda cls: tmp_path))
    for path in ('', '.', 'bin'):
        monkeypatch.setenv('PATH', path)
        assert real_program() is None, path
    monkeypatch.setenv('PATH', str(tmp_path / 'bin'))
    assert [Path(part) for part in real_program()] == [tmp_path / 'bin' / names[0]]


def test_uninstall_takes_the_tool_out_first_or_stops(world, monkeypatch):
    fake = FakeCodex(monkeypatch)
    assert install(world, '--apply')[0] == 0
    assert 'sinter' not in planning.load_record(world.home / '.codex').settings  # the entry's word alone counts
    before = snapshot(world.home)
    code, plan = uninstall(world)
    assert code == 0 and plan.splitlines()[1] == "  remove   Sinter's tool in Codex (codex mcp remove sinter)"
    for how in ('missing', 'fails', 'lies'):
        fake.how = how
        assert (' by hand.' in uninstall(world)[1]) is (how == 'missing')  # by hand, before the apply
        code, out = uninstall(world, '--apply')
        left = {name: data for name, data in snapshot(world.home).items() if '/backup' not in name}
        assert code == 1 and f"stopped at Sinter's tool in Codex ({codex_mcp.REMOVE})" in out, out
        assert left == {name: data for name, data in before.items() if '/backup' not in name}
    fake.how, gone = 'works', []
    real_remove = codex_uninstall._remove
    monkeypatch.setattr(codex_uninstall, '_remove', lambda path: (gone.append(len(fake.calls)), real_remove(path)))
    asked = len(fake.calls)
    code, out = uninstall(world, '--apply')
    assert code == 0 and config_text(world) == MINE and set(gone) == {asked + 1}, out
    assert not live(world, '.codex/sinter').exists()


@pytest.mark.parametrize('has_tomllib', [True, False])
def test_hooks_switched_off_in_codex_are_said(world, monkeypatch, has_tomllib):
    FakeCodex(monkeypatch)
    path = str(world.home / codex.HOOKS)
    events = ('pre_tool_use', 'session_start', 'user_prompt_submit', 'stop', 'session_end')
    off = ''.join(f'[hooks.state.{quoted(f"{path}:{event}:0:0")}]\nenabled = false # by /hooks\n'
                  for event, quoted in zip(events, [json.dumps, "'{}'".format] * 3))
    others = f"[hooks.state.'{path}x:stop:0:0']\nenabled = false\n[hooks.state.'{path}:stop:0:0']\nenabled = true\n"
    assert codex_checks.switched_off(off, world.home, has_tomllib) == list(codex.EVENTS)
    assert codex_checks.switched_off(others, world.home, has_tomllib) == []
    assert install(world, '--apply')[0] == 0
    for text, failed in ((off, 1), (off.split('\n', 2)[2], 0)):
        plant(world, CONFIG, (ours(world) + text).encode())
        code, said = status(world)
        assert code == failed and said[0].startswith("Codex has Sinter's hook switched off (") and said[1:] == ['ready']
        assert said[0] in install(world)[1]


ASKS = '[mcp_servers.sinter.tools.sessions_ask]\napproval_mode = "{}"\n'


@pytest.mark.parametrize('has_tomllib', [True, False])
def test_status_says_how_the_tool_stands(world, monkeypatch, has_tomllib):
    """... and an install adds none that could not start."""
    fake = FakeCodex(monkeypatch)
    if not has_tomllib:
        monkeypatch.setattr(codex_mcp.codex_config, 'tomllib', None)
    assert install(world, '--apply')[0] == 0
    foreign = codex_mcp.STATUS_FOREIGN.format(command=codex_mcp.add_command(context(world)))
    yours = lambda keys: codex_mcp.READY_YOURS.format(keys=keys)  # noqa: E731
    never = 'default_tools_approval_mode = "approve"\n'
    for text, said in (('', [codex_mcp.MISSING]), (ours(world), ['ready']),
                       (entry('x', []), [foreign]),
                       (ours(world, 'C:/old/python.exe'), [codex_mcp.OTHER_PYTHON]),
                       (ours(world, more='enabled = false\n' + never), ['switched off by you']),
                       (ours(world, more=never), [yours('default_tools_approval_mode'), codex_mcp.UNASKED]),
                       (ours(world, more=ASKS.format('approve')), [yours('tools'), codex_mcp.UNASKED]),
                       (ours(world, more=never + ASKS.format('prompt')), [yours('default_tools_approval_mode, tools')])):
        plant(world, CONFIG, (MINE + text).encode())
        assert status(world) == (0, said), text
    plant(world, CONFIG, ours(world).encode())
    server = live(world, f'.claude/skills/sessions/{codex_mcp.FILES[1]}')
    server.unlink()
    [said] = status(world)[1]
    assert said.startswith('does not start: Sinter in ') and said.endswith('--harness claude --apply'), said
    assert uninstall(world, '--apply')[0] == 0 and config_text(world) == ''
    code, out = install(world, '--apply')
    assert code == 0 and "Sinter's tool was not added: " in out and 'Then run: codex mcp add' in out, out
    assert config_text(world) == ''
    for more in ('', '[mcp_servers.sinter.env]\nX = "1"\n'):  # there, with another Python: no word that drops what is the user's
        plant(world, CONFIG, ours(world, 'C:/old/python.exe', more).encode())
        out = install(world, '--apply')[1]
        assert "could not start Sinter's tool now: Sinter in " in out and 'not added' not in out, out
        assert ('Then run: codex mcp add' in out, 'settings of yours (env)' in out) == (not more, bool(more)), out
    plant(world, CONFIG, b'')
    assert [call[2] for call in fake.calls] == ['add', 'remove']
    server.write_bytes(b'')
    plant(world, CONFIG, ours(world).encode())
    live(world, '.claude/sinter/installed.json').rename(live(world, '.claude/sinter/aside.json'))
    plant(world, CONFIG, b'')  # Sinter's own root: a plan counts the files its apply brings
    for early in (True, False):
        assert codex_mcp.step(context(world), world.env, True, True, before_files=early).adds is early
    plant(world, CONFIG, ours(world).encode())
    for name in ('one', 'two'):
        plant(world, f'.claude-{name}/sinter/installed.json', b'{"machine": "home"}')
        plant(world, f'.claude-{name}/skills/knowledge/knowledge.py', b'')
        for file in ('sessions.py', *codex_mcp.FILES):
            plant(world, f'.claude-{name}/skills/sessions/{file}', b'')
    world.env['CLAUDE_CONFIG_DIR'] = str(world.home / '.claude-one')
    [said] = status(world)[1]
    folder = f'{world.home.as_posix()}/.claude-one'
    assert said.startswith('does not start: Sinter is installed in several'), said
    assert f'set CLAUDE_CONFIG_DIR = "{folder}" under [mcp_servers.sinter.env]' in said and 'mcp add' not in said, said
    plant(world, CONFIG, b'')
    assert f'sinter --env CLAUDE_CONFIG_DIR={folder} ' in world.run('status', '--harness', 'codex')[1]
    given = f'[mcp_servers.sinter.env]\nCLAUDE_CONFIG_DIR = "{world.home.as_posix()}/.claude-one"\n'
    plant(world, CONFIG, ours(world, more=given).encode())
    assert status(world)[1] == [codex_mcp.READY_YOURS.format(keys='env')]
