"""Copies of marketplace plugins' skills (j361): the copy script, the packs it made, the machines that take them."""
# testing-select: reads agents/**/*.md, harness/antigravity/machine-*.json, harness/antigravity/skills/**/*, machines/*.json, rules/**/*.md, skills/**/*.md, third-party/**/*
import hashlib
import importlib.util
import json
import ntpath
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sinterlib import plugin_copies as copy  # noqa: E402
PLUGIN_PACKS = sorted(copy.PACKS)


def test_a_reference_to_a_pack_skill_loses_its_plugin_prefix_and_any_other_stays():
    text = 'Use superpowers:writing-plans, then superpowers:code-reviewer; not mysuperpowers:writing-plans.'
    assert (copy.rewrite(text, 'superpowers', {'writing-plans'})
            == 'Use writing-plans, then superpowers:code-reviewer; not mysuperpowers:writing-plans.')


def test_a_pack_holds_the_skills_rewritten_the_binaries_as_they_were_the_licence_and_its_source(tmp_path):
    plugin = tmp_path / 'plugin'
    (plugin / 'skills' / 'plan' / 'scripts').mkdir(parents=True)
    (plugin / 'skills' / 'plan' / 'SKILL.md').write_text('Then fake:build.\n', encoding='utf-8')
    (plugin / 'skills' / 'plan' / 'scripts' / 'start').write_bytes(b'#!/usr/bin/env bash\necho fake:plan\n')
    (plugin / 'skills' / 'plan' / '__pycache__').mkdir()
    (plugin / 'skills' / 'plan' / '__pycache__' / 'x.pyc').write_bytes(b'\x00')
    (plugin / 'skills' / 'build').mkdir()
    (plugin / 'skills' / 'build' / 'SKILL.md').write_text('Build.\n', encoding='utf-8')
    (plugin / 'skills' / 'build' / 'shot.png').write_bytes(b'\x89PNG\xff\xfe fake:plan')
    (plugin / 'LICENSE').write_text('MIT\n', encoding='utf-8')
    out = tmp_path / 'fake'
    out.mkdir()
    assert copy.build_pack(plugin, 'fake@market', '1.2.0', '', out, '2026-10-19') == ['build', 'plan']
    assert (out / 'plan' / 'SKILL.md').read_text(encoding='utf-8') == 'Then build.\n'
    assert (out / 'plan' / 'scripts' / 'start').read_bytes() == b'#!/usr/bin/env bash\necho plan\n'
    assert (out / 'build' / 'shot.png').read_bytes() == b'\x89PNG\xff\xfe fake:plan'
    assert not (out / 'plan' / '__pycache__').exists()
    assert (out / 'LICENSE').read_text(encoding='utf-8') == 'MIT\n'
    source = (out / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'plugin `fake@market`, version 1.2.0' in source and 'Skills: build, plan.' in source
    assert '\nUpstream commit unknown\n' in source


COMMITS = {'1.2.0': 'a' * 40, '1.3.0': 'b' * 40}


def copy_world(tmp_path, version):
    """A Claude folder with fake@market installed at `version`, and a third-party folder; PACKS just that one."""
    plugin = tmp_path / 'cache' / version
    (plugin / 'skills' / 'plan').mkdir(parents=True)
    (plugin / 'skills' / 'plan' / 'SKILL.md').write_bytes(b'Plan.\n')
    (plugin / 'LICENSE').write_bytes(b'MIT\n')
    claude = tmp_path / 'claude'
    (claude / 'plugins').mkdir(parents=True)
    (claude / 'plugins' / 'installed_plugins.json').write_text(json.dumps(
        {'plugins': {'fake@market': [{'installPath': str(plugin), 'version': version,
                                         'gitCommitSha': COMMITS[version]}]}}), encoding='utf-8')
    third_party = tmp_path / 'third-party'
    third_party.mkdir()
    return claude, third_party


def test_copy_plugins_writes_lf_and_keeps_the_old_source_note_when_only_the_date_moved(tmp_path, monkeypatch):
    monkeypatch.setattr(copy, 'PACKS', {'fake': 'fake@market'})
    claude, third_party = copy_world(tmp_path, '1.2.0')
    copy.copy_all(claude, third_party, '2026-10-19')
    first = (third_party / 'fake' / 'SOURCE.md').read_bytes()
    assert b'\r\n' not in first and b'on 2026-10-19 by' in first
    noted = first + b'\n## Local changes\n\n- `plan/SKILL.md`: a line, marked `Sinter local change`.\n'
    (third_party / 'fake' / 'SOURCE.md').write_bytes(noted)
    copy.copy_all(claude, third_party, '2026-11-26')
    assert (third_party / 'fake' / 'SOURCE.md').read_bytes() == noted


def test_copy_plugins_updates_the_source_header_on_a_new_version_and_keeps_its_later_sections(tmp_path, monkeypatch):
    monkeypatch.setattr(copy, 'PACKS', {'fake': 'fake@market'})
    claude, third_party = copy_world(tmp_path, '1.2.0')
    copy.copy_all(claude, third_party, '2026-10-19')
    source = third_party / 'fake' / 'SOURCE.md'
    source.write_bytes(source.read_bytes() + b'\n## Local changes\n\n- `plan/SKILL.md`: a line.\n')
    claude, _ = copy_world(tmp_path / 'next', '1.3.0')
    copy.copy_all(claude, third_party, '2026-11-26')
    text = source.read_bytes().decode('utf-8')
    assert '\r\n' not in text and 'version 1.3.0' in text and 'on 2026-11-26 by' in text
    assert f'\nUpstream commit {COMMITS["1.3.0"]}\n' in text and COMMITS['1.2.0'] not in text
    assert text.endswith('Skills: plan.\n\n## Local changes\n\n- `plan/SKILL.md`: a line.\n')


def tree(folder):
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob('*') if path.is_file()}


