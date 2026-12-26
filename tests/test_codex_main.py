"""Codex as the main tool: its own root, whole skills there, texts that run them, the list by name, the tool's name.

Confined as test_codex_install: every home root and CODEX_HOME under tmp_path; no test starts `codex`."""
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from helpers import ROOT
from sinterlib import antigravity, codex, codex_install, codex_texts, config, main_tool, own_root, tool_list
from sinterlib import plan as planning
from sinterlib.own_command import sinter_command
from test_codex_guard import judge
from test_codex_install import INTERPRETER, NOW, ROOT_VARIABLES, codex_world, context, install, live, snapshot
from test_codex_install_stop import AT_CODEX_RECORD, stop_at

RUN = 'python "$HOME/.codex/sinter/run.py"'
OWN_RECORD = '.sinter/sinter/installed.json'


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    monkeypatch.setenv('CODEX_HOME', str(tmp_path / 'home' / '.codex'))
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(codex, 'interpreter_present', lambda path: True)
    monkeypatch.setattr(codex, '_platform', lambda: 'win32')
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])


SKILLS = ('sessions', 'catch-up', 'testing')
# What an install looks for by name.
NAMED_FILES = {'SKILL.md', 'sessions_role.py', codex.CHAT_FILE, codex.FOLD_FILE, *codex.PRIVACY_FILES,
               *(f'{skill}.py' for skill in (*SKILLS, 'knowledge'))}


def own_world(tmp_path, claude_record=False, small=False, **keys):
    """No Claude Code record; the sessions and catch-up skills in the checkout, and Sinter's own Codex lists. small: of
    the skills only the files an install names, for a test of the install's own steps; else each install copies all."""
    world = codex_world(tmp_path, claude_record=claude_record, **keys)
    if not claude_record:
        world.claude.rmdir()
    never = shutil.ignore_patterns(*config.IGNORED_DIRS, '*.pyc')

    def left_out(folder, names):
        return never(folder, names) | {name for name in names if small and name not in NAMED_FILES
                                       and not os.path.isdir(os.path.join(folder, name))}

    for skill in SKILLS:
        shutil.copytree(ROOT / 'skills' / skill / 'skill', world.sinter / 'skills' / skill / 'skill',
                        ignore=left_out, dirs_exist_ok=True)
    for path in (world.sinter / 'skills').rglob('*') if small else ():
        if path.is_file() and path.name not in NAMED_FILES:
            path.unlink()
    for path in (ROOT / 'harness' / 'codex').glob('machine-*.json'):
        world.sinter_file(f'harness/codex/{path.name}', path.read_bytes())
    for path in (ROOT / 'rules').glob('*.md'):
        world.sinter_file(f'rules/{path.name}', path.read_bytes())
    return world


def by_name(world, *more):
    return world.run('install', '--harness', 'codex', *more, now=NOW)


def through_run(world, cwd, *words, run=codex.RUN_ID) -> subprocess.CompletedProcess:
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith(('CLAUDE', 'CODEX', 'SINTER', 'PYTHON'))}
    env.update({name: str(world.home) for name in ROOT_VARIABLES}, CODEX_HOME=str(world.home / '.codex'))
    return subprocess.run([sys.executable, str(world.home / run), *words], env=env, cwd=cwd,
                          capture_output=True, text=True, encoding='utf-8', timeout=60)


