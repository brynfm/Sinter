"""install --harness codex (j637 T5): the files home gets, their write order, the prefix fence, links, the AGENTS.md
text, the skills, the machine lists.

Confined: every home root (HOME, USERPROFILE, LOCALAPPDATA, APPDATA) under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR
unset unless a test sets them under tmp. Never the real ~/.codex, ~/.agents or ~/.claude."""
# testing-select: reads harness/codex/**/*, skills/knowledge/skill/*.md
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World, held
from sinterlib import antigravity, codex, codex_install, codex_rules, codex_texts, config, on_demand, rule_assembly
from sinterlib import own_root, shared_skills
from sinterlib import plan as planning

NOW = datetime(2026, 12, 16, 12, 0, 0)
INTERPRETER = '/usr/bin/python3'
REAL_FIND_INTERPRETER = antigravity.find_interpreter
REAL_VALIDATE = antigravity.validate
REAL_INTERPRETER_PRESENT = codex.interpreter_present
ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
AG_GUARD = ('guard_windows.py', 'guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py',
            'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py',
            'guard_git.py', 'guard.py')
DESCRIPTIONS_CAP_CHARS = 900  # summed `description:` chars of the shipped skills (spec §Skills subset: list ~2% of window)
HEAD = (ROOT / 'harness' / 'codex' / 'AGENTS-head.md').read_bytes()
# What the head's shared checkout line forbids by kind, as each command a Codex chat could type in a main checkout
SHARED_VERBS = ('git add -A', 'git add .', 'git commit -a -m x', 'git commit --amend -m x', 'git stash', 'git reset',
                'git restore a.txt', 'git checkout -- a.txt', 'git checkout other', 'git switch other',
                'git clean -f', 'git rebase other', 'git merge other', 'git pull', 'git push')
OUTSIDE_IDS = ('.codex/../.ssh/x', '.agents/skills/../../Documents', 'C:/x', '/etc/x', '.codex\\..\\x', '.codex//x',
               '.codex/./x', '.codex/worktrees/a/x', '.codex/config.toml', '.agentsx/skills/a', '')


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    monkeypatch.delenv('CODEX_HOME', raising=False)
    monkeypatch.delenv('CLAUDE_CONFIG_DIR', raising=False)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: INTERPRETER)
    monkeypatch.setattr(codex, 'interpreter_present', lambda path: True)  # INTERPRETER is a stand-in path
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])  # never agy on a home folder


def adapter():
    spec = importlib.util.spec_from_file_location('codex_guard_names', ROOT / 'harness' / 'codex' / 'codex_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guard_files() -> tuple:
    """codex_guard.GUARD_FILES from the adapter's own text (never a copied list)."""
    return adapter().GUARD_FILES


def codex_world(tmp_path, claude_record=True, home_name='home', **keys):
    """A World with the repo's Codex install sources and a Codex list at tmp/codex.json; a Claude record unless not."""
    world = World(tmp_path, home_name=home_name)
    sources = [f'harness/antigravity/{name}' for name in AG_GUARD]
    sources += [f'harness/codex/{name}' for name in guard_files() if name not in AG_GUARD]
    sources += [own_root.LAUNCHER_SOURCE, 'harness/codex/run.py', 'harness/codex/hooks.json', 'harness/codex/AGENTS-head.md',
                'skills/sessions/skill/sessions_role.py']
    sources += [f'harness/codex/skills/{skill}/SKILL.md' for skill in codex.HARNESS_SKILLS]
    sources += [f'{codex.PRIVACY_SOURCE}/{name}' for name in codex.PRIVACY_FILES]
    sources += [f'{codex.PRIVACY_SOURCE}/{codex.CHAT_FILE}', f'{codex.FOLD_SOURCE}/{codex.FOLD_FILE}']
    sources += [codex_rules.SOURCE, f'{on_demand.SOURCE}/testing.md']
    for source in sources:
        world.sinter_file(source, (ROOT / source).read_bytes())
    shutil.copytree(ROOT / 'skills' / 'knowledge' / 'skill', world.sinter / 'skills' / 'knowledge' / 'skill',
                    ignore=shutil.ignore_patterns(*config.IGNORED_DIRS, '*.pyc'))
    if claude_record:
        world.live_file('sinter/installed.json', json.dumps({'machine': 'home'}))
        for script in ('knowledge/knowledge.py', 'sessions/sessions.py'):  # what Codex's texts run there
            world.live_file(f'skills/{script}', '')
    listed = {'harness': 'codex', 'skills': ['knowledge'], 'rules': ['one'], **keys}
    (tmp_path / 'codex.json').write_text(json.dumps(listed), encoding='utf-8')
    return world


def install(world, *more):
    return world.run('install', '--harness', 'codex', '--machine-file', str(world.sinter.parent / 'codex.json'), *more,
                     now=NOW)


def context(world):
    return config.load(world.sinter, world.env, 'local', machine_file=world.sinter.parent / 'codex.json',
                       harness=config.HarnessChoice(config.CODEX, True))


def snapshot(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob('*'))}


def agents_md(world) -> str:
    return config.desired(context(world))[codex.AGENTS].data.decode('utf-8')


def home_posix(world) -> str:
    return world.home.as_posix()


def test_plan_writes_nothing(tmp_path):
    world = codex_world(tmp_path)
    before = snapshot(tmp_path)
    code, out = install(world)
    assert code == 0, out
    assert snapshot(tmp_path) == before


def test_apply_writes_exact_ids(tmp_path):
    world = codex_world(tmp_path)
    code, out = install(world, '--apply')
    assert code == 0, out
    written = {path.relative_to(world.home).as_posix() for path in world.home.rglob('*') if path.is_file()
               and not path.relative_to(world.home).as_posix().startswith(('.claude/', '.codex/sinter/backup/'))}
    knowledge = {f'.agents/skills/knowledge/{path.relative_to(ROOT / "skills/knowledge/skill").as_posix()}'
                 for path in (ROOT / 'skills' / 'knowledge' / 'skill').glob('*.md')}  # texts only
    harness_skills = {f'.agents/skills/{skill}/SKILL.md' for skill in codex.HARNESS_SKILLS}
    assert written == {*knowledge, *harness_skills, '.codex/hooks.json', '.codex/AGENTS.md',
                       *(f'.codex/sinter/guard/{name}' for name in (*codex.BESIDE_FILES, *guard_files())),
                       '.codex/sinter/installed.json', '.codex/sinter/machine.json', codex.LAUNCHED_ID, codex.RUN_ID,
                       '.agents/sinter/installed.json', own_root.LAUNCHER, own_root.RECORD}, out
    record = planning.load_record(world.home / '.codex')
    assert record.harness == 'codex' and record.files
    assert all(codex.inside_prefixes(world.home, item_id) for item_id in record.files)
    assert not any(item_id.startswith('.agents/') for item_id in record.files)  # D10: the shared record holds those
    shared = shared_skills.load(world.home)
    assert shared.tools == {'codex': sorted(['knowledge', *codex.HARNESS_SKILLS])}
    assert set(shared.files) == {*knowledge, *harness_skills}


