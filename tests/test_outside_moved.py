"""Before a move's commit: the settled version, and every ban or limit of ours still there or taken away by security."""
import json

import pytest

from outside_upstream import git
from sinterlib import outside_settle
from sinterlib.outside_ours import bans
from test_outside_settle import batch, ready  # noqa: F401  fixtures

PAGE, OTHER = 'skills/tools/x.md', 'rules/other.md'
TEXT = """# x
Install x@1.0.0 first.
- L3 Never run `scripts/hook.mjs`
- Never copied: `a.mjs`,
  `b.mjs` (writes settings)
- plain words
"""


@pytest.fixture
def moved(ready):  # noqa: F811
    """Recorded, its pin moved on its page, nothing committed."""
    root = ready.world.root
    for path, text in ((PAGE, TEXT), (OTHER, 'x is used only here\n'), ('rules/else.md', 'never of another\n'),
                       ('docs/evidence/package-batch/2026-03-03.md', 'the first batch\n')):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding='utf-8')
    ready.world.rows[0].update(pin='', pin_file=PAGE, pin_pattern=r'x@(\d+\.\d+\.\d+)')
    ready.world.save()
    git(root, 'init', '-q')
    git(root, 'add', '-A')
    git(root, 'commit', '-q', '-m', 'before')
    assert ready.settle('--record')[0] == 0
    ready.edit = lambda path, old, new: (root / path).write_text((root / path).read_text(encoding='utf-8').replace(old, new), encoding='utf-8')
    ready.edit(PAGE, '1.0.0', '1.1.0')
    ready.check = lambda: ready.settle_as('--moved', '--only', 'x')
    return ready


def test_a_move_to_the_settled_version_with_every_ban_kept_may_be_committed(moved):
    moved.edit(PAGE, 'plain words', 'other words')
    moved.edit('rules/else.md', 'never of another\n', '')
    assert moved.check() == (0, 'x: at 1.1.0, may be committed\n')


@pytest.mark.parametrize('path, old, new, line', [
    (PAGE, '- L3 Never run `scripts/hook.mjs`\n', '', 3), (PAGE, 'Never run', 'Run', 3), (PAGE, '`b.mjs`', '`c.mjs`', 5), (OTHER, 'only ', '', 1),
])
def test_a_ban_of_ours_that_went_is_refused_until_security_names_its_line(moved, path, old, new, line):
    moved.edit(path, old, new)
    code, out = moved.check()
    assert code == 1 and f'  our line {path}:{line} is gone or changed: ' in out and '1 lines of ours' in out
    moved.ruling(our_lines=[{'path': path, 'line': line + 1}])
    assert moved.check()[0] == 1
    moved.ruling(our_lines=[{'path': path, 'line': line}])
    assert moved.check()[0] == 0


@pytest.mark.parametrize('line', [
    "- `shutil.copytree(a, b, ignore=shutil.ignore_patterns('publish.mjs'))`", "- on the user's yes, `npm install -g x`",
    "Its reference starts the user's product: ask the user first.", "Skip GitHub's source archives.", '- `--exclude tests`',
    '- telemetry is disabled', '- `x` blocks the upload', '- deletes its cache', '- leave out `hooks/`', '- confirm each install', '- at most 3 pages', '- deny network access', '- opt out of telemetry'])
def test_a_limit_of_ours_without_a_no_in_it_counts(line):
    assert 3 in bans('x.md', f'plain\n\n{line}\n') and not bans('x.md', 'a task, a basket, eyes\n')


def test_a_page_taken_away_loses_its_bans(moved):
    (moved.world.root / OTHER).unlink()
    assert moved.check()[0] == 1


