"""A protected landing while a chat outside Claude coordinates: asked of the user, answered by their press in VS Code
(sessions_land_press). Same tmp repo as test_land_branch."""
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

import sessions
import sessions_digest
import sessions_land
import sessions_land_branch as branch_land
import sessions_land_press as land_press
import sessions_land_run
import sessions_land_worktree as worktree
import sessions_press
import sessions_relayed
import sessions_seat_handover
import sessions_store as store
from helpers import coordinated, me, NOW, put_file, seat_codex, write_record
from land_helpers import commit, git_ok
from sessions_base import _stamp
from sessions_land_state import LandError
from test_land_branch import common, host_view, main_state, never, passing, repo, stays_in_tmp  # noqa: F401
from test_land_worktree import AUTHOR, branch_commit, COORDINATOR

OWNED, GUARDED = 'CLAUDE.md', 'skills/sessions/skill/sessions_push_main.py'  # push-main's list alone holds the second


class Rig:
    """The repo with a Codex chat in the seat, AUTHOR's record, and the proof as `proof` says; `lines`: what a press gave."""

    def __init__(self, repo, monkeypatch, capsys):
        self.repo, self.monkeypatch, self.capsys = repo, monkeypatch, capsys
        self.main, self.lines, self.proof, self.now = repo.main.resolve(), [], None, NOW
        put_file(self.main, AUTHOR, 'the author', folder=self.main, name='shipwright')
        seat_codex(self.main)
        coordinated(None, self.main)
        monkeypatch.chdir(self.main)
        monkeypatch.setattr(sessions_press, 'PLATFORM', 'win32')
        monkeypatch.setattr(sessions_press, 'why_not_pressed', lambda env, line: self.lines.append(line) or self.proof)
        monkeypatch.setattr(sessions_seat_handover, '_tell_windows', lambda project, text: None)
        monkeypatch.setattr(sessions_land_run, 'land_power', lambda *_: None)
        monkeypatch.setattr(branch_land, 'land_power', lambda *_: None)  # who may land at all: test_role_fence
        monkeypatch.setattr(worktree, 'find_caller', lambda root, env, need_records: SimpleNamespace(session_id=AUTHOR))

    def change(self, branch='j7', path=OWNED, text='job'):
        return branch_commit(self.repo, branch, path, text)

    def land(self, sha, branch='j7', ok=None, runner=never):
        return branch_land.land_branch(self.main, branch, sha, self.repo.env, self.now, True, runner, ok=ok, tests='on')

    def refused(self, sha, branch='j7', ok=None):
        before = main_state(self.repo)
        with pytest.raises(LandError) as caught:
            self.land(sha, branch, ok)
        assert caught.value.code == 1 and main_state(self.repo) == before
        return str(caught.value)

    def shown(self):
        return land_press.landings(self.main, self.now)

    def press(self, shown, *more, **other):
        shown = {**shown, **other}
        env = {name: value for name, value in self.repo.env.items() if name != 'CLAUDE_CODE_SESSION_ID'}
        code = sessions.main(['land', '--allow', shown['branch'], shown['sha'], shown['hash'], *more, '--pressed'], env, self.now)
        return code, self.capsys.readouterr().out

    def decided(self):
        with sessions._reading(self.main) as conn:
            return [(row['session'], row['text'], row['where_']) for row in store.decisions_since(conn, '')]

    def asks(self):
        return sessions.load_session_files(self.main)[AUTHOR].asks

    def leave_the_seat(self):
        self.monkeypatch.setattr(land_press, 'outside_seat', lambda *_: None)
        self.monkeypatch.setattr(worktree, 'project_coordinator', lambda project: SimpleNamespace(holder=COORDINATOR))


@pytest.fixture
def rig(repo, monkeypatch, capsys):
    return Rig(repo, monkeypatch, capsys)


