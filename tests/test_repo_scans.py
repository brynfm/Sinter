"""Checks that read files of the whole repository, each cheap: group `repo-scans` runs whole on every change outside
docs/. A new check of that kind goes here (tests/test_scan_places.py fails when it sits in a narrower group)."""
import ast
import importlib.util
import json
import re
import subprocess
import sys

import pytest

from helpers import ROOT
from sinterlib import chat_pack, pack

OWNER_DOC = re.compile(r'[\w./-]*\bdocs/20\d\d-\d\d-\d\d[\w./-]*')  # a dated design doc: gitignored, owner-only
JOB_ID = re.compile(r'\bj\d{1,4}\b')
EXAMPLE_JOBS = {'j7', 'j9', 'j12', 'j13', 'j14'}  # example ids in command lines and record shapes
# Git started without git_start, each with why. A new one belongs here only when git_start cannot do it: the network by
# the user's own login, a hidden settings answer, a limit that must end a whole process tree.
STARTED_PLAIN = {
    'harness/codex/guard_codex_forms.py::runner_parts': 'reads a command, starts nothing',
    'harness/codex/probes/setup_probe.py::create': 'init, in a new folder it has just made',
    'mods/sinter-extension/install.py::untracked': 'the file stands alone; GIT_OFF holds what reading the index needs',
    'scripts/sinter_rename.py::_git': 'a one-time tool, run by hand on a clone of the person\'s own',
    'sinterlib/doctor.py::_git': 'only `--version`',
    'sinterlib/doctor.py::_remote_reachable': 'the network, by the settings the person\'s own fetch uses',
    'sinterlib/doctor.py::_sinter_version': 'by its probes: `log` with GIT_OFF; `remote get-url` starts nothing',
    'sinterlib/join_lines.py::fetch_origin': 'the network, by the settings the person\'s own fetch uses',
    'sinterlib/outside_git.py::_git': 'a repository made for a batch, by stricter settings; ended at a size too',
    'sinterlib/packs.py::_git': 'the network, and the clone just made from it; ends the whole tree',
    'sinterlib/process.py::run_git': 'git_start\'s settings and quiet; ends the whole tree of a filter',
    'sinterlib/proven.py::_git': 'reads a tree a partial clone may have to fetch: a missing one would open a gate',
    'sinterlib/publish.py::_network': 'the network, by the settings the push right after uses',
    'sinterlib/publish.py::push_args': 'the push',
    'sinterlib/update.py::git': 'fetches, moves the person\'s own clone; a list has git_start\'s settings, `ls-tree` starts nothing',
    'skills/knowledge/skill/knowledge_budget_files.py::_run': 'its own HARDENING; ended at a size too',
    'skills/sessions/skill/outside_hook_store.py::_git': '`worktree list` alone, which starts nothing',
    'skills/sessions/skill/privacy_hooks_install.py::_rev_parse': 'asks for the true core.hooksPath',
    'skills/sessions/skill/push_range.py::asked': 'the network, as the push did; ssh may ask',
    'skills/sessions/skill/sessions_claude_md.py::hooks_dir': 'asks for the true core.hooksPath',
    'skills/sessions/skill/sessions_instructions.py::_run_commit': 'a commit with the project\'s hooks; ends the whole tree',
    'skills/sessions/skill/sessions_land_state.py::run_git': 'what changes something; its hooks go by sessions_land_hooks',
    'skills/sessions/skill/sessions_push.py::run_git': 'the network, on the person\'s terminal: `console` alone',
    'skills/sessions/skill/sessions_spaces.py::_survey_start': 'two verbs that start nothing, in a folder of anyone\'s',
}
GIT_NAMES = frozenset(('git', 'git.exe', 'git.cmd'))
STARTERS = frozenset(('run', 'Popen', 'call', 'check_call', 'check_output', 'run_bounded', 'create_subprocess_exec',
                      'create_subprocess_shell', 'system', 'popen'))
LOOKUPS = frozenset(('which', 'which_outside_start', 'outside_start', 'find_program', '_program'))
FINDS_GIT = frozenset(('_git_program', '_programs', 'find_git'))
HANDED_ON = frozenset(('CompletedProcess', '_answer'))  # a result's own words; role_facts._answer goes by git_start
NOT_SHIPPED = re.compile(r'(docs|benchmark|rehearsal)/|(.*/)?tests?/|(.*/)?git_start\.py$')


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


def test_no_file_changed_since_the_last_push_holds_a_private_name():
    """Every change brings this one; the whole tree is read by tests/test_private_names.py in the main tier."""
    if not pack.names_file(ROOT).is_file():
        pytest.skip('no private names list on this machine')
    changed = subprocess.run(['git', '-C', str(ROOT), 'diff', '--name-only', '-z', 'origin/main'], capture_output=True)
    if changed.returncode != 0:
        pytest.skip('no origin/main to compare with')
    assert pack.private_hits(ROOT, only=set(changed.stdout.decode('utf-8').split('\0'))) == []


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
    """No shipped text hands out a role token any more; phrases built by concatenation so this file never holds them."""
    assert files_holding('-i', '-F', '-e', 'give this token' + ' to that chat') == []
    assert files_holding('-F', '-e', 'never paste it' + ' into a chat') == []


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


