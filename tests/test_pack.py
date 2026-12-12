"""sinter.py pack (j786 D2): a zip of HEAD for a colleague, without the owner's docs or the tests (.gitattributes
export-ignore, the real file), with VERSION; refused while a shipped path has uncommitted changes. Real git, local
repos only."""
import contextlib
import io
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World, installer
from sinterlib import config, pack

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NOW = datetime(2026, 10, 30, 9, 15, 0)
SHIPPED = ['sinter.py', 'sinterlib/pack.py', 'skills/alpha/SKILL.md', 'skills/alpha/skill/tool.py', 'mods/guard/hook.py',
           'rules/one.md', 'README.md', 'docs/linux-team-sandbox.md']  # the colleague doc
LEFT_OUT = ['docs/2026-10-01-notes.md', 'docs/scan/data.json', 'skills/alpha/docs/design.md',
            'skills/alpha/tests/test_tool.py', 'mods/docs/guide.md', 'mods/guard/tests/test_hook.py',
            'tests/test_sinter.py', 'mods/look/test/look.test.js', 'machine.local.json',
            'benchmark/run.py', 'benchmark/tasks/hidden/test_task.py', '.github/workflows/linux.yml',
            'rehearsal/guard.py', 'rehearsal/tests/test_guard.py']


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def repo(tmp_path) -> Path:
    folder = tmp_path / 'Team Folder' / 'Sinter'  # a space in the path
    for rel in SHIPPED + LEFT_OUT:
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(f'{rel}\n', encoding='utf-8')
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def files_in(path: Path) -> list:
    with zipfile.ZipFile(path) as archive:
        return sorted(name for name in archive.namelist())


def test_the_zip_holds_head_under_sinter_without_docs_or_tests(tmp_path):
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')
    out = tmp_path / 'out dir'
    pack.pack(folder, out, NOW)
    path = out / f'Sinter-2026-10-30-{sha[:7]}.zip'
    names = files_in(path)
    assert [name for name in names if not name.endswith('/')] == sorted(
        f'Sinter/{rel}' for rel in SHIPPED + ['.gitattributes', 'VERSION'])
    assert not [name for name in names if name.endswith('/') and name != 'Sinter/docs/' and (
        '/docs/' in name or '/tests/' in name or '/test/' in name or '/.github/' in name)]  # no empty
    # folders left behind
    assert not [name for name in names if '.github' in name]  # CI config stays out of a colleague's zip


README_PATH = re.compile(r'(?<![\w/.<"{-])((?:docs|machines|rules|mods|settings|skills|hooks|agents|sinterlib|'
                         r'third-party)/[\w./-]*\w\.\w+)')


def test_every_repo_path_the_readme_names_is_in_the_zip(tmp_path):
    # j786 review M8: a zip colleague follows README's pointers; the real README and .gitattributes, real git archive
    readme = ''.join((ROOT / name).read_text(encoding='utf-8') for name in ('README.md', 'WHY.md', 'INSTALL.md'))
    named = sorted({rel for rel in README_PATH.findall(readme) if (ROOT / rel).is_file()})
    assert 'docs/linux-team-sandbox.md' in named
    folder = tmp_path / 'Sinter'
    for rel in named + ['sinter.py', 'docs/2026-10-01-notes.md']:
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(f'{rel}\n', encoding='utf-8')
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    out = tmp_path / 'out'
    pack.pack(folder, out, NOW)
    names = set(files_in(next(out.glob('*.zip'))))
    assert [rel for rel in named if f'Sinter/{rel}' not in names] == []
    assert 'Sinter/docs/2026-10-01-notes.md' not in names  # the owner's docs still stay out


def test_version_is_the_commit_and_the_date(tmp_path):
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')
    pack.pack(folder, tmp_path, NOW)
    with zipfile.ZipFile(tmp_path / f'Sinter-2026-10-30-{sha[:7]}.zip') as archive:
        assert archive.read('Sinter/VERSION') == f'{sha} 2026-10-30\n'.encode('ascii')


def test_it_prints_the_zips_path_size_and_file_count(tmp_path):
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')
    line, *_ = pack.pack(folder, tmp_path, NOW)
    path = tmp_path / f'Sinter-2026-10-30-{sha[:7]}.zip'
    assert line == f'Packed {path.as_posix()}: {path.stat().st_size} bytes, {len(SHIPPED) + 2} files.'


