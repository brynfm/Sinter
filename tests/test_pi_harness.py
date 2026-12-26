"""install --harness pi: the harness, its fence, its refusals, its AGENTS.md and own.md, its skills.

Confined: every home root (HOME, USERPROFILE, LOCALAPPDATA, APPDATA) under tmp_path; PI_CODING_AGENT_DIR,
CLAUDE_CONFIG_DIR and CODEX_HOME unset unless a test points one into tmp. Never the real home, ~/.pi or ~/.claude."""
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from helpers import World, held
from sinterlib import antigravity, config, pi_harness, pi_install, pi_session, pi_skills, shared_skills
from sinterlib import plan as planning

ROOT = Path(__file__).resolve().parents[1]

NOW = datetime(2026, 12, 18, 12, 0, 0)
ROOT_VARIABLES = ('USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA')
PYTHON = 'C:/Py/python.exe' if os.name == 'nt' else '/usr/bin/python3'  # the extension's python: absolute, clean
OUTSIDE_IDS = ('../x', 'sinter/../../x', 'skills/..\\..\\x', 'skills\\a', 'C:/x', '/etc/x', 'sinter//x',
               'sinter/./x', '', 'settings.json', 'auth.json', 'models.json', 'sessions/a.jsonl',
               'extensions/other/index.ts', 'AGENTS.override.md', 'skillsx/a')


