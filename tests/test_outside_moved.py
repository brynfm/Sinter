"""Before a move's commit: the settled version, and every ban or limit of ours still there or taken away by security."""
import pytest

from outside_upstream import git
from sinterlib import outside_settle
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
    for path, text in ((PAGE, TEXT), (OTHER, 'x is used only here\n'), ('rules/else.md', 'never of another\n')):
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


def test_moves_off_refuses_the_move_and_still_records(moved, monkeypatch):
    monkeypatch.setattr(outside_settle, 'MOVES', False)
    code, out = moved.check()
    assert code == 1 and 'moves are off: report only' in out
    moved.edit(PAGE, '1.1.0', '1.0.0')
    moved.world.learned('x')['verdict_date'] = ''
    moved.world.save()
    code, out = moved.settle('--record')
    assert code == 0 and out.endswith('Recorded: x.\nmoves are off: report only\n')
