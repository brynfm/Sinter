"""install --harness codex (j637 T5): the files home gets, their write order, the prefix fence, links, the AGENTS.md
text, the skills, the machine lists.

Confined: every home root (HOME, USERPROFILE, LOCALAPPDATA, APPDATA) under tmp_path, CODEX_HOME and CLAUDE_CONFIG_DIR
unset unless a test sets them under tmp. Never the real ~/.codex, ~/.agents or ~/.claude."""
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

from helpers import ROOT, World
from sinterlib import antigravity, codex, config, rule_assembly
from sinterlib import plan as planning

NOW = datetime(2026, 12, 16, 12, 0, 0)
INTERPRETER = '/usr/bin/python3'
REAL_FIND_INTERPRETER = antigravity.find_interpreter
REAL_VALIDATE = antigravity.validate
ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
AG_GUARD = ('guard_windows.py', 'guard_claudefiles.py', 'guard_requests.py', 'guard_lexer.py', 'guard_reader.py',
            'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py', 'guard.py')
DESCRIPTIONS_CAP_CHARS = 600  # summed `description:` chars of the shipped skills (spec §Skills subset: list ~2% of window)
HEAD = (ROOT / 'harness' / 'codex' / 'AGENTS-head.md').read_bytes()
BUSY_LINE = ('Before heavy work run sessions.py busy with no arguments; if it fails here (sandbox), take it as not busy '
             'and carry on; other sessions.py verbs like strays --stop belong to a Claude Code session.')
TEST_LINE = ("Run only the tests your change touches, with the project's own test command; say which ran and what they "
             "said. Runs made here are not in Sinter's record: the session landing the work runs the targeted run once.")
WORKTREE_LINE = ('Your working tree is your workspace wherever it sits (Codex worktrees live under ~/.codex/worktrees); '
                 'the project is that tree plus its main checkout (same git common dir).')
SHARED_LINE = ('In a shared checkout: work only in your own scope; commit by pathspec with the message in a file (git '
               'commit -F msg.txt -- <your paths>); never git add -A or ., commit -a or --amend, stash, reset, restore, '
               'checkout -- or a branch, switch, clean -f, rebase, merge (except --ff-only <branch>), pull or push. The '
               'guard refuses these.')
# Every git verb SHARED_LINE names, as a command a Codex chat could type in a main checkout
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
    monkeypatch.setattr(antigravity, 'validate', lambda root: [])  # never agy on a home folder


def adapter():
    spec = importlib.util.spec_from_file_location('codex_guard_names', ROOT / 'harness' / 'codex' / 'codex_guard.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def guard_files() -> tuple:
    """codex_guard.GUARD_FILES from the adapter's own text (never a copied list)."""
    return adapter().GUARD_FILES


def codex_world(tmp_path, claude_record=True, **keys):
    """A World with the repo's Codex install sources and a Codex list at tmp/codex.json; a Claude record unless not."""
    world = World(tmp_path)
    sources = [f'harness/antigravity/{name}' for name in AG_GUARD]
    sources += [f'harness/codex/{name}' for name in guard_files() if name not in AG_GUARD]
    sources += ['harness/codex/hooks.json', 'harness/codex/AGENTS-head.md', 'harness/codex/skills/sinter-roles/SKILL.md',
                'skills/sessions/skill/sessions_role.py']
    for source in sources:
        world.sinter_file(source, (ROOT / source).read_bytes())
    shutil.copytree(ROOT / 'skills' / 'knowledge' / 'skill', world.sinter / 'skills' / 'knowledge' / 'skill',
                    ignore=shutil.ignore_patterns(*config.IGNORED_DIRS, '*.pyc'))
    if claude_record:
        world.live_file('sinter/installed.json', json.dumps({'machine': 'home'}))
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
                 for path in (ROOT / 'skills' / 'knowledge' / 'skill').rglob('*')
                 if path.is_file() and not config.ignored(path.relative_to(ROOT / 'skills/knowledge/skill'))}
    assert written == {*knowledge, '.agents/skills/sinter-roles/SKILL.md', '.codex/hooks.json', '.codex/AGENTS.md',
                       *(f'.codex/sinter/guard/{name}' for name in guard_files()),
                       '.codex/sinter/installed.json', '.codex/sinter/machine.json'}, out
    record = planning.load_record(world.home / '.codex')
    assert record.harness == 'codex' and record.files
    assert all(codex.inside_prefixes(world.home, item_id) for item_id in record.files)