@pytest.fixture(autouse=True)
def confined(tmp_path, monkeypatch):
    for name in ROOT_VARIABLES:
        monkeypatch.setenv(name, str(tmp_path / 'home'))
    for name in ('PI_CODING_AGENT_DIR', 'CLAUDE_CONFIG_DIR', 'CODEX_HOME'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(antigravity, 'find_interpreter', lambda command: PYTHON)  # no PATH lookup


def extension_ready(world) -> None:
    """What Pi's install needs beside its list: the session extension's sources in the world's checkout and a Claude
    install record (the extension runs that install's sessions.py). Skips where the temp path breaks the prefix."""
    character = antigravity.unsafe_character(world.claude.as_posix())
    if character is not None:
        pytest.skip(f'the temp path {world.claude.as_posix()} holds {character!r}: the command prefix refuses it')
    skill = ROOT / pi_session.SKILL_SOURCE
    for rel in pi_session.installer().SOURCES.values():
        world.sinter_file(f'{pi_session.SKILL_SOURCE}/{rel}', (skill / rel).read_bytes())
    if not planning.record_path(world.claude).exists():
        world.live_file('sinter/installed.json', json.dumps({'machine': 'home'}))


def pi_world(tmp_path, agent_outside=False, make_agent=True):
    """A World with a Pi list at tmp/pi.json; Pi's agent folder under home (~/.pi/agent) or, `agent_outside`, at
    tmp/pi-agent through PI_CODING_AGENT_DIR. Returns (world, agent folder)."""
    world = World(tmp_path)
    agent = tmp_path / 'pi-agent' if agent_outside else world.home / '.pi' / 'agent'
    if agent_outside:
        world.env['PI_CODING_AGENT_DIR'] = str(agent)
    if make_agent:
        agent.mkdir(parents=True)
    world.sinter_file(pi_harness.HEAD_SOURCE, (ROOT / pi_harness.HEAD_SOURCE).read_bytes())
    extension_ready(world)
    (tmp_path / 'pi.json').write_text(json.dumps({'harness': 'pi', 'skills': [], 'rules': ['one']}), encoding='utf-8')
    return world, agent


def install(world, *more):
    return world.run('install', '--harness', 'pi', '--machine-file', str(world.sinter.parent / 'pi.json'), *more,
                     now=NOW)


def snapshot(root: Path) -> dict:
    return {path.relative_to(root).as_posix(): path.read_bytes() if path.is_file() else None
            for path in sorted(root.rglob('*'))} if root.exists() else {}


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


def test_harness_dirs_follow_agent_dir(tmp_path):
    world, agent = pi_world(tmp_path, agent_outside=True)
    assert config.harness_dirs(world.env, config.PI) == (agent, agent)
    home = {'USERPROFILE': str(tmp_path / 'home'), 'HOME': str(tmp_path / 'home')}
    assert config.harness_dirs(home, config.PI)[0] == tmp_path / 'home' / '.pi' / 'agent'


@pytest.mark.parametrize('agent_outside', [False, True])
def test_install_writes_fenced_ids_only(tmp_path, agent_outside):
    world, agent = pi_world(tmp_path, agent_outside)
    before = snapshot(tmp_path)
    code, out = install(world)
    assert code == 0, out
    assert snapshot(tmp_path) == before  # the plan writes nothing
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    after = snapshot(tmp_path)
    agent_part = agent.relative_to(tmp_path).as_posix() + '/'
    changed = sorted(path for path in set(after) | set(before) if after.get(path) != before.get(path))
    assert changed and all(path.startswith(agent_part) for path in changed), changed
    written = [path[len(agent_part):] for path in changed if after.get(path) is not None]
    assert all(pi_harness.inside(agent, item_id) for item_id in written), written
    assert pi_harness.RECORD_ID in written
    assert json.loads((agent / pi_harness.RECORD_ID).read_text(encoding='utf-8'))['harness'] == config.PI


@pytest.mark.parametrize('item_id', OUTSIDE_IDS)
def test_inside_refuses_escapes(tmp_path, item_id):
    assert not pi_harness.inside(tmp_path / 'pi-agent', item_id)


@pytest.mark.parametrize('item_id', ['../x', 'sinter/../../x', 'settings.json', 'auth.json'])
def test_record_id_outside_fence_refused(tmp_path, item_id):
    world, agent = pi_world(tmp_path)
    (agent / 'settings.json').write_text('{}', encoding='utf-8')
    record = agent / pi_harness.RECORD_ID
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'machine': 'local', 'harness': 'pi', 'files': {item_id: '0' * 64}}),
                      encoding='utf-8')
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and f': {item_id}. Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('where', ['', 'sinter', 'skills'])
def test_link_in_agent_dir_refused(tmp_path, where):
    world, agent = pi_world(tmp_path, agent_outside=True, make_agent=bool(where))
    target = tmp_path / 'elsewhere'
    (target / 'keep.txt').parent.mkdir(parents=True)
    (target / 'keep.txt').write_text('mine', encoding='utf-8')
    make_link(target, agent / where if where else agent)
    before = snapshot(tmp_path / 'home'), snapshot(target)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and 'is a symbolic link or junction' in out, out
    assert (snapshot(tmp_path / 'home'), snapshot(target)) == before


@pytest.mark.parametrize('agent_outside', [False, True])
def test_no_agent_dir_refused(tmp_path, agent_outside):
    world, agent = pi_world(tmp_path, agent_outside, make_agent=False)
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and out.strip() == pi_install.NOT_INSTALLED.format(path=config.posix(agent)), out
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('flag', ['--sandbox', '--main'])
def test_flags_without_use_refused(tmp_path, flag):
    world, _ = pi_world(tmp_path)
    before = snapshot(tmp_path)
    code, out = install(world, flag, *(['codex'] if flag == '--main' else []))
    assert code == 1 and out.strip() == pi_install.NO_USE.format(flag=flag), out
    assert snapshot(tmp_path) == before


def test_pi_record_adds_note_never_picks_pi(tmp_path):
    world, agent = pi_world(tmp_path, agent_outside=True)
    planning.record_path(world.claude).unlink()  # no swept install recorded: extension_ready's stand-in Claude record
    assert config.select_harness(None, world.env) == config.HarnessChoice(config.CLAUDE, False)
    record = agent / pi_harness.RECORD_ID
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({'machine': 'local', 'harness': 'pi'}), encoding='utf-8')
    note = config.RECORDED_NOTE.format(kind='A Pi', path=config.posix(record), tool='pi')
    assert config.select_harness(None, world.env) == config.HarnessChoice(config.CLAUDE, False, note)


