"""pi land's DIRTY check follows git's content view: a path git status lists as M whose content equals HEAD after
git's filters (line-ending normalisation) is no dirt; temp git repos only, on test_pi_land's rig."""
import subprocess

import sessions_pi_state as pi_state
from test_pi_land import OWNER, git, rig  # noqa: F401  (rig: the fixture)


def stat_only_change(project):
    """eol.txt committed with LF, rewritten with CRLF under eol=lf + core.autocrlf: status lists it M, git diff sees
    no change. Bytes, not text mode: a CRLF blob is never normalised, so it would show no M."""
    (project / '.gitattributes').write_bytes(b'* text=auto eol=lf\n')
    (project / 'eol.txt').write_bytes(b'line\n')
    git(project, 'add', '.gitattributes', 'eol.txt')
    git(project, *OWNER, 'commit', '-q', '-m', 'attributes')
    git(project, 'config', 'core.autocrlf', 'true')
    (project / 'eol.txt').write_bytes(b'line\r\n')
    status = git(project, '--no-optional-locks', 'status', '--porcelain=v1', '--untracked-files=no')
    quiet = subprocess.run(['git', '-C', str(project), '--no-optional-locks', 'diff', '--quiet', 'HEAD'],
                           capture_output=True)
    assert status == 'M eol.txt' and quiet.returncode == 0  # the setup git must show: M without a content change


def test_land_ignores_a_stat_only_change(rig, capsys):
    rig.work({'other.txt': 'from the worker\n'})
    assert rig.verdict() == 0
    stat_only_change(rig.project)
    capsys.readouterr()
    assert rig.land() == 0, capsys.readouterr().out
    assert (rig.project / 'other.txt').read_text(encoding='utf-8') == 'from the worker\n'
    assert pi_state.read_run(rig.state, 'j7-1').record.get('landed')


def test_land_still_refuses_a_content_change_beside_a_stat_only_one(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    stat_only_change(rig.project)
    head = rig.head()
    (rig.project / 'other.txt').write_text('edited, not committed\n', encoding='utf-8')
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('DIRTY')
    assert rig.head() == head and 'landed' not in pi_state.read_run(rig.state, 'j7-1').record


def test_land_refuses_a_staged_change_undone_in_the_working_copy(rig, capsys):
    rig.work({'app.txt': 'new\n'})
    assert rig.verdict() == 0
    head = rig.head()
    (rig.project / 'other.txt').write_text('staged\n', encoding='utf-8')
    git(rig.project, 'add', 'other.txt')
    (rig.project / 'other.txt').write_text('other\n', encoding='utf-8')
    capsys.readouterr()
    assert rig.land() == 1 and capsys.readouterr().out.startswith('DIRTY')
    assert rig.head() == head