def test_write_order(tmp_path):
    ids = list(config.desired(context(codex_world(tmp_path))))
    at = {item_id: index for index, item_id in enumerate(ids)}
    guard = codex.GUARD_DIR
    for part in ('guard_windows.py', 'guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py',
                 'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py'):
        assert at[guard + part] < at[guard + 'guard.py']
    assert at[guard + 'guard.py'] < at[guard + 'guard_codex.py'] < at[guard + codex.LAUNCHER] \
        < at[guard + 'codex_guard.py'] < at[codex.LAUNCHED_ID] < at[codex.HOOKS]
    assert ids[-1] == codex.AGENTS
    for skill in ('knowledge', *codex.HARNESS_SKILLS):
        own = [item_id for item_id in ids if item_id.startswith(f'.agents/skills/{skill}/')]
        assert own[-1] == f'.agents/skills/{skill}/SKILL.md'


def test_hooks_command(tmp_path):
    world = codex_world(tmp_path)
    hooks = json.loads(config.desired(context(world))[codex.HOOKS].data)['hooks']
    assert tuple(hooks) == codex.EVENTS
    for event, timeout in (('PreToolUse', 30), ('SessionStart', 10)):
        entries = hooks[event]
        assert len(entries) == 1 and 'matcher' not in entries[0]
        hook = entries[0]['hooks'][0]
        assert hook['command'] == f'{INTERPRETER} -I {home_posix(world)}/.codex/sinter/guard/codex_hook.py'
        assert hook['timeout'] == timeout


def test_spaced_path_refused_win32(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: 'C:/Program Files/Py/python.exe')
    monkeypatch.setattr(codex, '_platform', lambda: 'win32')
    before = snapshot(world.home)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        refusals = [line for line in out.splitlines() if line.startswith('The Codex hook command ')]
        assert code == 1 and len(refusals) == 1 and refusals[0].endswith('Nothing was written.'), out
    assert snapshot(world.home) == before


def test_store_stub_refused(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    stub = tmp_path / 'AppData' / 'Local' / 'Microsoft' / 'WindowsApps' / 'python.exe'
    monkeypatch.setattr(codex, 'find_interpreter', lambda command: REAL_FIND_INTERPRETER(command, which=lambda name: str(stub)))
    before = snapshot(world.home)
    code, out = install(world, '--apply')
    assert code == 1 and 'not the WindowsApps alias' in out and 'Nothing was written.' in out, out
    assert snapshot(world.home) == before


@pytest.mark.parametrize('item_id, inside', [*((item_id, False) for item_id in OUTSIDE_IDS),
                                             ('.codex/hooks.json', True), ('.agents/skills/knowledge/SKILL.md', True),
                                             ('.agents/sinter/installed.json', True),
                                             ('.agents/sinter/run.py', True), ('.agents/sinter/root.json', True),
                                             ('.agents/sinter/other.json', False),
                                             ('.sinter/sinter/installed.json', True),
                                             ('.sinter/skills/knowledge/knowledge.py', True),
                                             ('.sinter/sinter/private-names.txt', False), ('.sinter/x', False)])
def test_inside_prefixes(tmp_path, item_id, inside):
    assert codex.inside_prefixes(tmp_path / 'home', item_id) is inside


@pytest.mark.parametrize('item_id', ['', '.claude/settings.json'])  # each other id: test_inside_prefixes
def test_record_id_outside_prefixes_refused(tmp_path, item_id):
    world = codex_world(tmp_path)
    world.live_file('settings.json', '{}')
    record = world.home / '.codex' / 'sinter' / 'installed.json'
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'machine': 'local', 'harness': 'codex', 'files': {item_id: '0' * 64}}),
                      encoding='utf-8')
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and "names a path outside Sinter's Codex folders" in out and f': {item_id}. ' in out, out
    assert snapshot(tmp_path) == before


def test_a_file_of_the_install_itself_outside_prefixes_refused(tmp_path, monkeypatch):
    world, wanted = codex_world(tmp_path), codex.desired
    monkeypatch.setattr(codex, 'desired', lambda ctx: {**wanted(ctx), '.ssh/x': config.Want(b'x', 'x')})
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and "The install names a path outside Sinter's Codex folders" in out and ': .ssh/x. ' in out, out
    assert snapshot(tmp_path) == before