def test_first_install_needs_no_list(tmp_path):
    world = own_world(tmp_path)
    before = snapshot(world.home)
    code, out = by_name(world)
    assert code == 0 and snapshot(world.home) == before, out
    assert 'install --harness codex --apply' in out and 'Main tool: Codex.' in out
    code, out = by_name(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    assert planning.load_record(world.home / '.codex').machine == 'codex-windows'
    assert not world.claude.exists() and not live(world, '.codex/sinter/machine.json').exists()


def test_list_change_arrives_with_the_next_install(tmp_path):
    world = own_world(tmp_path, small=True)
    shipped = world.sinter / 'harness' / 'codex' / 'machine-windows.json'
    code, out = world.run('install', '--harness', 'codex', '--machine-file', str(shipped), '--apply', now=NOW)
    assert code == 0 and planning.load_record(world.home / '.codex').machine == 'local', out
    code, out = by_name(world, '--apply')  # the copy was Sinter's own list: by name from now on
    assert code == 0 and tool_list.NOW_BY_NAME.format(name='codex-windows') in out, out
    listed = json.loads(shipped.read_text(encoding='utf-8'))
    shipped.write_text(json.dumps({**listed, 'rules': ['profile', 'one']}), encoding='utf-8')
    code, out = by_name(world, '--apply')
    assert code == 0 and '# One' in live(world, codex.AGENTS).read_text(encoding='utf-8'), out


def test_a_persons_own_list_is_kept_and_said(tmp_path):
    world = own_world(tmp_path, small=True)
    assert install(world, '--apply')[0] == 0
    code, out = by_name(world)
    assert code == 0 and 'Machine list: your own copy' in out and '--machine codex-windows' in out, out
    code, out = by_name(world, '--machine', 'codex-windows', '--apply')
    assert code == 0 and planning.load_record(world.home / '.codex').machine == 'codex-windows', out


def test_own_root_holds_whole_skills_and_texts_hold_no_script(tmp_path):
    world = own_world(tmp_path)
    wants = config.desired(context(world))
    for skill in ('knowledge', 'sessions'):
        source = world.sinter / 'skills' / skill / 'skill'
        for path in (path for path in source.rglob('*') if path.is_file()):
            assert wants[f'.sinter/skills/{skill}/{path.relative_to(source).as_posix()}'].data == path.read_bytes()
    shared = [item_id for item_id in wants if item_id.startswith('.agents/skills/')]
    assert shared and all(item_id.endswith('.md') and '/templates/' not in item_id for item_id in shared)
    items = codex_install.planned(context(world), planning.Record()).items
    ids, new = [item.id for item in items], {item.id: item.new for item in items}
    own = [item_id for item_id in ids if item_id.startswith('.sinter/')]
    assert own[-1] == OWN_RECORD and ids.index(own[0]) > ids.index(shared[-1])
    assert json.loads(new[OWN_RECORD]) == {'schema': 1, 'machine': 'local', 'sinter': world.sinter.as_posix()}


def test_stopped_first_install_finishes(tmp_path, monkeypatch):
    world = own_world(tmp_path, small=True)
    for when in (lambda path, count: path.as_posix().endswith(OWN_RECORD), AT_CODEX_RECORD):
        with monkeypatch.context() as patch:
            stop_at(patch, when)
            assert by_name(world, '--apply')[0] == 1
        assert not live(world, '.sinter/sinter/main-tool.txt').exists()
    code, out = by_name(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out


def test_scripts_work_through_run_from_the_own_root(tmp_path):
    """`knowledge setup` in an empty project, no rule file for a tool that is not here; `busy` answers."""
    world = own_world(tmp_path)
    assert by_name(world, '--apply')[0] == 0
    project = tmp_path / 'project'
    project.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=project, check=True, capture_output=True)
    done = through_run(world, project, 'knowledge/knowledge.py', 'setup')
    assert done.returncode == 0, done
    assert not (project / '.claude').exists() and 'AGENTS.md' in done.stdout
    done = through_run(world, project, 'sessions/sessions.py', 'busy')
    assert done.returncode in (0, 75) and 'Traceback' not in done.stderr, done
    assert not world.claude.exists()


def spelled(span: str) -> str:
    """An example as a chat types it: optional parts dropped, the first alternative taken, placeholders filled."""
    while (shorter := re.sub(r'\[[^\[\]]*\](?:\.\.\.)?', '', span)) != span:
        span = shorter
    span = re.sub(r'\(([^|()]*)\|[^()]*\)', r'\1', span)
    return ' '.join(re.sub(r'<[^<>]*>', 'x', span).split())


@pytest.mark.parametrize('claude_record', (False, True))
def test_every_command_in_a_shipped_text_exists(tmp_path, claude_record):
    """... and the guard lets each through in both its readings."""
    world = own_world(tmp_path, claude_record=claude_record, skills=['knowledge', 'catch-up'])
    ctx = context(world)
    texts = {item_id: want.data for item_id, want in config.desired(ctx).items()
             if item_id.startswith('.agents/skills/') or item_id == codex.AGENTS}
    assert codex_texts.missing_scripts(ctx, texts) == []
    found = []
    for item_id, data in texts.items():
        for span in re.findall(r'`([^`\n]+)`', data.decode('utf-8')):
            for start, full in ((RUN, RUN), ('knowledge.py ', f'{RUN} knowledge/knowledge.py '),
                                ('sessions.py ', f'{RUN} sessions/sessions.py ')):  # sinter-check's own name too
                if span.startswith(start):
                    found.append(full + span.removeprefix(start))
    assert len(found) > 10 and f'{RUN} {codex_texts.BUILT_IN_CHECK}' in found
    # catch-up names `land` only to say never; `push` is the line for the user's own terminal
    forbidden = {spelled(f'{RUN} sessions/sessions.py {verb}') for verb in ('land', 'push')}
    refused = [(command, windows) for command in map(spelled, found) for windows in (False, True)
               if command not in forbidden and judge(command, windows)]
    assert refused == []


def test_own_kind_ships_the_whole_list(tmp_path):
    world = own_world(tmp_path, small=True, skills=['knowledge', 'catch-up'])
    wants = config.desired(context(world))
    skills = {item_id.split('/')[2] for item_id in wants if item_id.startswith('.agents/skills/')}
    assert skills == {'knowledge', 'catch-up', 'sinter-check', 'sinter-roles'}
    assert 'project role' in wants[codex.AGENTS].data.decode('utf-8')


def test_skill_missing_under_claude_is_left_out_and_said(tmp_path):
    world = own_world(tmp_path, small=True, claude_record=True)
    (world.claude / 'skills' / 'knowledge' / 'knowledge.py').unlink()
    (world.claude / 'skills' / 'knowledge').rmdir()
    code, out = install(world, '--apply')
    assert code == 0 and 'Left out: knowledge, the testing rule.' in out and 'install --harness claude --apply' in out, out
    assert not live(world, '.agents/skills/knowledge').exists() and not live(world, '.sinter').exists()


@pytest.mark.parametrize('env, asked, flag, recorded, value, found, chosen', [
    ({}, 'claude', 'codex', ['claude'], 'codex', [], 'claude'),
    ({}, 'codex', 'codex', ['claude'], 'claude', [], 'codex'),
    ({}, None, 'codex', ['claude'], 'antigravity', [], 'antigravity'),
    ({}, None, 'codex', ['claude', 'antigravity'], None, [], 'claude'),
    ({'CLAUDECODE': '1'}, None, 'codex', [], None, ['claude'], 'codex'),
    ({'CODEX_THREAD_ID': 'x'}, None, None, [], None, ['claude'], 'codex'),
    ({'CODEX_THREAD_ID': 'x', 'CLAUDECODE': '1'}, None, None, [], None, ['antigravity'], 'antigravity'),
    ({}, None, None, [], None, ['claude', 'codex'], None)])
def test_first_install_records_the_main_tool(env, asked, flag, recorded, value, found, chosen):
    assert main_tool.choose(env, asked, flag, recorded, value, found) == chosen


def test_asking_for_a_tool_that_is_not_installed_refuses():
    with pytest.raises(config.Refusal, match='install --harness antigravity'):
        main_tool.choose({}, 'antigravity', 'codex', ['claude'], None, [])


@pytest.mark.parametrize('value, name', [(None, 'Claude Code'), ('codex', 'Codex')])
def test_second_tool_keeps_the_main_tool(tmp_path, value, name):
    world = codex_world(tmp_path)
    if value:
        world.live_file('sinter/main-tool.txt', value)
    code, out = install(world, '--apply')
    assert code == 0 and f'Main tool: {name}. Also here: ' in out, out
    assert main_tool.read(world.claude) == (value or 'claude')


def claude_install(world, *more):
    return world.run('install', '--harness', 'claude', *more, now=NOW)


def used(world, tmp_path) -> None:
    """A chat ran two scripts: Python compiled beside them, and one left its state."""
    project = tmp_path / 'project'
    project.mkdir()
    subprocess.run(['git', 'init', '-q'], cwd=project, check=True, capture_output=True)
    through_run(world, project, 'knowledge/knowledge.py', 'setup')
    through_run(world, project, 'sessions/sessions.py', 'busy')
    assert list((world.home / '.sinter' / 'skills').rglob('*.pyc'))


def files_under(folder) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob('*') if path.is_file())


