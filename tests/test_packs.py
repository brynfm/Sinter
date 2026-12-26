"""`sinter.py packs` (the user, 2026-10-29): is each copy in third-party/ still its source's current text?"""
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World
from sinterlib import packs

NOW = datetime(2026, 10, 29, 9, 0)


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def upstream(tmp: Path) -> Path:
    """A repo standing in for a pack's GitHub origin: one copied skill and one file nobody copies."""
    repo = tmp / 'upstream'
    repo.mkdir()
    git(repo, 'init', '-q', '-b', 'main')
    git(repo, 'config', 'user.email', 'u@example.com')
    git(repo, 'config', 'user.name', 'u')
    git(repo, 'config', 'commit.gpgsign', 'false')
    git(repo, 'config', 'uploadpack.allowFilter', 'true')  # file:// clones then really are blobless
    commit(repo, {'skills/eng/x/SKILL.md': 'x v1\n', 'skills/eng/x/notes.md': 'n\n', 'README.md': 'r1\n'})
    return repo


def commit(repo: Path, files: dict, gone=()) -> str:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding='utf-8')
    for rel in gone:
        git(repo, 'rm', '-r', '-q', rel)
    git(repo, 'add', '-A')
    git(repo, 'commit', '-q', '-m', 'change')
    return git(repo, 'rev-parse', 'HEAD')


def git_pack(world: World, repo: Path, pin: str, name='pack', paths='skills/eng/x\n-> x'):
    world.sinter_file(f'third-party/{name}/LICENSE', 'MIT\n')
    world.sinter_file(f'third-party/{name}/x/SKILL.md', 'x v1\n')
    world.sinter_file(f'third-party/{name}/SOURCE.md', (
        f'# {name}\n\nOrigin: {repo.as_uri()}. Upstream commit {pin}\n(date), copied.\n'
        f'Upstream paths: {paths}\n\n## Local changes\n\nNone.\n'))


def check(world: World):
    return packs.check_all(world.claude, world.sinter / 'third-party', NOW)


def test_a_git_pack_at_upstreams_head_is_current(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    git_pack(world, repo, git(repo, 'rev-parse', 'HEAD'))
    lines, ok = check(world)
    assert ok and lines == [f'pack: current (upstream {git(repo, "rev-parse", "HEAD")[:12]}).']


def test_upstream_moving_without_touching_a_copied_path_is_still_current(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin)
    head = commit(repo, {'README.md': 'r2\n'})
    lines, ok = check(world)
    assert ok and lines == [f'pack: current; upstream moved {pin[:12]} -> {head[:12]} (1 commit), nothing copied '
                            'changed.']


def test_a_change_to_a_copied_path_upstream_is_behind_and_names_the_path(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin)
    head = commit(repo, {'skills/eng/x/SKILL.md': 'x v2\n', 'skills/eng/x/more.md': 'm\n'})
    lines, ok = check(world)
    assert not ok
    assert lines == [f'pack: BEHIND upstream {pin[:12]} -> {head[:12]}: skills/eng/x (2 files changed). Refresh as '
                     'third-party/pack/SOURCE.md says.']


def test_a_copied_path_gone_upstream_is_behind(tmp_path):
    # Upstream renamed or dropped the skill (mattpocock 2026-10: diagnose -> diagnosing-bugs).
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin)
    commit(repo, {'skills/eng/y/SKILL.md': 'y\n'}, gone=['skills/eng/x'])
    lines, ok = check(world)
    assert not ok and 'skills/eng/x (gone upstream)' in lines[0]


def test_an_unreachable_upstream_is_not_called_current(tmp_path):
    world = World(tmp_path)
    git_pack(world, tmp_path / 'no-such-repo', 'a' * 40)
    lines, ok = check(world)
    assert not ok and lines[0].startswith('pack: could not reach upstream')