def test_list_pi_without_flag_refused(tmp_path):
    world, _ = pi_world(tmp_path)
    assert planning.record_path(world.claude).is_file()  # as on every real machine: Claude installed first
    before = snapshot(tmp_path)
    code, out = world.run('install', '--machine-file', str(tmp_path / 'pi.json'))
    assert code == 1 and 'pass --harness pi' in out, out
    assert snapshot(tmp_path) == before


def test_pi_is_never_the_main_tool(tmp_path):
    world, _ = pi_world(tmp_path)
    with pytest.raises(SystemExit):
        world.run('install', '--harness', 'claude', '--main', 'pi')


@pytest.mark.parametrize('flag, argv', [('--harness', ('status',)), ('--harness', ('adopt', 'some/id')),
                                        ('--harn', ('status',))])
def test_commands_not_built_for_pi_refused(tmp_path, flag, argv):
    world, _ = pi_world(tmp_path)
    before = snapshot(tmp_path)
    code, out = world.run(*argv, flag, 'pi')
    assert code == 1 and out.strip() == config.NOT_FOR_PI.format(what=argv[0]), out
    assert snapshot(tmp_path) == before


MINE = b'# My own Pi rules\n\nKeep answers short.\n'


def test_foreign_agents_md_moves_to_own_md_and_stays(tmp_path):
    world, agent = pi_world(tmp_path, agent_outside=True)
    (agent / 'AGENTS.md').write_bytes(MINE)
    before = snapshot(tmp_path)
    code, out = install(world)
    assert code == 0 and config.posix(agent / pi_harness.OWN_ID) in out, out
    assert snapshot(tmp_path) == before  # the plan moves nothing
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    own = agent / pi_harness.OWN_ID
    assert own.read_bytes() == MINE
    written = (agent / 'AGENTS.md').read_bytes()
    head = (ROOT / pi_harness.HEAD_SOURCE).read_bytes().replace(b'\r\n', b'\n')
    assert written.startswith(head.split(b'\n')[0]) and written.endswith(MINE) and b'Text.' in written
    for _ in range(2):  # reinstall: own.md kept, AGENTS.md the same
        code, out = install(world, '--apply')
        assert code == 0 and out.rstrip().endswith('Check: pass'), out
        assert own.read_bytes() == MINE and (agent / 'AGENTS.md').read_bytes() == written
    own.write_bytes(MINE + b'More.\n')  # the user edits own.md: the next install carries it
    code, out = install(world, '--apply')
    assert code == 0 and (agent / 'AGENTS.md').read_bytes().endswith(MINE + b'More.\n'), out
    assert own.read_bytes() == MINE + b'More.\n'


def test_own_md_that_cannot_be_read_refuses(tmp_path, monkeypatch):
    """Fault caught: AGENTS.md rewritten without the person's own text while another program held own.md."""
    world, agent = pi_world(tmp_path, agent_outside=True)
    own = agent / pi_harness.OWN_ID
    put(own, MINE)
    code, out = install(world, '--apply')
    assert code == 0 and (agent / 'AGENTS.md').read_bytes().endswith(MINE), out
    before = snapshot(tmp_path)
    with held(monkeypatch, own):
        code, out = install(world, '--apply')
    assert code == 1 and f'{config.posix(own)} is there but cannot be read' in out, out
    assert snapshot(tmp_path) == before


def test_foreign_agents_md_with_other_own_md_refused(tmp_path):
    world, agent = pi_world(tmp_path)
    (agent / 'AGENTS.md').write_bytes(MINE)
    (agent / 'sinter').mkdir()
    (agent / pi_harness.OWN_ID).write_bytes(b'other text\n')
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and config.posix(agent / pi_harness.OWN_ID) in out and 'Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize('name', ['Agents.Override.md', 'CLAUDE.md'])
def test_rules_file_pi_reads_instead_or_no_longer_is_named(tmp_path, name):
    world, agent = pi_world(tmp_path)
    theirs = agent / name
    theirs.write_bytes(b'theirs\n')
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 0 and f'{config.posix(theirs)} ' in out, out
    assert theirs.read_bytes() == b'theirs\n'