def three_packs(tmp_path, monkeypatch):
    """copy_world with three packs in place, and a newer plugin folder given by hand."""
    monkeypatch.setattr(copy, 'PACKS', {'one': 'one@market', 'fake': 'fake@market', 'two': 'two@market'})
    claude, third_party = copy_world(tmp_path, '1.2.0')
    for pack in ('one', 'fake', 'two'):
        (third_party / pack / 'plan').mkdir(parents=True)
        (third_party / pack / 'plan' / 'SKILL.md').write_bytes(b'Old.\r\n')
        (third_party / pack / 'SOURCE.md').write_bytes(b'# old\n\n## Local changes\n\nNone.\n')
    given = tmp_path / 'given'
    (given / 'skills' / 'plan').mkdir(parents=True)
    (given / '.claude-plugin').mkdir()
    (given / '.claude-plugin' / 'plugin.json').write_text('{"name": "fake"}', encoding='utf-8')
    (given / 'skills' / 'plan' / 'SKILL.md').write_bytes(b'Given.\n')
    (given / 'LICENSE').write_bytes(b'MIT\n')
    return claude, third_party, given


def test_copy_plugins_from_a_folder_rebuilds_only_the_pack_named(tmp_path, monkeypatch):
    claude, third_party, given = three_packs(tmp_path, monkeypatch)
    others = {pack: tree(third_party / pack) for pack in ('one', 'two')}
    copy.copy_all(claude, third_party, '2026-11-26', [['fake', str(given), '1.4.0', 'c' * 40]])
    assert (third_party / 'fake' / 'plan' / 'SKILL.md').read_bytes() == b'Given.\n'
    source = (third_party / 'fake' / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'version 1.4.0' in source and f'\nUpstream commit {"c" * 40}\n' in source
    assert source.endswith('\n## Local changes\n\nNone.\n')
    assert {pack: tree(third_party / pack) for pack in ('one', 'two')} == others


@pytest.mark.parametrize('pack, folder, commit, said', [
    ('two', 'given', 'c' * 7, 'not a full commit'),
    ('two', 'given', 'main', 'not a full commit'),
    ('other', 'given', 'c' * 40, 'at most once'),
    ('two', 'given', 'c' * 40, 'not the folder of plugin two'),
    ('two', '', 'c' * 40, 'not the folder of plugin two'),
])
def test_copy_plugins_from_a_bad_row_writes_nothing(tmp_path, monkeypatch, pack, folder, commit, said):
    claude, third_party, given = three_packs(tmp_path, monkeypatch)
    here = tmp_path / 'here'  # an empty folder argument must not mean the current folder, even one that fits
    (here / '.claude-plugin').mkdir(parents=True)
    (here / '.claude-plugin' / 'plugin.json').write_text('{"name": "two"}', encoding='utf-8')
    (here / 'skills').mkdir()
    (here / 'LICENSE').write_bytes(b'MIT\n')
    monkeypatch.chdir(here)
    before = tree(third_party)
    with pytest.raises(copy.config.Refusal, match=said):  # the good row beside it is not applied either
        copy.copy_all(claude, third_party, '2026-11-26', [['fake', str(given), '1.4.0', 'c' * 40],
                                                          [pack, folder and str(given), '1.4.0', commit]])
    assert tree(third_party) == before


def test_a_pack_that_fails_to_build_leaves_every_old_pack_and_no_half_built_folder(tmp_path, monkeypatch):
    claude, third_party, given = three_packs(tmp_path, monkeypatch)
    broken = tmp_path / 'broken'  # a skills folder with no files
    (broken / 'skills').mkdir(parents=True)
    (broken / '.claude-plugin').mkdir()
    (broken / '.claude-plugin' / 'plugin.json').write_text('{"name": "two"}', encoding='utf-8')
    (broken / 'LICENSE').write_bytes(b'MIT\n')
    before = tree(third_party)
    with pytest.raises(OSError):
        copy.copy_all(claude, third_party, '2026-11-26', [['fake', str(given), '1.4.0', 'c' * 40],
                                                          ['two', str(broken), '1.4.0', 'c' * 40]])
    assert tree(third_party) == before
    assert sorted(path.name for path in third_party.iterdir()) == ['fake', 'one', 'two']


def test_each_committed_pack_has_its_licence_its_source_and_no_prefixed_reference_left():
    for pack in PLUGIN_PACKS:
        folder = ROOT / 'third-party' / pack
        assert (folder / 'LICENSE').is_file() and (folder / 'SOURCE.md').is_file(), pack
        skills = {path.name for path in folder.iterdir() if path.is_dir()}
        plugin = copy.PACKS[pack].split('@', 1)[0]
        for path in folder.rglob('*.md'):
            text = path.read_text(encoding='utf-8')
            assert copy.rewrite(text, plugin, skills) == text, path


def test_only_a_machine_without_the_marketplace_takes_the_copies_and_it_turns_the_plugins_off():
    # The user, 2026-10-19: the marketplace where it is reachable (it stays current), the copies where it is not.
    # 2026-10-29: a plugin off by default (shared.json) is off there too: its copy is the toolbox's to set up per
    # project, never a personal skill.
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))['enabledPlugins']
    on_by_default = {pack for pack in PLUGIN_PACKS if shared.get(copy.PACKS[pack])}
    assert on_by_default and on_by_default != set(PLUGIN_PACKS)
    for path in sorted((ROOT / 'machines').glob('*.json')):
        machine = json.loads(path.read_text(encoding='utf-8'))
        packs = set(machine.get('third_party', [])) & set(PLUGIN_PACKS)
        enabled = machine.get('settings', {}).get('enabledPlugins', {})
        if machine.get('install') == 'files':  # j131 cloud: linux's packs; no settings, so no plugin to turn off
            assert packs == on_by_default and machine['settings'] == {}, path.name
        elif path.stem in ('linux-sandbox', 'linux'):  # j48: linux.json = linux-sandbox's lists
            assert packs == on_by_default
            assert all(enabled[copy.PACKS[pack]] is False for pack in PLUGIN_PACKS)
        else:
            assert not packs, path.name


