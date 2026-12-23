"""j56 T4: three scripts find Sinter's data folder from their own path. `antigravity_data_dir` is copied into each
(a script runs alone, without Sinter's package): the copies must stay equal."""
import ast
import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent  # not `helpers`: other suites ship a module of that name

KNOWLEDGE_PLACE = ROOT / 'skills' / 'knowledge' / 'skill' / 'knowledge_budget_place.py'  # the budget cache's folder
SCRIPTS = (ROOT / 'skills' / 'testing' / 'skill' / 'testing.py',
           ROOT / 'skills' / 'backup' / 'skill' / 'backup.py',
           ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_accounts.py', KNOWLEDGE_PLACE)

# The state folder resolver and the env reader are copied into every script that runs alone; the copies stay equal.
SESSIONS_STATE = ROOT / 'skills' / 'sessions' / 'skill' / 'sessions_state.py'
OUTSIDE_HOOK_CORE = ROOT / 'skills' / 'sessions' / 'skill' / 'outside_hook_core.py'  # Pi, Antigravity hooks load it
STATE_COPIES = (SCRIPTS[0], SCRIPTS[1], SCRIPTS[2], SESSIONS_STATE,
                ROOT / 'hooks' / 'compact-handoff.py', ROOT / 'hooks' / 'knowledge-nudge.py',
                ROOT / 'skills' / 'token-audit' / 'skill' / 'audit.py',
                ROOT / 'skills' / 'design-systems' / 'skill' / 'design_system_core.py',
                ROOT / 'skills' / 'stacks' / 'skill' / 'stacks.py',
                ROOT / 'harness' / 'antigravity' / 'guard.py', OUTSIDE_HOOK_CORE,  # ag_hook imports the core's (j361)
                KNOWLEDGE_PLACE)
ENV_COPIES = (ROOT / 'skills' / 'testing' / 'skill' / 'testing_argv.py', SCRIPTS[1], SCRIPTS[2], SESSIONS_STATE,
              OUTSIDE_HOOK_CORE)
STATE_PIECES = ('STATE_NAME', 'OLD_STATE_NAME', 'MIGRATED_MARK', 'state_dir')
ENV_PIECES = ('ENV_PREFIX', 'OLD_ENV_PREFIX', '_NOTED_OLD_ENV', 'env_value')
TESTING_PIECES = ('record_key',)
# The root block: sinterlib/roots.py's, in every script that runs alone and in Codex's run.py.
ROOTS = ROOT / 'sinterlib' / 'roots.py'
ROOT_COPIES = (SCRIPTS[0], SCRIPTS[1], KNOWLEDGE_PLACE, ROOT / 'harness' / 'codex' / 'run.py',
               *(ROOT / 'skills' / 'sessions' / 'skill' / name
                 for name in ('sessions_base.py', 'role_identity.py', 'privacy_scan.py')))
ROOT_PIECES = ('has_record', 'account_folders', 'own_root', 'config_root')
NOTICE_PIECES = ('PROJECT_MARKER', 'OLD_PROJECT_MARKER', 'WALK_LEVELS', 'markers')
SINTER_NOTICE = ROOT / 'hooks' / 'sinter-notice.py'


def helper_source(path: Path) -> str:
    text = path.read_text(encoding='utf-8')
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == 'antigravity_data_dir':
            return ast.get_source_segment(text, node)
    raise AssertionError(f'{path.name} has no antigravity_data_dir')


def pieces(path: Path, wanted: tuple[str, ...]) -> dict[str, str]:
    """Source of each wanted module-level constant or function in `path`: what the copies must hold alike."""
    text = path.read_text(encoding='utf-8')
    found: dict[str, str] = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            found[node.name] = ast.get_source_segment(text, node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if isinstance(target, ast.Name) and target.id in wanted:
                found[target.id] = ast.get_source_segment(text, node)
    missing = [name for name in wanted if name not in found]
    assert not missing, f'{path.name} lacks {missing}'
    return found


def module_imports(path: Path) -> list[str]:
    """Source of the module's own top-level standard-library imports: what a copied piece runs with."""
    text = path.read_text(encoding='utf-8')
    found = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module != '__future__':
            names = [node.module]
        else:
            continue
        if all(name.split('.')[0] in sys.stdlib_module_names for name in names):
            found.append(ast.get_source_segment(text, node))
    return found


def helper_namespace(path: Path, wanted: tuple[str, ...]) -> dict:
    """The copied pieces of `path`, run alone with only the imports its module has: a copy whose module lacks an
    import its piece uses fails here, as it would in the script."""
    namespace = {'__name__': 'copied_pieces'}
    for source in (*module_imports(path), *pieces(path, wanted).values()):
        exec(source, namespace)
    return namespace


def ids(paths) -> list[str]:
    return [path.name for path in paths]


def load_from(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses look the module up by name while the class is made
    try:
        spec.loader.exec_module(module)
    finally:
        del sys.modules[name]
    return module


@functools.cache
def load_testing():
    """testing.py, run once per session."""
    return load_from(SCRIPTS[0], 'testing_for_data_dir')


def folder_link(target: Path, link: Path):
    """A folder link: a symbolic link, else (Windows without the symlink privilege) a junction, else skip."""
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('no symbolic links here')
        subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)], check=True, capture_output=True)