@pytest.mark.parametrize('change', ['modify', 'untracked', 'staged', 'delete'])
def test_an_uncommitted_change_to_a_shipped_path_refuses(tmp_path, change):
    folder = repo(tmp_path)
    if change == 'modify':
        (folder / 'skills/alpha/SKILL.md').write_text('edited\n', encoding='utf-8')
    elif change == 'untracked':
        (folder / 'skills/alpha/new.md').write_text('new\n', encoding='utf-8')
    elif change == 'staged':
        (folder / 'rules/two.md').write_text('two\n', encoding='utf-8')
        git(folder, 'add', 'rules/two.md')
    else:
        (folder / 'sinter.py').unlink()
    with pytest.raises(config.Refusal) as refused:
        pack.pack(folder, tmp_path, NOW)
    assert 'uncommitted' in str(refused.value)
    assert not list(tmp_path.glob('Sinter-*.zip'))


def test_changes_outside_the_shipped_set_and_machine_local_json_do_not_refuse(tmp_path):
    folder = repo(tmp_path)
    (folder / 'docs/2026-10-01-notes.md').write_text('edited\n', encoding='utf-8')
    (folder / 'skills/alpha/tests/test_new.py').write_text('\n', encoding='utf-8')
    (folder / 'machine.local.json').write_text('{}\n', encoding='utf-8')
    assert pack.pack(folder, tmp_path, NOW)[0].startswith('Packed ')


def test_out_inside_the_sinter_folder_refuses(tmp_path):
    folder = repo(tmp_path)
    for inside in (folder, folder / 'dist'):
        with pytest.raises(config.Refusal) as refused:
            pack.pack(folder, inside, NOW)
        assert 'inside' in str(refused.value)
    assert not list(folder.rglob('Sinter-*.zip*'))


def test_a_relative_out_from_another_folder_lands_there_whole(tmp_path, monkeypatch):
    # j786 final review I1: git -C resolved a relative -o against the repo, zipfile against the cwd
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')
    other = tmp_path / 'other'
    other.mkdir()
    monkeypatch.chdir(other)
    pack.pack(folder, Path('.'), NOW)
    path = other / f'Sinter-2026-10-30-{sha[:7]}.zip'
    assert 'Sinter/sinter.py' in files_in(path)
    assert not list(folder.rglob('*.part'))


def test_an_archive_without_sinter_py_refuses(tmp_path):
    folder = repo(tmp_path)
    git(folder, 'rm', '-q', 'sinter.py')
    git(folder, 'commit', '-q', '-m', 'two')
    out = tmp_path / 'out'
    with pytest.raises(config.Refusal) as refused:
        pack.pack(folder, out, NOW)
    assert 'sinter.py' in str(refused.value)
    assert list(out.iterdir()) == []


def test_a_failed_version_append_leaves_no_part_file(tmp_path, monkeypatch):
    folder = repo(tmp_path)
    out = tmp_path / 'out'

    def broken(*args, **kwargs):
        raise OSError('disk full')

    monkeypatch.setattr(pack.zipfile, 'ZipFile', broken)
    with pytest.raises(OSError):
        pack.pack(folder, out, NOW)
    assert list(out.iterdir()) == []


def test_every_git_call_goes_through_the_bounded_runner(tmp_path, monkeypatch):
    """Review M5: one helper for pack and doctor (no window, no prompt, a timeout that kills the process tree)."""
    from sinterlib import process
    folder = repo(tmp_path)
    calls = []
    real = process.run_bounded

    def recording(args, **kwargs):
        calls.append(list(args))
        return real(args, **kwargs)

    monkeypatch.setattr(process, 'run_bounded', recording)
    pack.pack(folder, tmp_path / 'out', NOW)
    # j207: one rev-parse after status, one after archive: each names-list lookup (no own list here)
    assert [args[3] for args in calls] == ['rev-parse', 'status', 'rev-parse', 'archive', 'rev-parse']
    assert all(args[:3] == ['git', '-C', str(folder)] for args in calls)


def test_a_folder_that_is_no_clone_refuses(tmp_path):
    folder = tmp_path / 'Sinter'
    folder.mkdir()
    with pytest.raises(config.Refusal) as refused:
        pack.pack(folder, tmp_path, NOW)
    assert 'clone' in str(refused.value)


def test_sinter_py_pack_takes_out(tmp_path):
    sinter = installer()
    folder = repo(tmp_path)
    sha = git(folder, 'rev-parse', 'HEAD')
    world = World(tmp_path / 'w')
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sinter.main(['pack', '--out', str(tmp_path / 'given')], env=world.env, sinter_dir=folder, now=NOW)
    assert code == 0 and (tmp_path / 'given' / f'Sinter-2026-10-30-{sha[:7]}.zip').is_file()
    assert out.getvalue().startswith('Packed ')


# install --apply copies the working folder, so an uncommitted shipped file would go live under a commit that lacks it (j2).

