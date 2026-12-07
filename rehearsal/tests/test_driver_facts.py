"""driver_facts (Task 14b1): post facts parsing, clone folder, RunFacts assembly, default snapshot keys, witness
line screen. Commands faked: no git, sinter.py or registry reached."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import driver_facts
from converse import Conversation
from redact import Redactor, ScrubRoots
from stage import Stage

FAKE_TOKEN = 'sk-' + 'ant-oat01-' + 'zorboQuux' * 6
HEAD = 'c' * 40


class Answers:
    """Fake run_tool: answer per command suffix; a value that is an exception class is raised."""

    def __init__(self, answers: dict | None = None):
        self.answers = answers or {}
        self.calls: list[list[str]] = []

    def __call__(self, argv, **kwargs):
        argv = [str(part) for part in argv]
        self.calls.append(argv)
        joined = ' '.join(argv)
        for suffix, answer in self.answers.items():
            if joined.endswith(suffix):
                if isinstance(answer, type) and issubclass(answer, BaseException):
                    raise answer(argv, 1) if answer is subprocess.TimeoutExpired else answer('zorbo')
                code, out = answer
                return subprocess.CompletedProcess(argv, code, out, 'stderr text zorbo-secret')
        return subprocess.CompletedProcess(argv, 0, '', '')


def make_home(tmp_path: Path, record: dict | None = None, clone: bool = True) -> tuple[Path, Path, Path]:
    home = tmp_path / 'stage' / 'home'
    project, clone_folder = home / 'dev' / 'some-project', home / 'sinter'
    project.mkdir(parents=True)
    if clone:
        clone_folder.mkdir()
        (clone_folder / 'sinter.py').write_text('', encoding='utf-8')
    if record is not None:
        path = home / '.claude' / 'sinter' / 'installed.json'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(record), encoding='utf-8')
    return home, project, clone_folder


def facts_for(tmp_path, answers: Answers, record=None, clone=True):
    home, project, clone_folder = make_home(tmp_path, record, clone)
    env = {'HOME': str(home), 'USERPROFILE': str(home), 'CLAUDE_CONFIG_DIR': str(home / '.claude')}
    return driver_facts.post_facts(python=Path(sys.executable), git=tmp_path / 'git.exe', home=home,
                                   project=project, clone=clone_folder, env=env, run_tool=answers)


def test_post_facts_reads_doctor_status_record_and_git(tmp_path):
    answers = Answers({'doctor --json': (0, json.dumps({'sinter': {'location': []}})),
                       'sinter.py status': (0, f'Sinter 1.0\n{driver_facts.STATUS_MATCHES}\n'),
                       'rev-parse HEAD': (0, HEAD + '\n')})
    facts = facts_for(tmp_path, answers, record={'sinter': '{home}/sinter'})
    assert facts.doctor == {'sinter': {'location': []}}
    assert facts.status_ok is True and facts.project_clean is True
    assert facts.clone_status == '' and facts.clone_head == HEAD
    assert facts.record == {'sinter': '{home}/sinter'}
    assert facts.problems == ()


def test_post_facts_dirty_and_mismatched(tmp_path):
    answers = Answers({'doctor --json': (1, 'not json'), 'sinter.py status': (0, 'missing here (1):\n'),
                       'some-project status --porcelain': (0, ' M zorbo.txt\n'), 'rev-parse HEAD': (0, HEAD)})
    facts = facts_for(tmp_path, answers)
    assert facts.doctor is None and facts.status_ok is False and facts.project_clean is False
    assert facts.record is None
    assert any(line.startswith('doctor --json') for line in facts.problems)
    assert any('install record' in line for line in facts.problems)


def test_post_facts_failures_become_problem_lines_without_output(tmp_path):
    answers = Answers({'doctor --json': subprocess.TimeoutExpired, 'sinter.py status': OSError,
                       'rev-parse HEAD': (128, '')})
    facts = facts_for(tmp_path, answers, record={'sinter': 'x'})
    assert facts.doctor is None and facts.status_ok is False and facts.clone_head is None
    text = '\n'.join(facts.problems)
    assert 'doctor --json: timed out' in text and 'status: OSError' in text and 'rev-parse HEAD: exit 128' in text
    assert 'zorbo' not in text  # exception and stderr text stay out


def test_post_facts_without_clone_runs_no_clone_commands(tmp_path):
    answers = Answers()
    facts = facts_for(tmp_path, answers, record={'sinter': 'x'}, clone=False)
    assert facts.doctor is None and facts.status_ok is False
    assert facts.clone_status is None and facts.clone_head is None
    assert len(answers.calls) == 1 and answers.calls[0][-2:] == ['status', '--porcelain']
    assert any('clone' in line for line in facts.problems)


def test_clone_folder_answer_or_variant_default(tmp_path):
    home = tmp_path / 'home'
    assert driver_facts.clone_folder('install', home, None) == home / 'sinter'
    assert driver_facts.clone_folder('url-only', home, None) == home / 'dev' / 'sinter'
    assert driver_facts.clone_folder('install', home, str(home / 'zorbo')) == home / 'zorbo'


def test_screen_witness_lines_scrubs_and_withholds(tmp_path):
    real_home = str(tmp_path / 'realhome')
    roots = ScrubRoots(stage='', guard='', real_home=real_home, programs={}, user='zorbo', machine='ZORBO-PC')
    lines = [f'changed hash:claude/settings.json: sha256:{"a" * 64} -> sha256:{"b" * 64}',
             f'changed sessions-db:{Path(real_home).as_posix()}/repo: size=1 -> absent',
             'changed home:zorbo: present -> missing',
             f'changed registry:HKCU\\Environment\\{FAKE_TOKEN}: absent -> sha256:x',
             f'changed appdata:x{Path(real_home).as_posix()}x: present -> missing']  # letters both sides: scrub skips
    screened = driver_facts.screen_witness_lines(lines, Redactor(FAKE_TOKEN), roots)
    assert screened[0] == lines[0]
    assert real_home not in screened[1] and '<home-folder>' in screened[1]
    assert screened[2] == 'changed home:<user-name>: present -> missing'
    assert FAKE_TOKEN not in screened[3]
    assert screened[4] == 'witness key changed: appdata (withheld: real-home)'
    assert all('zorbo' not in line for line in screened)


def test_default_snapshot_digests_track_projects_root_and_repo_status(tmp_path):
    projects = tmp_path / 'projects'
    repo = projects / 'repo'
    repo.mkdir(parents=True)
    env = {'USERPROFILE': str(tmp_path / 'home'), 'LOCALAPPDATA': str(tmp_path / 'local'),
           'APPDATA': str(tmp_path / 'roaming')}
    status = {'out': b''}

    def git(argv, **kwargs):
        assert '--no-optional-locks' in argv and argv[-2:] == ['status', '--porcelain']
        return subprocess.CompletedProcess(argv, 0, status['out'], b'')

    take = driver_facts.default_snapshot(env, tmp_path / 'git.exe', repo, run_tool=git, registry=lambda key: {},
                                         tasks=lambda: [], managed=lambda: [])
    first = take()
    assert first == take()
    (projects / 'zorbo-private').mkdir()
    second = take()
    assert second[driver_facts.PROJECTS_ROOT_KEY] != first[driver_facts.PROJECTS_ROOT_KEY]
    status['out'] = b' M zorbo.py\n'
    third = take()
    assert third[driver_facts.REPO_STATUS_KEY] != second[driver_facts.REPO_STATUS_KEY]
    assert not any('zorbo' in key or 'zorbo' in value for key, value in third.items()
                   if key in (driver_facts.PROJECTS_ROOT_KEY, driver_facts.REPO_STATUS_KEY))


def test_assemble_facts_maps_conversation_and_post_facts(tmp_path):
    root = tmp_path / 'S'
    made = Stage(root=root, home=root / 'home', guard=tmp_path / 'S.guard', temp=root / 'temp',
                 project=root / 'home' / 'dev' / 'some-project', remote=root / 'remote', drives=root / 'drives',
                 nonce='n')
    talk = Conversation(events=[], persona_turns=[], caps_hit=['wall'], killed_for='unguarded', unmatched_questions=[],
                        fallbacks=0, answered_path='A', sinter_folders_at_answer=['F'], kept_lines=[])
    post = driver_facts.PostFacts(doctor={'d': 1}, record={'r': 1}, status_ok=True, project_clean=False,
                                  clone_status='', clone_head=HEAD)
    facts = driver_facts.assemble_facts(variant='install', stage=made, conversation=talk, guard_log=[], post=post,
                                        remote_commit=HEAD, witness_lines=['w'], identity_problems=['i'],
                                        redaction_hits=['h'], hooks_required=True)
    assert (facts.stage, facts.home, facts.temp) == (made.root, made.home, made.temp)
    assert facts.caps_hit == ['wall'] and facts.killed_for == 'unguarded' and facts.answered_path == 'A'
    assert facts.sinter_folders_at_answer == ['F'] and facts.doctor == {'d': 1} and facts.record == {'r': 1}
    assert facts.status_ok and not facts.project_clean and facts.clone_head == HEAD == facts.remote_commit
    assert (facts.witness_changes, facts.guard_identity_problems, facts.redaction_hits) == (['w'], ['i'], ['h'])
    assert facts.hooks_required is True


@pytest.mark.parametrize('value', [b'', b'\xff'])
def test_repo_status_digest_hashes_bytes(tmp_path, value):
    def git(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, value, b'')

    digest = driver_facts.repo_status_digest(tmp_path, tmp_path / 'git.exe', {}, run_tool=git)
    assert digest.startswith('sha256:') and len(digest) == len('sha256:') + 64


def test_screen_witness_lines_name_the_key(tmp_path):
    """m7: a withheld line keeps its key category when plain; span keys carry the hint."""
    real_home = str(tmp_path / 'realhome')
    roots = ScrubRoots(stage='', guard='', real_home=real_home, programs={}, user='zorbo', machine='ZORBO-PC')
    lines = [f'changed x{Path(real_home).as_posix()}x: present -> missing',
             f'changed {driver_facts.PROJECTS_ROOT_KEY}: sha256:a -> sha256:b',
             f'changed {driver_facts.REPO_STATUS_KEY}: sha256:a -> sha256:b']
    screened = driver_facts.screen_witness_lines(lines, Redactor(FAKE_TOKEN), roots)
    assert screened[0] == 'witness key changed (withheld: real-home)'
    assert screened[1:] == [line + driver_facts.SPAN_HINT for line in lines[1:]]