def test_copies_equal():
    first = helper_source(SCRIPTS[0])
    for path in SCRIPTS[1:]:
        assert helper_source(path) == first, path.name
    first_state = pieces(STATE_COPIES[0], STATE_PIECES)
    for path in STATE_COPIES[1:]:
        assert pieces(path, STATE_PIECES) == first_state, path.name
    first_env = pieces(ENV_COPIES[0], ENV_PIECES)
    for path in ENV_COPIES[1:]:
        assert pieces(path, ENV_PIECES) == first_env, path.name
    assert pieces(KNOWLEDGE_PLACE, TESTING_PIECES) == pieces(SCRIPTS[0], TESTING_PIECES)
    for path in ROOT_COPIES:
        assert pieces(path, ROOT_PIECES) == pieces(ROOTS, ROOT_PIECES), path.name


def test_the_budget_place_markers_and_walk_equal_sinter_notices():
    """The session-start line finds the same marked top sinter-notice nudges about."""
    assert pieces(KNOWLEDGE_PLACE, NOTICE_PIECES) == pieces(SINTER_NOTICE, NOTICE_PIECES)
    place = helper_namespace(KNOWLEDGE_PLACE, NOTICE_PIECES)
    notice = helper_namespace(SINTER_NOTICE, NOTICE_PIECES)
    assert place['markers']() == notice['markers']() and place['WALK_LEVELS'] == notice['WALK_LEVELS']


@pytest.mark.parametrize('path', STATE_COPIES, ids=ids(STATE_COPIES))
def test_state_dir_old_wins_until_marker(path, tmp_path):
    state_dir = helper_namespace(path, STATE_PIECES)['state_dir']
    old, new = tmp_path / 'oldname', tmp_path / 'newname'
    old.mkdir()
    assert state_dir(tmp_path, 'newname', 'oldname') == old
    new.mkdir()  # a folder some code made, nothing marking it: the old one still holds the state
    assert state_dir(tmp_path, 'newname', 'oldname') == old
    (new / '.migrated').write_text('', encoding='utf-8')
    assert state_dir(tmp_path, 'newname', 'oldname') == new
    old.rmdir()
    old.mkdir()  # an old install's code re-creating its folder beside the marked one: the marked one wins
    assert state_dir(tmp_path, 'newname', 'oldname') == new