def test_the_users_press_lands_what_they_were_shown_and_nothing_else(rig):
    """Faults: a yes nobody pressed; one for a tip or files that changed under the open question, or for another branch; a
    question the chat withdrew, or a Claude coordinator's again, still answered; the user's own files not named."""
    git_ok(rig.main, 'branch', 'j9')
    sha = rig.change(path=GUARDED) and rig.change()
    said = rig.refused(sha)
    assert 'VS Code asks the user, as a1,' in said and f'sessions.py land --branch j7 --commit {sha} --protected-ok\nIf no' in said
    assert rig.refused(sha) == said and len(rig.asks()) == 1
    shown, = rig.shown()
    assert {key: shown[key] for key in ('branch', 'sha', 'job', 'by', 'files', 'own', 'plain')} == {
        'branch': 'j7', 'sha': sha, 'job': None, 'by': 'shipwright', 'files': [OWNED, GUARDED], 'own': [OWNED], 'plain': True}
    assert (shown['at'], shown['noAt'], shown['loaded']) == (_stamp(NOW), None, [OWNED])  # main holds none yet
    rig.proof = 'a chat runs it'
    assert rig.press(shown)[0] == 3 and rig.press(shown, '--no')[0] == 3
    assert rig.lines == [f'land j7 {sha} {shown["hash"]}', f'no-land j7 {sha} {shown["hash"]}']
    rig.proof = None
    look_again = (1, land_press.LOOK_AGAIN + '\n')
    assert rig.press(shown, hash='0' * 64) == look_again
    assert rig.press(shown, branch='j9') == look_again
    newer = rig.change(text='more')
    assert rig.press(shown) == look_again and rig.shown() == []
    assert 'not the newest' in rig.refused(sha)
    rig.refused(newer)
    shown, = rig.shown()
    with rig.monkeypatch.context() as seat:
        seat.setattr(land_press, 'outside_seat', lambda *_: None)
        assert rig.press(shown) == look_again and rig.shown() == []
    with sessions._writing(rig.main) as conn:
        store.drop_asks(conn, AUTHOR, [rig.asks()[0].id])
    assert rig.press(shown) == look_again and rig.decided() == []
    rig.refused(newer)
    assert rig.press(rig.shown()[0])[0] == 0
    assert rig.decided() == [('user-press', f'land-ok j7 {newer}', 'VS Code')]
    assert rig.asks()[0].answer.startswith('Yes') and rig.shown() == []
    with sessions._reading(rig.main) as conn:
        assert sessions_relayed.is_by_press(conn, AUTHOR, rig.asks()[0].id)
    assert [item.recorder for item in sessions_relayed.relayed_of(rig.main, NOW)] == [sessions_relayed.USER_SHOWN]
    rig.leave_the_seat()  # the yes is the user's: it holds whoever coordinates by then
    assert rig.land(newer, runner=passing)[-1].endswith(f'under d1 (the user, in VS Code): {OWNED}, {GUARDED}')
    rig.monkeypatch.setattr(sessions_land, 'land_power', lambda *_: None)
    args = ['land', '--branch', 'j7', '--commit', newer, '--protected-ok']
    assert sessions.main(args, rig.repo.env, NOW) == 1 and rig.asks() == ()  # landed already: its question leaves Needs you


