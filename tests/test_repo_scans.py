"""Checks that read files of the whole repository, each cheap: group `repo-scans` runs whole on every change outside
docs/. A new check of that kind goes here (tests/test_scan_places.py fails when it sits in a narrower group)."""
import importlib.util
import re
import subprocess
import sys

from helpers import ROOT
from sinterlib import pack

OWNER_DOC = re.compile(r'[\w./-]*\bdocs/20\d\d-\d\d-\d\d[\w./-]*')  # a dated design doc: gitignored, owner-only
JOB_ID = re.compile(r'\bj\d{1,4}\b')
EXAMPLE_JOBS = {'j7', 'j9', 'j12', 'j13', 'j14'}  # example ids in command lines and record shapes


def loaded(relative: str):
    """A module by path, its folder importable meanwhile only: this folder's `helpers` and the skills' stay apart."""
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(f'repo_scans_{path.stem}', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    sys.path.insert(0, str(path.parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(str(path.parent))
    return module


def files_holding(*words: str) -> list[str]:
    """Tracked text files outside docs/ that match `git grep`'s `words`."""
    done = subprocess.run(['git', '-C', str(ROOT), 'grep', '-I', '-l', *words, '--', '.', ':!docs'],
                          capture_output=True, text=True, encoding='utf-8', check=False)
    assert done.returncode in (0, 1), done.stderr  # 1 = no match
    return done.stdout.splitlines()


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


def test_no_give_token_text_shipped():
    """One token sentence everywhere shipped; phrases built by concatenation so this file never holds them."""
    fence = 'skills/sessions/skill/role_fence.py'
    assert files_holding('-i', '-F', '-e', 'give this token' + ' to that chat') == []
    pasted = files_holding('-F', '-e', 'never paste it' + ' into a chat')
    assert fence in pasted
    line = loaded(fence).TOKEN_LINE
    assert [name for name in pasted if name != fence and line not in (ROOT / name).read_text(encoding='utf-8')] == []


def test_no_tracked_file_holds_a_token_shape():
    """The publish tree reaches the child's clone under <S>: a token-shaped literal there would FAIL scan_tree."""
    public = 'sk-' + 'ant-oat01'  # split: this file never holds the prefix text itself
    assert files_holding('-E', '-e', loaded('rehearsal/redact.py').SK_ANT.pattern, '-e', public) == []


def test_no_printed_command_takes_a_free_text_field():
    """Judged by the sessions tests' own guard, which tests itself there."""
    guard = loaded('skills/sessions/tests/test_printed_command_sources.py')
    paths = {path.relative_to(ROOT).as_posix() for path, _ in guard.source_files(ROOT)}
    assert {'skills/sessions/skill/pi/guard_pi.py', 'skills/sessions/skill/pi/sinter-session/index.ts',
            'hooks/compact-handoff.py', 'mods/sinter-extension/install.py'} <= paths
    assert not [path for path in paths if '/test/' in path or path.endswith('_test.py')]
    hits = guard.scan(ROOT)
    assert not hits, '\n'.join(hits)


def test_one_real_profile_dir():
    """One real GetUserProfileDirectoryW call in shipped Python: any other module needing the profile folder imports
    this one."""
    found = files_holding('-F', '-e', 'GetUserProfileDirectoryW')
    assert [name for name in found if name.endswith('.py') and name.startswith(('skills/', 'sinterlib/', 'hooks/'))
            and '/tests/' not in name] == ['skills/sessions/skill/outside_hook_high_water.py']


def test_skill_commands_quote_the_skill_folder():
    # the Antigravity install writes ${CLAUDE_SKILL_DIR} as an absolute path, which a home may give a space
    bare = re.compile(r'\b(python3?|bash|sh|node|pwsh)\s+\$\{CLAUDE_SKILL_DIR\}')
    hits = [f'{path.relative_to(ROOT).as_posix()}:{number}' for path in sorted(ROOT.glob('skills/*/skill/**/*.md'))
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), start=1) if bare.search(line)]
    assert not hits, hits