def test_first_plan_names_a_new_skill_folder_once(tmp_path):
    world = own_world(tmp_path, small=True)
    out = by_name(world)[1]
    count = sum(1 for item_id in config.desired(context(world)) if item_id.startswith('.sinter/skills/sessions/'))
    assert f'  add      .sinter/skills/sessions/ ({count} files)' in out and '.sinter/skills/sessions/sessions' not in out
    assert by_name(world, '--apply')[0] == 0
    world.sinter_file('skills/sessions/skill/sessions.py', '# changed\n')
    out = by_name(world)[1]
    assert '  replace  .sinter/skills/sessions/sessions.py' in out and '.sinter/skills/sessions/ (' not in out, out


def test_hook_command_lines_are_pinned(tmp_path):
    """Codex ties the user's trust to this text (timeouts pinned with it): another one asks every user again."""
    world = own_world(tmp_path, small=True)
    data = config.desired(context(world))[codex.HOOKS].data.decode('utf-8').replace(world.home.as_posix(), '<home>')
    guard = f'{INTERPRETER} -I <home>/.codex/sinter/guard/codex_hook.py'
    quiet = (f'{INTERPRETER} -I -c "import os,runpy,sys;del sys.argv[0];os.path.isfile(sys.argv[0]) and '
             'runpy.run_path(sys.argv[0],run_name=\'__main__\')" <home>/.codex/sinter/guard/codex_hook.py')
    hooks = json.loads(data)['hooks']
    assert tuple(hooks) == codex.EVENTS and hooks == {
        event: [{'hooks': [{'type': 'command', 'command': command, 'timeout': timeout}]}] for event, command, timeout in
        (('PreToolUse', guard, 30), ('SessionStart', guard, 10), ('UserPromptSubmit', quiet, 10), ('Stop', quiet, 10),
         ('SessionEnd', quiet, 3))}