def a_no_an_old_question_and_a_full_list(rig):
    """A chat asks until the user gives in, or floods them; a question the user left for days is gone, asked no more or not
    to be answered, or keeps others from being asked; a file name that cannot be shown takes a yes."""
    sha = rig.change()
    rig.refused(sha)
    shown, = rig.shown()
    rig.now = NOW + timedelta(days=9, hours=3)
    land_press.close_over(rig.main, rig.now)
    assert rig.shown() == [{**shown, 'at': _stamp(NOW + timedelta(days=9))}] and len(rig.asks()) == 1
    rig.now = NOW
    assert rig.press(shown, '--no')[0] == 0 and rig.decided() == []
    assert rig.asks()[0].answer.startswith('No') and rig.press(shown)[0] == 1
    assert 'The user said no to j7' in rig.refused(sha) and rig.shown() == []
    second = rig.change(text='another way')
    rig.now = NOW + timedelta(minutes=5)
    rig.refused(second)
    assert [(each['sha'], each['noAt']) for each in rig.shown()] == [(second, _stamp(NOW))]
    rig.now = NOW + timedelta(minutes=5 + land_press.ASK_AGAIN_MINUTES)  # the question comes anew, the ask is the same
    asks = [each.id for each in rig.asks()]
    for minutes, renewed in ((-1, 5), (0, 5 + land_press.ASK_AGAIN_MINUTES), (3, 5 + land_press.ASK_AGAIN_MINUTES)):
        rig.now = NOW + timedelta(minutes=5 + land_press.ASK_AGAIN_MINUTES + minutes)
        rig.refused(second)
        assert [each['at'] for each in rig.shown()] == [_stamp(NOW + timedelta(minutes=renewed))]
    assert [each.id for each in rig.asks()] == asks
    rig.now = NOW + timedelta(hours=land_press.NO_HOURS)
    assert [each['noAt'] for each in rig.shown()] == [None]
    rig.now = NOW
    for number in range(20, 24):
        rig.refused(rig.change(f'j{number}'), f'j{number}')
    assert 'wait for the user' in rig.refused(sixth := rig.change('j30'), 'j30')
    rig.now = NOW + timedelta(hours=land_press.COUNTED_HOURS + 1)
    assert 'VS Code asks the user' in rig.refused(sixth, 'j30')
    old = next(each for each in rig.shown() if each['branch'] == 'j20')
    assert rig.press(old)[0] == 0 and rig.decided() == [('user-press', f'land-ok j20 {old["sha"]}', 'VS Code')]
    assert not land_press.is_plain(['CLAUDE~1/rules/x.md'])  # the file it stands for is not the one named
    rig.monkeypatch.setattr(land_press, 'PATH_MAX', 3)
    shown = rig.shown()[0]
    assert (shown['plain'], shown['files']) == (False, [OWNED]) and rig.press(shown)[0] == 1


def a_file_main_renamed(rig, to='hooks/long.py'):
    """git's rebase follows main's rename, so the landing changes a guarded file the user was not asked about."""
    (rig.main / 'tools' / 'long.py').write_text('\n'.join(f'line {number}' for number in range(40)) + '\n', encoding='utf-8')
    git_ok(rig.main, 'add', 'tools/long.py')
    commit(rig.main, 'a long file')
    text = (rig.main / 'tools' / 'long.py').read_text(encoding='utf-8').replace('line 20', 'line twenty').rstrip('\n')
    shas = {branch: rig.change(branch) and rig.change(branch, 'tools/long.py', text) for branch in ('j7', 'j8')}
    rig.refused(shas['j7'])
    assert rig.press(rig.shown()[0])[0] == 0
    (rig.main / to).parent.mkdir(parents=True, exist_ok=True)
    git_ok(rig.main, 'mv', 'tools/long.py', to)
    commit(rig.main, 'moved')
    for branch, sha in shas.items():
        assert f'{to}. Rebase {branch} onto main' in rig.refused(sha, branch)
    assert len(rig.asks()) == 1  # j8: never asked


def a_file_main_renamed_into_push_mains_list(rig):
    """land's own list does not hold it, so no refusal of land's names it."""
    a_file_main_renamed(rig, GUARDED)