def test_rules_over_limit_refused(tmp_path, monkeypatch):
    world, _ = pi_world(tmp_path)
    monkeypatch.setattr(antigravity, 'RULES_LIMIT_BYTES', 5, raising=False)
    before = snapshot(tmp_path)
    for more in ((), ('--apply',)):
        code, out = install(world, *more)
        assert code == 1 and pi_harness.LIMIT_NAME in out and 'Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


def test_bare_install_reads_the_shipped_list_of_this_system(tmp_path):
    """No --machine: Sinter's Pi list, by name, so an update brings its changes. Its skills are Antigravity's less those
    that need Claude Code."""
    world, agent = pi_world(tmp_path)
    lists = {path.name: json.loads(path.read_text(encoding='utf-8'))
             for path in (ROOT / 'harness/pi').glob('machine-*')}
    wide = json.loads((ROOT / 'harness/antigravity/machine-windows.json').read_text(encoding='utf-8'))['skills']
    assert {tuple(each['skills']) for each in lists.values()} == {
        tuple(name for name in wide if name not in pi_skills.NEEDS_CLAUDE)}
    for name, data in lists.items():
        world.sinter_file(f'harness/pi/{name}', json.dumps({**data, 'rules': ['one'], 'skills': []}))
    code, out = world.run('install', '--harness', 'pi', '--apply', now=NOW)
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    system = {'win32': 'windows', 'darwin': 'macos'}.get(sys.platform, 'linux')
    assert planning.load_record(agent).machine == f'pi-{system}'
    applied(world)  # a list of one's own from here on, and back
    assert planning.load_record(agent).machine == config.LOCAL
    code, out = world.run('install', '--harness', 'pi', '--machine', f'pi-{system}', '--apply', now=NOW)
    assert code == 0 and planning.load_record(agent).machine == f'pi-{system}', out


def shipped(tmp_path, name: str):
    """A Context of the repo's own list `name`, Claude Code's folder holding the repo's skills, all under tmp_path."""
    home = tmp_path / 'home'
    (home / '.pi' / 'agent').mkdir(parents=True)
    listed = ROOT / 'harness' / 'pi' / f'machine-{name}.json'
    for skill in json.loads(listed.read_text(encoding='utf-8'))['skills']:
        put(home / '.claude' / 'skills' / skill / 'SKILL.md', b'there')
    put(home / '.claude/sinter/installed.json', b'{}')  # Sinter for Claude Code is here
    env = {'USERPROFILE': str(home), 'HOME': str(home)}
    return config.load(ROOT, env, 'local', machine_file=listed, harness=config.HarnessChoice(config.PI, True))