# Who may see a test run line made inside Codex's sandbox, or opens the record itself. A new reader calls read_records.
RECORD_READERS = {
    'skills/testing/skill/testing_fold.py': 'writes marked lines',
    'skills/testing/skill/testing_records.py': 'the record itself; its trim keeps marked lines',
    'skills/testing/skill/testing_sandbox.py': "status' display; a run inside the sandbox",
    'skills/testing/skill/testing_where.py': 'statistics: marked lines count as time, never for the answer kept',
    'skills/sessions/skill/sessions_speed.py': 'statistics, marked lines left out',
}
OPENS_RECORD = re.compile(r"""['"]runs\.jsonl['"]|\bRUNS_FILE\b|\ball_records\b|import [\w, ]*\bjoined\b"""
                          r'|testing_records\.joined\b|\btree_lines\b')


def test_no_other_module_opens_the_test_record_or_sees_a_marked_line():
    folders = ('skills/testing/skill', 'skills/sessions/skill', 'sinterlib', 'hooks', 'harness')
    found = {path.relative_to(ROOT).as_posix() for folder in folders for path in (ROOT / folder).rglob('*.py')
             if OPENS_RECORD.search(path.read_text(encoding='utf-8'))}
    assert found == set(RECORD_READERS)


def test_no_other_shipped_code_has_git_remove_a_worktree():
    """git for Windows empties the folder behind a junction in the tree: every road goes through sessions_worktrees_remove."""
    found = [name for name in files_holding('-E', """['"]worktree['"], *['"]remove['"]""")
             if name.endswith('.py') and '/tests/' not in f'/{name}']
    assert found == ['skills/sessions/skill/sessions_worktrees.py',  # picks the record it is judged by, starts none
                     'skills/sessions/skill/sessions_worktrees_remove.py',
                     'skills/testing/skill/testing_behind.py']  # its folder is proven gone first


def test_every_shipped_header_is_strict_yaml():
    # A strict reader (another tool) drops a skill whose bare value holds `: ` or ` #`; Claude Code loads it anyway.
    paths = [path for folder in ('skills', 'third-party', 'agents', 'harness', '.claude/skills')
             for path in (ROOT / folder).rglob('*.md') if path.name == 'SKILL.md' or folder == 'agents']
    assert len(paths) > 30
    for path in paths:
        split = chat_pack._split_front(path.read_text(encoding='utf-8'))
        for line in split[0].splitlines() if split else []:
            value = '' if line.startswith((' ', '\t', '-', '#')) else line.partition(':')[2].strip()
            if value and value[0] not in '"\'[{|>' and not chat_pack.YAML_TYPED.fullmatch(value):
                assert chat_pack._plain(value), (path.relative_to(ROOT).as_posix(), line[:80])


def last_name(node: ast.expr) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ''


def is_command(node: ast.expr) -> bool:
    """A command written as one text."""
    if isinstance(node, ast.JoinedStr):
        return bool(node.values) and is_command(node.values[0])
    return isinstance(node, ast.Constant) and str(node.value).startswith('git ')


def is_git(node: ast.expr, known: set[str]) -> bool:
    """Whether a command that begins with `node` starts git, by the names assigned so far."""
    if isinstance(node, ast.Constant):
        return str(node.value).replace('\\', '/').rpartition('/')[2] in GIT_NAMES
    if isinstance(node, ast.BoolOp):
        return any(is_git(value, known) for value in node.values)
    if isinstance(node, ast.NamedExpr):
        return is_git(node.value, known)
    if isinstance(node, ast.BinOp):
        return is_git(node.left, known)
    if isinstance(node, (ast.List, ast.Tuple)):
        return bool(node.elts) and is_git(node.elts[0], known)
    if isinstance(node, (ast.Starred, ast.Subscript)):
        return is_git(node.value, known)
    if isinstance(node, ast.IfExp):
        return is_git(node.body, known) or is_git(node.orelse, known)
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr == 'split':
            return is_command(node.func.value)
        return last_name(node.func) in FINDS_GIT or last_name(node.func) in (*LOOKUPS, 'str', 'list') and any(
            is_git(word, known) for word in node.args)
    return last_name(node) in known


def defaults(part: ast.AST, known: set[str]) -> set[str]:
    """The parameters of `part` that are git unless the caller says otherwise."""
    if isinstance(part, ast.ClassDef):
        return set()
    placed = [*part.args.posonlyargs, *part.args.args]
    given = [*zip(placed[len(placed) - len(part.args.defaults):], part.args.defaults),
             *zip(part.args.kwonlyargs, part.args.kw_defaults)]
    return {word.arg for word, value in given if value is not None and is_git(value, known)}