def a_question_that_is_over(rig):
    """One damaged landing record hides every question, or stops the cleaning; a question nobody can be asked any more stays in
    Needs you; one is put where no press can be proven; the press's words mixed with a landing's."""
    for branch in ('j7', 'j8', 'j9'):
        rig.refused(rig.change(branch), branch)
    damaged = branch_land.branch_record_path(common(rig.repo), 'j8', 'wt')
    damaged.parent.mkdir(parents=True, exist_ok=True)
    damaged.write_text('[', encoding='utf-8')
    first, last = rig.shown()
    assert (first['branch'], last['branch']) == ('j7', 'j9')
    git_ok(rig.main, 'branch', '-m', 'j9', 'j10')
    land_press.close_over(rig.main, NOW)
    assert len(rig.asks()) == 2
    damaged.unlink()
    git_ok(rig.main, 'branch', '-m', 'j10', 'j9')
    for more in (['--branch', 'j7'], ['--ok', 'd1'], ['plan.md']):
        assert rig.press(first, *more) == (2, land_press.FORM + '\n') and not rig.lines
    assert rig.press(first)[0] == 0
    rig.monkeypatch.setattr(sessions_press, 'PLATFORM', 'linux')
    assert f'land-ok j9 {last["sha"]}' in rig.refused(last['sha'], 'j9') and len(rig.asks()) == 2
    rig.leave_the_seat()
    config = Path(rig.repo.env['CLAUDE_CONFIG_DIR'])
    write_record(config, 100, AUTHOR, cwd=str(rig.main), name='shipwright')
    sessions.main(['go', '--task', 'the next one'], {**rig.repo.env, **me(config, AUTHOR)}, NOW)
    left, = rig.asks()
    assert left.answer.startswith('Yes')  # the yes is the user's, whoever coordinates


@pytest.mark.parametrize('fault', [a_no_an_old_question_and_a_full_list, a_file_main_renamed,
                                   a_file_main_renamed_into_push_mains_list, a_question_that_is_over])
def test_the_question_is_put_once_and_whole(rig, fault):
    fault(rig)


def test_the_question_names_an_agents_md_origins_guide_does_not_replace(rig):
    """Fault: the user's own instruction file is asked about as any other, or the question is lost."""
    def guide(text):
        (rig.main / 'CLAUDE.md').write_text(text, encoding='utf-8')
        git_ok(rig.main, 'add', 'CLAUDE.md')
        commit(rig.main, 'a guide')
    guide('# Rules\n')
    rig.refused(rig.change(path='AGENTS.md'))
    assert [each['own'] for each in rig.shown()] == [[]]  # no origin: judged by the main here
    git_ok(rig.main, 'update-ref', 'refs/remotes/origin/main', 'HEAD')
    assert [(each['files'], each['own']) for each in rig.shown()] == [(['AGENTS.md'], [])]
    guide('@AGENTS.md\n')  # landed here, not pushed: the change lands on a main whose guide is AGENTS.md
    assert [(each['files'], each['own']) for each in rig.shown()] == [(['AGENTS.md'], ['AGENTS.md'])]


def test_the_presss_name_is_no_ok_by_itself(rig):
    """Faults: the press's yes pushes or publishes; a line under its name with no press behind it lands, or reads as the
    user's; a chat takes the name and logs one."""
    sha = rig.change()

    def refusal(text, wanted, where='VS Code'):
        with sessions._writing(rig.main) as conn:
            number = store.add_decision(conn, '2026-10-06T19:00:00Z', 'user-press', text, where, False, None)
        return worktree.ok_refusal(rig.main, rig.repo.env, f'd{number}', wanted, own_refused=False)

    for text in (f'push-ok {sha}', f'push-ok {sha} good-now', 'push-rights role builder on'):
        assert refusal(text, text) == land_press.NOT_A_LANDING
    assert refusal(f'land-ok j7 {sha}', f'land-ok j7 {sha}') == land_press.NO_PRESS
    assert land_press.NO_PRESS in rig.refused(sha, ok='d4')
    before = rig.decided()
    for name, text in (('user-press', f'land-ok j7 {sha}'), ('user-press', 'pick sqlite'), ('User-Press', 'pick sqlite')):
        env = {**rig.repo.env, 'CLAUDE_CODE_SESSION_ID': name}
        assert sessions.main(['decided', text, '--where', 'VS Code'], env, NOW) == 2
    assert rig.decided() == before
    row = {'session': 'user-press', 'text': f'land-ok j7 {sha}', 'where_': 'VS Code', 'taste': 0, 'job': None}
    assert 'the user, in VS Code' in sessions_digest._decision_text(row, 'user-pre')
    assert 'user-pre)' in sessions_digest._decision_text({**row, 'text': 'pick sqlite'}, 'user-pre')