def put(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


@pytest.mark.parametrize('name', ('windows', 'macos', 'linux'))
def test_shipped_lists_give_every_skill_and_the_owner_only_list(tmp_path, name):
    ctx = shipped(tmp_path, name)
    wants = pi_harness.desired(ctx)
    text = wants[pi_harness.AGENTS].data
    rule = (ROOT / 'rules/working-with-the-user.md').read_bytes().replace(b'\r\n', b'\n')
    start = rule.index(b'## Owner-only list and stop')
    assert rule[start:rule.index(b'## Defaults')] in text.replace(b'\r\n', b'\n')  # word for word
    assert len(text) <= pi_harness.rules_limit() + len((ROOT / pi_harness.HEAD_SOURCE).read_bytes())
    skills = [item_id for item_id in wants if item_id.startswith('skills/')]
    assert skills == [f'skills/{skill}/SKILL.md' for skill in ctx.machine['skills']] and not pi_skills.lines(ctx)


# Skills: one SKILL.md each in Pi's folder; everything else stays one copy in Claude Code's.
def skilled(world, skills: list) -> None:
    """`skills` listed in pi.json, their SKILL.md in the world's checkout and in its Claude folder."""
    for name in skills:
        data = (ROOT / 'skills' / name / 'skill' / 'SKILL.md').read_bytes()
        world.sinter_file(f'skills/{name}/skill/SKILL.md', data)
        world.live_file(f'skills/{name}/SKILL.md', data)
    (world.sinter.parent / 'pi.json').write_text(json.dumps({'harness': 'pi', 'skills': skills, 'rules': ['one']}),
                                                 encoding='utf-8')


def applied(world) -> str:
    code, out = install(world, '--apply')
    assert code == 0 and out.rstrip().endswith('Check: pass'), out
    return out


@pytest.mark.parametrize('agent_outside', [False, True])
def test_skill_points_at_claude_codes_folder(tmp_path, agent_outside):
    world, agent = pi_world(tmp_path, agent_outside)
    skilled(world, ['knowledge', 'backup'])
    applied(world)
    assert sorted(path.relative_to(agent).as_posix() for path in (agent / 'skills').rglob('*.*')) == \
        ['skills/backup/SKILL.md', 'skills/knowledge/SKILL.md']
    text = (agent / 'skills/backup/SKILL.md').read_bytes()
    folder = config.posix(world.claude / 'skills' / 'backup')
    assert f'python "{folder}/backup.py"'.encode() in text and b'CLAUDE_SKILL_DIR' not in text
    assert pi_skills.FILES_LINE.format(folder=folder).encode() in text
    assert shared_skills.frontmatter(text, 'backup', 'pi')['name'] == 'backup'
    assert not (world.home / '.agents').exists()


def test_skill_codex_or_claude_code_settles(tmp_path):
    """There from Codex's install: not written twice. Gone from Claude Code's folder: left out, an older copy goes."""
    world, agent = pi_world(tmp_path)
    skilled(world, ['knowledge', 'backup'])
    applied(world)
    put(world.home / '.agents/skills/knowledge/SKILL.md', b'theirs')
    shared_skills.save(world.home, shared_skills.SharedRecord({'codex': ['knowledge']}, {}))
    (world.claude / 'skills/backup/SKILL.md').unlink()
    out = applied(world)
    assert pi_skills.FROM_CODEX.format(names='knowledge') in out and pi_skills.LEFT_OUT.format(names='backup') in out
    assert not (agent / 'skills/knowledge').exists() and not (agent / 'skills/backup').exists()


def test_skill_needing_claude_refused(tmp_path):
    world, _ = pi_world(tmp_path)
    name = sorted(pi_skills.NEEDS_CLAUDE)[0]
    skilled(world, [name])
    before = snapshot(tmp_path)
    code, out = install(world, '--apply')
    assert code == 1 and f'"{name}"' in out and 'Nothing was written.' in out, out
    assert snapshot(tmp_path) == before


# Pi's files -> Pi's record; a stop after each part.
PI_STOPS = {'after-first-write': lambda path, count: count == 2,
            'after-pi-files': lambda path, count: path.name == 'installed.json'}


@pytest.mark.parametrize('when', PI_STOPS)
def test_rerun_after_stopped_apply_completes(tmp_path, monkeypatch, when):
    from test_codex_install_stop import stop_at
    world, agent = pi_world(tmp_path)
    skilled(world, ['knowledge', 'backup'])
    with monkeypatch.context() as patch:
        stop_at(patch, PI_STOPS[when])
        code, out = install(world, '--apply')
    assert code == 1 and 'Check: FAIL: stopped at' in out, out
    applied(world)
    recorded = set(planning.load_record(agent).files)
    assert {'skills/backup/SKILL.md', 'skills/knowledge/SKILL.md', 'AGENTS.md'} <= recorded