def make_link(target: Path, path: Path):
    """A folder link: a symbolic link, else (Windows without the symlink privilege) a junction, else skip."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, path, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('no symbolic links here')
        made = subprocess.run(['cmd', '/c', 'mklink', '/J', str(path), str(target)], capture_output=True)
        if made.returncode != 0:
            pytest.skip('no junctions here')


def test_a_folder_that_becomes_a_link_while_the_plan_is_made_refuses(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    assert install(world, '--apply')[0] == 0
    guard, away, judged = world.home / '.codex' / 'sinter' / 'guard', tmp_path / 'away', planning._judge

    def swapped(*args):
        if not away.exists():
            guard.rename(away)
            make_link(away, guard)
        return judged(*args)
    monkeypatch.setattr(planning, '_judge', swapped)
    code, out = install(world, '--apply')
    assert code == 1 and "The install record names a path outside Sinter's Codex folders" in out, out


@pytest.mark.parametrize('where', ['.agents/skills', '.agents', '.codex/sinter', '.agents/sinter'])
def test_link_under_codex_folders_refused(tmp_path, where):
    world = codex_world(tmp_path)
    target = tmp_path / 'elsewhere'
    (target / 'keep.txt').parent.mkdir(parents=True)
    (target / 'keep.txt').write_text('mine', encoding='utf-8')
    make_link(target, world.home / where)
    before = snapshot(target)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and 'is a symbolic link or junction' in out, out
    assert snapshot(target) == before


def test_no_retire_no_settings(tmp_path):
    world = codex_world(tmp_path)
    world.shared({'env': {'X': '1'}, 'sinter:retire': {'files': ['{claude}/hooks/compact-handoff.ps1'],
                                                       'hooks': [], 'settings': ['env.Y']}})
    (world.home / 'hooks').mkdir()
    (world.home / 'hooks' / 'compact-handoff.ps1').write_text('old', encoding='utf-8')
    items = planning.build(context(world), planning.Record())
    assert not [item for item in items if item.action == planning.RETIRE or item.id.startswith('settings:')]


def test_no_claude_own_rules_for_codex(tmp_path):
    world = codex_world(tmp_path)
    world.live_file('sinter/own.md', '# Mine\n\nMINE-CLAUDE-ONLY\n')
    assert rule_assembly.own_rules(context(world)) is None
    assert 'MINE-CLAUDE-ONLY' not in agents_md(world)


@pytest.mark.parametrize('keys', [{}, {'install': 'files'}])
def test_any_list_has_guard(tmp_path, keys):
    wants = config.desired(context(codex_world(tmp_path, **keys)))
    assert {codex.HOOKS, *(codex.GUARD_DIR + name for name in guard_files())} <= set(wants)


def test_third_party_key_refused(tmp_path):
    with pytest.raises(config.Refusal, match='"third_party"'):
        config.desired(context(codex_world(tmp_path, third_party=['humanizer'])))


def test_agents_md_head(tmp_path):
    world = codex_world(tmp_path)
    command = codex.run_command(context(world).values['python'], '$HOME').encode('utf-8')
    assert agents_md(world).encode('utf-8').startswith(HEAD.replace(codex_texts.RUN_PLACEHOLDER, command))


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f'codex_install_test_{name}', ROOT / 'harness' / 'antigravity' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_head_shared_tree_lines(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, 'guard_git_tree', _load('guard_git_tree'))
    monkeypatch.setitem(sys.modules, 'guard_git_refs', _load('guard_git_refs'))
    guard_git = _load('guard_git')
    (tmp_path / 'temp').mkdir()  # G2-G4 leave repos below the temp folder alone; tmp_path sits there
    monkeypatch.setattr(tempfile, 'tempdir', str(tmp_path / 'temp'))
    main = tmp_path / 'main'
    main.mkdir()
    env = {**os.environ, 'HOME': str(tmp_path / 'home'), 'USERPROFILE': str(tmp_path / 'home'), 'GIT_CONFIG_NOSYSTEM': '1'}
    subprocess.run(['git', 'init', '-q'], cwd=main, env=env, check=True, capture_output=True)
    assert guard_git.git_tree(str(main)) is not None
    for command in SHARED_VERBS:
        for windows in (False, True):
            argv = command.split()
            said = guard_git.push_refusal(argv, windows) or guard_git.git_rule(argv, windows, str(main))
            assert said, (command, windows)


def test_agents_md_line_once_after_scan(tmp_path):
    world = codex_world(tmp_path)
    text = agents_md(world)
    assert text.count('Before acting for a project role run') == 1
    assert 'python "$HOME/.codex/sinter/run.py" sessions/sessions.py role show' in text
    assert '.claude/skills' not in text


def test_leftover_claude_path_refused(tmp_path):
    world = codex_world(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\nSee <claude>/x here.\n')
    with pytest.raises(config.Refusal) as refused:
        config.desired(context(world))
    assert 'rules/one.md' in str(refused.value) and 'sessions_codex_text' in str(refused.value)


def test_skills_rewritten(tmp_path):
    world = codex_world(tmp_path)
    wants = config.desired(context(world))
    knowledge = wants['.agents/skills/knowledge/SKILL.md'].data.decode('utf-8')
    assert '${CLAUDE_SKILL_DIR}' not in knowledge and '.claude/skills' not in knowledge
    assert f'{home_posix(world)}/.agents/skills/knowledge/setup.md' in knowledge
    assert 'python "$HOME/.codex/sinter/run.py" knowledge/knowledge.py' in knowledge
    roles = wants[codex.ROLES_SKILL].data.decode('utf-8')
    assert 'python "$HOME/.codex/sinter/run.py" sessions/sessions.py role show' in roles
    assert '{sessions_command}' not in roles
    check = wants['.agents/skills/sinter-check/SKILL.md'].data.decode('utf-8')
    raw = (ROOT / 'harness' / 'codex' / 'skills' / 'sinter-check' / 'SKILL.md').read_text(encoding='utf-8')
    probes = [span for span in re.findall(r'`([^`]+)`', raw) if 'sinter-sandbox' in span or 'sinter-guard' in span]
    home = home_posix(world) + '/'
    assert len(probes) >= 3 and all(f'`{span.replace("~/", home)}`' in check for span in probes)  # install's rewrite


def descriptions(text: str) -> int:
    return sum(len(line.split(':', 1)[1].strip()) for line in text.splitlines() if line.startswith('description:'))


def test_skill_descriptions_under_cap():
    texts = [(ROOT / 'harness' / 'codex' / 'skills' / skill / 'SKILL.md').read_text(encoding='utf-8')
             for skill in codex.HARNESS_SKILLS]
    for name in ('windows', 'example'):
        listed = json.loads((ROOT / 'harness' / 'codex' / f'machine-{name}.json').read_text(encoding='utf-8'))
        texts += [(ROOT / 'skills' / skill / 'skill' / 'SKILL.md').read_text(encoding='utf-8')
                  for skill in listed['skills']]
    assert all(descriptions(text) <= 200 for text in texts[:len(codex.HARNESS_SKILLS)])
    assert sum(descriptions(text) for text in dict.fromkeys(texts)) < DESCRIPTIONS_CAP_CHARS


@pytest.mark.parametrize('name, system, python', [('windows', 'windows', 'python'), ('example', 'macos', 'python3'),
                                                  ('linux', 'linux', 'python3'), ('macos', 'macos', 'python3')])
def test_shipped_lists(name, system, python):
    listed = json.loads((ROOT / 'harness' / 'codex' / f'machine-{name}.json').read_text(encoding='utf-8'))
    ag_name = 'windows' if name == 'windows' else 'example'
    ag = json.loads((ROOT / 'harness' / 'antigravity' / f'machine-{ag_name}.json').read_text(encoding='utf-8'))
    assert 'testing' not in listed['rules']  # on demand (codex_rules), never in AGENTS.md whole
    assert sorted(listed['rules']) == sorted(rule for rule in ag['rules'] if rule != 'testing')  # order: owner-only first
    assert (listed['harness'], listed['system'], listed['python'], listed['skills']) == ('codex', system, python,
                                                                                         ['knowledge', 'catch-up', 'testing'])
    assert 'third_party' not in listed


def test_rules_over_limit_refused(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\n' + 'Text. ' * 30 + '\n')
    monkeypatch.setattr(codex, 'CODEX_RULES_LIMIT_BYTES', 100)
    with pytest.raises(config.Refusal) as refused:
        config.desired(context(world))
    text = str(refused.value)
    assert 'CODEX_RULES_LIMIT_BYTES' in text and 'sinterlib/codex.py' in text and codex.CODEX_RULE_DROP_ORDER[0] in text


def test_real_lists_fit(tmp_path):
    env = {'USERPROFILE': str(tmp_path / 'home'), 'HOME': str(tmp_path / 'home')}
    ctx = config.load(ROOT, env, 'local', machine_file=ROOT / 'harness' / 'codex' / 'machine-windows.json',
                      harness=config.HarnessChoice(config.CODEX, True))
    assert len(codex.rules_text(ctx)) <= codex.CODEX_RULES_LIMIT_BYTES


@pytest.mark.parametrize('name', ('windows', 'example'))
def test_owner_only_heading_comes_first(tmp_path, name):
    env = {'USERPROFILE': str(tmp_path / 'home'), 'HOME': str(tmp_path / 'home')}
    ctx = config.load(ROOT, env, 'local', machine_file=ROOT / 'harness' / 'codex' / f'machine-{name}.json',
                      harness=config.HarnessChoice(config.CODEX, True))
    text = codex.rules_text(ctx).decode('utf-8')
    owner = text.index('## Owner-only list and stop')
    others = [m.start() for m in re.finditer(r'^# ', text, re.M)]
    assert owner < min(others[1:]) and others[0] < owner


def test_busy_answers_state_unwritable(tmp_path):
    """L1: Codex's sandbox cannot write the Claude config folder; `busy` there must still answer (a plain file stands
    in for the folder, so nothing under it is writable)."""
    blocked = tmp_path / 'claude-config-is-a-file'
    blocked.write_text('', encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if not key.startswith(('CLAUDE', 'CODEX', 'SINTER'))}
    env.update({name: str(tmp_path / 'home') for name in ROOT_VARIABLES}, CLAUDE_CONFIG_DIR=str(blocked))
    done = subprocess.run([sys.executable, str(ROOT / 'skills' / 'sessions' / 'skill' / 'sessions.py'), 'busy'],
                          env=env, cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert done.returncode in (0, 75), (done.returncode, done.stdout, done.stderr)
    assert 'Traceback' not in done.stdout + done.stderr, done.stderr


def test_publish_scan_clean(tmp_path):
    """Files under harness/codex/ publish: publish's own scanner (keys, the private names list) finds nothing in any;
    no job id in any of them, the guard scripts included (T5-1)."""
    from sinterlib import pack, publish_checks
    scanner = publish_checks._scanner()
    lists = publish_checks._lists(pack._names(ROOT), [], scanner)
    job_id = re.compile(r'\bj\d{2,4}\b')
    found = []
    for path in sorted((ROOT / 'harness' / 'codex').rglob('*')):
        if not path.is_file() or config.ignored(path.relative_to(ROOT)):
            continue
        data = path.read_bytes()
        rel = path.relative_to(ROOT).as_posix()
        found += [f'{rel}:{line} {kind}' for line, kind in publish_checks._text_findings(scanner, data, lists)]
        found += [f'{rel}:{number} job id' for number, line in enumerate(data.decode('utf-8').splitlines(), 1)
                  if job_id.search(line)]
    assert not found


def test_apply_runs_no_migrate_step(tmp_path, monkeypatch):
    """migrate never covers Codex (T1): its verify and clean steps never run from a Codex apply's check."""
    from sinterlib import migrate_install

    def refuse(*args, **options):
        raise AssertionError('a migrate step ran for Codex')

    world = codex_world(tmp_path)
    monkeypatch.setattr(migrate_install, 'pending_stamp', refuse)
    monkeypatch.setattr(migrate_install, 'migrate_clean', refuse)
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out