def test_install_dirty_names_shipped_changes_and_nothing_else(tmp_path):
    folder = repo(tmp_path)
    assert pack.install_dirty(folder) == []
    (folder / 'tests/test_sinter.py').write_text('edited\n', encoding='utf-8')
    (folder / 'machine.local.json').write_text('{}\n', encoding='utf-8')
    (folder / 'docs/2026-10-01-notes.md').write_text('edited\n', encoding='utf-8')
    assert pack.install_dirty(folder) == []
    (folder / 'rules/one.md').write_text('edited\n', encoding='utf-8')
    (folder / 'rules/new.md').write_text('new\n', encoding='utf-8')
    assert pack.install_dirty(folder) == ['rules/new.md', 'rules/one.md']


def test_install_dirty_has_nothing_to_say_about_a_zip_or_a_git_that_cannot_read(tmp_path):
    (tmp_path / 'zip').mkdir()
    assert pack.install_dirty(tmp_path / 'zip') == []
    (tmp_path / 'broken' / '.git').mkdir(parents=True)  # no repository in it: git status fails
    assert pack.install_dirty(tmp_path / 'broken') == []


def committed_world(tmp_path) -> World:
    world = World(tmp_path)
    git(world.sinter, 'init', '-q')
    git(world.sinter, 'add', '-A')
    git(world.sinter, 'commit', '-q', '-m', 'one')
    return world