@pytest.mark.parametrize('event', ('UserPromptSubmit', 'Stop', 'SessionEnd'))
def test_idle_events_return_at_once(tmp_path, event):
    """Beside a guard that cannot load: nothing loaded, nothing said, no chat stopped, no file written."""
    folder = tmp_path / 'guard'
    folder.mkdir()
    shutil.copyfile(ROOT / 'harness' / 'codex' / 'codex_hook.py', folder / 'codex_hook.py')
    (folder / 'codex_guard.py').write_text('raise SystemExit(2)\n', encoding='utf-8')
    before = snapshot(tmp_path)
    for more in ({}, {'prompt': 'python'}, {'cwd': None, 'transcript_path': 7}):
        payload = json.dumps({'hook_event_name': event, 'cwd': str(tmp_path), **more}).encode('utf-8')
        done = subprocess.run([sys.executable, '-I', str(folder / 'codex_hook.py')], input=payload, capture_output=True,
                              timeout=60)
        assert (done.returncode, done.stdout, done.stderr) == (0, b'', b'')
    assert snapshot(tmp_path) == before


def test_plan_says_when_guard_files_changed(tmp_path):
    world = own_world(tmp_path, small=True)
    assert 'changes the command guard' not in by_name(world)[1]
    assert by_name(world, '--apply')[0] == 0
    assert 'changes the command guard' not in by_name(world)[1]
    path = world.sinter / 'harness' / 'antigravity' / 'guard_git.py'
    path.write_bytes(path.read_bytes() + b'# newer\n')
    code, out = by_name(world)
    [said] = [line for line in out.splitlines() if 'changes the command guard' in line]
    assert code == 0 and ': guard_git.py. ' in said and '$sinter-check' in said
    assert codex.live_hook_command(world.home) == codex.desired_command(context(world))


