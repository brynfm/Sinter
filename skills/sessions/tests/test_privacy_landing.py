"""j277 T8: landing scans each incoming commit in a privacy-mode project (spec D8(3), I2, I8; plan PF5) beside the
project's commit-msg hook. Fake names only: Quillon (user list), Moraine (project list); repos under the temp
folder; no output holds a listed name (D20)."""
import pytest

import privacy_commits
import privacy_config
import privacy_landing
import privacy_scan
import sessions_land_run as land_run
from outside_hook_privacy import CONFIG
from sessions_land_state import LandError
from test_pi_land import REFUSING_HOOK, Rig
from test_privacy_hooks import REAL, commit, git, head, new_repo, privacy_on

pytestmark = pytest.mark.usefixtures('privacy_git')

LISTED = ('quillon', 'moraine')
NO_NAMES = land_run.Names((), False, None)


def silent(*texts):
    shown = ' '.join(texts).lower()
    assert not [word for word in LISTED if word in shown], 'a listed name was printed'


@pytest.fixture
def repo(tmp_path):
    """Privacy on, lists present, one clean commit."""
    folder = new_repo(tmp_path, 'repo')
    privacy_on(folder, tmp_path)
    commit(folder, 'README.md', '# Project\n', 'start')
    return folder


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """test_pi_land's run j7-1, its project in privacy mode (privacy.json untracked: main stays clean)."""
    made = Rig(tmp_path, monkeypatch)
    privacy_on(made.project, tmp_path)
    return made


def landed(rig, capsys, files, message='pi j7-1: work'):
    """pi land of one worker commit -> (exit code, stdout)."""
    rig.work(files, message=message)
    assert rig.verdict() == 0
    capsys.readouterr()
    code = rig.land()
    return code, capsys.readouterr().out


# -- the commit-msg hook stays -----------------------------------------------------------------------------------------

def test_commit_msg_hook_present_still_runs(rig, capsys):
    (rig.project / '.git' / 'hooks' / 'commit-msg').write_text(REFUSING_HOOK, encoding='utf-8', newline='\n')
    before = rig.head()
    code, out = landed(rig, capsys, {'app.txt': 'new\n'}, message='pi j7-1: Fix SECRETNAME parser')
    assert code == 1 and out.startswith('HOOK_REFUSED') and 'private name' in out  # the hook's own words
    rig.unchanged(before)


# -- no hook: the scanner refuses ------------------------------------------------------------------------------------

def test_no_hook_scanner_refuses_incoming_name(rig, capsys):
    before = rig.head()
    code, out = landed(rig, capsys, {'notes.md': 'first\nAsk Quillon about it.\n'})
    assert code == 1 and out.startswith('HOOK_REFUSED') and 'privacy scan' in out and 'U1' in out
    silent(out)
    rig.unchanged(before)


def test_clean_commit_lands_in_privacy_mode(rig, capsys):
    """T8 M1: mode on, a clean worker commit: pi land lands it (a scan that raised in the pi environment would refuse
    every landing, fail closed hiding an outage)."""
    code, out = landed(rig, capsys, {'app.txt': 'new\n'})
    assert code == 0 and out.startswith('LANDED'), out


def test_clean_session_landing_in_privacy_mode_passes(repo):
    """T8 M1: land_run step 7 in a mode-on project, a clean commit, no names list: the skip note only."""
    before = head(repo)
    tip = commit(repo, 'notes.md', 'fine\n', 'clean work')
    assert land_run._messages_checked(repo, '1', f'{before}..{tip}', NO_NAMES) == (land_run.SKIP_NOTE,)


def test_incoming_refusal_names_the_commit_masked(repo):
    before = head(repo)
    clean = commit(repo, 'a.md', 'fine\n', 'clean work')
    hit = commit(repo, 'b.md', 'fine\n', 'about moraine here')
    commit(repo, 'c.md', 'fine\n', 'later work')
    found = privacy_landing.incoming_refusal(repo, before, head(repo))
    assert found is not None and found[0] == hit != clean
    assert found[1].startswith(f'privacy scan: {hit[:12]} (commit message):1') and 'P1' in found[1]
    silent(*found)


def test_session_landing_scans_incoming_commits(repo):
    """land_run step 7 (lanes, land --branch): the scan runs with no names list in the main tree."""
    before = head(repo)
    hit = commit(repo, 'notes.md', 'Ask Quillon.\n', 'notes')
    with pytest.raises(LandError) as caught:
        land_run._messages_checked(repo, '1', f'{before}..{hit}', NO_NAMES)
    assert caught.value.code == 1 and str(caught.value).startswith(f'Task 1: commit {hit}: privacy scan: ')
    silent(str(caught.value))


# -- identity --------------------------------------------------------------------------------------------------------

def test_landing_passes_real_identity_pair_with_flag(repo):
    before = head(repo)
    tip = commit(repo, 'clean.md', 'fine\n', 'clean', GIT_AUTHOR_NAME=REAL['name'], GIT_AUTHOR_EMAIL=REAL['email'])
    git(repo, 'config', '--local', 'user.name', REAL['name'])
    git(repo, 'config', '--local', 'user.email', REAL['email'])
    git(repo, 'config', '--local', privacy_config.REAL_IDENTITY_FLAG, 'true')
    assert privacy_landing.incoming_refusal(repo, before, tip) is None
    git(repo, 'config', '--local', privacy_config.REAL_IDENTITY_FLAG, 'false')
    found = privacy_landing.incoming_refusal(repo, before, tip)  # the flag is what accepts the pair
    assert found is not None and found[0] == tip and 'identity' in found[1]
    silent(*found)