def test_every_pack_has_its_licence_and_says_where_it_came_from():
    # CIDE #16: the hand-copied git packs (mattpocock, cloudflare) as well as the plugin copies
    for folder in sorted(path for path in (ROOT / 'third-party').iterdir() if path.is_dir()):
        assert (folder / 'LICENSE').is_file(), folder.name
        assert (folder / 'SOURCE.md').read_text(encoding='utf-8').count('Origin: ') == 1, folder.name


SHEETJS = ROOT / 'third-party' / 'sheetjs'


def test_the_sheetjs_copy_is_the_file_its_source_names():
    from sinterlib import packs
    text = (SHEETJS / 'SOURCE.md').read_text(encoding='utf-8')
    for name in ('xlsx.mini.min.js', 'LICENSE'):
        named = re.search(rf'{re.escape(name)} sha256 ([0-9a-f]{{64}})', text)
        assert named, name
        assert hashlib.sha256((SHEETJS / name).read_bytes()).hexdigest() == named.group(1), name
    assert packs.parse_source(text) == packs.Source(
        'https://git.sheetjs.com/sheetjs/sheetjs', '8a7cfd47bde8258c0d91df6a737bf0136699cdf8',
        ['dist/xlsx.mini.min.js', 'LICENSE'])
    assert '(v0.20.3)' in text
    assert 'npm install' not in text and 'npm i ' not in text


