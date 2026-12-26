"""The start hook's line when the installed tool cache folder is not in force (hooks/sinter-notice.py cache_line)."""
import json

from helpers import make_world, run_hook


def test_one_line_while_the_cache_folder_is_not_in_force_and_none_once_it_is(tmp_path):
    # Faults: silence while commands ask at every step; a line at every start of a machine that is right, or has none.
    world = make_world(tmp_path)
    place = tmp_path / 'caches'
    (world.claude / 'sinter').mkdir()
    record = {'sinter': str(tmp_path), 'settings': {'env.XDG_CACHE_HOME': {'value': str(place)}}}
    settings = world.claude / 'settings.json'
    settings.write_text(json.dumps({'sandbox': {'filesystem': {'allowWrite': [str(place)]}}}), encoding='utf-8')
    world.env.pop('XDG_CACHE_HOME', None)

    def said():
        return [line for line in run_hook(world, world.home)[0].stdout.decode('utf-8').splitlines() if 'cache' in line]

    installed = world.claude / 'sinter' / 'installed.json'
    installed.write_text(json.dumps({'sinter': str(tmp_path), 'settings': {}}), encoding='utf-8')
    assert said() == []
    installed.write_text(json.dumps(record), encoding='utf-8')
    assert len(said()) == 1 and 'is missing' in said()[0]
    place.mkdir()
    assert len(said()) == 1 and 'do not go to' in said()[0]
    world.env['XDG_CACHE_HOME'] = str(place)
    assert said() == []
    settings.write_text(json.dumps({'permissions': {'additionalDirectories': [str(tmp_path)]}}), encoding='utf-8')
    assert said() == []  # the wider access, and a folder above it
    settings.write_text('{}', encoding='utf-8')
    assert len(said()) == 1
