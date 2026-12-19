"""budget items (j550 T2): the widened always-loaded set, `@` imports, guides, start folders, the Verdict."""
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import knowledge_budget as budget
import knowledge_budget_files
import knowledge_budget_imports as imports

TEXT = 'word ' * 70  # 350 characters = 100 tokens
LOOSE = budget.limits(rule=10**6, read=10**6, always=10**6, index=10**6)


def put(root: Path, relative: str, text: str) -> Path:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def rule(root: Path, relative: str, paths=None, body=TEXT) -> Path:
    head = '---\npaths:\n' + ''.join(f'  - "{pattern}"\n' for pattern in paths) + '---\n' if paths else ''
    return put(root, relative, head + body)


@pytest.fixture
def root(tmp_path) -> Path:
    """A project root one level below tmp_path, so a test can put files above it."""
    folder = tmp_path / 'proj'
    folder.mkdir()
    return folder


@pytest.fixture
def opened(monkeypatch):
    """Every path read_inside opens (os.open in knowledge_budget_files), normcased realpaths."""
    seen: list[str] = []
    real_open = os.open

    def recording(path, flags, *args, **kwargs):
        seen.append(os.path.normcase(os.path.realpath(path)))
        return real_open(path, flags, *args, **kwargs)
    monkeypatch.setattr(knowledge_budget_files.os, 'open', recording)
    return seen


def files_of(root: Path) -> list[str]:
    return sorted(path.relative_to(root).as_posix() for path in root.rglob('*') if path.is_file()
                  and '.git' not in path.relative_to(root).parts)


def verdict(root: Path, kinds=budget.KINDS, files='all', gate=True, limit=LOOSE, **extra) -> budget.Verdict:
    listed = files_of(root) if files == 'all' else files
    return budget.items(root, frozenset(kinds), listed, start_folders_gate=gate, limit=limit, **extra)


def one(found: budget.Verdict, kind: str, root_label: str = '.') -> budget.Item:
    matches = [item for item in found.items if item.kind == kind and item.root == root_label]
    assert len(matches) == 1, matches
    return matches[0]


def parts(item: budget.Item) -> list[str]:
    return [line.split('\t')[0] for line in item.detail.splitlines()]


# --- imports ----------------------------------------------------------------------------------------------------

def test_an_import_counts_once_and_a_missing_one_is_skipped(root):
    put(root, 'CLAUDE.md', '# P\n@docs/a.md and again @docs/a.md\n@docs/missing.md\n')
    put(root, 'docs/a.md', TEXT + '@b.md\n')
    put(root, 'docs/b.md', TEXT + '@a.md\n')  # cycle back to a.md
    always = one(verdict(root, kinds={'always'}, files=None), 'always')
    assert parts(always) == ['CLAUDE.md', 'docs/a.md', 'docs/b.md']
    assert always.size == budget.tokens('# P\n@docs/a.md and again @docs/a.md\n@docs/missing.md\n') \
        + budget.tokens(TEXT + '@b.md\n') + budget.tokens(TEXT + '@a.md\n')


def test_an_import_in_a_code_span_or_fence_is_no_import(root):
    put(root, 'CLAUDE.md', '# P\nsee `@docs/a.md` here\n```\n@docs/b.md\n```\n')
    put(root, 'docs/a.md', TEXT)
    put(root, 'docs/b.md', TEXT)
    assert parts(one(verdict(root, kinds={'always'}, files=None), 'always')) == ['CLAUDE.md']


def test_a_long_unmatched_backtick_run_is_scanned_in_linear_time():
    # A backreference regex took ~10 s on 1,200 backticks, holding the GIL past the start child's deadline.
    line = 'x' + '`' * 5000 + ' @a.md ' + '` `` ' * 2000
    started = time.monotonic()
    assert imports.imports_written(line) == ['a.md']
    assert time.monotonic() - started < 1.0


def test_imports_stop_at_the_depth_given(root):
    for number in range(4):
        put(root, f'f{number}.md', f'@f{number + 1}.md\n')
    put(root, 'f4.md', 'end\n')
    found, _ = imports.resolve(root / 'f0.md', root, 2, 1 << 20)
    assert [path.name for path in found] == ['f1.md', 'f2.md']


def test_imports_outside_the_root_are_listed_as_written_and_never_opened(root, opened):
    put(root.parent, 'secret.md', TEXT)
    put(root, 'CLAUDE.md', '# P\n@~/secret.md\n@../secret.md\n')
    found = verdict(root, kinds={'always'}, files=None)
    assert found.outside_imports == ('~/secret.md', '../secret.md')
    assert os.path.normcase(os.path.realpath(root.parent / 'secret.md')) not in opened
    assert all(path.startswith(os.path.normcase(os.path.realpath(root))) for path in opened)


