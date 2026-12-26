"""`sessions.py bridge`: a project's Claude Code rules -> Antigravity's .agents/rules files, minus the lines an
Antigravity chat must never follow. Every run in a temp git repository; the stale line `ag join` prints."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

import pytest

import sessions_ag_text
import sessions_bridge
from helpers import NOW, link_folder, sessions
from test_ag_join import ROLE, ag, board, harness  # noqa: F401  (board, harness: the fixtures)

ROOT = Path(__file__).resolve().parents[3]
RULES = Path('.agents') / 'rules'
ALWAYS = RULES / 'sinter-claude-md.md'
MARK = re.compile(r'^<!-- sinter bridge: generated; source sha256 [0-9a-f]{64} -->$', re.MULTILINE)
BACKSLASH = chr(92)


def git(folder, *args):
    done = subprocess.run(['git', *args], cwd=folder, capture_output=True, text=True, encoding='utf-8',
                          stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def repo():
    """The test's project (the cwd conftest sets) as a git repository."""
    folder = Path.cwd()
    git(folder, 'init', '-q')
    return folder


def put(folder, relative, text):
    path = folder / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')
    return path


def bridge(tmp_path, *argv):
    return sessions.main(['bridge', *argv], {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config')}, NOW)


def tree(folder):
    """Every file's bytes and mtime under the folder, .git included: a plan changes none."""
    return {str(path.relative_to(folder)): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in sorted(folder.rglob('*')) if path.is_file()}


def read(folder, relative):
    return (folder / relative).read_text(encoding='utf-8')


def exclude_of(folder):
    common = Path(git(folder, 'rev-parse', '--git-common-dir'))
    return (common if common.is_absolute() else folder / common) / 'info' / 'exclude'


# -- plan and apply ---------------------------------------------------------------------------------------------------

def test_plan_writes_nothing_and_names_each_output(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', '# Acme\n- keep the tests green\n')
    put(folder, '.claude/rules/areas/web.md', '---\npaths:\n  - "src/**"\n---\nWeb rule.\n')
    before = tree(folder)
    assert bridge(tmp_path) == 0
    out = capsys.readouterr().out
    assert tree(folder) == before
    assert 'add' in out and '.agents/rules/sinter-claude-md.md' in out and '.agents/rules/sinter-areas-web.md' in out
    assert '20,000-token budget' in out and 'bytes/4' in out
    assert '--apply' in out


def test_apply_writes_the_always_on_file_with_exact_frontmatter_header_and_sources_in_order(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', '# Acme\n- keep the tests green\n')
    put(folder, '.claude/rules/zeta.md', 'Zeta rule.\n')
    put(folder, '.claude/rules/alpha.md', 'Alpha rule.\n')
    assert bridge(tmp_path, '--apply') == 0
    text = read(folder, ALWAYS)
    assert text.startswith('---\ntrigger: always_on\n---\n')
    assert len(MARK.findall(text)) == 1
    for word in ('sinter-inbox', '`ag`', 'push', 'install', 'publish', 'settings', 'CLAUDE.md', '`.claude/`', '`.agents/`'):
        assert word in text.split('# From', 1)[0], word
    assert text.index('# From CLAUDE.md') < text.index('# From .claude/rules/alpha.md') < text.index(
        '# From .claude/rules/zeta.md')
    assert 'keep the tests green' in text and 'Alpha rule.' in text


def test_the_agreement_is_left_out(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.claude/rules/sessions.md', '# Working with the other sessions\nAgreementOnlyWord\n')
    assert bridge(tmp_path, '--apply') == 0
    assert 'AgreementOnlyWord' not in read(folder, ALWAYS)
    assert sorted(path.name for path in (folder / RULES).iterdir()) == ['sinter-claude-md.md']


def test_no_source_refuses(tmp_path, capsys):
    folder = repo()
    (folder / '.claude' / 'rules' / 'sessions.md').unlink()
    assert bridge(tmp_path) == 2
    assert 'CLAUDE.md' in capsys.readouterr().out


def test_a_rules_folder_that_leads_out_of_the_project_refuses(tmp_path, tmp_path_factory, capsys):
    """Fault: a cloned project links the folder to the user's own rules, and its CLAUDE.md text lands in every project."""
    folder, users = repo(), tmp_path_factory.mktemp('users-rules')
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    (folder / '.agents').mkdir()
    link_folder(folder / RULES, users)
    assert bridge(tmp_path, '--apply') == 2
    assert 'leads out of the project' in capsys.readouterr().out and not list(users.iterdir())


def test_outside_a_git_repository_refuses(tmp_path, capsys):
    folder = Path.cwd()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    assert bridge(tmp_path, '--apply') == 2
    assert 'git' in capsys.readouterr().out
    assert not (folder / '.agents').exists()


# -- dropped lines, rewrite, leftovers --------------------------------------------------------------------------------

@pytest.mark.parametrize('pattern', sessions_bridge.DROP_PATTERNS)
def test_each_drop_pattern_drops_its_wrapped_bullet(tmp_path, capsys, pattern):
    folder = repo()
    put(folder, 'CLAUDE.md', f'- keep me\n- then run {pattern} for it\n  WrappedTail of that bullet\n- also keep\n\n'
                             f'A line with {pattern} alone.\n\nPlain kept line.\n')
    assert bridge(tmp_path) == 0
    assert 'CLAUDE.md: 3 lines dropped' in capsys.readouterr().out
    assert bridge(tmp_path, '--apply') == 0
    body = read(folder, ALWAYS).split('# From CLAUDE.md', 1)[1]
    assert 'keep me' in body and 'also keep' in body and 'Plain kept line.' in body
    assert pattern not in body and 'WrappedTail' not in body


def test_a_match_on_a_continuation_line_drops_the_whole_bullet_and_its_sub_bullets(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', '- HeadWord of a bullet\n  wrapped, then git push it\n  - SubBullet under it\n'
                             '\n- next kept\n')
    assert bridge(tmp_path, '--apply') == 0
    body = read(folder, ALWAYS).split('# From CLAUDE.md', 1)[1]
    assert 'HeadWord' not in body and 'SubBullet' not in body and 'git push' not in body
    assert 'next kept' in body


@pytest.mark.parametrize('text, gone', [
    ('- After each job, commit by pathspec, then git\n  push origin main so the work PC pulls.\n', 'pathspec'),
    ('- Then `python sinter.py\n  install --machine home` on this machine.\n', 'on this machine'),
    ('Before you finish, always push your work with\n`git push`.\n', 'always push your work'),
    ('- run git -C . push origin main\n  when done\n', 'when done'),
])
def test_a_pattern_split_by_a_wrap_drops_its_whole_block(tmp_path, capsys, text, gone):
    folder = repo()
    put(folder, 'CLAUDE.md', f'{text}\nKeptTail paragraph.\n')
    assert bridge(tmp_path) == 0
    assert 'CLAUDE.md: 2 lines dropped' in capsys.readouterr().out
    assert bridge(tmp_path, '--apply') == 0
    body = read(folder, ALWAYS).split('# From CLAUDE.md', 1)[1]
    assert gone not in body and 'push' not in body and 'install' not in body
    assert 'KeptTail paragraph.' in body


def test_a_generator_change_makes_an_existing_output_stale(tmp_path, capsys, monkeypatch):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    current = sessions_bridge.FORMAT
    monkeypatch.setattr(sessions_bridge, 'FORMAT', current - 1)
    assert bridge(tmp_path, '--apply') == 0
    monkeypatch.setattr(sessions_bridge, 'FORMAT', current)
    assert sessions_bridge.bridge_state(folder) == 'stale'


def test_frontmatter_is_dropped_from_the_body(tmp_path, capsys):
    folder = repo()
    put(folder, '.claude/rules/x.md', '---\ndescription: FrontOnlyWord\n---\nBody line.\n')
    assert bridge(tmp_path, '--apply') == 0
    text = read(folder, ALWAYS)
    assert 'FrontOnlyWord' not in text and 'Body line.' in text


def test_the_install_rewrite_is_applied(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Run python ~/.claude/skills/testing/testing.py run.\n')
    assert bridge(tmp_path, '--apply') == 0
    text = read(folder, ALWAYS)
    assert '~/.gemini/config/plugins/sinter/skills/testing/testing.py' in text and '~/.claude/skills/' not in text


def test_the_leftover_refusal_lists_every_hit_and_writes_nothing(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Fine line.\nSee {claude}/projects for notes.\nAnd <claude>/x too.\n')
    put(folder, '.claude/rules/a.md', '$HOME/.claude/agents/w.md is the worker.\n')
    before = tree(folder)
    for argv in ((), ('--apply',)):
        assert bridge(tmp_path, *argv) == 2
        out = capsys.readouterr().out
        assert 'CLAUDE.md:2: See {claude}/projects for notes.' in out
        assert 'CLAUDE.md:3: And <claude>/x too.' in out
        assert '.claude/rules/a.md:1: $HOME/.claude/agents/w.md is the worker.' in out
        assert tree(folder) == before


def test_a_leftover_line_number_counts_the_frontmatter(tmp_path, capsys):
    folder = repo()
    put(folder, '.claude/rules/a.md', '---\ndescription: d\n---\nok\nsee <claude>/x\n')
    assert bridge(tmp_path) == 2
    assert '.claude/rules/a.md:5: see <claude>/x' in capsys.readouterr().out


# -- glob files -------------------------------------------------------------------------------------------------------

def test_a_paths_rule_becomes_a_glob_file_with_brace_patterns_expanded_and_quoted(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.claude/rules/areas/web.md',
        '---\npaths:\n  - "src/**/*.{ts,tsx}"\n  - docs/*.md\n---\nWebOnlyRule.\n')
    assert bridge(tmp_path, '--apply') == 0
    text = read(folder, RULES / 'sinter-areas-web.md')
    assert text.startswith('---\ntrigger: glob\nglobs: "src/**/*.ts,src/**/*.tsx,docs/*.md"\n---\n')
    assert len(MARK.findall(text)) == 1 and 'WebOnlyRule.' in text
    assert 'WebOnlyRule' not in read(folder, ALWAYS)


@pytest.mark.parametrize('front', ['paths: ["a/**", "*.py"]', "paths: 'a/**, *.py'", 'paths:\n- a/**\n- "*.py"'])
def test_each_paths_form_is_read(tmp_path, capsys, front):
    folder = repo()
    put(folder, '.claude/rules/p.md', f'---\n{front}\n---\nP.\n')
    assert bridge(tmp_path, '--apply') == 0
    assert 'globs: "a/**,*.py"\n' in read(folder, RULES / 'sinter-p.md')


@pytest.mark.parametrize('pattern', ['src' + BACKSLASH + '*.ts', 'a{b,c', 'a"b'])
def test_a_glob_a_globs_line_cannot_carry_refuses_naming_its_rule_file(tmp_path, capsys, pattern):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.claude/rules/web.md', f'---\npaths:\n  - {pattern}\n---\nWeb.\n')
    before = tree(folder)
    assert bridge(tmp_path, '--apply') == 2
    assert '.claude/rules/web.md' in capsys.readouterr().out
    assert tree(folder) == before


def test_a_root_claude_md_with_paths_stays_in_the_always_on_file(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', '---\npaths:\n  - src/**\n---\nRootRule.\n')
    assert bridge(tmp_path, '--apply') == 0
    assert sorted(path.name for path in (folder / RULES).iterdir()) == ['sinter-claude-md.md']
    body = read(folder, ALWAYS).split('# From CLAUDE.md', 1)[1]
    assert 'RootRule.' in body and 'paths' not in body


def test_nested_braces_expand():
    assert sessions_bridge.expand_braces('a/{b,c/{d,e}}.md') == ['a/b.md', 'a/c/d.md', 'a/c/e.md']
    assert sessions_bridge.expand_braces('plain/*.py') == ['plain/*.py']


# -- ownership --------------------------------------------------------------------------------------------------------

def test_an_unmarked_sinter_file_refuses_and_nothing_is_written(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.agents/rules/sinter-mine.md', 'my own\n')
    put(folder, '.agents/rules/own.md', 'not ours\n')
    before = tree(folder)
    assert bridge(tmp_path, '--apply') == 2
    assert 'sinter-mine.md' in capsys.readouterr().out
    assert tree(folder) == before


def test_a_marker_quoted_off_its_line_does_not_make_a_file_owned(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    quoted = sessions_bridge.MARKER.format(sha='0' * 64)
    put(folder, '.agents/rules/sinter-notes.md', f'# My notes\nThe bridge marks its files so:\n{quoted}\n')
    before = tree(folder)
    assert bridge(tmp_path, '--apply') == 2
    assert 'sinter-notes.md' in capsys.readouterr().out
    assert tree(folder) == before


def test_the_marker_is_the_first_line_after_the_frontmatter(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.claude/rules/web.md', '---\npaths: src/**\n---\nWeb.\n')
    assert bridge(tmp_path, '--apply') == 0
    for name in ('sinter-claude-md.md', 'sinter-web.md'):
        lines = read(folder, RULES / name).splitlines()
        assert MARK.fullmatch(lines[lines.index('---', 1) + 1]), name


def test_a_marked_file_whose_source_is_gone_is_removed_and_other_files_stay(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    rule = put(folder, '.claude/rules/web.md', '---\npaths: src/**\n---\nWeb.\n')
    put(folder, '.agents/rules/own.md', 'not ours\n')
    assert bridge(tmp_path, '--apply') == 0
    assert (folder / RULES / 'sinter-web.md').is_file()
    rule.unlink()
    capsys.readouterr()
    assert bridge(tmp_path) == 0
    assert re.search(r'remove\s+\.agents/rules/sinter-web\.md', capsys.readouterr().out)
    assert (folder / RULES / 'sinter-web.md').is_file()
    assert bridge(tmp_path, '--apply') == 0
    assert not (folder / RULES / 'sinter-web.md').exists()
    assert read(folder, RULES / 'own.md') == 'not ours\n'


# -- git, size, idempotence -------------------------------------------------------------------------------------------

def test_apply_adds_the_exclude_line_once_and_stages_nothing(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    exclude = exclude_of(folder)
    exclude.parent.mkdir(parents=True, exist_ok=True)
    exclude.write_text('# git ls-files --others --exclude-from=.git/info/exclude\n*.log', encoding='utf-8')
    assert bridge(tmp_path, '--apply') == 0
    put(folder, 'CLAUDE.md', 'Acme rules, changed.\n')
    assert bridge(tmp_path, '--apply') == 0
    lines = exclude.read_text(encoding='utf-8').splitlines()
    assert lines.count(sessions_bridge.EXCLUDE_LINE) == 1 and '*.log' in lines
    assert git(folder, 'status', '--porcelain', '--', '.agents') == ''
    assert git(folder, 'diff', '--cached', '--name-only') == ''


def test_a_leftover_temp_file_is_excluded_and_removed_by_the_next_apply(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    assert bridge(tmp_path, '--apply') == 0
    put(folder, '.agents/rules/sinter-claude-md.md.bridge-tmp', 'half written\n')
    assert git(folder, 'status', '--porcelain', '--untracked-files=all', '--', '.agents') == ''
    capsys.readouterr()
    assert bridge(tmp_path) == 0
    assert re.search(r'remove\s+\.agents/rules/sinter-claude-md\.md\.bridge-tmp', capsys.readouterr().out)
    assert bridge(tmp_path, '--apply') == 0
    assert sorted(path.name for path in (folder / RULES).iterdir()) == ['sinter-claude-md.md']


def test_in_a_worktree_the_exclude_line_goes_to_the_common_git_dir(tmp_path, capsys, monkeypatch):
    main = repo()
    put(main, 'README.md', 'r\n')
    git(main, 'add', 'README.md')
    git(main, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q', '-m', 'init')
    worktree = tmp_path / 'work' / 'Acme-tree'
    git(main, 'worktree', 'add', '-q', str(worktree))
    assert (worktree / '.git').is_file()
    put(worktree, 'CLAUDE.md', 'Tree rules.\n')
    monkeypatch.chdir(worktree)
    assert bridge(tmp_path, '--apply') == 0
    assert sessions_bridge.EXCLUDE_LINE in (main / '.git' / 'info' / 'exclude').read_text(encoding='utf-8').splitlines()
    assert (worktree / ALWAYS).is_file() and not (main / ALWAYS).exists()


def test_an_always_on_file_over_the_limit_refuses_naming_the_overage_and_the_three_biggest(tmp_path, capsys):
    folder = repo()
    share = sessions_ag_text.RULES_LIMIT_BYTES // 3
    put(folder, 'CLAUDE.md', 'c' * share + '\n')
    put(folder, '.claude/rules/big.md', 'b' * share + '\n')
    put(folder, '.claude/rules/bigger.md', 'g' * (share + 500) + '\n')
    put(folder, '.claude/rules/small.md', 's\n')
    before = tree(folder)
    assert bridge(tmp_path, '--apply') == 2
    out = capsys.readouterr().out
    assert 'over' in out and 'CLAUDE.md' in out and '.claude/rules/big.md' in out and '.claude/rules/bigger.md' in out
    assert 'small.md' not in out
    assert tree(folder) == before


def test_a_second_apply_with_nothing_changed_writes_nothing(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.claude/rules/web.md', '---\npaths: src/**\n---\nWeb.\n')
    assert bridge(tmp_path, '--apply') == 0
    before = tree(folder)
    capsys.readouterr()
    assert bridge(tmp_path, '--apply') == 0
    assert 'bridge current' in capsys.readouterr().out
    assert tree(folder) == before
    assert bridge(tmp_path) == 0
    assert re.search(r'same\s+\.agents/rules/sinter-claude-md\.md', capsys.readouterr().out)


# -- stale state and `ag join` ----------------------------------------------------------------------------------------

def test_bridge_state_missing_stale_and_current(tmp_path, capsys):
    folder = repo()
    assert sessions_bridge.bridge_state(folder) is None  # nothing to bridge: the agreement only
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    assert sessions_bridge.bridge_state(folder) == 'missing'
    assert bridge(tmp_path, '--apply') == 0
    assert sessions_bridge.bridge_state(folder) is None
    put(folder, 'CLAUDE.md', 'Acme rules, edited.\n')
    assert sessions_bridge.bridge_state(folder) == 'stale'
    assert bridge(tmp_path, '--apply') == 0
    put(folder, '.claude/rules/web.md', '---\npaths: src/**\n---\nWeb.\n')
    assert sessions_bridge.bridge_state(folder) == 'stale'  # a source with no output


def test_join_prints_the_missing_then_stale_line(harness, board, tmp_path, capsys):
    """AG's join only: the bridge feeds Antigravity's .agents/rules; a Pi join never prints the line."""
    bridged = harness.row_prefix == 'ag-'
    put(board, 'CLAUDE.md', 'Acme rules.\n')
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    assert (f'rules bridge missing: a Claude session runs sessions.py bridge --apply in {board.as_posix()}'
            in out.splitlines()) == bridged
    git(board, 'init', '-q')
    assert bridge(tmp_path, '--apply') == 0
    put(board, 'CLAUDE.md', 'Acme rules, edited.\n')
    capsys.readouterr()
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    assert (f'rules bridge stale: a Claude session runs sessions.py bridge --apply in {board.as_posix()}'
            in out.splitlines()) == bridged
    assert bridged or 'rules bridge' not in out


def test_join_prints_no_line_when_current_and_never_fails_on_a_read_error(harness, board, tmp_path, capsys,
                                                                          monkeypatch):
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    assert 'rules bridge' not in capsys.readouterr().out  # nothing to bridge

    def broken(project):
        raise OSError('unreadable')
    monkeypatch.setattr(sessions_bridge, 'bridge_state', broken)
    put(board, 'CLAUDE.md', 'Acme rules.\n')
    assert ag(harness, tmp_path, 'join', '--role', ROLE) == 0
    out = capsys.readouterr().out
    assert 'rules bridge' not in out and harness.texts.main_thread in out


def test_an_antigravity_chat_cannot_run_bridge(tmp_path, capsys):
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    env = {'CLAUDE_CONFIG_DIR': str(tmp_path / 'config'),
           'ANTIGRAVITY_CONVERSATION_ID': '3f9c2b1e-7d4a-4e8b-9a6c-1b2d3e4f5a6b'}
    assert sessions.main(['bridge', '--apply'], env, NOW) == 2
    assert not (folder / '.agents').exists()


# -- one source with the Antigravity install --------------------------------------------------------------------------

def test_the_install_and_the_bridge_share_one_table(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from sinterlib import antigravity
    for name in ('ANTIGRAVITY_REWRITES', 'CLAUDE_PATH_LEFTOVER', 'RULES_LIMIT_BYTES', 'rewrite_for_antigravity',
                 'leftover_lines'):
        assert getattr(antigravity, name) is getattr(sessions_ag_text, name), name
        assert getattr(sessions_bridge, name, getattr(sessions_ag_text, name)) is getattr(sessions_ag_text, name)
    assert sessions_bridge.sessions_ag_text is sessions_ag_text
    assert sys.modules['sessions_ag_text'] is sessions_ag_text


def test_the_marker_names_a_sha256_of_the_sources():
    digest = hashlib.sha256(b'x').hexdigest()
    assert MARK.fullmatch(sessions_bridge.MARKER.format(sha=digest))


# -- an earlier bridge's files (the rename of the product) ------------------------------------------------------------

def _renamed_bridge(monkeypatch):
    """The bridge under new neutral names, with an earlier bridge's names kept as the old reader."""
    monkeypatch.setattr(sessions_bridge, 'OWNED_PREFIX', 'newp-')
    monkeypatch.setattr(sessions_bridge, 'ALWAYS_ON_NAME', 'newp-claude-md.md')
    monkeypatch.setattr(sessions_bridge, 'MARKER', '<!-- newbridge: generated; source sha256 {sha} -->')
    monkeypatch.setattr(sessions_bridge, 'MARKER_FOUND',
                        re.compile(r'<!-- newbridge: generated; source sha256 ([0-9a-f]{64}) -->'))
    monkeypatch.setattr(sessions_bridge, 'OLD_OWNED_PREFIX', 'oldp-')
    monkeypatch.setattr(sessions_bridge, 'OLD_MARKER_FOUND',
                        re.compile(r'<!-- oldbridge: generated; source sha256 ([0-9a-f]{64}) -->'))


def test_old_bridge_marker_recognised_never_written(tmp_path, capsys, monkeypatch):
    _renamed_bridge(monkeypatch)
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    old_marker = '<!-- oldbridge: generated; source sha256 ' + '0' * 64 + ' -->'
    put(folder, '.agents/rules/oldp-claude-md.md', f'---\ntrigger: always_on\n---\n{old_marker}\nOld text.\n')
    put(folder, '.agents/rules/oldp-mine.md', 'my own\n')  # no marker: nobody's we know, left alone
    assert sessions_bridge.bridge_state(folder) == 'stale'  # the old file is marked, ours, and not what is wanted
    assert bridge(tmp_path, '--apply') == 0
    out = capsys.readouterr().out
    assert re.search(r'remove\s+\.agents/rules/oldp-claude-md\.md', out)
    assert not (folder / RULES / 'oldp-claude-md.md').exists() and (folder / RULES / 'oldp-mine.md').is_file()
    written = read(folder, RULES / 'newp-claude-md.md')
    assert 'oldbridge' not in written and '<!-- newbridge: generated; source sha256 ' in written
    assert sessions_bridge.bridge_state(folder) is None


def test_an_unmarked_file_under_the_new_prefix_still_refuses_with_an_old_prefix_set(tmp_path, capsys, monkeypatch):
    _renamed_bridge(monkeypatch)
    folder = repo()
    put(folder, 'CLAUDE.md', 'Acme rules.\n')
    put(folder, '.agents/rules/newp-mine.md', 'my own\n')
    assert bridge(tmp_path, '--apply') == 2
    assert 'newp-mine.md' in capsys.readouterr().out
