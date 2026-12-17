"""An interrupted update must leave the startup notice's dependencies in place (j506)."""
from sinterlib import config, plan


def test_notice_dependencies_precede_importers_and_follow_them_on_rollback(tmp_path):
    kit, live = tmp_path / 'kit', tmp_path / 'live'
    ctx = config.Context(kit, live, 'demo', {}, {}, {'hooks': [], 'files': [], 'settings': []},
                         {'home': tmp_path.as_posix()}, data=live)
    prefix = 'sinter/notice/sinterlib/'
    record = plan.Record(machine='demo')
    (kit / 'sinterlib').mkdir(parents=True)
    (live / prefix).mkdir(parents=True)
    pairs = [('adopt.py', 'apply.py'), ('rule_assembly.py', 'config.py'), ('harness.py', 'config.py')]
    for dependency, importer in pairs:
        (kit / 'sinterlib' / dependency).write_bytes(b'# new dependency')
        (kit / 'sinterlib' / importer).write_bytes(b'# new importer')
        (live / prefix / importer).write_bytes(b'# old importer')
        record.files[prefix + importer] = plan.sha(b'# old importer')
    changes = [item.id for item in plan.build(ctx, record, live_settings={}) if item.id.startswith(prefix)]
    for dependency, importer in pairs:
        # Apply records this order. Rollback reads it in reverse, restoring the importer before removal.
        assert changes.index(prefix + dependency) < changes.index(prefix + importer)