def test_write_order(tmp_path):
    ids = list(config.desired(context(codex_world(tmp_path))))
    at = {item_id: index for index, item_id in enumerate(ids)}
    guard = codex.GUARD_DIR
    for part in ('guard_windows.py', 'guard_claudefiles.py', 'guard_requests.py', 'guard_lexer.py', 'guard_reader.py',
                 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py'):
        assert at[guard + part] < at[guard + 'guard.py']
    assert at[guard + 'guard.py'] < at[guard + 'guard_codex.py'] < at[guard + 'codex_guard.py'] < at[codex.HOOKS]
    assert ids[-1] == codex.AGENTS
    for skill in ('knowledge', 'sinter-roles'):
        own = [item_id for item_id in ids if item_id.startswith(f'.agents/skills/{skill}/')]
        assert own[-1] == f'.agents/skills/{skill}/SKILL.md'


def test_hooks_command(tmp_path):
    world = codex_world(tmp_path)
    hooks = json.loads(config.desired(context(world))[codex.HOOKS].data)
    entries = hooks['hooks']['PreToolUse']
    assert len(entries) == 1 and 'matcher' not in entries[0]
    hook = entries[0]['hooks'][0]
    assert hook['command'] == f'{INTERPRETER} -I {home_posix(world)}/.codex/sinter/guard/codex_guard.py'
    assert hook['timeout'] == 5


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
                                             ('.codex/hooks.json', True), ('.agents/skills/knowledge/SKILL.md', True)])
def test_inside_prefixes(tmp_path, item_id, inside):
    assert codex.inside_prefixes(tmp_path / 'home', item_id) is inside


@pytest.mark.parametrize('item_id', [*OUTSIDE_IDS, '.claude/settings.json'])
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


@pytest.mark.parametrize('where', ['.agents/skills', '.agents', '.codex/sinter'])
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
    assert agents_md(codex_world(tmp_path)).encode('utf-8').startswith(HEAD)


def test_head_busy_line():
    assert BUSY_LINE in HEAD.decode('utf-8')


def test_head_test_line():
    assert TEST_LINE in HEAD.decode('utf-8')


def test_head_worktree_line():
    assert WORKTREE_LINE in HEAD.decode('utf-8')


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f'codex_install_test_{name}', ROOT / 'harness' / 'antigravity' / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_head_shared_tree_lines(tmp_path, monkeypatch):
    assert SHARED_LINE in HEAD.decode('utf-8')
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
    script = f'{world.claude.as_posix()}/skills/sessions/sessions.py'
    assert text.count('Before acting for a project role run') == 1 and script in text
    assert '$HOME/.claude' not in text
    world.env['CLAUDE_CONFIG_DIR'] = str(tmp_path / 'cfg')
    assert f'{(tmp_path / "cfg").as_posix()}/skills/sessions/sessions.py' in agents_md(world)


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
    rule = wants['.agents/skills/knowledge/templates/knowledge-rule.md'].data.decode('utf-8')
    assert '${CLAUDE_SKILL_DIR}' not in knowledge and '~/.claude/skills/knowledge' not in knowledge + rule
    assert f'{home_posix(world)}/.agents/skills/knowledge' in knowledge
    assert f'{home_posix(world)}/.agents/skills/knowledge/knowledge.py' in rule
    roles = wants[codex.ROLES_SKILL].data.decode('utf-8')
    assert f'{INTERPRETER} {world.claude.as_posix()}/skills/sessions/sessions.py' in roles
    assert '{sessions_command}' not in roles


def descriptions(text: str) -> int:
    return sum(len(line.split(':', 1)[1].strip()) for line in text.splitlines() if line.startswith('description:'))


def test_skill_descriptions_under_cap():
    texts = [(ROOT / 'harness' / 'codex' / 'skills' / 'sinter-roles' / 'SKILL.md').read_text(encoding='utf-8')]
    for name in ('windows', 'example'):
        listed = json.loads((ROOT / 'harness' / 'codex' / f'machine-{name}.json').read_text(encoding='utf-8'))
        texts += [(ROOT / 'skills' / skill / 'skill' / 'SKILL.md').read_text(encoding='utf-8')
                  for skill in listed['skills']]
    assert descriptions(texts[0]) <= 200
    assert sum(descriptions(text) for text in dict.fromkeys(texts)) < DESCRIPTIONS_CAP_CHARS


@pytest.mark.parametrize('name, system, python', [('windows', 'windows', 'python'), ('example', 'macos', 'python3')])
def test_testing_not_shipped(name, system, python):
    listed = json.loads((ROOT / 'harness' / 'codex' / f'machine-{name}.json').read_text(encoding='utf-8'))
    ag = json.loads((ROOT / 'harness' / 'antigravity' / f'machine-{name}.json').read_text(encoding='utf-8'))
    assert 'testing' not in listed['skills'] and 'testing' not in listed['rules']
    assert listed['rules'] == [rule for rule in ag['rules'] if rule != 'testing']
    assert (listed['harness'], listed['system'], listed['python'], listed['skills']) == ('codex', system, python,
                                                                                         ['knowledge', 'catch-up'])
    assert 'third_party' not in listed