def test_a_rule_file_linked_out_of_the_root_is_never_opened(root, opened):
    outside = put(root.parent, 'shared.md', TEXT)
    link = root / '.claude' / 'rules' / 'shared.md'
    link.parent.mkdir(parents=True)
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip('no symlink rights here')
    found = verdict(root, kinds={'rule-file', 'always'}, files=None)
    assert [item for item in found.items if item.kind == 'rule-file'] == []
    assert os.path.normcase(os.path.realpath(outside)) not in opened


# --- always-loaded and guides -----------------------------------------------------------------------------------

def test_agents_md_is_always_loaded_when_no_claude_md_and_is_then_no_guide(root):
    put(root, 'AGENTS.md', TEXT)
    found = verdict(root)
    assert parts(one(found, 'always')) == ['AGENTS.md']
    assert [item for item in found.items if item.kind == 'guide'] == []


def test_agents_md_is_a_guide_not_always_loaded_when_claude_md_exists(root):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, 'AGENTS.md', TEXT)
    found = verdict(root)
    assert parts(one(found, 'always')) == ['CLAUDE.md']
    guide = one(found, 'guide')
    assert (guide.subject, guide.size, guide.limit_name) == ('AGENTS.md', budget.tokens(TEXT), 'ALWAYS_TOKENS')


def test_a_claude_md_above_the_root_stops_the_fallback_and_is_never_opened(root, opened):
    put(root.parent, 'CLAUDE.md', TEXT)
    put(root, 'AGENTS.md', TEXT)
    found = verdict(root)
    assert parts(one(found, 'always')) == []
    assert one(found, 'guide').subject == 'AGENTS.md'
    assert os.path.normcase(os.path.realpath(root.parent / 'CLAUDE.md')) not in opened


def test_claude_local_md_and_dot_claude_claude_md_are_priced(root):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, '.claude/CLAUDE.md', TEXT)
    put(root, 'CLAUDE.local.md', TEXT + '@notes.md\n')
    put(root, 'notes.md', TEXT)
    assert parts(one(verdict(root, files=None), 'always')) == ['CLAUDE.md', '.claude/CLAUDE.md', 'CLAUDE.local.md',
                                                               'notes.md']


def test_a_claude_md_block_comment_is_not_priced_unless_in_a_fence(root):
    shown = '# P\n```\n<!-- in a fence: loaded -->\n```\n'
    put(root, 'CLAUDE.md', '# P\n<!-- maintainer notes\n' + TEXT + '\n-->\n```\n<!-- in a fence: loaded -->\n```\n')
    assert one(verdict(root, kinds={'always'}, files=None), 'always').size == budget.tokens(shown)


def test_agents_override_is_priced_in_place_of_agents_md(root):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, 'sub/AGENTS.md', 'short\n')
    put(root, 'sub/AGENTS.override.md', TEXT)
    guides = [item for item in verdict(root).items if item.kind == 'guide']
    assert [(item.subject, item.size) for item in guides] == [('sub/AGENTS.override.md', budget.tokens(TEXT))]


def test_a_guide_includes_its_in_root_imports(root):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, 'AGENTS.md', TEXT + '@docs/more.md\n')
    put(root, 'docs/more.md', TEXT)
    guide = one(verdict(root), 'guide')
    assert parts(guide) == ['AGENTS.md', 'docs/more.md']
    assert guide.size == budget.tokens(TEXT + '@docs/more.md\n') + budget.tokens(TEXT)


def test_a_rule_without_parseable_paths_is_always_loaded_with_its_problem(root):
    put(root, '.claude/rules/typo.md', '---\npaths: [src/**\n---\n' + TEXT)
    always = one(verdict(root, files=None), 'always')
    assert always.rule_files == ('.claude/rules/typo.md',)
    assert 'does not parse' in always.detail


# --- unpriced, start-line mode, deadline ------------------------------------------------------------------------

def test_a_rule_file_not_utf8_is_unpriced(root):
    put(root, '.claude/rules/a.md', 'x')
    (root / '.claude/rules/a.md').write_bytes(b'\xff\xfe bad')
    assert verdict(root, files=None).unpriced == ('not UTF-8: .claude/rules/a.md',)


def test_an_unreadable_rules_folder_is_unpriced(root, monkeypatch):
    rule(root, '.claude/rules/a.md')

    def refuse(path):
        raise PermissionError(13, 'denied')
    monkeypatch.setattr(budget.os, 'scandir', refuse)
    assert verdict(root, files=None).unpriced == ('rules folder unreadable: .claude/rules',)