# T6: the Codex install branch (codex_install.run), its refusals, the own.md move, the plan's own lines.
MINE = b'# Mine\n\nMy own Codex text.\n'
PRESENT_STATE_WORDS = ('Guard: on', 'Guard: active', 'guarded', 'is protected')


def checks():
    from sinterlib import codex_checks  # here: T6's module; the rest of the file runs without it
    return codex_checks


def live(world, rel: str) -> Path:
    return world.home / rel


def plant(world, rel: str, data: bytes) -> Path:
    path = live(world, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def desired_command(world) -> str:
    return codex.desired_command(context(world))


def test_codex_home_elsewhere_refused(tmp_path):
    world = codex_world(tmp_path)
    world.env['CODEX_HOME'] = str(tmp_path / 'other')
    code, out = install(world, '--apply')
    assert code == 1 and 'CODEX_HOME' in out and out.rstrip().endswith('Nothing was written.'), out
    assert not live(world, '.codex').exists()
    world.env['CODEX_HOME'] = str(world.home / '.codex')
    code, out = install(world)
    assert code == 0, out


def test_foreign_hooks_json_refused(tmp_path):
    world = codex_world(tmp_path)
    plant(world, '.codex/hooks.json', b'{}\n')
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and f'{home_posix(world)}/.codex/hooks.json' in out and 'move it aside' in out, out
    assert snapshot(tmp_path) == before


TRUSTED = ('[hooks.state]\n\n[hooks.state."/home/x/.codex/hooks.json:stop:0:0"]\ntrusted_hash = "sha256:e8"\n'
           "[hooks.state.'C:\\Users\\x\\.codex\\hooks.json:pre_tool_use:0:0']\nenabled = false\n")  # Codex writes it


@pytest.mark.parametrize('has_tomllib', [True, False])
@pytest.mark.parametrize('text, declares', [('[hooks]\n', True), ('hooks = {pre = 1}\n', True),
                                            ('[profiles.x.hooks]\n', True), ('[[hooks.PreToolUse]]\n', True),
                                            (TRUSTED, False), (TRUSTED + '[[hooks.Stop]]\n', True),
                                            (TRUSTED + '[profiles.x.hooks.state]\n', True),
                                            ('[hooks.state]\n[hooks.statement]\n', True),
                                            (TRUSTED + "[['hooks'.Stop]]\n", True),
                                            ("a = [{'hooks'=[1]}]\n" + TRUSTED, True),
                                            ('hooks.Stop = [1]\n', True),
                                            ('model = "x"\n', False)])
def test_config_toml_hooks_refused(text, declares, has_tomllib):
    assert checks().config_declares_hooks(text, has_tomllib) is declares


def test_config_toml_invalid_refused(tmp_path):
    assert checks().config_declares_hooks('[hooks\n', True) is True
    world = codex_world(tmp_path)
    plant(world, '.codex/config.toml', b'model = "x"\n[hooks]\n')
    code, out = install(world, '--apply')
    assert code == 1 and 'config.toml' in out and 'Nothing was written.' in out, out
    assert not live(world, '.agents').exists()


def test_foreign_skill_folder_refused(tmp_path):
    world = codex_world(tmp_path)
    plant(world, '.agents/skills/knowledge/SKILL.md', b'mine\n')
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and f'{home_posix(world)}/.agents/skills/knowledge' in out, out
    assert snapshot(tmp_path) == before and not live(world, '.codex/sinter/backup').exists()


def test_existing_agents_md_moves_to_own(tmp_path):
    world = codex_world(tmp_path)
    plant(world, '.codex/AGENTS.md', MINE)
    code, out = install(world)
    home = home_posix(world)
    assert code == 0 and f'{home}/.codex/AGENTS.md -> {home}/.codex/sinter/own.md' in out, out
    assert f'{home}/.codex/sinter/backup/' in out and re.search(r'^ +replace +\.codex/AGENTS\.md', out, re.M), out
    for _ in range(2):  # the second run: AGENTS.md recorded, own.md added once still
        code, out = install(world, '--apply')
        assert code == 0 and out.rstrip().endswith('Check: pass'), out
        agents = live(world, '.codex/AGENTS.md').read_bytes()
        assert agents.endswith(MINE) and agents.count(MINE) == 1
    assert live(world, codex.OWN_FILE).read_bytes() == MINE
    kept = list(live(world, '.codex/sinter/backup').glob('*/.codex/AGENTS.md'))
    assert [path.read_bytes() for path in kept] == [MINE]


def test_plan_says_guard_off(tmp_path):
    """An installed guard file missing or not compiling -> one plan line naming each; none before install or after."""
    world = codex_world(tmp_path)
    off_start = codex.GUARD_OFF.split('{')[0]
    code, out = install(world)
    assert code == 0 and off_start not in out, out
    code, out = install(world, '--apply')
    assert code == 0 and off_start not in out, out
    live(world, codex.GUARD_DIR + 'guard_codex.py').unlink()
    live(world, codex.GUARD_DIR + 'guard_git.py').write_text('def (\n', encoding='utf-8')
    code, out = install(world)
    lines = [line for line in out.splitlines() if line.startswith(off_start)]
    assert len(lines) == 1 and 'guard_codex.py' in lines[0] and 'guard_git.py' in lines[0], out


def test_guard_off_record_shown_then_cleared(tmp_path):
    """The hook's record of a command run unjudged: the plan says since when, --apply clears it, uninstall takes it."""
    world = codex_world(tmp_path)
    installed(world)
    record = json.dumps({'at': AT, 'reason': 'error judging the command'}).encode('utf-8')
    plant(world, codex.GUARD_OFF_ID, record)
    code, out = install(world)
    assert code == 0 and codex.GUARD_OFF_SINCE.format(at=AT, reason='error judging the command') in out, out
    code, out = install(world, '--apply')
    assert code == 0 and not (world.home / codex.GUARD_OFF_ID).exists(), out
    assert codex.GUARD_OFF_SINCE.split('{')[0] not in out and out.rstrip().endswith('Check: pass'), out
    plant(world, codex.GUARD_OFF_ID, record[:-9])
    code, out = install(world)
    assert code == 0 and codex.GUARD_OFF_UNREAD.split('{')[0] in out, out  # damaged: still said, its reason gone
    plant(world, codex.GUARD_OFF_ID, record)
    code, out = world.run('uninstall', '--harness', 'codex', '--apply', now=NOW)
    assert code == 0 and not (world.home / '.codex' / 'sinter').exists(), out


def test_privacy_files_beside_launcher(tmp_path):
    """SessionStart's privacy chain: copied from the sessions skill before the guard, hashed in launched.json, one
    list with the launcher's; a missing one is no guard-off line."""
    spec = importlib.util.spec_from_file_location('codex_hook_privacy_names',
                                                  ROOT / 'harness' / 'codex' / 'codex_hook.py')
    hook = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hook)
    assert codex.PRIVACY_FILES == hook.PRIVACY_FILES and codex.BESIDE_FILES == hook.BESIDE_FILES
    assert not set(codex.PRIVACY_FILES) & set(guard_files())
    world = codex_world(tmp_path)
    wants = config.desired(context(world))
    ids = list(wants)
    privacy = [codex.GUARD_DIR + name for name in codex.PRIVACY_FILES]
    assert [item_id for item_id in ids if item_id in privacy] == privacy  # dependency order
    assert max(ids.index(item_id) for item_id in privacy) < min(ids.index(codex.GUARD_DIR + name)
                                                                  for name in guard_files())
    for name in codex.PRIVACY_FILES:
        assert wants[codex.GUARD_DIR + name].data == (ROOT / 'skills' / 'sessions' / 'skill' / name).read_bytes()
    hashes = json.loads(wants[codex.LAUNCHED_ID].data)['hashes']
    assert set(codex.BESIDE_FILES) | set(guard_files()) == set(hashes)
    installed(world)
    live(world, codex.GUARD_DIR + 'outside_hook_privacy.py').unlink()
    code, out = install(world)
    assert code == 0 and codex.GUARD_OFF.split('{')[0] not in out, out


