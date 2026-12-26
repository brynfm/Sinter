"""An interrupted update must leave the startup notice's dependencies in place (j506). The start hook's lines keep
their order: the rule-budget line, spawned first, prints last (j550 T9)."""
from sinterlib import config, plan
from helpers import BUDGET_LINE, NOTICE_LINE, answer, make_world, marked_project, run_hook


def test_notice_dependencies_precede_importers_and_follow_them_on_rollback(tmp_path):
    kit, live = tmp_path / 'kit', tmp_path / 'live'
    ctx = config.Context(kit, live, 'demo', {}, {}, {'hooks': [], 'files': [], 'settings': []},
                         {'home': tmp_path.as_posix()}, data=live)
    prefix = 'sinter/notice/sinterlib/'
    record = plan.Record(machine='demo')
    (kit / 'sinterlib').mkdir(parents=True)
    (live / prefix).mkdir(parents=True)
    pairs = [('adopt.py', 'apply.py'), ('levels.py', 'rule_assembly.py'), ('rule_assembly.py', 'config.py'),
             ('harness.py', 'config.py'), ('cache_place.py', 'config.py')]
    for dependency, importer in pairs:
        (kit / 'sinterlib' / dependency).write_bytes(b'# new dependency')
        (kit / 'sinterlib' / importer).write_bytes(b'# new importer')
        (live / prefix / importer).write_bytes(b'# old importer')
        record.files[prefix + importer] = plan.sha(b'# old importer')
    changes = [item.id for item in plan.build(ctx, record, live_settings={}) if item.id.startswith(prefix)]
    for dependency, importer in pairs:
        # Apply records this order. Rollback reads it in reverse, restoring the importer before removal.
        assert changes.index(prefix + dependency) < changes.index(prefix + importer)


def test_budget_line_comes_after_the_earlier_lines(tmp_path):
    world = make_world(tmp_path, answer(BUDGET_LINE), others=True)
    done, _ = run_hook(world, marked_project(world), model='fable')
    lines = done.stdout.decode('utf-8').splitlines()
    assert len(lines) == 4, (lines, done.stderr)
    assert lines[0] == NOTICE_LINE and 'not refreshed' in lines[1] and lines[2].startswith('Fable is past')
    assert lines[3] == BUDGET_LINE