@pytest.mark.parametrize('path', STATE_COPIES, ids=ids(STATE_COPIES))
def test_state_dir_record_in_new_folder_wins(path, tmp_path):
    state_dir = helper_namespace(path, STATE_PIECES)['state_dir']
    (tmp_path / 'oldname').mkdir()
    (tmp_path / 'newname').mkdir()
    (tmp_path / 'newname' / 'installed.json').write_text('{}', encoding='utf-8')
    assert state_dir(tmp_path, 'newname', 'oldname') == tmp_path / 'newname'


@pytest.mark.parametrize('path', STATE_COPIES, ids=ids(STATE_COPIES))
def test_state_dir_fresh_machine_new(path, tmp_path):
    state_dir = helper_namespace(path, STATE_PIECES)['state_dir']
    assert state_dir(tmp_path, 'newname', 'oldname') == tmp_path / 'newname'
    (tmp_path / 'oldname').write_text('a file, not a folder', encoding='utf-8')
    assert state_dir(tmp_path, 'newname', 'oldname') == tmp_path / 'newname'


@pytest.mark.parametrize('path', ENV_COPIES, ids=ids(ENV_COPIES))
def test_env_value_prefers_new_and_notes_old_once(path, capsys):
    env_value = helper_namespace(path, ENV_PIECES)['env_value']
    assert env_value({'OLDP_THING': 'o'}, 'THING', 'NEWP_', 'OLDP_') == 'o'
    assert env_value({'OLDP_THING': 'o'}, 'THING', 'NEWP_', 'OLDP_') == 'o'
    assert env_value({'OLDP_OTHER': 'p'}, 'OTHER', 'NEWP_', 'OLDP_') == 'p'
    noted = capsys.readouterr().err.splitlines()
    assert len(noted) == 2 and 'OLDP_THING' in noted[0] and 'NEWP_THING' in noted[0] and 'OLDP_OTHER' in noted[1]
    assert env_value({'OLDP_THING': 'o', 'NEWP_THING': 'n'}, 'THING', 'NEWP_', 'OLDP_') == 'n'
    assert env_value({}, 'THING', 'NEWP_', 'OLDP_') is None
    assert capsys.readouterr().err == ''  # the new name wins silently; nothing set says nothing


@pytest.mark.skipif(os.name != 'nt', reason='only Windows names are case-insensitive')
@pytest.mark.parametrize('path', ENV_COPIES, ids=ids(ENV_COPIES))
def test_env_value_finds_a_name_in_any_case_on_windows(path, capsys):
    env_value = helper_namespace(path, ENV_PIECES)['env_value']
    assert env_value({'Newp_Thing': 'n'}, 'THING', 'NEWP_', 'OLDP_') == 'n'
    assert env_value({'oldp_thing': 'o'}, 'THING', 'NEWP_', 'OLDP_') == 'o'
    assert 'oldp_thing'.upper() in capsys.readouterr().err
    assert env_value({'newp_thing': 'n', 'OLDP_THING': 'o'}, 'THING', 'NEWP_', 'OLDP_') == 'n'


@pytest.mark.parametrize('path', ENV_COPIES, ids=ids(ENV_COPIES))
def test_env_value_same_prefix_is_a_plain_read(path, capsys):
    env_value = helper_namespace(path, ENV_PIECES)['env_value']
    assert env_value({'SAMEP_A': '1'}, 'A', 'SAMEP_', 'SAMEP_') == '1'
    assert env_value({}, 'A', 'SAMEP_', 'SAMEP_') is None
    assert capsys.readouterr().err == ''


def map_env_census() -> list[list[str]]:
    return json.loads((ROOT / 'scripts' / 'sinter_rename_map.json').read_text(encoding='utf-8'))['env_convenience']


def tracked_text(skip: tuple[str, ...] = ('docs/', 'temp/')):
    """(path, text) of every tracked file that reads as text, outside `skip`."""
    listed = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True, check=True).stdout
    for name in listed.decode('utf-8').split('\0'):
        if not name or name.startswith(skip) or not (ROOT / name).is_file():
            continue
        try:
            yield name, (ROOT / name).read_text(encoding='utf-8')
        except (UnicodeDecodeError, OSError):
            continue