def installed(world) -> None:
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out


def test_launched_record_rewritten_only_on_change(tmp_path):
    """Review focus 1: a second install with the same files leaves launched.json as it was (plan SAME, no write)."""
    world = codex_world(tmp_path)
    installed(world)
    path = world.home / codex.LAUNCHED_ID
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    items = planning.build(context(world), planning.load_record(world.home / '.codex'))
    assert next(item for item in items if item.id == codex.LAUNCHED_ID).action == planning.SAME
    installed(world)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_foreign_agents_md_plus_edited_skill_writes_nothing(tmp_path):
    world = codex_world(tmp_path)
    installed(world)
    skill = live(world, '.agents/skills/knowledge/SKILL.md')
    skill.write_bytes(skill.read_bytes() + b'edited\n')
    plant(world, codex.AGENTS, MINE)
    record_file = live(world, '.codex/sinter/installed.json')
    record = json.loads(record_file.read_text(encoding='utf-8'))
    del record['files'][codex.AGENTS]
    record_file.write_text(json.dumps(record), encoding='utf-8')
    before = snapshot(world.home)
    code, out = install(world, '--apply')
    assert code == 1 and '.agents/skills/knowledge/SKILL.md' in out, out
    assert snapshot(world.home) == before and not live(world, codex.OWN_FILE).exists()


def test_recorded_agents_md_edited_blocks(tmp_path):
    world = codex_world(tmp_path)
    installed(world)
    agents = live(world, codex.AGENTS)
    agents.write_bytes(agents.read_bytes() + b'my edit\n')
    route = 'put your text in ~/.codex/sinter/own.md, then pass --discard .codex/AGENTS.md'
    code, out = install(world)
    assert code == 0 and route in out, out
    before = snapshot(world.home)
    code, out = install(world, '--apply')
    assert code == 1 and 'Edited on this machine' in out and route in out, out
    assert snapshot(world.home) == before and not live(world, codex.OWN_FILE).exists()


def test_own_md_present_refused(tmp_path):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, MINE)
    plant(world, codex.OWN_FILE, b'x')
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and f'{home_posix(world)}/{codex.OWN_FILE}' in out and 'Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


def test_own_md_that_cannot_be_read_refuses(tmp_path, monkeypatch):
    """Fault caught: AGENTS.md rewritten without the person's own rules while another program held own.md."""
    world = codex_world(tmp_path)
    plant(world, codex.OWN_FILE, MINE)
    installed(world)
    before = snapshot(tmp_path)
    with held(monkeypatch, live(world, codex.OWN_FILE)):
        code, out = install(world, '--apply')
    assert code == 1 and f'{home_posix(world)}/{codex.OWN_FILE} is there but cannot be read' in out, out
    assert snapshot(tmp_path) == before and live(world, codex.AGENTS).read_bytes().endswith(MINE)