def test_the_sheetjs_copy_can_be_inlined():
    # It goes into the stand-in maker page as one inline script block.
    data = (SHEETJS / 'xlsx.mini.min.js').read_bytes()
    text = data.decode('utf-8')
    assert b'\r' not in data and b'\x00' not in data
    assert '</script' not in text.lower() and '<script' not in text.lower()
    assert data.endswith(b'\n')


def test_no_machine_lists_sheetjs():
    # A data library for one page, not a skill.
    from sinterlib import chat_pack
    for path in sorted((ROOT / 'machines').glob('*.json')):
        assert 'sheetjs' not in json.loads(path.read_text(encoding='utf-8')).get('third_party', []), path.name
    assert chat_pack.skill_names(['third-party/sheetjs/LICENSE', 'third-party/sheetjs/xlsx.mini.min.js']) == set()


def test_no_two_skills_share_a_name_across_sinter_and_its_packs():
    names = [path.name for path in (ROOT / 'skills').iterdir() if (path / 'skill' / 'SKILL.md').is_file()]
    names += [skill.name for pack in (ROOT / 'third-party').iterdir() if pack.is_dir()
              for skill in pack.iterdir() if (skill / 'SKILL.md').is_file()]
    assert sorted(names) == sorted(set(names))


AUDIT = ROOT / 'third-party' / 'cloudflare' / 'security-audit'


def test_every_machine_takes_the_security_audit_pack_and_it_loads_only_on_an_explicit_request():
    # CIDE #16: a run spawns many agents, so not on any passing security question. j401: a core skill, on every
    # machine (the user, 2026-10-20: security matters in every project).
    for path in sorted((ROOT / 'machines').glob('*.json')):
        assert 'cloudflare' in json.loads(path.read_text(encoding='utf-8'))['third_party'], path.name
    head = (AUDIT / 'SKILL.md').read_text(encoding='utf-8').split('---')[1]
    assert 'description: ' in head and 'Use only when the user explicitly asks' in head
    assert 'python3 <skill-dir>/run-node.py' in (AUDIT / 'SKILL.md').read_text(encoding='utf-8')
    assert 'Upstream commit c1c8a8c1471069fb0e188eeaff69b8e8db6564a8' in (
        ROOT / 'third-party' / 'cloudflare' / 'SOURCE.md').read_text(encoding='utf-8')