def test_an_uncommitted_shipped_file_stops_the_apply_and_the_plan_says_so(tmp_path):
    world = committed_world(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\nNot committed.\n')
    code, out = world.run('install', '--machine', 'home')
    assert code == 0 and out.splitlines()[0].startswith('Uncommitted shipped files: rules/one.md'), out
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 1 and 'rules/one.md' in out and 'commit' in out and '--uncommitted' in out, out
    assert world.live_bytes('CLAUDE.md') is None and not (world.claude / 'sinter').exists()


def test_uncommitted_sends_them_anyway(tmp_path):
    world = committed_world(tmp_path)
    world.sinter_file('rules/one.md', '# One\n\nNot committed.\n')
    code, out = world.run('install', '--machine', 'home', '--apply', '--uncommitted', now=NOW)
    assert code == 0, out
    assert b'Not committed.' in world.live_bytes('CLAUDE.md')


def test_a_clean_clone_applies_as_before(tmp_path):
    world = committed_world(tmp_path)
    code, out = world.run('install', '--machine', 'home', '--apply', now=NOW)
    assert code == 0 and 'Uncommitted' not in out, out
    assert world.run('install', '--machine', 'home', '--uncommitted')[0] == 1  # goes with --apply, as --discard


# Private names (j7): the list stays out of git, or it would leak them itself.

def names_file(folder: Path, text: str) -> None:
    (folder / pack.PRIVATE_NAMES).write_text(text, encoding='utf-8')
    with (folder / '.gitignore').open('a', encoding='utf-8') as handle:
        handle.write(f'{pack.PRIVATE_NAMES}\n')
    git(folder, 'add', '.gitignore')
    git(folder, 'commit', '-q', '-m', 'ignore')


def test_a_shipped_file_holding_a_private_name_stops_the_pack_and_says_which(tmp_path):
    folder = repo(tmp_path)
    (folder / 'rules/one.md').write_text('Measured in Secret-Game, 2026.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, '# my projects\nsecret-game = a game project\n')
    assert pack.private_hits(folder) == ['rules/one.md: private name']  # never the name itself
    with pytest.raises(config.Refusal) as refused:
        pack.pack(folder, tmp_path / 'out', NOW)
    assert 'rules/one.md' in str(refused.value) and not list((tmp_path / 'out').glob('*.zip'))
    assert 'secret-game' not in str(refused.value).lower()


def test_a_private_name_counts_as_a_whole_word_in_every_tracked_text_file(tmp_path):
    folder = repo(tmp_path)
    (folder / 'rules/one.md').write_text('trustapp and rustapp5 are other words.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, 'rustapp\n')
    assert pack.private_hits(folder) == []
    (folder / 'tests/test_sinter.py').write_text('rustapp in a test the zip leaves out, a clone does not.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'three')
    assert pack.private_hits(folder) == ['tests/test_sinter.py: private name']


def test_binaries_and_archive_members_are_read_as_publish_reads_them(tmp_path):
    """j261 (audit M6): a file with a NUL byte, a zip member, a gzip are scanned (publish_checks' blob scan); the
    finding never shows the name."""
    import gzip
    import io
    folder = repo(tmp_path)
    (folder / 'mods/guard/hook.py').write_bytes(b'\0binary rustapp\n')
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('inner/notes.txt', 'made by Rustapp\n')
    (folder / 'rules/bundle.zip').write_bytes(packed.getvalue())
    (folder / 'rules/log.gz').write_bytes(gzip.compress(b'rustapp was here\n'))
    (folder / 'rules/clean.bin').write_bytes(b'\0\x01 nothing listed\n')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, 'rustapp\n')
    hits = pack.private_hits(folder)
    assert hits == ['mods/guard/hook.py: private name', 'rules/bundle.zip!inner/notes.txt: private name',
                    'rules/log.gz (unpacked): private name']
    with pytest.raises(config.Refusal):
        pack.pack(folder, tmp_path / 'out', NOW)


def test_an_archive_publish_cannot_read_is_said_so_and_does_not_stop_the_pack(tmp_path):
    """j261: publish refuses an unreadable archive (`archive not fully readable`); pack says it without refusing."""
    folder = repo(tmp_path)
    (folder / 'rules/broken.zip').write_bytes(b'PK\x03\x04 not a zip at all')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, 'rustapp\n')
    unchecked: list[str] = []
    assert pack.private_hits(folder, unchecked) == []
    assert unchecked == ['rules/broken.zip: archive not fully readable']
    lines = pack.pack(folder, tmp_path / 'out', NOW)
    assert 'rules/broken.zip: archive not fully readable' in lines, lines


def test_private_hits_skip_publish_ignored(tmp_path):
    """D7: docs/ is tracked in the private repo and never published: a name there is no leak. The colleague doc
    publishes, so it is scanned; a path nobody marks publish-ignore stays scanned."""
    folder = repo(tmp_path)
    for rel in ('docs/2026-10-01-notes.md', 'skills/alpha/docs/design.md', 'mods/docs/guide.md',
                'docs/linux-team-sandbox.md', 'rules/one.md'):
        (folder / rel).write_text('rustapp here.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, 'rustapp\n')
    assert pack.private_hits(folder) == ['docs/linux-team-sandbox.md: private name', 'rules/one.md: private name']


def test_a_name_marked_exact_matches_only_in_that_case(tmp_path):
    folder = repo(tmp_path)
    (folder / 'rules/one.md').write_text('publisher sam, marketplace sam-mods.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, '!Sam = the owner\n')
    assert pack.private_hits(folder) == []
    (folder / 'rules/one.md').write_text('Sam said so.\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'three')
    assert pack.private_hits(folder) == ['rules/one.md: private name']


def test_a_name_marked_with_a_tilde_counts_inside_a_longer_word(tmp_path):
    folder = repo(tmp_path)
    (folder / 'rules/one.md').write_text('const secretGameOnly = 1\n', encoding='utf-8')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'two')
    names_file(folder, 'SecretGame\n')
    assert pack.private_hits(folder) == []
    names_file(folder, '~SecretGame\n')
    assert pack.private_hits(folder) == ['rules/one.md: private name']


def test_no_list_means_nothing_to_check(tmp_path):
    assert pack.private_hits(repo(tmp_path)) == []


NOT_CHECKED = f'Private names not checked: no {pack.PRIVATE_NAMES}.'


def test_no_list_adds_a_line_saying_names_were_not_checked_and_a_list_adds_none(tmp_path):
    folder = repo(tmp_path)
    assert NOT_CHECKED in pack.pack(folder, tmp_path / 'one', NOW)
    names_file(folder, 'secret-game\n')
    assert NOT_CHECKED not in pack.pack(folder, tmp_path / 'two', NOW)


OWNER_DOC = re.compile(r'[\w./-]*\bdocs/20\d\d-\d\d-\d\d[\w./-]*')  # a dated design doc: gitignored, owner-only
JOB_ID = re.compile(r'\bj\d{1,4}\b')
EXAMPLE_JOBS = {'j7', 'j9', 'j12', 'j13', 'j14'}  # example ids in command lines and record shapes


def shipped_markdown() -> tuple:
    listed = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, check=True, capture_output=True).stdout
    paths = [path for path in listed.decode('utf-8').split('\0') if path]
    shipped = pack._shipped(ROOT, paths)
    return {path: (ROOT / path).read_text(encoding='utf-8') for path in shipped if path.endswith('.md')
            and (ROOT / path).is_file()}, set(shipped)


def test_no_shipped_md_points_at_an_owner_only_doc_or_names_a_job_id():
    # A-F12: a clone or zip has no docs/ and no job board: such a pointer sends a colleague's session nowhere
    texts, shipped = shipped_markdown()
    assert len(texts) > 100
    docs = [f'{path}: {found}' for path, text in sorted(texts.items()) for found in OWNER_DOC.findall(text)
            if found not in shipped]
    jobs = [f'{path}: {found}' for path, text in sorted(texts.items()) for found in JOB_ID.findall(text)
            if found not in EXAMPLE_JOBS]
    assert docs == [] and jobs == []