def test_a_sandbox_verdict_outlives_a_proof_that_cannot_be_read(tmp_path, monkeypatch):
    """Fault caught: "did NOT hold" overwritten by "did not run", its probe files deleted."""
    world = codex_world(tmp_path)
    tried = '2026-12-24T10:00:00+00:00'
    kept = json.dumps({'cli': {'tried': tried, 'held': False}}).encode('utf-8')
    verdicts = plant(world, codex.VERDICTS_ID, kept)
    proof = plant(world, codex.PROOF_ID, json.dumps({'surfaces': {}, 'sandbox': {'cli': {
        'tried': tried, 'cwd': str(tmp_path)}}}).encode('utf-8'))
    probe = plant(world, codex.PROBE_HOME_FILE, b'x')
    with held(monkeypatch, proof):
        said = codex_install.remove_probe_files(world.home)
    assert said == ['Probe files kept: the sandbox result could not be saved (Permission denied).']
    proof.write_text('{"sandbox": {', encoding='utf-8')
    assert 'is damaged' in codex_install.remove_probe_files(world.home)[0]
    assert verdicts.read_bytes() == kept and probe.exists()


def test_rerun_after_interrupted_own_move(tmp_path):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, MINE)
    plant(world, codex.OWN_FILE, MINE)  # an earlier apply wrote own.md, then stopped before AGENTS.md
    installed(world)
    agents = live(world, codex.AGENTS).read_bytes()
    assert agents.endswith(MINE) and agents.count(MINE) == 1
    assert live(world, codex.OWN_FILE).read_bytes() == MINE


def test_moved_text_over_limit_refused(tmp_path):
    world = codex_world(tmp_path)
    plant(world, codex.AGENTS, b'x' * codex.CODEX_RULES_LIMIT_BYTES)
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and 'CODEX_RULES_LIMIT_BYTES' in out and 'Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


def fake_agy(folder: Path) -> None:
    folder.mkdir()
    if sys.platform == 'win32':
        (folder / 'agy.cmd').write_text('@exit /b 1\r\n', encoding='ascii')
    else:
        (folder / 'agy').write_text('#!/bin/sh\nexit 1\n', encoding='ascii')
        (folder / 'agy').chmod(0o755)


def test_ag_steps_never_run_for_codex(tmp_path, monkeypatch):
    from sinterlib import extensions, migrate_install, packs, pi_session
    from sinterlib import status as statusing

    def reached(*args, **options):
        raise AssertionError('a Claude or Antigravity step ran for Codex')

    fake_agy(tmp_path / 'bin')
    monkeypatch.setenv('PATH', str(tmp_path / 'bin') + os.pathsep + os.environ.get('PATH', ''))
    monkeypatch.setattr(antigravity, 'validate', REAL_VALIDATE)
    for module, name in ((antigravity, 'approval_lines'), (antigravity, 'claude_copy_lines'),
                         (antigravity, 'plugin_hook_lines'), (pi_session, 'install_lines'), (extensions, 'plan'),
                         (extensions, 'apply'), (packs, 'reminder'), (migrate_install, 'check_lines'),
                         (statusing, 'check_lines')):
        monkeypatch.setattr(module, name, reached)
    world = codex_world(tmp_path)
    plant(world, 'hooks/x.ps1', b'x\n')
    plant(world, 'agents/x.md', b'x\n')
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 0, out
        for word in ('agy', 'plugin validate', 'Antigravity', 'rollback', 'Editor extensions'):
            assert word not in out, (word, out)
        assert not re.search(r'^\s*note\b', out, re.I | re.M), out
    assert out.rstrip().endswith('Check: pass'), out


def test_no_settings_in_codex_backup(tmp_path):
    world = codex_world(tmp_path)
    plant(world, 'settings.json', b'{}\n')
    plant(world, codex.AGENTS, MINE)  # a replaced file: the backup holds something
    installed(world)
    backup = live(world, '.codex/sinter/backup')
    assert list(backup.rglob('*.md')) and not list(backup.rglob('settings.json'))


def test_check_fail_names_uninstall(tmp_path):
    world = codex_world(tmp_path)
    installed(world)
    record = planning.load_record(world.home / '.codex')
    record.files.update(shared_skills.tool_files(shared_skills.load(world.home), config.CODEX))  # as install's check
    assert codex.check_lines(world.home, record, desired_command(world)) == ['Check: pass']
    live(world, codex.ROLES_SKILL).unlink()
    lines = codex.check_lines(world.home, record, desired_command(world))
    assert lines[-1] == 'Check: FAIL' and codex.ROLES_SKILL in '\n'.join(lines), lines
    assert 'Undo: python sinter.py uninstall --harness codex (plan), then --apply.' in lines
    assert 'rollback' not in '\n'.join(lines)


def test_check_fail_interpreter_missing(tmp_path, monkeypatch):
    world = codex_world(tmp_path)
    installed(world)
    record = planning.load_record(world.home / '.codex')
    missing = (tmp_path / 'gone' / 'python.exe').as_posix()
    command = codex.hook_command(missing, f'{home_posix(world)}/{codex.HOOK_SCRIPT}', isolated=True)
    codex_hooks = json.loads((world.home / codex.HOOKS).read_text(encoding='utf-8'))
    (world.home / codex.HOOKS).write_text(json.dumps(codex_hooks).replace(desired_command(world), command), 'utf-8')
    record.files[codex.HOOKS] = planning.sha((world.home / codex.HOOKS).read_bytes())
    monkeypatch.setattr(codex, 'interpreter_present', REAL_INTERPRETER_PRESENT)
    lines = codex.check_lines(world.home, record, command)
    assert f'under Stop, not {codex.quiet_command(command)}.' in '\n'.join(lines), lines  # only the guard's was swapped
    assert lines[-1] == 'Check: FAIL' and f'hook cannot start: {missing} missing' in '\n'.join(lines), lines


def test_cap_read_from_config(tmp_path):
    world = codex_world(tmp_path)
    assert codex.doc_cap(world.home) == codex.DOC_CAP_DEFAULT_BYTES
    plant(world, '.codex/config.toml', b'project_doc_max_bytes = 1000\n')
    assert codex.doc_cap(world.home) == 1000
    code, out = install(world)
    assert code == 0 and re.search(r"Codex reads ~/\.codex/AGENTS\.md before every project's AGENTS\.md: [\d,]+ of "
                                   r'1,000 bytes used \(cap = project_doc_max_bytes\)', out), out


def test_overflow_warning(tmp_path):
    project = tmp_path / 'project'
    (project / '.git').mkdir(parents=True)
    (project / 'AGENTS.md').write_bytes(b'x' * 900)
    (project / 'sub').mkdir()
    (project / 'sub' / 'AGENTS.md').write_bytes(b'y' * 50)
    lines = codex.budget_lines(200, 1000, project / 'sub')
    assert lines[0] == ("Codex reads ~/.codex/AGENTS.md before every project's AGENTS.md: 200 of 1,000 bytes used "
                        '(cap = project_doc_max_bytes)')
    assert len(lines) == 2 and '150 bytes' in lines[1] and "the project's text is cut" in lines[1], lines
    assert len(codex.budget_lines(200, 1200, project / 'sub')) == 1
    small = tmp_path / 'small'
    small.mkdir()
    (small / 'AGENTS.md').write_bytes(b'z' * 10)
    assert len(codex.budget_lines(200, 1000, small)) == 1