def git_starts(source: str) -> list[tuple[str, int]]:
    """(function, line) of each argument list that begins with git, and each such command given to a starter."""
    found: list[tuple[str, int]] = []

    def look(body: list[ast.stmt], function: str, known: set[str]) -> None:
        inner, here, left = [], [], [(node, '') for node in body]
        while left:
            node, given_to = left.pop()
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner.append(node)
                continue
            here.append((node, given_to))
            call = last_name(node.func) if isinstance(node, ast.Call) else ''
            left += [(child, call) for child in ast.iter_child_nodes(node)]
        assigned = [node for node, _ in here if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value]
        for node in sorted(assigned, key=lambda node: node.lineno):
            if is_git(node.value, known):
                known |= {last_name(name) for name in getattr(node, 'targets', None) or [node.target]} - {''}
        for node, given_to in here:
            if isinstance(node, ast.List) and given_to not in HANDED_ON and is_git(node, known):
                found.append((function, node.lineno))
            elif isinstance(node, ast.Call) and last_name(node.func) in STARTERS:
                first = [*node.args[:1], *(word.value for word in node.keywords if word.arg == 'args')]
                if any(is_git(word, known) or is_command(word) for word in first):
                    found.append((function, node.lineno))
        for part in inner:
            look(part.body, part.name, {*known, *defaults(part, known)})
    look(ast.parse(source).body, '<module>', set())
    return found


def test_git_is_started_one_way():
    """Fault: a new question goes by a plain start, and the config of the folder it looks at runs a program."""
    listed = [name for name in files_holding('-E', r"""['"]git(\.exe|\.cmd)?['" ]|_programs?\(|find_git\(""")
              if name.endswith('.py')]
    found = {f'{name}::{function}': f'{name}:{line}' for name in listed if not NOT_SHIPPED.match(name)
             for function, line in git_starts((ROOT / name).read_text(encoding='utf-8'))}
    plain = [f'{where} starts git itself: use git_start.git (tree=Tree(main, folder) for a worktree another chat can '
             f'write), or give the reason in STARTED_PLAIN' for key, where in found.items() if key not in STARTED_PLAIN]
    assert not plain, '\n'.join(plain)
    assert [key for key in STARTED_PLAIN if key not in found] == [], 'gone: take the line out of STARTED_PLAIN'


@pytest.mark.parametrize('body', [
    "subprocess.run(['git', 'status'])", "command = ('git', 'status')\n    subprocess.run(command)",
    "program = shutil.which('git')\n    subprocess.Popen([program, 'status'])", "ask(['git', *words])",
    "command = [*GIT, 'status']\n    process.run_bounded(command, timeout=1)",
    "subprocess.run('git status', shell=True)", "subprocess.run(args=['git', 'status'])",
    "program = shutil.which('git') or 'git'\n    subprocess.run((program, 'status'))",
    "subprocess.run((str(shutil.which('git')), 'status'))", "subprocess.run(('git',) + words)",
    "if program := shutil.which('git'):\n        subprocess.run((program, 'status'))",
    "program = git_start._programs(path)[0]\n    subprocess.Popen([program, 'status'])",
    "os.system(f'git status {folder}')", "subprocess.run('git status'.split())",
    "subprocess.run(('C:/Program Files/Git/cmd/git.exe', 'status'))",
    "pass\ndef asked(program='git'):\n    subprocess.run((program, 'status'))"])
def test_the_look_for_plain_starts_sees_each_way_to_write_one(body):
    """Fault: a start by a name or a wrapper passes unseen."""
    assert {function for function, _ in git_starts(f"GIT = ('git',)\ndef asked():\n    {body}\n")} == {'asked'}
    assert git_starts("def asked():\n    git_start.git(folder, 'status')\n    print(['ls', 'git'])\n") == []


def test_no_repo_list_uses_the_local_list_keys():
    """Reads the real repo: `base` and `settings_remove` are a local list's; `local` is no repo list's name."""
    for path in (ROOT / 'machines').glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        assert 'base' not in data and 'settings_remove' not in data, path.name
    assert not (ROOT / 'machines' / 'local.json').exists()


def test_no_code_line_holds_a_collapsed_continuation():
    """Review M9: a line break with its indent squeezed into one line (`) +                     packs...`), which a
    shell's backslash handling can leave."""
    collapsed = re.compile(r'[-+*/,(=]\s{8,}\S')
    for path in [ROOT / 'sinter.py', *sorted((ROOT / 'sinterlib').glob('*.py'))]:
        for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
            assert not collapsed.search(line.split('#')[0]), f'{path.name}:{number}: {line.strip()}'


def test_no_loop_over_all_harnesses():
    loop = re.compile(r'for\s+\w+\s+in\s+(?:config\.)?HARNESSES\b|\bin\s+(?:config\.)?HARNESSES\s*\]')
    sources = [*sorted((ROOT / 'sinterlib').glob('*.py')), ROOT / 'sinter.py']
    hits = [f'{path.name}:{number}' for path in sources
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
            if loop.search(line) and not line.startswith('SWEPT_HARNESSES = ')]  # the swept list's own definition
    assert hits == []