def test_a_pin_upstream_no_longer_has_is_not_called_current(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    git_pack(world, repo, 'b' * 40)
    lines, ok = check(world)
    assert not ok and lines[0].startswith(f'pack: pinned commit {"b" * 12} is not upstream')


def test_a_pack_with_no_upstream_record_says_it_cannot_be_checked(tmp_path):
    world = World(tmp_path)
    world.sinter_file('third-party/odd/LICENSE', 'MIT\n')
    world.sinter_file('third-party/odd/SOURCE.md', '# odd\n\nOrigin: somewhere.\n')
    lines, ok = check(world)
    assert not ok and lines == ['odd: no upstream commit and paths in its SOURCE.md: cannot be checked.']


# -- plugin packs: rebuilt from the installed plugin and compared, SOURCE.md aside

def plugin(world: World, text: str, version='1.0.0'):
    folder = world.home / 'plugin-cache' / 'superpowers' / version
    (folder / 'skills' / 'brainstorming').mkdir(parents=True)
    (folder / 'skills' / 'brainstorming' / 'SKILL.md').write_text(text, encoding='utf-8')
    (folder / 'LICENSE').write_text('MIT\n', encoding='utf-8')
    world.live_file('plugins/installed_plugins.json', json.dumps({'plugins': {
        'superpowers@claude-plugins-official': [{'installPath': str(folder), 'version': version}]}}))


def plugin_pack(world: World, text: str, version='0.9', local=''):
    world.sinter_file('third-party/superpowers/LICENSE', 'MIT\n')
    world.sinter_file('third-party/superpowers/brainstorming/SKILL.md', text)
    world.sinter_file('third-party/superpowers/SOURCE.md', (
        f'# superpowers\n\nOrigin: plugin `superpowers@claude-plugins-official`, version {version}, copied from an '
        'installed plugin.\n' + local))


LOCAL_CHANGE = ('\n## Local changes\n\n- `brainstorming/SKILL.md`, step two: a rule added, marked `Sinter local change`.'
                '\n')
MARKED = 'Step one.\n\n<!-- Sinter local change --> Confine the test.\n\nStep two.\n'


def test_a_plugin_pack_whose_only_difference_is_a_documented_local_change_is_current(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Step one.\n\nStep two.\n', version='7.0.2')
    plugin_pack(world, MARKED, local=LOCAL_CHANGE)
    lines, ok = check(world)
    assert ok and lines == ['superpowers: current (plugin superpowers@claude-plugins-official 7.0.2).']


def test_a_plugin_pack_with_the_same_change_undocumented_is_behind(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Step one.\n\nStep two.\n', version='7.0.2')
    plugin_pack(world, MARKED)
    lines, ok = check(world)
    assert not ok and 'BEHIND' in lines[0]


def test_a_documented_file_whose_unmarked_text_changed_upstream_is_behind(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Step one, reworded.\n\nStep two.\n', version='7.0.3')
    plugin_pack(world, MARKED, local=LOCAL_CHANGE)
    lines, ok = check(world)
    assert not ok and 'BEHIND' in lines[0]


REPLACED_LINE = 'See references/page.md for more.'
UPSTREAM_TEXT = f'Step one.\n\n{REPLACED_LINE}\n\nStep two.\n'
REPLACING_COPY = ('Step one.\n\nSee https://example.com/page (Sinter local change: a link).\n\nStep two.\n\n'
                  '<!-- Sinter local change --> Confine the test.\n')
DELETION = 'Deleted: `brainstorming/references/page.md`\n'
REPLACEMENT = (f'Replaced in `brainstorming/SKILL.md`: sha256 {hashlib.sha256(REPLACED_LINE.encode()).hexdigest()}\n')


@pytest.mark.parametrize('case, current', [
    ({}, True),
    ({'text': UPSTREAM_TEXT.replace('for more', 'first')}, False),  # upstream edits the replaced line
    ({'text': UPSTREAM_TEXT.replace(REPLACED_LINE + '\n\n', '')}, False),  # upstream removes it
    ({'text': f'{UPSTREAM_TEXT}\n{REPLACED_LINE}\n'}, False),  # upstream adds a second one
    ({'text': UPSTREAM_TEXT.replace('two', 'three')}, False),  # another upstream line changes
    ({'text': f'{UPSTREAM_TEXT}\nUpstream names a Sinter local change.\n'}, False),
    ({'notes': REPLACEMENT}, False),  # deletion not documented
    ({'copy': UPSTREAM_TEXT}, False),  # the replacement lost in a refresh
    ({'extra': 'brainstorming/references/page.md'}, False),  # the deleted file back in the copy
])
def test_a_documented_deletion_and_replaced_line_are_current_and_any_other_difference_behind(tmp_path, case, current):
    world = World(tmp_path)
    plugin(world, case.get('text', UPSTREAM_TEXT), version='7.0.2')
    references = world.home / 'plugin-cache/superpowers/7.0.2/skills/brainstorming/references'
    references.mkdir()
    (references / 'page.md').write_text('Page.\n', encoding='utf-8')
    plugin_pack(world, case.get('copy', REPLACING_COPY),
                local=LOCAL_CHANGE + '\n' + case.get('notes', DELETION + REPLACEMENT))
    if 'extra' in case:
        world.sinter_file(f'third-party/superpowers/{case["extra"]}', 'Page.\n')
    lines, ok = check(world)
    assert ok is current and ('BEHIND' in lines[0]) is not current
    assert ('re-apply SOURCE.md\'s "Local changes"' in lines[0]) is not current


def test_a_source_note_inside_a_skill_upstream_is_compared_like_any_file(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Text.\n')
    plugin_pack(world, 'Text.\n')
    (world.home / 'plugin-cache/superpowers/1.0.0/skills/brainstorming/SOURCE.md').write_text('New.\n', encoding='utf-8')
    lines, ok = check(world)
    assert not ok and 'BEHIND' in lines[0]


def test_the_cli_hands_copy_plugins_its_from_rows(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Installed.\n')
    plugin_pack(world, 'Old.\n')
    given = tmp_path / 'given'
    for rel, text in {'skills/brainstorming/SKILL.md': 'Given.\n', 'LICENSE': 'MIT\n',
                      '.claude-plugin/plugin.json': '{"name": "superpowers"}'}.items():
        (given / rel).parent.mkdir(parents=True, exist_ok=True)
        (given / rel).write_text(text, encoding='utf-8')
    code, out = world.run('copy-plugins', '--from', 'superpowers', str(given), '7.0.3', 'c' * 40, now=NOW)
    pack = world.sinter / 'third-party' / 'superpowers'
    assert code == 0 and out == 'superpowers: superpowers@claude-plugins-official 7.0.3, 1 skill(s).\n'
    assert (pack / 'brainstorming' / 'SKILL.md').read_text(encoding='utf-8') == 'Given.\n'


def test_a_plugin_pack_with_the_installed_plugins_text_is_current_whatever_its_label(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Use superpowers:brainstorming first.\n', version='7.0.0')
    plugin_pack(world, 'Use brainstorming first.\n')  # the copy rewrites the plugin prefix
    lines, ok = check(world)
    assert ok and lines == ['superpowers: current (plugin superpowers@claude-plugins-official 7.0.0).']


def test_a_plugin_pack_whose_text_differs_from_the_installed_plugin_is_behind(tmp_path):
    world = World(tmp_path)
    plugin(world, 'New text.\n', version='7.0.1')
    plugin_pack(world, 'Old text.\n')
    lines, ok = check(world)
    assert not ok and lines == ['superpowers: BEHIND the installed plugin superpowers@claude-plugins-official 7.0.1: '
                                'python sinter.py copy-plugins.']


def test_where_the_sources_are_listed_no_line_and_no_command_brings_in_a_version_nobody_read(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    world.sinter_file('docs/third-party/sources.json', '{}')
    plugin(world, 'New text.\n', version='7.0.1')
    plugin_pack(world, 'Old text.\n')
    git_pack(world, repo, git(repo, 'rev-parse', 'HEAD'))
    commit(repo, {'skills/eng/x/SKILL.md': 'x v2\n'})
    lines, ok = check(world)
    assert not ok and all('BEHIND' in line and line.endswith('A new version comes with routine package-batch only.') for line in lines)
    code, out = world.run('copy-plugins', now=NOW)
    assert code == 1 and 'takes --from only' in out
    assert (world.sinter / 'third-party/superpowers/brainstorming/SKILL.md').read_text(encoding='utf-8') == 'Old text.\n'


def test_a_plugin_not_installed_here_is_said_and_not_counted_as_behind(tmp_path):
    world = World(tmp_path)
    plugin_pack(world, 'Text.\n')
    lines, ok = check(world)
    assert ok and lines == ['superpowers: superpowers@claude-plugins-official is not installed here: not checked.']


def test_a_plugin_whose_install_folder_is_gone_is_said_and_the_other_packs_still_checked(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    plugin_pack(world, 'Text.\n')
    world.live_file('plugins/installed_plugins.json', json.dumps({'plugins': {'superpowers@claude-plugins-official': [
        {'installPath': str(tmp_path / 'removed'), 'version': '7.0.0'}]}}))
    git_pack(world, repo, git(repo, 'rev-parse', 'HEAD'))
    lines, ok = check(world)
    assert not ok and lines[0].startswith('pack: current') and lines[1].startswith(
        'superpowers: the installed plugin superpowers@claude-plugins-official 7.0.0 could not be read')
    assert json.loads((world.claude / 'sinter' / 'packs-checked.json').read_text(encoding='utf-8'))['ok'] is False


def test_an_installed_plugin_older_than_the_copy_says_update_the_plugin_not_copy_over_it(tmp_path):
    world = World(tmp_path)
    plugin(world, 'Old text.\n', version='6.4.1')
    plugin_pack(world, 'New text.\n', version='7.0.0')
    lines, ok = check(world)
    assert not ok and lines == ['superpowers: the installed plugin superpowers@claude-plugins-official 6.4.1 is older '
                                'than the copy (7.0.0): claude plugin update superpowers@claude-plugins-official, '
                                'then check again.']


def test_where_the_batch_moves_the_copy_an_older_installed_plugin_is_no_fault(tmp_path):
    world = World(tmp_path)
    world.sinter_file('docs/third-party/sources.json', '{}')
    plugin(world, 'Old text.\n', version='7.0.2')
    plugin_pack(world, 'New text.\n', version='7.0.10')
    lines, ok = check(world)
    assert ok and 'claude plugin update' not in lines[0] and '7.0.10, newer than' in lines[0] and 'not compared' in lines[0]


# -- odd inputs: a file as an upstream path, an unreadable listing, a note in another encoding, no login prompts

def test_a_copied_file_changing_upstream_is_behind(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin, paths='README.md -> x/README.md')
    commit(repo, {'README.md': 'r2\n'})
    lines, ok = check(world)
    assert not ok and 'README.md (1 file changed)' in lines[0]


def test_a_path_upstream_cannot_list_is_an_error_not_gone(tmp_path, monkeypatch):
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin)
    commit(repo, {'README.md': 'r2\n'})
    real = packs._git

    def failing_listing(*args, cwd=None):
        if 'ls-tree' in args:
            return subprocess.CompletedProcess(list(args), 128, '', 'fatal: unable to read tree')
        return real(*args, cwd=cwd)
    monkeypatch.setattr(packs, '_git', failing_listing)
    lines, ok = check(world)
    assert not ok and 'gone' not in lines[0] and 'could not list skills/eng/x upstream' in lines[0]


def test_a_source_note_with_a_bom_and_crlf_parses_and_one_not_in_utf8_is_said(tmp_path):
    text = ('Origin: https://github.com/o/r. Upstream commit ' + 'c' * 40 + '\r\nUpstream paths: skills/a -> a\r\n')
    assert packs.parse_source(('﻿' + text).encode('utf-8').decode('utf-8-sig')).paths == ['skills/a']
    world = World(tmp_path)
    world.sinter_file('third-party/odd/LICENSE', 'MIT\n')
    world.sinter_file('third-party/odd/SOURCE.md', b'Origin: \xff\xfe bad\n')
    lines, ok = check(world)
    assert not ok and lines == ['odd: no upstream commit and paths in its SOURCE.md: cannot be checked.']


def test_git_never_asks_for_a_login(monkeypatch):
    # A private or moved repo answers 401: with no helper and no prompt, git fails at once instead of waiting.
    seen = {}

    def record(command, **kwargs):
        seen.update(command=command, env=kwargs['env'])
        return packs.process.Ran(0, '', '')
    monkeypatch.setattr(packs.process, 'run_bounded', record)
    packs._git('ls-remote', 'https://github.com/o/r', 'HEAD')
    assert seen['command'][:3] == ['git', '-c', 'credential.helper=']
    assert seen['env']['GIT_TERMINAL_PROMPT'] == '0' and seen['env']['GCM_INTERACTIVE'] == 'never'


def test_a_record_that_cannot_be_written_is_said_and_the_lines_kept(tmp_path):
    world = World(tmp_path)
    (world.claude / 'sinter' / 'packs-checked.json').mkdir(parents=True)  # a folder where the file goes
    lines, ok = check(world)
    assert not ok and lines[-1].startswith('Could not record this check')


# -- the record of the last check, and install's reminder of the weekly batch

def test_a_check_records_its_date_and_result(tmp_path):
    world = World(tmp_path)
    check(world)
    stamp = json.loads(packs.stamp_path(world.claude).read_text(encoding='utf-8'))
    assert stamp == {'checked': NOW.isoformat(timespec='seconds'), 'ok': True}


@pytest.mark.parametrize('listed, reports, last', [
    (False, [], ''), (True, [], 'none'), (True, ['2026-10-23'], ''), (True, ['2026-10-22'], '2026-10-22'),
    (True, ['2026-10-01', '2026-10-25', 'notes'], ''), (True, ['notes'], 'none'),
])
def test_the_weekly_batch_is_due_seven_days_after_its_last_report_only_where_it_can_run(tmp_path, listed, reports, last):
    world = World(tmp_path)
    if listed:
        world.sinter_file('docs/third-party/sources.json', '{}')
    for name in reports:
        world.sinter_file(f'docs/evidence/package-batch/{name}.md', '')
    line = f'Weekly package batch due (last: {last}): queue routine package-batch.'
    assert packs.reminder(world.sinter, NOW) == ([line] if last else [])


def test_the_cli_prints_each_pack_and_fails_when_one_is_behind(tmp_path):
    world, repo = World(tmp_path), upstream(tmp_path)
    pin = git(repo, 'rev-parse', 'HEAD')
    git_pack(world, repo, pin)
    code, out = world.run('packs', now=NOW)
    assert code == 0 and out.startswith('pack: current')
    commit(repo, {'skills/eng/x/SKILL.md': 'x v2\n'})
    code, out = world.run('packs', now=NOW)
    assert code == 1 and 'BEHIND' in out


def test_every_committed_git_pack_names_its_upstream_commit_and_paths():
    for folder in sorted(path for path in (ROOT / 'third-party').iterdir() if path.is_dir()):
        if folder.name in packs.plugin_copies.PACKS:
            continue
        source = packs.parse_source((folder / 'SOURCE.md').read_text(encoding='utf-8'))
        # j77: sheetjs lives on its own git host, not GitHub
        assert source and source.url.startswith(('https://github.com/', 'https://git.sheetjs.com/')) \
            and len(source.commit) == 40, folder.name
        assert source.paths and all(' ' not in path for path in source.paths), (folder.name, source.paths)


def test_the_path_list_ends_at_the_next_field_and_may_wrap():
    # cloudflare's "Why a copy:" follows its list on the next line; mattpocock's list wraps over several.
    assert packs.parse_source((ROOT / 'third-party' / 'cloudflare' / 'SOURCE.md').read_text(
        encoding='utf-8')).paths == ['skills/security-audit']
    paths = packs.parse_source((ROOT / 'third-party' / 'mattpocock' / 'SOURCE.md').read_text(encoding='utf-8')).paths
    assert len(paths) == 9 and 'skills/productivity/writing-for-agents' in paths
    text = ('Origin: https://github.com/o/r. Upstream commit ' + 'c' * 40 + '\nUpstream paths: skills/a -> a,\n'
            'skills/b -> b\nRefresh: run the tests, then copy x -> y.\n')
    assert packs.parse_source(text).paths == ['skills/a', 'skills/b']


def test_install_shows_the_reminder_in_its_plan(tmp_path):
    world = World(tmp_path)
    assert 'Weekly package batch' not in world.run('install', '--machine', 'home', now=NOW)[1]  # a clone without docs/
    world.sinter_file('docs/third-party/sources.json', '{}')
    code, out = world.run('install', '--machine', 'home', now=NOW)
    assert code == 0 and 'Weekly package batch due (last: none): queue routine package-batch.' in out


HOLDER = ('import subprocess, sys, time\n'
          "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], stdout=sys.stdout, stderr=sys.stderr)\n"
          'time.sleep(20)\n')


def test_git_behind_a_blocked_proxy_stops_at_its_timeout(tmp_path, monkeypatch):
    # E-F5: a grandchild (git-remote-https) holding the output pipe kept subprocess.run waiting past its timeout.
    import sys
    import time
    holder = tmp_path / 'holder.py'
    holder.write_text(HOLDER, encoding='utf-8')
    monkeypatch.setattr(packs, 'GIT_COMMAND', (sys.executable, str(holder)))
    monkeypatch.setattr(packs, 'GIT_TIMEOUT_S', 1)
    started = time.monotonic()
    done = packs._git('ls-remote', '--', 'https://github.com/o/r', 'HEAD')
    assert time.monotonic() - started < 10 and done.returncode != 0


def test_the_origin_goes_to_git_after_a_double_dash(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(packs, '_git', lambda *args, cwd=None: (seen.append(args),
                                                                subprocess.CompletedProcess(args, 1, '', 'no'))[1])
    packs.check_git_pack('p', packs.Source('-uhttps://x', 'c' * 40, ['a']))
    assert seen[0] == ('ls-remote', '--', '-uhttps://x', 'HEAD')