def test_head_names_the_full_command_for_busy(tmp_path):
    text = config.desired(context(own_world(tmp_path, small=True)))[codex.AGENTS].data.decode('utf-8')
    assert f'`{RUN} sessions/sessions.py busy`' in text and '{run_command}' not in text


def test_claude_install_beside_an_own_root_without_data_keeps_the_main_tool(tmp_path):
    world = own_world(tmp_path, small=True)
    assert by_name(world, '--apply')[0] == 0
    code, out = claude_install(world, '--machine', 'home', '--apply')
    assert code == 0 and 'Main tool: Codex. Also here: Claude Code. ' in out, out
    assert main_tool.read(world.claude) == 'codex'
    code, out = claude_install(world, '--main', 'claude')
    assert 'Main tool: Claude Code. ' in out and '--main claude --harness claude --apply' in out and main_tool.read(world.claude) == 'codex'
    assert claude_install(world, '--main', 'claude', '--apply')[0] == 0 and main_tool.read(world.claude) == 'claude'
    code, out = claude_install(world, '--main', 'antigravity', '--apply')
    assert code == 1 and 'install --harness antigravity' in out and main_tool.read(world.claude) == 'claude'


def test_nothing_decides_asks_and_installs(tmp_path):
    world = codex_world(tmp_path, claude_record=False)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    [asked] = [line for line in out.splitlines() if line.startswith('Which tool do you mainly use')]
    assert code == 0 and main_tool.read(world.claude) is None and planning.load_record(world.claude).machine
    for tool in ('--machine home --harness claude --main claude', '--harness antigravity --main antigravity',
                 '--harness codex --main codex'):
        assert sinter_command(f'install {tool}') in asked, asked
    assert claude_install(world, '--apply')[0] == 0 and main_tool.read(world.claude) == 'claude'


def test_uninstall_after_use_leaves_only_codex_and_kept_state(tmp_path):
    world = own_world(tmp_path)
    assert by_name(world, '--apply')[0] == 0
    used(world, tmp_path)
    live(world, '.sinter/sinter/private-names.txt').write_text('Robin Example\n', encoding='utf-8')
    live(world, '.sinter/skills/knowledge/__pycache__/mine.txt').write_text('mine', encoding='utf-8')
    live(world, '.codex/history.jsonl').write_text('Codex own', encoding='utf-8')
    live(world, '.sinter/sinter/main-tool.txt').write_text('no tool', encoding='utf-8')  # goes whatever it holds
    recorded = {OWN_RECORD, *own_root.load(world.home).files}
    kept = [name for name in files_under(world.home / '.sinter') if f'.sinter/{name}' not in recorded
            and not name.endswith(('.pyc', 'main-tool.txt', 'calls.jsonl'))]
    assert 'sinter/private-names.txt' in kept and 'skills/knowledge/__pycache__/mine.txt' in kept
    before = snapshot(world.home)
    code, plan = world.run('uninstall', '--harness', 'codex', now=NOW)
    assert code == 0 and snapshot(world.home) == before, plan
    code, out = world.run('uninstall', '--harness', 'codex', '--apply', now=NOW)
    assert code == 0 and files_under(world.home / '.sinter') == kept, out
    for said in (plan, out):
        assert '~/.sinter/sinter/private-names.txt' in said and '__pycache__/mine.txt' in said, said
    assert files_under(world.home / '.codex') == ['history.jsonl'] and files_under(world.home / '.agents') == []
    assert by_name(world, '--apply')[0] == 0  # and it installs again beside the kept data


def test_codex_uninstall_leaves_the_other_tool_as_the_main_one(tmp_path):
    world = codex_world(tmp_path)
    assert install(world, '--main', 'codex', '--apply')[0] == 0 and main_tool.read(world.claude) == 'codex'
    code, out = world.run('uninstall', '--harness', 'codex', now=NOW)
    assert 'Main tool once this is done: Claude Code.' in out and out.splitlines()[-1].startswith('Remove it:')
    code, out = world.run('uninstall', '--harness', 'codex', '--apply', now=NOW)
    assert code == 0 and out.splitlines()[-2] == 'Main tool: Claude Code.' and main_tool.read(world.claude) is None