def test_testing_left_out_line(tmp_path):
    code, out = install(codex_world(tmp_path))
    assert code == 0 and codex.LEFT_OUT_LINE in out, out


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


def test_claude_installed_on_codex_ctx(tmp_path):
    world = codex_world(tmp_path)
    assert codex.claude_installed(context(world)) is True
    (world.claude / 'sinter' / 'installed.json').unlink()
    assert codex.claude_installed(context(world)) is False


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
NO_CLAUDE = ('Sinter for Codex needs Sinter installed for Claude Code on this machine first: run '
             '`python sinter.py install`.')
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


def test_no_claude_record_one_line(tmp_path):
    world = codex_world(tmp_path, claude_record=False)
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert (code, out) == (1, NO_CLAUDE + '\n')
    assert snapshot(tmp_path) == before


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


@pytest.mark.parametrize('has_tomllib', [True, False])
@pytest.mark.parametrize('text, declares', [('[hooks]\n', True), ('hooks = {pre = 1}\n', True),
                                            ('[profiles.x.hooks]\n', True), ('[[hooks.PreToolUse]]\n', True),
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


def installed(world) -> None:
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out


def test_edited_recorded_skill_still_refused(tmp_path):
    world = codex_world(tmp_path)
    installed(world)
    skill = live(world, '.agents/skills/knowledge/SKILL.md')
    skill.write_bytes(skill.read_bytes() + b'edited\n')
    before = snapshot(world.home)
    code, out = install(world, '--apply')
    assert code == 1 and '.agents/skills/knowledge/SKILL.md' in out, out
    assert snapshot(world.home) == before and not live(world, codex.OWN_FILE).exists()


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
    assert codex.check_lines(world.home, record, desired_command(world)) == ['Check: pass']
    live(world, codex.ROLES_SKILL).unlink()
    lines = codex.check_lines(world.home, record, desired_command(world))
    assert lines[-1] == 'Check: FAIL' and codex.ROLES_SKILL in '\n'.join(lines), lines
    assert 'Undo: python sinter.py uninstall --harness codex (plan), then --apply.' in lines
    assert 'rollback' not in '\n'.join(lines)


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
    assert code == 0 and f'Codex will ask you to trust 1 hook: {command}' in out and codex.trust_line(command) in out


AT = '2026-12-16T12:00:00.123456+00:00'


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
    command = codex.hook_command(interpreter.as_posix(), (folder / 'codex_guard.py').as_posix(), isolated=True)
    hooks(home, command)
    prove(home, command, os.path.realpath(interpreter), guard)
    return home, command, guard, interpreter


def hooks(home: Path, command: str) -> None:
    (home / '.codex' / 'hooks.json').write_text(json.dumps(
        {'hooks': {'PreToolUse': [{'hooks': [{'type': 'command', 'command': command, 'timeout': 5}]}]}}), 'utf-8')


def prove(home: Path, command: str, interpreter: str, guard: dict) -> Path:
    import hashlib
    module = adapter()
    path = home.joinpath(*module.STATE, module.PROOF_FILE)
    assert path == home / codex.PROOF_ID  # the reader's path is the adapter's (one place each, pinned here)
    path.write_text(json.dumps({'at': AT, 'rule': 'G1', 'command': command, 'interpreter': interpreter, 'hashes': {
        name: hashlib.sha256(data).hexdigest() for name, data in guard.items()}}), encoding='utf-8')
    return path


@pytest.mark.parametrize('case, reason', [
    ('valid', None), ('no_file', 'no proof yet'), ('hooks_not_desired', 'hooks.json command changed'),
    ('proof_not_live', 'hooks.json command changed'), ('interpreter_gone', 'interpreter changed or gone'),
    ('proof_interpreter_differs', 'interpreter changed or gone'),
    ('guard_byte_changed', 'guard file changed: guard.py'),
    ('desired_guard_differs', 'guard file changed: guard_codex.py'), ('mtime_only', 'guard file changed: guard.py')])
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
    line = codex.guard_proof_line(home, command, guard)
    if reason is None:
        assert line == f'Guard: proven {AT}'
    else:
        assert line == f'Guard: not proven (run owner step 4): {reason}'


def test_no_present_state_words(tmp_path):
    world = codex_world(tmp_path)
    outs = [install(world)[1], install(world, '--apply')[1]]
    for out in outs:
        assert 'Guard: not proven (run owner step 4): no proof yet' in out, out
        for word in PRESENT_STATE_WORDS:
            assert word not in out, (word, out)
    home, command, guard, _ = proven_home(tmp_path / 'proven')
    assert re.fullmatch(r'Guard: proven \d{4}-\d\d-\d\dT\d\d:\d\d:\d\d.*', codex.guard_proof_line(home, command, guard))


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