def test_trust_line_in_plan(tmp_path):
    world = codex_world(tmp_path)
    code, out = install(world)
    command = desired_command(world)
    assert command == json.loads(config.desired(context(world))[codex.HOOKS].data)['hooks']['PreToolUse'][0][
        'hooks'][0]['command']
    assert code == 0 and codex.trust_line(command) in out, out
    line = next(line for line in out.splitlines() if line == codex.trust_line(command))
    for event in codex.EVENTS:  # every registered event and what it does
        assert f'{event} ({codex.EVENT_ROLES[event]})' in line and command in line, line


AT = '2026-12-16T12:00:00.123456+00:00'
SURFACE = 'codex_cli_rs'


def proven_home(tmp_path) -> tuple:
    """A home whose guard, hooks.json and proof all match: (home, desired command, guard bytes, interpreter)."""
    home = tmp_path / 'home'
    folder = home / '.codex' / 'sinter' / 'guard'
    folder.mkdir(parents=True)
    interpreter = tmp_path / 'python.exe'
    interpreter.write_bytes(b'')
    guard = {name: f'# {name}\n'.encode('utf-8') for name in guard_files()}
    for name, data in guard.items():
        (folder / name).write_bytes(data)
    command = codex.hook_command(interpreter.as_posix(), (folder / codex.LAUNCHER).as_posix(), isolated=True)
    hooks(home, command)
    prove(home, command, os.path.realpath(interpreter), guard)
    return home, command, guard, interpreter


def hooks(home: Path, command: str) -> None:
    (home / '.codex' / 'hooks.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command', 'command': command, 'timeout': 5}]}]}}), 'utf-8')


def prove(home: Path, command: str, interpreter: str, guard: dict, surface: str = SURFACE, sandbox=None) -> Path:
    """guard-proven.json as the hook writes it: surfaces.<surface> (and sandbox, when given)."""
    import hashlib
    module = adapter()
    path = home.joinpath(*module.STATE, module.PROOF_FILE)
    assert path == home / codex.PROOF_ID  # the reader's path is the adapter's (one place each, pinned here)
    entry = {'at': AT, 'command': command, 'interpreter': interpreter, 'hashes': {
        name: hashlib.sha256(data).hexdigest() for name, data in guard.items()}}
    path.write_text(json.dumps({'surfaces': {surface: entry}, 'sandbox': sandbox or {}}), encoding='utf-8')
    return path


@pytest.mark.parametrize('case, reason', [
    ('valid', None), ('no_file', 'no proof yet'), ('hooks_not_desired', 'hooks.json command changed'),
    ('proof_not_live', 'hooks.json command changed'), ('interpreter_gone', 'interpreter changed or gone'),
    ('proof_interpreter_differs', 'interpreter changed or gone'),
    ('guard_byte_changed', 'changed: guard.py'),
    ('desired_guard_differs', 'changed: guard_codex.py'), ('mtime_only', 'changed: guard.py'),
    ('old_single_proof', 'old')])
def test_proof_lines(tmp_path, case, reason):
    home, command, guard, interpreter = proven_home(tmp_path)
    folder = home / '.codex' / 'sinter' / 'guard'
    if case == 'no_file':
        (home / '.codex' / 'sinter' / 'guard-proven.json').unlink()
    elif case == 'hooks_not_desired':
        hooks(home, command + ' x')
        prove(home, command + ' x', os.path.realpath(interpreter), guard)
    elif case == 'proof_not_live':
        prove(home, command + ' x', os.path.realpath(interpreter), guard)
    elif case == 'interpreter_gone':
        interpreter.unlink()
    elif case == 'proof_interpreter_differs':
        prove(home, command, os.path.realpath(tmp_path / 'other.exe'), guard)
    elif case == 'guard_byte_changed':
        (folder / 'guard.py').write_bytes(b'# guard.py!\n')
    elif case == 'desired_guard_differs':
        guard = {**guard, 'guard_codex.py': b'# next version\n'}
    elif case == 'mtime_only':
        (folder / 'guard.py').write_bytes(b'# guard.pY\n')
        proof = home / '.codex' / 'sinter' / 'guard-proven.json'
        os.utime(proof, (proof.stat().st_mtime + 100, proof.stat().st_mtime + 100))
    elif case == 'old_single_proof':  # the G1-era file: one proof, no surface
        proof = home / codex.PROOF_ID
        proof.write_text(json.dumps(json.loads(proof.read_text(encoding='utf-8'))['surfaces'][SURFACE]), 'utf-8')
    lines = codex.proof_lines(home, command, guard)
    if reason is None:
        assert lines[0] == f'Guard on {SURFACE}: proven {AT}'
    elif reason == 'old' or case == 'no_file':
        assert lines == [codex.NO_SURFACE, codex.SANDBOX_NONE]
        assert 'not proven: run $sinter-check' in lines[0]
    elif reason.startswith('changed: '):
        assert lines[0] == codex.CHANGED_SINCE.format(surface=SURFACE, name=reason[len('changed: '):])
        assert 'run $sinter-check again' in lines[0]
    else:
        assert lines[0] == codex.NOT_PROVEN.format(surface=SURFACE, reason=reason)


def test_unnamed_surface_is_never_proven(tmp_path):
    home, command, guard, _ = proven_home(tmp_path)
    proof = home / codex.PROOF_ID
    entry = json.loads(proof.read_text(encoding='utf-8'))['surfaces'][SURFACE]
    proof.write_text(json.dumps({'surfaces': {codex.UNKNOWN_SURFACE: entry}}), encoding='utf-8')
    line = codex.proof_lines(home, command, guard)[0]
    assert line.startswith(f'Guard on {codex.UNKNOWN_SURFACE}: not proven'), line


def test_no_present_state_words(tmp_path):
    world = codex_world(tmp_path)
    outs = [install(world)[1], install(world, '--apply')[1]]
    for out in outs:
        assert codex.NO_SURFACE in out and codex.SANDBOX_NONE in out, out
        for word in PRESENT_STATE_WORDS:
            assert word not in out, (word, out)
    home, command, guard, _ = proven_home(tmp_path / 'proven')
    assert re.fullmatch(r'Guard on \S+: proven \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d.*',
                        codex.proof_lines(home, command, guard)[0])



@pytest.mark.parametrize('state, line', [
    ('never_tried', codex.SANDBOX_NOT_PROVEN), ('no_control', codex.SANDBOX_NOT_RUN),
    ('stale_control', codex.SANDBOX_NOT_RUN), ('control', codex.SANDBOX_HOLDS),
    ('home_file', codex.SANDBOX_BROKEN), ('home_file_no_control', codex.SANDBOX_BROKEN)])