def test_only_the_recorded_version_is_moved_and_before_its_commit(moved):
    moved.edit(PAGE, '1.1.0', '1.2.0')
    assert 'its pin says 1.2.0' in moved.check()[1]
    moved.edit(PAGE, '1.2.0', '1.1.0')
    row = moved.world.learned('x')
    for field, value in (('verdict', 'stop'), ('verdict', ''), ('verdict_version', '1.0.9')):
        moved.world.rows[0] = {**row, field: value}
        moved.world.save()
        assert 'no verdict pass or limits recorded' in moved.check()[1]
    moved.world.rows[0] = {**row, 'held_for': 'read by nobody'}
    moved.world.save()
    assert 'held: read by nobody' in moved.check()[1]
    moved.world.rows[0] = row
    moved.world.save()
    moved.reply(verdict='stop')
    moved.world.rows[0] = {**row, 'verdict': 'stop'}
    moved.world.save()
    assert 'no verdict pass or limits recorded' in moved.check()[1]
    moved.world.rows[0] = row
    moved.world.save()
    assert 'no verdict pass or limits recorded' in moved.check()[1]
    moved.reply()
    git(moved.world.root, 'commit', '-q', '-a', '-m', 'moved')
    assert 'comes before the commit' in moved.check()[1]


@pytest.mark.parametrize('days, committed, allowed', [
    ([], True, False), (['2026-03-03'], False, False), (['{today}'], True, False), (['2026-03-03', '{today}'], True, True), (['notes'], True, False),
])
def test_the_first_batch_moves_nothing_and_a_later_one_only_after_its_committed_report(moved, days, committed, allowed):
    root = moved.world.root
    today = json.loads((moved.folder / 'batch.json').read_text(encoding='utf-8'))['date']
    git(root, 'rm', '-q', '-r', 'docs/evidence/package-batch')
    git(root, 'commit', '-q', '-m', 'none', '--', 'docs/evidence/package-batch')
    for day in days:
        report = root / f'docs/evidence/package-batch/{day.format(today=today)}.md'
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text('a report\n', encoding='utf-8')
    if days and committed:
        git(root, 'add', '--', 'docs/evidence/package-batch')
        git(root, 'commit', '-q', '-m', 'reports', '--', 'docs/evidence/package-batch')
    code, out = moved.check()
    assert (code == 0) is allowed and ('the first batch only reports' in out) is not allowed


@pytest.mark.parametrize('row, allowed', [
    ({}, False), ({'verdict': 'pass', 'verdict_version': '8.0.0'}, False), ({'verdict': 'stop', 'verdict_version': '9.0.0'}, False),
    ({'verdict': 'limits', 'verdict_version': '9.0.0'}, True), ({'verdict': 'pass', 'verdict_version': '9.0.0', 'held_for': 'unread'}, False),
])
def test_another_source_whose_pin_moved_along_needs_its_own_verdict(moved, row, allowed):
    root = moved.world.root
    git(root, 'commit', '-q', '-m', 'recorded', '--', 'docs/third-party/sources.json')
    page = root / PAGE
    now = page.read_text(encoding='utf-8')
    page.write_text(now.replace('1.1.0', '1.0.0') + 'its list: y@8.0.0\n', encoding='utf-8')
    git(root, 'commit', '-q', '-m', 'two pins', '--', PAGE)
    page.write_text(now + 'its list: y@9.0.0\n', encoding='utf-8')
    known = moved.world.learned('x')
    moved.world.rows.append({**known, 'name': 'y', 'pin_pattern': r'y@(\d+\.\d+\.\d+)', 'verdict': '', 'verdict_version': '', **row})
    moved.world.save()
    code, out = moved.check()
    assert (code == 0) is allowed and ('the pin of y moved too, to 9.0.0' in out) is not allowed


def test_moves_off_refuses_the_move_and_still_records(moved, monkeypatch):
    monkeypatch.setattr(outside_settle, 'MOVES', False)
    code, out = moved.check()
    assert code == 1 and 'moves are off: report only' in out
    moved.edit(PAGE, '1.1.0', '1.0.0')
    moved.world.learned('x')['verdict_date'] = ''
    moved.world.save()
    code, out = moved.settle('--record')
    assert code == 0 and out.endswith('Recorded: x.\nmoves are off: report only\n')