# -- mode off --------------------------------------------------------------------------------------------------------

def scan_must_not_run(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError('scanned with privacy mode off')
    monkeypatch.setattr(privacy_commits, 'scan_commits', refuse)


@pytest.mark.parametrize('config', ['mode false', 'absent'])
def test_mode_off_landing_unchanged(tmp_path, monkeypatch, config):
    folder = new_repo(tmp_path, 'repo')
    privacy_on(folder, tmp_path, mode=False)
    if config == 'absent':
        (folder / CONFIG).unlink()
    before = commit(folder, 'README.md', '# Project\n', 'start')
    tip = commit(folder, 'notes.md', 'Ask Quillon.\n', 'about Moraine')
    scan_must_not_run(monkeypatch)
    assert privacy_landing.incoming_refusal(folder, before, tip) is None
    assert land_run._messages_checked(folder, '1', f'{before}..{tip}', NO_NAMES) == (land_run.SKIP_NOTE,)


def test_mode_off_pi_landing_unchanged(tmp_path, monkeypatch, capsys):
    made = Rig(tmp_path, monkeypatch)
    privacy_on(made.project, tmp_path, mode=False)
    scan_must_not_run(monkeypatch)
    code, out = landed(made, capsys, {'notes.md': 'Ask Quillon.\n'})
    assert code == 0 and out.startswith('LANDED')


# -- fail closed -----------------------------------------------------------------------------------------------------

def test_scan_failure_refuses_masked(repo, monkeypatch):
    before = head(repo)
    tip = commit(repo, 'a.md', 'fine\n', 'work')

    def broken(*args, **kwargs):
        raise RuntimeError('object for Quillon\nmissing')
    monkeypatch.setattr(privacy_commits, 'scan_commits', broken)
    found = privacy_landing.incoming_refusal(repo, before, tip)
    assert found is not None and found[0] == tip and found[1].startswith('privacy scan could not run: ')
    assert '\n' not in found[1]
    silent(*found)


def test_unreadable_config_refuses(repo):
    before = head(repo)
    tip = commit(repo, 'a.md', 'fine\n', 'work')
    (repo / CONFIG).write_bytes(b'{not json')
    found = privacy_landing.incoming_refusal(repo, before, tip)
    assert found is not None and found[0] == tip and found[1].startswith('privacy scan could not run: ')


def test_unreadable_list_detail_prints_no_home_path(repo, tmp_path):
    """j277 final-d N1 (D20): the lists cannot be read (no scope to mask with): the detail names the list from home
    and its fix, never the home path (a run-time term) -- the landing line reaches Claude."""
    before = head(repo)
    tip = commit(repo, 'a.md', 'fine\n', 'work')
    (tmp_path / '.claude' / 'sinter' / privacy_scan.USER_LIST).unlink()
    (tmp_path / '.claude' / 'sinter' / privacy_scan.USER_LIST).mkdir()  # a folder at the list's path: unreadable
    found = privacy_landing.incoming_refusal(repo, before, tip)
    assert found is not None and found[0] == tip and found[1].startswith('privacy scan could not run: ')
    assert '~/.claude/sinter/' in found[1], found
    assert str(tmp_path).lower() not in found[1].lower() and tmp_path.as_posix().lower() not in found[1].lower()


def test_unreadable_config_detail_is_the_error_type(repo, tmp_path):
    """j277 final-d N1: a config error names no path either (its text holds <repo>/.claude/privacy.json)."""
    before = head(repo)
    tip = commit(repo, 'a.md', 'fine\n', 'work')
    (repo / CONFIG).write_bytes(b'{not json')
    found = privacy_landing.incoming_refusal(repo, before, tip)
    assert found is not None and tmp_path.as_posix().lower() not in found[1].lower(), found


def test_unreadable_config_refuses_even_when_mode_was_off(tmp_path):
    """T8 M4, intended: a privacy.json that cannot be read cannot say mode is off: the landing refuses (as P8's
    hooks)."""
    folder = new_repo(tmp_path, 'repo')
    privacy_on(folder, tmp_path, mode=False)
    before = commit(folder, 'README.md', '# Project\n', 'start')
    tip = commit(folder, 'a.md', 'fine\n', 'work')
    (folder / CONFIG).write_bytes(b'{not json')
    found = privacy_landing.incoming_refusal(folder, before, tip)
    assert found is not None and found[0] == tip and found[1].startswith('privacy scan could not run: ')


def test_scan_that_cannot_run_stops_the_landing_for_the_owner(repo, monkeypatch):
    """T8 M3: a scanner failure is no content refusal: exit 2 with its reason, never "fix that commit"."""
    before = head(repo)
    tip = commit(repo, 'a.md', 'fine\n', 'work')

    def broken(*args, **kwargs):
        raise RuntimeError('object missing')
    monkeypatch.setattr(privacy_commits, 'scan_commits', broken)
    with pytest.raises(LandError) as caught:
        land_run._messages_checked(repo, '1', f'{before}..{tip}', NO_NAMES)
    text = str(caught.value)
    assert caught.value.code == 2 and 'privacy scan could not run: object missing' in text, text
    assert 'fix that commit' not in text and text.startswith('Task 1: ')