def test_start_line_mode_prices_no_reads_and_runs_no_subprocess(root, monkeypatch):
    rule(root, '.claude/rules/a.md', ['src/**'])
    put(root, 'src/x.py', 'x\n')
    calls = []
    monkeypatch.setattr(subprocess, 'Popen', lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: calls.append(args))
    found = budget.items(root, budget.KINDS, None, limit=budget.limits(read=1))
    assert calls == []
    assert not found.reads_complete
    assert {item.kind for item in found.items} == {'rule-file', 'always', 'index'}


def test_a_read_over_names_its_rule_files_pattern_and_match_count(root):
    rule(root, '.claude/rules/a.md', ['src/**'])
    rule(root, '.claude/rules/b.md', ['src/net/*.py', 'lib/**'])
    put(root, 'src/net/socket.py', 'x\n')
    put(root, 'src/ui/view.py', 'x\n')
    found = verdict(root, kinds={'read'}, limit=budget.limits(read=150))
    reads = [item for item in found.items if item.kind == 'read']
    assert [item.subject for item in reads] == ['src/net/socket.py']
    assert reads[0].detail.splitlines() == ['.claude/rules/a.md\tsrc/**\t2', '.claude/rules/b.md\tsrc/net/*.py\t1']
    assert found.reads_complete


def test_reads_stop_at_the_deadline(root):
    rule(root, '.claude/rules/a.md', ['src/**'])
    for number in range(5):
        put(root, f'src/f{number}.py', 'x\n')
    ticks = iter(range(100))
    found = verdict(root, kinds={'read'}, files=[f'src/f{number}.py' for number in range(5)],
                    limit=budget.limits(read=1), deadline=2, clock=lambda: next(ticks))
    assert not found.reads_complete
    assert len([item for item in found.items if item.kind == 'read']) == 2


# --- start folders ----------------------------------------------------------------------------------------------

def test_a_read_under_a_start_folder_loads_its_claude_md(root):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, 'app/CLAUDE.md', TEXT)
    put(root, 'app/main.py', 'x\n')
    found = verdict(root, kinds={'read'}, limit=budget.limits(read=50))
    read = [item for item in found.items if item.kind == 'read' and item.root == '.' and item.subject == 'app/main.py']
    assert read and read[0].rule_files == ('app/CLAUDE.md',)


def test_a_start_folder_is_priced_as_its_own_root(root):
    put(root, 'CLAUDE.md', '# P\n')
    rule(root, 'app/.claude/rules/big.md', body=TEXT * 3)
    found = verdict(root, kinds={'rule-file', 'always'}, limit=budget.limits(rule=200, always=10**6))
    item = one(found, 'rule-file', 'app')
    assert (item.subject, item.over) == ('app/.claude/rules/big.md', True)
    assert one(found, 'always', 'app').rule_files == ('app/.claude/rules/big.md',)


@pytest.mark.parametrize('gate', [False, True])
def test_an_unreadable_start_folder_is_a_note_without_the_gate_and_unpriced_with_it(root, gate):
    put(root, 'CLAUDE.md', '# P\n')
    put(root, 'app/.claude/rules/a.md', 'x')
    (root / 'app/.claude/rules/a.md').write_bytes(b'\xff bad')
    found = verdict(root, gate=gate)
    line = 'start folder not priced: app (not UTF-8: app/.claude/rules/a.md)'
    assert (found.unpriced, found.notes) == (((line,), ()) if gate else ((), (line,)))


@pytest.mark.parametrize('gate', [False, True])
def test_start_folders_past_the_cap_are_a_note_with_or_without_the_gate(root, gate):
    # Ruling R3: past START_FOLDERS_MAX is a pricing limit, never exit 2.
    put(root, 'one/CLAUDE.md', TEXT)
    put(root, 'two/CLAUDE.md', TEXT)
    found = verdict(root, gate=gate, limit=budget.limits(start_folders=1))
    assert 'start folder not priced: two: past START_FOLDERS_MAX' in found.notes and not found.unpriced
    assert {item.root for item in found.items} == {'.', 'one'}


def test_skip_list_and_git_ignored_start_folders_are_skipped_and_counted(root):
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    put(root, '.gitignore', 'build/\n')
    put(root, 'build/CLAUDE.md', TEXT)
    put(root, f'{budget.START_FOLDER_SKIP[0]}/pkg/CLAUDE.md', TEXT)
    put(root, 'app/CLAUDE.md', TEXT)
    listed = knowledge_budget_files.file_list(root, budget.GIT_SECONDS)
    found = verdict(root, files=listed)
    assert found.notes == ('start folders skipped: 2',)
    assert {item.root for item in found.items} == {'.', 'app'}