def test_env_census_names_every_product_variable():
    from sinterlib.old_names import OLD_ENV_PREFIX
    found = re.compile(re.escape(OLD_ENV_PREFIX) + r'[A-Z][A-Z0-9_]*')
    listed = {entry[0] for entry in map_env_census()}
    seen = {name for _path, text in tracked_text() for name in found.findall(text)}
    assert seen <= listed, f'unclassified in the MAP env_convenience census: {sorted(seen - listed)}'
    assert all(len(entry) == 3 and entry[1] in ('convenience', 'runner', 'test', 'identifier') for entry in map_env_census())


def env_read_patterns(prefix: str):
    """(a call through the fallback reader: its suffix argument; a direct read of a product name)."""
    call = re.compile(r"""\b(?:env_value|envValue)\((?:[^()]|\([^()]*\))*?,\s*['"]([A-Z][A-Z0-9_]*)['"]""")  # an argument may call
    direct = re.compile(r"""\b(?:environ|env)(?:\.get\(|\[)\s*['"](""" + re.escape(prefix) + r"""[A-Z][A-Z0-9_]*)['"]""")
    return call, direct


def test_the_env_read_patterns_see_a_call_with_parentheses_and_a_direct_read():
    call, direct = env_read_patterns('NEWP_')
    assert call.findall("env_value(dict(os.environ), 'PI_RUN')") == ['PI_RUN']
    assert call.findall("envValue($, 'X')") == ['X']
    assert direct.findall("os.environ.get('NEWP_THING')") == ['NEWP_THING']
    assert direct.findall('await $.env.get("NEWP_THING")') == ['NEWP_THING']
    assert direct.findall("env['NEWP_THING']") == ['NEWP_THING']
    assert direct.findall("env.get('OTHER_THING')") == []


def test_runner_internal_names_have_no_fallback():
    """Only a name a person sets by hand reads through env_value / envValue; runner and test names are read directly."""
    from sinterlib.old_names import OLD_ENV_PREFIX
    by_suffix = {entry[0][len(OLD_ENV_PREFIX):]: entry[1] for entry in map_env_census()
                 if entry[0].startswith(OLD_ENV_PREFIX)}
    call, direct = env_read_patterns(OLD_ENV_PREFIX)
    used: set[str] = set()
    for path, text in tracked_text():
        if path.startswith(('tests/', 'scripts/')) or '/tests/' in path or path.endswith(('.test.js', '.test.ts')):
            continue
        for name in direct.findall(text):
            assert by_suffix.get(name[len(OLD_ENV_PREFIX):]) != 'convenience', f'{path} reads {name} past env_value'
        for suffix in call.findall(text):
            used.add(suffix)
            assert by_suffix.get(suffix) == 'convenience', f'{path} reads {suffix} through the old-name fallback'
    wanted = {suffix for suffix, kind in by_suffix.items() if kind == 'convenience'
              and not any(entry[0] == OLD_ENV_PREFIX + suffix and entry[2].startswith('shell') for entry in map_env_census())}
    assert wanted <= used, f'convenience names no reader falls back for: {sorted(wanted - used)}'


def test_antigravity_layout(tmp_path):
    here = tmp_path / '.gemini' / 'config' / 'plugins' / 'sinter' / 'skills' / 'testing' / 'testing.py'
    assert load_testing().antigravity_data_dir(here) == tmp_path / '.gemini' / 'sinter'


def test_near_miss_layout_not_antigravity(tmp_path):
    testing = load_testing()
    other = tmp_path / '.gemini' / 'config' / 'plugins' / 'other' / 'skills' / 'x' / 'y.py'
    assert testing.antigravity_data_dir(other) is None
    assert testing.antigravity_data_dir(tmp_path / '.claude' / 'skills' / 'testing' / 'testing.py') is None


