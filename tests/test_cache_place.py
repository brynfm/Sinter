"""One cache folder where Bash is sandboxed (j866): derived settings, when none is set, and the folder itself."""
import json
from datetime import timedelta

import pytest

from sinterlib import apply as applying
from sinterlib import cache_place, config
from test_machine_kinds import KIND, kind_world, NOW

SANDBOXED = {'base': 'windows', 'root': '{home}/projects', 'rules_add': ['sandbox']}


def world_with(tmp_path, monkeypatch, own):
    monkeypatch.setattr(config, 'managed_folders', lambda: [tmp_path / 'managed'])  # no host sandbox
    world = kind_world(tmp_path, own)
    world.machine({**KIND, 'settings': {'permissions': {'additionalDirectories': ['{claude}']}}}, 'windows')
    world.sinter_file('rules/sandbox.md', '# Sandboxed\n\nText.\n')
    return world


def wanted(world):
    ctx = config.load(world.sinter, world.env, 'windows')
    return config.desired_settings(ctx), cache_place.lines(ctx)


def test_an_install_sets_the_variables_opens_the_folder_and_makes_it(tmp_path, monkeypatch):
    # Faults: a variable without access (every write asks); access to a folder that is not there (Linux ignores it).
    world = world_with(tmp_path, monkeypatch, SANDBOXED)
    code, out = world.run('install', '--machine', 'windows', '--apply', now=NOW)
    assert code == 0, out
    place = (world.home / 'projects' / '.cache').as_posix()
    settings = world.settings()
    token = f'{world.home.as_posix()}/.cache/huggingface/token'  # a login never moves into the shared folder
    assert settings['env'] == {'XDG_CACHE_HOME': place, 'npm_config_cache': f'{place}/npm', 'HF_TOKEN_PATH': token}
    assert settings['sandbox']['filesystem']['allowWrite'] == [place]
    assert (world.home / 'projects' / '.cache').is_dir() and f'go to {place}' in out


def test_no_folder_is_set_without_a_sandbox_or_a_named_projects_folder(tmp_path, monkeypatch):
    # Fault: the default projects folder lies in home: the cache back where the sandbox locks it, and no word said.
    world = world_with(tmp_path, monkeypatch, {**SANDBOXED, 'rules_add': []})
    settings, said = wanted(world)
    assert 'env' not in settings and 'sandbox' not in settings and said == []
    world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({'base': 'windows', 'rules_add': ['sandbox']}))
    settings, said = wanted(world)
    assert 'env' not in settings and 'sandbox' not in settings and said == [cache_place.NO_ROOT]


def test_the_wider_access_keeps_the_folders_already_listed(tmp_path, monkeypatch):
    # Fault: the switch replaces the list, and sessions lose the Claude config folder.
    world = world_with(tmp_path, monkeypatch, {**SANDBOXED, 'cache': '{home}/fast', 'cache_access': 'folder'})
    settings, _ = wanted(world)
    assert settings['permissions']['additionalDirectories'] == [world.claude.as_posix(), f'{world.home.as_posix()}/fast']
    assert 'sandbox' not in settings
    ctx = config.load(world.sinter, world.env, 'windows')
    listed = settings['permissions']['additionalDirectories']  # adopt writes a tracked list: this machine's path stays out
    assert cache_place.without_folder(ctx, 'permissions.additionalDirectories', listed) == [world.claude.as_posix()]


def test_the_persons_own_settings_beside_it_stay_through_install_and_uninstall(tmp_path, monkeypatch):
    # Faults: the install refused, or their write paths replaced; uninstall taking their variable or paths along.
    world = world_with(tmp_path, monkeypatch, SANDBOXED)
    mine = (tmp_path / 'mine').as_posix()
    before = {'env': {'XDG_CACHE_HOME': mine}, 'sandbox': {'filesystem': {'allowWrite': ['/srv/x', '/srv/y']}}}
    (world.claude / 'settings.json').write_text(json.dumps(before), encoding='utf-8')
    for _ in range(2):  # the second meets its own record
        code, out = world.run('install', '--machine', 'windows', '--apply', now=NOW)
        assert code == 0, out
        settings = world.settings()
        assert settings['env']['XDG_CACHE_HOME'] == mine
        assert settings['sandbox']['filesystem']['allowWrite'] == ['/srv/x', '/srv/y', mine]
    code, out = world.run('uninstall', '--apply', now=NOW)
    assert code == 0, out
    assert {key: world.settings()[key] for key in before} == before


