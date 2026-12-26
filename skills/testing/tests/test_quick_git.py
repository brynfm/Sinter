"""quick_git: what the tests' git reader answers is what git answers, whatever state a repository is in."""
import os
import re
import shutil

import pytest

import git_start
import quick_git

SHA_ONLY = re.compile(rb'[0-9a-f]{40}\n')
ON_PATHS = ('a/x.txt', 'top.txt', 'new/deep.txt')
QUESTIONS = [
    (quick_git.STATUS, None), (('status', '--porcelain', '--untracked-files=no'), None),
    (('rev-parse', '--show-toplevel'), None), (('rev-parse', '--path-format=absolute', '--git-common-dir'), None),
    (('rev-parse', '--abbrev-ref', 'HEAD'), None), (('rev-parse', 'HEAD'), None),
    (('rev-parse', '-q', '--verify', 'HEAD^{commit}'), None),
    (('rev-parse', '--verify', '--quiet', '--end-of-options', 'HEAD~1^{commit}'), None),
    (('rev-parse', '--verify', '--quiet', 'HEAD^{commit}'), None),
    (('ls-tree', '-r', '-z', '--full-tree', 'HEAD'), None), (('ls-files', '-v', '-s', '-z'), None),
    (('ls-files', '-z'), None), (('ls-files', '-z', '--others', '--exclude-standard'), None),
    (('ls-files', '-z', '--cached', '--others', '--exclude-standard'), None),
    (('diff', '--name-only', '-z', '--no-renames', 'HEAD~1', '--'), None),
    (('log', '--format=%s', 'HEAD~1..HEAD'), None),
    (('merge-base', '--is-ancestor', 'HEAD~1', 'HEAD'), None),
    (('merge-base', '--is-ancestor', 'HEAD', 'HEAD~1'), None),  # a no is always git's
    (('cat-file', '--batch'), b'HEAD:top.txt\nHEAD~1:a/x.txt\n'),
    (('hash-object', '--stdin-paths'), b'top.txt\n'),
    *((('check-attr', '-z', '--stdin', name), '\0'.join(ON_PATHS).encode() + b'\0')
      for name in ('filter', 'linguist-generated')),
]


def staged(repo):
    repo.write('top.txt', 'staged\n')
    repo.write('new/deep.txt')
    repo.git('add', '-A')
    repo.write('top.txt', 'staged, then edited\n')


def merged(repo):
    repo.git('checkout', '-q', '-b', 'side', 'HEAD~1')
    repo.write('side.txt')
    repo.commit()
    repo.git('merge', '-q', 'main')


def conflict(repo):
    repo.git('checkout', '-q', '-b', 'side', 'HEAD~1')
    repo.write('top.txt', 'other\n')
    repo.commit()
    repo.git('merge', '-q', 'main', check=False)


def lost_object(repo):
    tree = repo.git('rev-parse', 'HEAD^{tree}')
    path = repo.path / '.git/objects' / tree[:2] / tree[2:]
    os.chmod(path, 0o600)
    path.unlink()


def other_case(repo):
    (repo.path / 'top.txt').rename(repo.path / 'x')
    (repo.path / 'x').rename(repo.path / 'TOP.txt')