def test_a_path_too_short_for_the_layout_is_not_antigravity():
    assert load_testing().antigravity_data_dir(Path('/testing.py')) is None


def test_a_linked_skill_folder_keeps_the_layout(tmp_path):
    """Absolute, never resolved: the plugin's skill folder links elsewhere, the script still finds ~/.gemini/sinter."""
    real = tmp_path / 'clone' / 'testing'
    real.mkdir(parents=True)
    for script in SCRIPTS[0].parent.glob('*.py'):  # testing.py imports its sibling modules
        (real / script.name).write_bytes(script.read_bytes())
    linked = tmp_path / '.gemini' / 'config' / 'plugins' / 'sinter' / 'skills' / 'testing'
    folder_link(real, linked)
    module = load_from(linked / 'testing.py', 'testing_through_a_link')
    assert module.antigravity_data_dir() == tmp_path / '.gemini' / 'sinter'


def rename_tools():
    """scripts/sinter_rename.py (R never rewrites it nor its MAP) and the shipped map: the tree as R would leave it."""
    module = load_from(ROOT / 'scripts' / 'sinter_rename.py', 'sinter_rename_for_state_sites')
    return module, module.load_map(ROOT / 'scripts' / 'sinter_rename_map.json')


def site_line_found(root: Path, name: str, pattern: str, module, rename_map) -> bool:
    """A state_sites entry before or after R: the file under its listed path, else its mapped path; the raw pattern,
    else the pattern R rewrites (the entry's line_pattern passes through rewrite_text)."""
    listed = root / name
    path = listed if listed.is_file() else root / rename_map.map_path(name)
    text = path.read_text(encoding='utf-8')
    return bool(re.search(pattern, text) or re.search(module.rewrite_text(pattern, rename_map, name)[0], text))


def state_sites():
    return json.loads((ROOT / 'scripts' / 'sinter_rename_map.json').read_text(encoding='utf-8'))['state_sites']


def test_state_sites_name_a_real_line():
    """MAP state_sites: each entry's pattern still matches a line of its file (a moved site must be re-listed)."""
    module, rename_map = rename_tools()
    sites = state_sites()
    assert sites and all(len(site) == 3 and site[2] for site in sites)
    for name, pattern, _how in sites:
        assert site_line_found(ROOT, name, pattern, module, rename_map), f'{name}: no line matches {pattern}'


def test_state_sites_still_match_after_the_rename_moved_and_rewrote_their_files(tmp_path):
    """No test flips at R (binding): the same check on a tree as R leaves it (mapped paths, rewritten text)."""
    module, rename_map = rename_tools()
    for name, _pattern, _how in state_sites():
        listed = ROOT / name  # after R the file sits at its mapped path, already rewritten (rewrite_text is idempotent)
        text = (listed if listed.is_file() else ROOT / rename_map.map_path(name)).read_text(encoding='utf-8')
        moved = tmp_path / rename_map.map_path(name)
        moved.parent.mkdir(parents=True, exist_ok=True)
        moved.write_text(module.rewrite_text(text, rename_map, name)[0], encoding='utf-8', newline='')
    assert any(rename_map.map_path(name) != name for name, _p, _h in state_sites()), 'the map moves no site file'
    for name, pattern, _how in state_sites():
        assert site_line_found(tmp_path, name, pattern, module, rename_map), f'{name}: no line matches {pattern} after R'


def test_a_copy_runs_on_its_own_modules_imports(tmp_path):
    """The copies run with what their file imports, nothing the test adds: a copy missing `import os` fails."""
    source = SESSIONS_STATE.read_text(encoding='utf-8')
    assert source.count('\nimport os\n') == 1
    broken = tmp_path / 'broken.py'
    broken.write_text(source.replace('\nimport os\n', '\n'), encoding='utf-8')
    env_value = helper_namespace(broken, ENV_PIECES)['env_value']
    with pytest.raises(NameError):
        env_value({}, 'THING', 'NEWP_', 'OLDP_')