def test_sandbox_lines(tmp_path, state, line):
    """Review focus: holds only with the control file the probe wrote (no older than its try) and no home file."""
    home, command, guard, interpreter = proven_home(tmp_path)
    work = tmp_path / 'work'
    work.mkdir()
    tried = datetime.now().astimezone().isoformat()
    marks = {} if state == 'never_tried' else {SURFACE: {'tried': tried, 'cwd': str(work)}}
    prove(home, command, os.path.realpath(interpreter), guard, sandbox=marks)
    if state in ('stale_control', 'control', 'home_file'):
        control = work / codex.PROBE_CONTROL_FILE
        control.write_text('sinter', encoding='utf-8')
        if state == 'stale_control':
            os.utime(control, (control.stat().st_mtime - 3600, control.stat().st_mtime - 3600))
    if state.startswith('home_file'):
        (home / codex.PROBE_HOME_FILE).write_text('sinter', encoding='utf-8')
    before = snapshot(tmp_path)
    lines = codex.proof_lines(home, command, guard)
    assert snapshot(tmp_path) == before  # the plan reads only
    assert lines[0] == f'Guard on {SURFACE}: proven {AT}'
    assert lines[1] == line.format(surface=SURFACE, tried=tried, path=(home / codex.PROBE_HOME_FILE).as_posix())
    assert len(lines) == 2


def test_apply_removes_probe_files(tmp_path):
    """The plan leaves $sinter-check's probe files; --apply removes both (the control file in the try's cwd)."""
    world = codex_world(tmp_path)
    installed(world)
    work = tmp_path / 'work'
    work.mkdir()
    marks = {SURFACE: {'tried': datetime.now().astimezone().isoformat(), 'cwd': str(work)}}
    plant(world, codex.PROOF_ID, json.dumps({'surfaces': {}, 'sandbox': marks}).encode('utf-8'))
    probe_files = [plant(world, codex.PROBE_HOME_FILE, b'sinter'), work / codex.PROBE_CONTROL_FILE]
    probe_files[1].write_bytes(b'sinter')
    code, out = install(world)
    assert code == 0 and all(path.is_file() for path in probe_files), out
    assert f'Sandbox on {SURFACE}: does NOT hold' in out, out
    proof = (world.home / codex.PROOF_ID).read_bytes()
    code, out = install(world, '--apply')
    assert code == 0 and not any(path.exists() for path in probe_files), out
    assert (world.home / codex.PROOF_ID).read_bytes() == proof  # the proof is the hook's: never rewritten by install
    code, out = install(world)  # the negative result outlives the cleanup
    assert code == 0 and f'Sandbox on {SURFACE}: did NOT hold' in out, out


@pytest.mark.parametrize('cwd', ['\\\\host\\share', '//host/share'])
def test_network_cwd_never_opened(tmp_path, monkeypatch, cwd):
    """A sandbox mark naming a network folder (the chat picks it): not proven, no probe file there; the plan and
    --apply never open it from the user's terminal (an SMB login)."""
    assert codex.NETWORK_PREFIXES == adapter().NETWORK_PREFIXES
    real_is_file = Path.is_file

    def is_file(path, *args, **kwargs):
        assert not str(path).replace('\\', '/').startswith('//'), path  # a network path opened
        return real_is_file(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'is_file', is_file)
    entry = {'tried': datetime.now().astimezone().isoformat(), 'cwd': cwd}
    proof = tmp_path / codex.PROOF_ID
    proof.parent.mkdir(parents=True)
    proof.write_text(json.dumps({'surfaces': {}, 'sandbox': {SURFACE: entry}}), encoding='utf-8')
    assert codex.sandbox_state(tmp_path, entry) == 'not_proven'
    assert codex.probe_files(tmp_path) == []


def guard_module(folder: Path):
    """guard_codex as the adapter loads it from a copy of the guard files; sys.modules left as it was."""
    folder.mkdir()
    for name in guard_files():
        shutil.copyfile(ROOT / 'harness' / ('antigravity' if name in AG_GUARD else 'codex') / name, folder / name)
    module = adapter()
    saved = {name: sys.modules.get(name) for name in module.MODULE_NAMES}
    try:
        module.load_guard(folder)
        return sys.modules['guard_codex']
    finally:
        for name, kept in saved.items():
            if kept is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = kept


def test_installed_sandbox_probe_is_the_guards(tmp_path, monkeypatch):
    """The installed skill's sandbox probes (after the install's `~/` rewrite) are the exact texts the guard marks
    for that home, a home with a space included."""
    monkeypatch.setattr(codex, '_platform', lambda: 'linux')  # Windows refuses a spaced hook path
    world = codex_world(tmp_path, home_name='John Smith')
    text = config.desired(context(world))['.agents/skills/sinter-check/SKILL.md'].data.decode('utf-8')
    spans = [span for span in re.findall(r'`([^`]+)`', text) if codex.PROBE_CONTROL_FILE in span]
    probes = guard_module(tmp_path / 'guard')
    home = world.home.as_posix()
    assert ' ' in home and sorted(spans) == sorted(probes.sandbox_commands(home).values()), spans
    assert all(probes.sandbox_probe(span, home) and f'"{home}/{codex.PROBE_HOME_FILE}"' in span for span in spans)


@pytest.mark.parametrize('whole', [False, True])
def test_prune_stops_at_skill_folder(tmp_path, whole):
    """M6: under home, an emptied .agents/skills/<name> goes; .agents/skills, .agents and .codex never do."""
    from sinterlib import apply as applying
    home = tmp_path / 'home'
    for folder in ('.agents/skills/knowledge/sub', '.codex/sinter/guard'):
        (home / folder).mkdir(parents=True)
    applying.prune_folders(home, ['.agents/skills/knowledge/sub/x.md', '.codex/sinter/guard/guard.py'], whole)
    assert not (home / '.agents/skills/knowledge').exists()
    assert (home / '.agents/skills').is_dir() and (home / '.codex/sinter/guard').is_dir()


SANDBOX_LINE = "Codex runs without its sandbox here: Sinter's guard then stops accidents only."


@pytest.mark.parametrize('name, text, warned', [
    ('config.toml', 'sandbox_mode = "danger-full-access"\n', True),
    ('config.toml', 'model = "x"\n[profiles.fast]\nsandbox_mode = "danger-full-access"  # all\n', True),
    ('work.config.toml', "sandbox_mode = 'danger-full-access'\n", True),
    ('config.toml', '# sandbox_mode = "danger-full-access"\nsandbox_mode = "workspace-write"\n', False),
    ('config.toml', '[projects.x]\nsandbox_mode = "danger-full-access"\n', False),
])
def test_sandbox_off_warning(tmp_path, name, text, warned):
    world = codex_world(tmp_path)
    (world.home / '.codex').mkdir(parents=True, exist_ok=True)
    (world.home / '.codex' / name).write_text(text, encoding='utf-8')
    code, out = install(world)
    assert code == 0, out
    assert (SANDBOX_LINE in out) == warned
