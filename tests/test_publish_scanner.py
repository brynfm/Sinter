"""j277 T3: sinterlib's publish checks run the one scanner (privacy_scan), loaded from the sessions skill folder
beside prepush_scan, never a copy (plan P16). Confined module (CONFINED_PREFIXES); invented names only."""
import json
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from sinterlib import publish
from sinterlib import publish_checks as checks

ROOT = Path(__file__).resolve().parent.parent
BACKSLASH = chr(92)
# Every module the scanner loads: each must be in CHECK_FILES (N2) and in the `publish` test target's paths. A new
# scanner module -> add it here.
SCANNER_MODULES = ('skills/sessions/skill/privacy_scan.py', 'skills/sessions/skill/privacy_readings.py',
                   'skills/sessions/skill/privacy_terms.py', 'skills/sessions/skill/privacy_text.py',
                   'skills/sessions/skill/outside_hook_privacy.py', 'skills/sessions/skill/outside_hook_core.py',
                   'skills/sessions/skill/outside_hook_paths.py', 'skills/sessions/skill/git_start.py')
# The privacy git hooks (j277 T5, T6): the push-safety list holds them too.
HOOK_MODULES = ('skills/sessions/skill/privacy_hooks.py', 'skills/sessions/skill/privacy_hooks_install.py',
                'skills/sessions/skill/privacy_commits.py', 'skills/sessions/skill/privacy_config.py',
                'skills/sessions/skill/role_fence.py', 'skills/sessions/skill/role_identity.py',
                'skills/sessions/skill/role_console.py', 'skills/sessions/skill/pid_namespace.py',
                'skills/sessions/skill/push_range.py')
# How the checks and the choice of the version ask git: a wrong answer there reads as a pass.
ASKING_MODULES = ('sinterlib/git_start.py', 'sinterlib/process.py', 'sinterlib/proven.py')


@pytest.fixture(autouse=True)
def lists_in_temp(tmp_path, monkeypatch):
    monkeypatch.setattr(checks._scanner(), 'LISTS_DIR_OF', lambda env: tmp_path / 'lists')


def test_publish_run_time_terms_unchanged(tmp_path, monkeypatch):
    """The re-export gives what publish_checks.run_time_terms gave before the move (output pinned from it)."""
    monkeypatch.setattr(socket, 'gethostname', lambda: 'examplehost-box')
    config = tmp_path / 'gitconfig'
    config.write_bytes(b'[user]\n\tname = Test Author\n\temail = a.tester@alicecorp.net\n')
    monkeypatch.setenv('GIT_CONFIG_GLOBAL', str(config))
    monkeypatch.setenv('GIT_CONFIG_NOSYSTEM', '1')
    repo = tmp_path / 'repo'
    repo.mkdir()
    subprocess.run(['git', 'init', '-q', str(repo)], check=True, capture_output=True)
    env = {'USERNAME': 'qtester', 'USER': 'Sinter', 'COMPUTERNAME': 'EXAMPLEHOST-1',
           'USERPROFILE': 'C:/Users/qtester', 'HOME': '/'}
    terms = checks.run_time_terms(env, repo, ['https://github.com/alicecorp/secret-repo.git', 'C:/temp/local.git'])
    assert terms == [('user name', 'qtester'), ('host name', 'EXAMPLEHOST-1'), ('host name', 'examplehost-box'),
                     ('home path', 'C:/Users/qtester'), ('home path', BACKSLASH.join(['C:', 'Users', 'qtester'])),
                     ('git name', 'Test Author'), ('git email', 'a.tester@alicecorp.net'),
                     ('git email domain', 'alicecorp.net'), ('url', 'github.com/alicecorp/secret-repo'),
                     ('url owner', 'alicecorp'), ('url', 'c:/temp/local')]


def test_publish_loader_imports_siblings():
    scanner = checks._scanner()
    assert callable(scanner.matcher_of)
    assert Path(scanner.__file__).resolve() == ROOT / 'skills' / 'sessions' / 'skill' / 'privacy_scan.py'
    assert 'outside_hook_privacy' in sys.modules
    assert checks._prepush().SHARED_URL_KEY == 'sinter.sharedUrl'
    assert checks._prepush().KEYS is scanner.KEYS  # one source
    assert callable(checks._metadata)  # Task 11's module: loaded by `--repo` publishes only (PF9)


def test_check_files_hold_scanner_modules():
    targets = json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']
    paths = next(target for target in targets if target['name'] == 'publish')['paths']
    for module in SCANNER_MODULES + HOOK_MODULES + ASKING_MODULES:
        assert module in publish.CHECK_FILES and module in paths, module


def test_publish_mask_uses_the_d4_matcher():
    """P16: a name glued to `_` (a word character to the old pattern, M7) is masked now."""
    reasons = ['C2 notes/quillon_plan.md (path): private name', 'C2 a.md:1: ' + 'AKIA' + 'Q' * 16]
    assert checks.mask_reasons(reasons, ['quillon']) == ['C2 notes/***_plan.md (path): private name', 'C2 a.md:1: ***']