PLAIN = {
    'clean': lambda repo: None,
    'edited, one deleted, one new': lambda repo: (repo.write('top.txt', 'EDIT\n'), (repo.path / 'a/x.txt').unlink(),
                                                  repo.write('new/deep.txt')),
    'staged': staged,
    'left the index only': lambda repo: repo.git('rm', '-q', '--cached', 'top.txt'),
    'packed': lambda repo: repo.git('repack', '-adq'),
    'ignored folder': lambda repo: (repo.write('.gitignore', '__pycache__/\n'), repo.write('a/__pycache__/x.pyc'),
                                    repo.write('__pycache__'), repo.commit('.gitignore')),
    'names in byte order': lambda repo: [repo.write(name) for name in ('a.txt', 'a-b/c', 'a/é ü.txt', 'B', '_')],
    'line ends kept': lambda repo: repo.write('top.txt', 'a\r\nb\r\n'),
}
OTHER = {
    'no commit': lambda repo: repo.git('update-ref', '-d', 'refs/heads/main'),
    'one commit': lambda repo: repo.git('update-ref', 'refs/heads/main', 'HEAD~1'),
    'renamed': lambda repo: repo.git('mv', 'top.txt', 'moved.txt'),
    'merge': merged, 'conflict': conflict, 'object lost': lost_object, 'another case': other_case,
    'detached': lambda repo: repo.git('checkout', '-q', '--detach'),
    'attributes': lambda repo: repo.write('.gitattributes', '*.txt filter=lfs linguist-generated text eol=crlf\n'),
    'own attributes': lambda repo: repo.write('.git/info/attributes', '*.txt filter=x\n'),
    'exclude': lambda repo: (repo.write('.git/info/exclude', '*.txt\n'), repo.write('new/deep.txt')),
    'ignore pattern': lambda repo: (repo.write('.gitignore', '*.txt\n!top.txt\n'), repo.write('new/deep.txt')),
    'ignore file below': lambda repo: (repo.write('new/.gitignore', '*\n'), repo.write('new/deep.txt')),
    'hidden from status': lambda repo: (repo.git('update-index', '--assume-unchanged', 'top.txt'),
                                        repo.write('top.txt', 'EDIT\n')),
    'sparse': lambda repo: (repo.git('update-index', '--skip-worktree', 'top.txt'), (repo.path / 'top.txt').unlink()),
    'meant to add': lambda repo: (repo.write('new/deep.txt'), repo.git('add', '-N', 'new/deep.txt')),
    'a repository inside': lambda repo: (repo.write('new/x'), repo.git('init', '-q', cwd=repo.path / 'new')),
    'executable': lambda repo: repo.git('update-index', '--chmod=+x', 'top.txt'),
    'executable, committed': lambda repo: (repo.git('update-index', '--chmod=+x', 'top.txt'),
                                           repo.git('commit', '-q', '-m', 'third')),
    'ignored in another case': lambda repo: (repo.write('.gitignore', 'Build/\n'), repo.write('build/x')),
    'a tag named like the branch': lambda repo: repo.git('tag', 'main'),
    'an indented subject': lambda repo: repo.git('commit', '-q', '--allow-empty', '--cleanup=verbatim', '-m',
                                                 '  third'),
    'attributes in capitals': lambda repo: repo.write('.GITATTRIBUTES', '*.txt filter=lfs\n'),
    'a long path': lambda repo: repo.write('/'.join(['f' * 60] * 3 + ['x.txt'])),
    'config': lambda repo: repo.git('config', 'core.autocrlf', 'true'),
    'machine config': lambda repo: (repo.path.parent / 'gitconfig').write_text('[core]\n\tautocrlf = input\n'),
    'replaced commit': lambda repo: repo.git('replace', 'HEAD', 'HEAD~1'),
}

GITS_OWN = {'packed': [('cat-file', '--batch')]}  # a plain repository's question that goes to git all the same


@pytest.fixture(scope='module')
def prepared(tmp_path_factory):
    return tmp_path_factory.mktemp('prepared') / 'repo'


@pytest.fixture
def two_commits(repo, prepared):
    if prepared.exists():
        shutil.copytree(prepared, repo.path, dirs_exist_ok=True)
        return repo
    repo.write('top.txt')
    repo.write('a/x.txt')
    repo.commit(message='first')
    repo.write('top.txt', 'second\n')
    repo.commit(message='second')
    shutil.copytree(repo.path, prepared)
    return repo


@pytest.mark.parametrize('state', [*PLAIN, *OTHER])
def test_each_answer_is_gits_and_a_plain_repository_starts_no_git(two_commits, monkeypatch, state):
    """Faults: a test sees a clean or known tree where git sees another one, and the runner's mistake passes; the reader
    gives every question back to git, and the tests are slow again unseen."""
    {**PLAIN, **OTHER}[state](two_commits)
    monkeypatch.delenv('SINTER_QUICK_GIT', raising=False)
    given_back = []

    def real(folder, *args, **more):
        given_back.append(args)
        if args == ('cat-file', '--batch') and SHA_ONLY.fullmatch(more['data']):  # the reader's own, for a packed object
            return git_start.git(folder, *args, **more)
        return None  # git's to answer: nothing to compare
    git = quick_git.answering(real)
    for question, data in QUESTIONS:
        answer = git(two_commits.path, *question, data=data, own=True)
        if answer is not None:
            told = git_start.git(two_commits.path, *question, data=data, own=True)
            assert (told.returncode, told.stdout) == (0, answer.stdout), question
    if state in PLAIN:
        assert set(given_back) == {('merge-base', '--is-ancestor', 'HEAD', 'HEAD~1'), *GITS_OWN.get(state, ())}


@pytest.mark.parametrize('args, more', [
    (quick_git.STATUS, {}), (('diff', '--name-only', '-z', '--no-renames', 'HEAD~1', '--'), {}),
    (('hash-object', '--stdin-paths'), {'data': b'top.txt\n'})])
def test_a_call_the_runner_may_not_make_is_refused_here_too(two_commits, args, more):
    """Fault: the runner asks without saying whose folder it is: every user's run crashes, and its own tests pass."""
    with pytest.raises(ValueError, match='say whose it is'):
        quick_git.answering(git_start.git)(two_commits.path, *args, **more)