@pytest.mark.parametrize('start_whole', (True, False))
def test_the_folder_stays_while_a_list_starts_or_stops_naming_the_paths_whole(tmp_path, monkeypatch, start_whole):
    # Faults: the one entry's removal takes the folder the other wrote; the next install, or the rollback, refused.
    whole = {**SANDBOXED, 'settings': {'sandbox': {'filesystem': {'allowWrite': ['/srv/listed']}}}}
    steps = [whole, SANDBOXED] if start_whole else [SANDBOXED, whole]
    world = world_with(tmp_path, monkeypatch, steps[0])
    place = (world.home / 'projects' / '.cache').as_posix()
    for own, when in zip(steps, (NOW, NOW + timedelta(minutes=1))):
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(own))
        code, out = world.run('install', '--machine', 'windows', '--apply', now=when)
        assert code == 0, out
        again = world.run('install', '--machine', 'windows', now=NOW)[1]
        assert 'edited' not in again.casefold(), again
        listed = ['/srv/listed'] if own is whole else []
        assert world.settings()['sandbox']['filesystem']['allowWrite'] == [*listed, place]
    code, out = world.run('rollback', '--apply', now=NOW + timedelta(minutes=2))
    assert code == 0, out
    before = ['/srv/listed'] if start_whole else []
    assert world.settings()['sandbox']['filesystem']['allowWrite'] == [*before, place]


def test_a_path_the_person_had_before_stays_theirs_where_it_is_the_cache_folder(tmp_path, monkeypatch):
    # Fault: recorded as Sinter's at install, then removed by a switch-off, and not put back by uninstall.
    world = world_with(tmp_path, monkeypatch, SANDBOXED)
    place = (world.home / 'projects' / '.cache').as_posix()
    (world.claude / 'settings.json').write_text(json.dumps({'sandbox': {'filesystem': {'allowWrite': [place]}}}),
                                                encoding='utf-8')
    for minute, own in enumerate((SANDBOXED, SANDBOXED, {**SANDBOXED, 'cache': False})):
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(own))
        code, out = world.run('install', '--machine', 'windows', '--apply', now=NOW + timedelta(minutes=minute))
        assert code == 0, out
        assert world.settings()['sandbox']['filesystem']['allowWrite'] == [place]


@pytest.mark.parametrize('start_whole', (True, False))
def test_an_install_stopped_before_its_record_is_finished_with_the_persons_new_path_kept(tmp_path, monkeypatch,
                                                                                         start_whole):
    # Faults: the rerun refuses "edited here" and its --discard drops the person's path; a stopped install's own items
    # stay behind once the list is changed back.
    whole = {**SANDBOXED, 'settings': {'sandbox': {'filesystem': {'allowWrite': ['/srv/listed']}}}}
    first, second = (whole, SANDBOXED) if start_whole else (SANDBOXED, whole)
    world = world_with(tmp_path, monkeypatch, first)
    place = (world.home / 'projects' / '.cache').as_posix()

    def install(own, minute):
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps(own))
        return world.run('install', '--machine', 'windows', '--apply', now=NOW + timedelta(minutes=minute))

    assert install(first, 0)[0] == 0
    write = applying.write_bytes

    def full_disk(path, data):
        if path.name == 'installed.json':
            raise OSError('no space left')
        write(path, data)

    monkeypatch.setattr(applying, 'write_bytes', full_disk)
    assert install(second, 1)[0] != 0
    monkeypatch.setattr(applying, 'write_bytes', write)
    assert 'edited here' not in world.run('status', now=NOW)[1]
    if start_whole:  # one item is Sinter's by now: the list is the person's to add to
        settings = world.settings()
        settings['sandbox']['filesystem']['allowWrite'].append('/mine')
        (world.claude / 'settings.json').write_text(json.dumps(settings), encoding='utf-8')
    code, out = install(SANDBOXED, 2)
    assert code == 0, out
    assert world.settings()['sandbox']['filesystem']['allowWrite'] == [place, *(['/mine'] if start_whole else [])]


def test_the_persons_own_choices_win(tmp_path, monkeypatch):
    # Faults: a variable of the person's own replaced; `false` ignored; a relative folder taken from wherever it runs.
    world = world_with(tmp_path, monkeypatch, {**SANDBOXED, 'settings': {'env': {'XDG_CACHE_HOME': '/mine'}}})
    settings, _ = wanted(world)
    assert settings['env']['XDG_CACHE_HOME'] == '/mine'
    assert settings['sandbox']['filesystem'] == {'allowWrite[/mine]': '/mine'}
    for off in ({'cache': False}, {'settings_remove': ['sandbox.filesystem.allowWrite']}, {'settings_remove': ['env']}):
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**SANDBOXED, **off}))
        settings, said = wanted(world)
        assert 'env' not in settings and 'sandbox' not in settings and said == []
    for bad in ({'cache': 'near'}, {'cache': '{root}'}, {'cache_access': 'all'}):
        world.sinter_file(config.LOCAL_LIST_DEFAULT, json.dumps({**SANDBOXED, **bad}))
        with pytest.raises(config.Refusal):
            wanted(world)