def test_the_framework_mapping_step_is_documented_and_recorded_as_a_local_change():
    # j150: optional framework_ids on units and records, recon coverage of every category, a validation check, a report table.
    read = lambda name: (AUDIT / name).read_text(encoding='utf-8')
    assert 'framework mapping' in read('RECONNAISSANCE.md') and 'framework_ids' in read('RECONNAISSANCE.md')
    assert 'framework mapping check' in read('VALIDATION-AND-REPORTING.md')
    assert 'category -> units -> outcome' in read('VALIDATION-AND-REPORTING.md')
    # no unit yet -> add one (assigned) or defer with a reason; needs_validation-only = unconfirmed, rejected-only = clean
    assert 'add a unit for it, assigned, or `deferred` with its reason' in read('VALIDATION-AND-REPORTING.md')
    assert 'only `needs_validation` records: `unconfirmed`' in read('VALIDATION-AND-REPORTING.md')
    assert 'only `rejected` records: `clean`' in read('VALIDATION-AND-REPORTING.md')
    assert 'parallel Agent calls' in read('SKILL.md') and 'Workflow tool only when the user opted in' in read('SKILL.md')
    schema = json.loads(read('report-schema.json'))
    for branch in schema['items']['oneOf']:
        assert branch['properties']['framework_ids']['type'] == 'array'
        assert 'framework_ids' not in branch['required']
    source = (ROOT / 'third-party' / 'cloudflare' / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'framework_ids' in source and 'framework mapping' in source


# -- j401: the validators need Node; a machine without it runs them with VS Code's own runtime

def run_node():
    spec = importlib.util.spec_from_file_location('sinter_run_node', AUDIT / 'run-node.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def server_node(home, layout, mtime):
    """A VS Code Server's bundled node under `home`, in one of its two layouts."""
    path = home / '.vscode-server' / layout / 'node'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'')
    os.utime(path, (mtime, mtime))
    return path


def test_node_on_the_path_comes_first(tmp_path):
    found = run_node().runtime(which=lambda name: '/usr/bin/node' if name == 'node' else None, home=tmp_path,
                               env={}, platform='linux', exists=lambda path: True)
    assert found == (['/usr/bin/node'], {}, 'node on PATH')


def test_without_node_a_remote_hosts_vscode_server_node_runs_the_newest(tmp_path):
    server_node(tmp_path, 'bin/aaa', 1000)
    newest = server_node(tmp_path, 'cli/servers/Stable-bbb/server', 2000)
    found = run_node().runtime(which=lambda name: None, home=tmp_path, env={}, platform='linux',
                               exists=lambda path: False)
    assert found == ([str(newest)], {}, 'VS Code Server\'s node')


def test_without_node_or_a_server_vscode_itself_runs_as_node(tmp_path):
    module = run_node()
    code = 'C:/Users/u/AppData/Local/Programs/Microsoft VS Code/Code.exe'
    found = module.runtime(which=lambda name: None, home=tmp_path, env={'LOCALAPPDATA': 'C:/Users/u/AppData/Local'},
                           platform='win32', exists=lambda path: path == code)
    assert found == ([code], {'ELECTRON_RUN_AS_NODE': '1'}, 'VS Code run as Node')
    mac = '/Applications/Visual Studio Code.app/Contents/MacOS/Electron'
    assert module.runtime(which=lambda name: None, home=tmp_path, env={}, platform='darwin',
                          exists=lambda path: path == mac)[0] == [mac]


def test_with_no_runtime_at_all_it_says_the_audit_ends_incomplete(tmp_path, monkeypatch, capsys):
    module = run_node()
    monkeypatch.setattr(module, 'runtime', lambda **kwargs: None)
    assert module.main(['validate-findings.cjs', str(tmp_path / 'findings.json')]) == module.NO_RUNTIME
    err = capsys.readouterr().err
    assert 'No Node runtime' in err and 'incomplete' in err


def test_it_runs_only_this_skills_own_validators(capsys):
    module = run_node()
    for script in ('../../../sinter.py', 'SKILL.md', 'missing.cjs'):
        assert module.main([script, 'x.json']) == module.REFUSED, script
    assert 'validate-coverage-ledger.cjs, validate-findings.cjs' in capsys.readouterr().err


def test_a_validator_really_runs_on_this_machines_runtime(tmp_path):
    module = run_node()
    if module.runtime() is None:
        pytest.skip('no Node runtime here')
    done = subprocess.run([sys.executable, str(AUDIT / 'run-node.py'), 'validate-findings.cjs'],
                          capture_output=True, text=True, timeout=60)
    assert 'Usage: node validate-findings.cjs' in done.stderr and done.returncode not in (0, module.NO_RUNTIME)


def node_command(module):
    """This machine's Node runtime as run-node.py finds it, with its environment; skips the test when there is none."""
    found = module.runtime()
    if found is None:
        pytest.skip('no Node runtime here')
    command, extra, _ = found
    return command, {**os.environ, **extra}


def test_the_validators_pass_their_own_tests_on_this_machine():
    # j401: upstream refused every input on Windows (no O_NOFOLLOW or O_NONBLOCK there), so no Windows audit could
    # validate; the local patch opens the file there and proves it is the regular file lstat saw.
    command, env = node_command(run_node())
    done = subprocess.run(command + ['--test', 'validate-findings.test.cjs', 'validate-coverage-ledger.test.cjs'],
                          cwd=AUDIT, env=env, capture_output=True, text=True, encoding='utf-8', timeout=300)
    assert done.returncode == 0, done.stdout[-3000:]


@pytest.mark.skipif(sys.platform != 'win32', reason='the O_NOFOLLOW path, tested by upstream, covers the rest')
def test_on_windows_a_validator_refuses_a_symlink(tmp_path):
    module = run_node()
    command, env = node_command(module)
    real = tmp_path / 'findings.json'
    real.write_text('[]', encoding='utf-8')
    link = tmp_path / 'link.json'
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip('this Windows account cannot make symlinks')
    for validator in module.validators():
        done = subprocess.run(command + [str(AUDIT / validator), str(link)], env=env, capture_output=True, text=True,
                              timeout=60)
        assert done.returncode == 1 and 'input must not be a symlink' in done.stderr, validator


def test_the_tdd_skill_confines_a_destructive_bug_before_its_red_run():
    # j512 (data-app, 2026-10-23): a red run executes the bug; an unconfined test of a delete deleted the
    # project's real, gitignored models. A Sinter local change to the mattpocock copy, recorded in its SOURCE.md.
    text = (ROOT / 'third-party' / 'mattpocock' / 'tdd' / 'SKILL.md').read_text(encoding='utf-8')
    rule = text.index('confine the test before its first run')
    # upstream 2026-10-27 layout; the seams rule above carries a local change of its own
    assert text.index('## Rules of the loop') < text.rindex('Sinter local change', 0, rule) < rule
    source = (ROOT / 'third-party' / 'mattpocock' / 'SOURCE.md').read_text(encoding='utf-8')
    assert '## Local changes' in source and 'tdd/SKILL.md' in source.split('## Local changes')[1]



def test_every_shipped_tdd_skill_confines_a_destructive_bug_before_its_red_run():
    # Review A-F4: the testing rule names superpowers test-driven-development; its copy carries the rule too.
    for path in ('third-party/mattpocock/tdd/SKILL.md', 'third-party/superpowers/test-driven-development/SKILL.md'):
        assert 'confine the test before its first run' in (ROOT / path).read_text(encoding='utf-8'), path
    source = (ROOT / 'third-party' / 'superpowers' / 'SOURCE.md').read_text(encoding='utf-8')
    assert '## Local changes' in source and 'test-driven-development/SKILL.md' in source.split('## Local changes')[1]

BEST_PRACTICES = 'https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices'


def test_writing_skills_links_the_best_practices_page_and_ships_no_copy_of_it():
    # j214 O1: the upstream copy of Anthropic's page has no licence; a copy-plugins refresh brings it back.
    writing = ROOT / 'third-party' / 'superpowers' / 'writing-skills'
    assert not (writing / 'references' / 'anthropic-best-practices.md').exists()
    text = (writing / 'SKILL.md').read_text(encoding='utf-8')
    assert BEST_PRACTICES in text and 'Sinter local change' in text
    source = (ROOT / 'third-party' / 'superpowers' / 'SOURCE.md').read_text(encoding='utf-8')
    changes = source.split('## Local changes')[1].split('\n## ')[0]
    assert 'writing-skills/SKILL.md' in changes and BEST_PRACTICES in changes


LICENCE_KINDS = {'MIT License': 'MIT', 'Apache License': 'Apache-2.0'}  # first line of a LICENSE -> NOTICE's name


def test_notice_names_every_third_party_pack_with_its_licence_and_holder():
    # j214 small M3: a new pack, or a changed licence or holder, must reach NOTICE.
    notice = (ROOT / 'NOTICE').read_text(encoding='utf-8')
    lines = {line.split(':', 1)[0]: line for line in notice.splitlines() if line.startswith('third-party/')}
    packs = sorted(path.parent.name for path in (ROOT / 'third-party').glob('*/LICENSE'))
    assert packs and sorted(lines) == [f'third-party/{pack}' for pack in packs], sorted(lines)
    for pack in packs:
        licence = (ROOT / 'third-party' / pack / 'LICENSE').read_text(encoding='utf-8')
        kind = LICENCE_KINDS.get(licence.strip().splitlines()[0].strip())
        assert kind, f'{pack}: licence kind unknown: add its first line to LICENCE_KINDS'
        line = lines[f'third-party/{pack}']
        assert kind in line, (pack, kind)
        for holder in re.findall(r'^Copyright \(c\) .+$', licence, re.M | re.I):  # MIT's holder line
            assert holder.strip() in line, (pack, holder)


def test_implement_calls_the_kept_tdd_skill():
    # j92 review I1: tdd is off on Claude Code (skillOverrides); implement's test-first step names the winner.
    text = (MATTPOCOCK / 'implement' / 'SKILL.md').read_text(encoding='utf-8')
    assert '"superpowers:test-driven-development"' in text and 'with "tdd"' not in text
    source = (MATTPOCOCK / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'implement/SKILL.md' in source.split('## Local changes')[1]


# -- Humanizer and Claude Security (the user, 2026-10-29)

HUMANIZER = ROOT / 'third-party' / 'humanizer'
CLAUDE_SECURITY = 'claude-security@claude-plugins-official'


def test_every_machine_takes_the_humanizer_pack_at_its_pinned_commit():
    for path in sorted((ROOT / 'machines').glob('*.json')):
        assert 'humanizer' in json.loads(path.read_text(encoding='utf-8'))['third_party'], path.name
    head = (HUMANIZER / 'humanizer' / 'SKILL.md').read_text(encoding='utf-8').split('---')[1]
    assert 'name: humanizer' in head
    assert 'Upstream commit a32f24407364c74c812b43c15926d638bee1e072' in (HUMANIZER / 'SOURCE.md').read_text(
        encoding='utf-8')


def test_humanizer_keeps_the_no_invention_local_change():
    # 4.0.0 told the rewrite to add true specifics; Sinter runs it on reports and change records: invented detail = false record.
    skill = ' '.join((HUMANIZER / 'humanizer' / 'SKILL.md').read_text(encoding='utf-8').split())
    assert 'add a specific detail you know to be true' not in skill
    assert ('Do not add a fact, name, number, date, quote, or citation unless it comes from the source or the user. '
            'If a sentence needs a detail you do not have, ask for it or write a simpler sentence.') in skill
    assert 'Sinter local change' in skill
    source = (HUMANIZER / 'SOURCE.md').read_text(encoding='utf-8')
    assert 'humanizer/SKILL.md' in source.split('## Local changes')[1].split('## ')[0]


AG_SKILL_BODY_CAP = 24000  # Antigravity loads only this many bytes of a SKILL.md body; `agy plugin validate` warns past it


def _skill_body_size(skill_file: Path) -> int:
    data = skill_file.read_bytes().replace(b'\r\n', b'\n')
    assert data.startswith(b'---\n'), f'{skill_file}: no frontmatter'
    assert b'\n---\n' in data, f'{skill_file}: frontmatter never closes'
    return len(data.split(b'\n---\n', 1)[1])


def test_every_skill_installed_for_antigravity_fits_its_skill_cap():
    # j217: humanizer's body was 33,292 bytes; Gemini never saw its later patterns. Packs install every skill folder in them.
    over = []
    for machine in sorted((ROOT / 'harness' / 'antigravity').glob('machine-*.json')):
        listing = json.loads(machine.read_text(encoding='utf-8'))
        folders = [ROOT / 'skills' / name / 'skill' for name in listing.get('skills', [])]
        for pack in listing.get('third_party', []):
            folders += sorted(path for path in (ROOT / 'third-party' / pack).iterdir() if path.is_dir())
        assert folders, machine.name
        folders += sorted(path for path in (ROOT / 'harness' / 'antigravity' / 'skills').iterdir() if path.is_dir())
        for folder in folders:
            size = _skill_body_size(folder / 'SKILL.md')
            if size > AG_SKILL_BODY_CAP:
                over.append(f'{machine.name}: {(folder / "SKILL.md").relative_to(ROOT).as_posix()} body {size} bytes')
    assert over == []


def test_claude_security_is_off_by_default_and_security_audit_says_how_to_turn_it_on():
    # Its licence forbids copies, so Sinter holds none: a machine without the marketplace has only security-audit.
    shared = json.loads((ROOT / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    assert shared['enabledPlugins'][CLAUDE_SECURITY] is False  # j394: off by default, on per project
    sandboxed = json.loads((ROOT / 'machines' / 'linux-sandbox.json').read_text(encoding='utf-8'))
    assert sandboxed['settings']['enabledPlugins'][CLAUDE_SECURITY] is False
    assert not any('claude-security' in path.name for path in (ROOT / 'third-party').rglob('*'))
    head = (AUDIT / 'SKILL.md').read_text(encoding='utf-8').split('---')[1]
    assert '/claude-security' in head
    assert '.claude/settings.json' in head and 'enabledPlugins' in head and 'restart' in head


# -- mattpocock refresh (the user, 2026-10-29): upstream's current skills, with the companions they call

MATTPOCOCK = ROOT / 'third-party' / 'mattpocock'
MATTPOCOCK_SKILLS = {'codebase-design', 'diagnosing-bugs', 'domain-modeling', 'grill-with-docs', 'grilling',
                     'implement', 'improve-codebase-architecture', 'tdd', 'writing-for-agents'}
BUILT_IN_SKILLS = {'code-review'}  # Claude Code's own; upstream's skill of that name is not copied


def test_the_mattpocock_pack_is_upstreams_current_skills_without_other_agents_files():
    assert {path.name for path in MATTPOCOCK.iterdir() if path.is_dir()} == MATTPOCOCK_SKILLS
    assert 'Upstream commit 6f7f7831a625f040a8e06a0e7954826b87ce775a' in (MATTPOCOCK / 'SOURCE.md').read_text(
        encoding='utf-8')
    assert not [path for path in MATTPOCOCK.rglob('agents') if path.is_dir()]  # openai.yaml: not Claude's


def test_a_mattpocock_skill_calls_only_skills_a_machine_has():
    import re
    known = {path.name for path in (ROOT / 'skills').iterdir() if (path / 'skill' / 'SKILL.md').is_file()}
    known |= {skill.name for pack in (ROOT / 'third-party').iterdir() if pack.is_dir()
              for skill in pack.iterdir() if (skill / 'SKILL.md').is_file()}
    called = set()
    for path in MATTPOCOCK.rglob('*.md'):
        text = path.read_text(encoding='utf-8')
        called |= set(re.findall(r'Skill tool with "([a-z0-9-]+)"', text))
        called |= set(re.findall(r'the `([a-z0-9-]+)` skill', text))
        called |= {name for name in re.findall(r'`/([a-z0-9-]+)`', text) if name != 'tmp'}
    assert called and called <= known | BUILT_IN_SKILLS, sorted(called - known - BUILT_IN_SKILLS)


def test_no_sinter_file_names_a_retired_mattpocock_skill():
    retired = ('write-a-skill', 'writing-great-skills', '`/diagnose`', '(diagnose)', 'grill-with-docs/ADR-FORMAT',
               'grill-with-docs/CONTEXT-FORMAT')
    for folder in ('skills', 'rules', 'agents'):
        for path in (ROOT / folder).rglob('*.md'):
            text = path.read_text(encoding='utf-8')
            assert not [name for name in retired if name in text], path


BLENDER = ROOT / 'third-party' / 'blender'


def blender_guard() -> tuple[str, str]:
    """The export guard's two expressions (which names, is one bad), from its `Sinter local change` lines."""
    script = (BLENDER / 'blender-export-pipelines' / 'scripts' / 'export_asset.py').read_text(encoding='utf-8')
    marked = [line.strip() for line in script.splitlines() if 'Sinter local change' in line]
    used = next(line for line in marked if line.startswith('named = ')).split(' = ', 1)[1].split('  #')[0]
    bad = next(line for line in marked if line.startswith('if ') and 'o.name' in line)[3:].split(':  #')[0]
    return used, bad


@pytest.mark.parametrize('path', [ntpath, posixpath])
def test_the_blender_export_refuses_an_object_name_that_leaves_the_export_folder(path):
    # j247 security read: upstream joins object names into the output path; a Sinter local change refuses those
    _, bad = blender_guard()
    def refused(name):
        return eval(bad, {'os': SimpleNamespace(path=path)}, {'o': SimpleNamespace(name=name)})
    for name in ('', '.', '..', 'a/b', '/abs', 'C:x'):
        assert refused(name), name
    assert refused(r'..\x') == (path is ntpath)  # a plain file name on POSIX
    for name in ('Cube.001', 'Chair', 'SM_Crate_01'):
        assert not refused(name), name


def test_the_blender_export_checks_only_names_that_become_file_names():
    # j247 review I1: with --out and no --batch no name reaches a path (`ns:Body` from Maya or Mixamo FBX is common)
    used, _ = blender_guard()
    def names(out, batch):
        a, b, c = SimpleNamespace(name='a', parent=None), SimpleNamespace(name='b', parent=None), None
        c = SimpleNamespace(name='c', parent=a)
        obs = [a, b, c]
        listed = eval(used, {}, {'obs': obs, 'out': out})
        if batch:
            listed += [o for o in obs if o.parent is None or o.parent not in obs]
        return [o.name for o in listed]
    assert names('', False) == ['a'] and names('x.fbx', False) == []
    assert names('', True) == ['a', 'a', 'b'] and names('x.fbx', True) == ['a', 'b']
    script = (BLENDER / 'blender-export-pipelines' / 'scripts' / 'export_asset.py').read_text(encoding='utf-8')
    batch_line = '        named += [o for o in obs if o.parent is None or o.parent not in obs]  # Sinter local change'
    assert batch_line in script and script.index(batch_line) < script.index('out = bpy.path.abspath(out)')


def test_the_blender_pack_records_its_local_changes_and_no_machine_takes_it():
    source = (BLENDER / 'SOURCE.md').read_text(encoding='utf-8')
    assert '`blender-export-pipelines/scripts/export_asset.py`' in source and '`blender-core/SKILL.md`' in source
    assert (BLENDER / 'blender-core' / 'SKILL.md').read_text(encoding='utf-8').count('Sinter local change') == 2
    assert not (BLENDER / 'blender-workflow-recipes').exists()
    for path in sorted((ROOT / 'machines').glob('*.json')):
        assert 'blender' not in json.loads(path.read_text(encoding='utf-8')).get('third_party', []), path.name
