"""Tests for `check`: does /sessions work on this machine, for this session?"""
import json
import os
import subprocess
from pathlib import Path

import sessions
import sessions_base
import sessions_directory
from helpers import patch_all  # noqa: E402
from helpers import SID_A, STAMP, jsonl, live_record, project, setup, title, use_home, write_record, write_transcript


def checked_session(root, monkeypatch, name='Fresh', own_board=False):
    """This test process as a session in a new project set up by the real setup command (--own-board: one under a
    board, j229)."""
    folder = project(root, name, set_up=False)
    monkeypatch.chdir(folder)
    live_record(root, cwd=str(folder))
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    assert setup(root, 'Robin', own_board=own_board) == 0
    return folder, {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_PID': str(os.getpid()), 'CLAUDE_CODE_SESSION_ID': SID_A}


def test_check_passes_for_this_session_in_a_project_set_up_by_setup(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    out = capsys.readouterr().out
    assert 'is judged running' in out and 'FAIL' not in out
    assert 'ok    its transcript was found, name "guns"' in out
    assert 'ok    its standard part matches the installed agreement.md' in out
    assert out.rstrip().endswith('All checks passed.')


def test_check_flags_an_agreement_whose_standard_part_was_changed(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('answer it at once', 'ignore it'),
                         encoding='utf-8')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    assert 'FAIL  its standard part differs from the installed agreement.md' in capsys.readouterr().out


def test_check_flags_conversations_kept_too_short_for_a_set_up_project(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    assert "ok    Claude Code keeps conversations 365 days" in capsys.readouterr().out
    (tmp_path / 'settings.json').write_text('{"cleanupPeriodDays": 30}', encoding='utf-8')
    assert sessions.run_check(tmp_path, env) == 1
    assert ("FAIL  Claude Code deletes a conversation left unused 30 days: keep them longer with the user's OK "
            "(/sessions setup --refresh)") in capsys.readouterr().out
    (tmp_path / 'settings.json').write_text('{"cleanupPeriodDays": 90}', encoding='utf-8')  # a choice: fine
    assert sessions.run_check(tmp_path, env) == 0
    assert "ok    Claude Code keeps conversations 90 days" in capsys.readouterr().out


def test_check_fails_when_no_record_carries_this_machines_stamp(tmp_path, capsys):
    write_record(tmp_path, 100, SID_A, pidDomain='win32:some-other-pc')
    assert sessions.run_check(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path)}) == 1
    assert (f"FAIL  1 session record(s), none carrying this machine's stamp ({STAMP})"
            in capsys.readouterr().out)


def test_check_reads_a_project_not_set_up_as_a_fact_not_a_failure(tmp_path, monkeypatch, capsys):
    plain = project(tmp_path, 'Input', set_up=False)
    monkeypatch.chdir(plain)
    live_record(tmp_path, cwd=str(plain))
    write_transcript(tmp_path, SID_A, jsonl(title(SID_A, 'guns')))
    assert sessions.run_check(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_PID': str(os.getpid())}) == 0
    assert 'is not set up (/sessions setup)' in capsys.readouterr().out


def test_check_compares_the_coordinator_section_too(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    assert setup(tmp_path, coordinator='add') == 0
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    assert 'ok    its coordinator section matches the installed coordinator-rules.md' in capsys.readouterr().out
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('paces their work', 'runs their work'),
                         encoding='utf-8')
    assert sessions.run_check(tmp_path, env) == 1
    assert 'FAIL  its coordinator section differs' in capsys.readouterr().out


def test_check_reports_a_missing_template_instead_of_failing(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    patch_all(monkeypatch, '__file__', str(tmp_path / 'partial' / 'sessions.py'))
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    assert 'FAIL  The skill is missing agreement.md beside sessions.py' in capsys.readouterr().out


def other_namespace_check(tmp_path, monkeypatch, capsys, nested, pid_one):
    """check, every record the host wrote carrying another PID namespace of this machine; the kernel says `nested`,
    pid 1 of this namespace is named `pid_one`."""
    _, env = checked_session(tmp_path, monkeypatch)
    for path in (tmp_path / 'sessions').glob('*.json'):
        data = json.loads(path.read_text(encoding='utf-8'))
        path.write_text(json.dumps({**data, 'pidDomain': 'linux:0f1e2d3c:pid:[4026531836]'}), encoding='utf-8')
    sandboxed = lambda platform, hostname: 'linux:0f1e2d3c:pid:[4026532494]'  # noqa: E731
    monkeypatch.setattr(sessions_base, 'machine_stamp', sandboxed)  # this_machine_stamp's, on Linux
    monkeypatch.setattr(sessions_base, 'PID_NAMESPACE_NESTED', lambda: nested)
    monkeypatch.setattr(sessions_base, 'PID_ONE_COMM', lambda: pid_one, raising=False)
    capsys.readouterr()
    sessions.run_check(tmp_path, env)
    return capsys.readouterr().out


def test_check_inside_the_bash_sandbox_trusts_this_sessions_record(tmp_path, monkeypatch, capsys):  # CIDE #5
    out = other_namespace_check(tmp_path, monkeypatch, capsys, True, 'bwrap')
    assert "1 session record(s): 0 this machine's sessions, 1 this machine's from another PID namespace" in out
    assert ("runs outside this command's PID namespace (the Bash sandbox, pid 1 here: bwrap): its record is "
            'trusted') in out


def test_check_in_a_container_says_what_pid_one_it_read(tmp_path, monkeypatch, capsys):
    # Not the sandbox (pid 1 docker-init): the record's namespace mark is not trusted; check says what it read.
    out = other_namespace_check(tmp_path, monkeypatch, capsys, False, 'docker-init')
    assert 'its record is trusted' not in out
    assert ('its record names another PID namespace, but this command runs in no Bash sandbox, pid 1 here: '
            'docker-init: judged by its process') in out


def test_check_names_pid_ones_command_when_its_name_is_an_fd_number(tmp_path, monkeypatch, capsys):
    # The sandbox runtime's pid 1 is named '3': check shows its command too, so a misread is legible.
    monkeypatch.setattr(sessions_base, 'PID_ONE_ARGV', lambda: ['/proc/self/fd/3', '/bin/bash', '-c', 'x'],
                        raising=False)
    out = other_namespace_check(tmp_path, monkeypatch, capsys, False, '3')
    assert 'no Bash sandbox, pid 1 here: 3 (/proc/self/fd/3 /bin/bash -c): judged by its process' in out



# -- CIDE #9: check says when Bash is sandboxed, which commands then need the user's own terminal, and whether the
# sessions state can be written

def sandboxed_check(tmp_path, monkeypatch, capsys, read_only, writable=lambda project: (),
                    rules=f'# Agents\n\nA part.\n\n{sessions_base.SANDBOX_RULE_HEADING}\n\nOne plain command.\n',
                    cache='.'):
    """check in a set-up project with SANDBOX_RUNTIME=1. `read_only(root, project)` names the folders that read as
    not writable, everything under them too, as the sandbox's read-only mounts make them; `writable(project)` the
    paths that read as writable all the same (a link out of a read-only folder); `rules` the global CLAUDE.md (None:
    none); `cache` the tool cache folder, under tmp_path."""
    if rules is not None:
        (tmp_path / 'CLAUDE.md').write_text(rules, encoding='utf-8')
    folder, env = checked_session(tmp_path, monkeypatch)
    import sessions_state_dir
    blocked = [path.resolve() for path in read_only(tmp_path, folder)]
    allowed = {path.resolve() for path in writable(folder)}
    monkeypatch.setattr(sessions_state_dir, '_writable', lambda path: Path(path).resolve() in allowed or not any(
        Path(path).resolve() == top or top in Path(path).resolve().parents for top in blocked))
    capsys.readouterr()
    code = sessions.run_check(tmp_path, {**env, 'SANDBOX_RUNTIME': '1', 'XDG_CACHE_HOME': str(tmp_path / cache)})
    return folder, code, capsys.readouterr().out


def test_check_outside_a_sandbox_says_nothing_of_one(tmp_path, monkeypatch, capsys):
    _, env = checked_session(tmp_path, monkeypatch)
    capsys.readouterr()
    sessions.run_check(tmp_path, env)
    out = capsys.readouterr().out
    assert 'Bash sandboxed' not in out and 'sessions state' not in out


def test_check_in_a_sandbox_names_what_is_read_only_and_the_commands_for_the_users_terminal(tmp_path, monkeypatch,
                                                                                               capsys):
    folder, _, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (root, project / '.claude'))
    line = next(line for line in out.splitlines() if 'Bash sandboxed' in line)
    assert line.startswith('ok    Bash sandboxed (SANDBOX_RUNTIME=1): ')
    assert f'{tmp_path.as_posix()} read-only' in line and f'{(folder / ".claude").as_posix()} read-only' in line
    assert (f"{len(sessions.TERMINAL_ONLY)} commands need the user's own terminal: "
            + '; '.join(sessions.TERMINAL_ONLY)) in line
    assert line.endswith('(Sinter docs/linux-team-sandbox.md)')
    assert 'sinter.py install --apply' in sessions.TERMINAL_ONLY


def test_check_in_a_sandbox_fails_while_the_sessions_state_is_read_only(tmp_path, monkeypatch, capsys):
    folder, code, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (project / '.claude',))
    assert code == 1
    assert ('FAIL  ' + sessions.READ_ONLY.format(path=(folder / '.claude' / 'session-roles').as_posix())) in out


def test_check_in_a_sandbox_passes_once_the_sessions_state_is_linked_out(tmp_path, monkeypatch, capsys):
    folder, code, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (project / '.claude',),
                                        writable=lambda project: (project / '.claude' / 'session-roles',))
    assert f'ok    sessions state writable: {(folder / ".claude" / "session-roles").as_posix()}' in out
    assert code == 0


def test_check_in_a_sandbox_fails_when_the_tool_cache_folder_does_not_work(tmp_path, monkeypatch, capsys):
    # Faults: settings that look right taken as proof; the probe file left in the cache.
    _, code, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (), cache='not-there')
    assert code == 1 and f'FAIL  the tool cache folder {(tmp_path / "not-there").as_posix()} is not there' in out
    assert '`sinter.py install --apply`' in out
    (tmp_path / 'not-there').mkdir()
    import sessions_check
    assert sessions_check._cache_check(tmp_path, {'XDG_CACHE_HOME': str(tmp_path / 'not-there')})[0]
    assert sessions_check._cache_check(tmp_path, {})[0]  # none set by Sinter: nothing to fix
    assert list((tmp_path / 'not-there').iterdir()) == []


# -- CIDE #21: the sandbox rules (Sinter rules/sandbox.md) belong in the global CLAUDE.md of a sandboxed machine

def test_check_in_a_sandbox_fails_while_the_sandbox_rules_are_missing(tmp_path, monkeypatch, capsys):
    """Found inside a session, where SANDBOX_RUNTIME shows; installed from the user's terminal, where it does not."""
    _, code, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (),
                                   writable=lambda project: (project / '.claude' / 'session-roles',), rules=None)
    assert code == 1
    assert ('FAIL  ' + sessions.NO_SANDBOX_RULE.format(path=(tmp_path / 'CLAUDE.md').as_posix())) in out
    assert 'sinter.py install --sandbox --apply' in sessions.NO_SANDBOX_RULE


def test_check_in_a_sandbox_says_the_sandbox_rules_are_in_force(tmp_path, monkeypatch, capsys):
    _, code, out = sandboxed_check(tmp_path, monkeypatch, capsys, lambda root, project: (),
                                   writable=lambda project: (project / '.claude' / 'session-roles',))
    assert f'ok    sandbox rules in {(tmp_path / "CLAUDE.md").as_posix()} (Sinter rules/sandbox.md)' in out
    assert code == 0


def test_the_heading_check_looks_for_is_the_sandbox_rule_files_own():
    rule = Path(__file__).resolve().parents[3] / 'rules' / 'sandbox.md'
    assert rule.read_text(encoding='utf-8').splitlines()[0] == sessions_base.SANDBOX_RULE_HEADING


# -- work style (j223): advisory, never a failure; an unknown value is ------------------------------------------------

def styled(folder, value):
    """The agreement with a `Style:` line directly after its first line."""
    agreement = folder / '.claude' / 'rules' / 'sessions.md'
    agreement.write_text(agreement.read_text(encoding='utf-8').replace('-->\n', f'-->\nStyle: {value}\n', 1),
                         encoding='utf-8')


def inner_repos(folder, *names):
    for name in names:
        (folder / name / '.git').mkdir(parents=True)


def test_check_suggests_a_workspace_for_a_per_project_folder_of_repositories(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    inner_repos(folder, 'alpha', 'beta', 'gamma')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    assert ('ok    style: per project; this folder holds 3 repositories: if they are one workspace, setup --refresh '
            '--style workspace makes it one board') in capsys.readouterr().out


def test_check_reads_a_workspace_line_and_notes_too_few_repositories(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    styled(folder, 'workspace')
    inner_repos(folder, 'alpha')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 0
    out = capsys.readouterr().out
    assert 'ok    style: workspace; only 1 repository under it' in out
    assert 'ok    its standard part matches the installed agreement.md' in out
    inner_repos(folder, 'beta')
    assert sessions.run_check(tmp_path, env) == 0
    assert [line for line in capsys.readouterr().out.splitlines() if 'style:' in line] == ['ok    style: workspace']


def test_check_matches_a_workspace_agreement_with_its_in_a_workspace_line(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)  # j225: the line under `Style: workspace` is not drift
    styled(folder, 'workspace\nIn a workspace: run git, testing.py, knowledge.py and backup.py from inside your '
                   'repository (go names it).')
    capsys.readouterr()
    sessions.run_check(tmp_path, env)
    assert 'ok    its standard part matches the installed agreement.md' in capsys.readouterr().out


def test_check_fails_an_unknown_style_value_on_its_own_line(tmp_path, monkeypatch, capsys):
    folder, env = checked_session(tmp_path, monkeypatch)
    styled(folder, 'galaxy')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    out = capsys.readouterr().out
    assert 'FAIL  `Style: galaxy` unknown; known: workspace' in out
    assert 'ok    its standard part matches the installed agreement.md' in out


def test_check_prints_no_style_line_without_an_agreement(tmp_path, monkeypatch, capsys):
    plain = project(tmp_path, 'Input', set_up=False)
    monkeypatch.chdir(plain)
    live_record(tmp_path, cwd=str(plain))
    sessions.run_check(tmp_path, {'CLAUDE_CONFIG_DIR': str(tmp_path), 'CLAUDE_PID': str(os.getpid())})
    assert 'style:' not in capsys.readouterr().out


# -- split boards (j226, work styles 4): the walk up stops at the temp root, made the home folder -------------------

def git_repo(folder):
    folder.mkdir(parents=True, exist_ok=True)
    subprocess.run(['git', 'init', '-q', str(folder)], check=True, capture_output=True)
    return folder


def test_check_from_a_workspace_names_an_inner_repository_keeping_its_own_agreement(tmp_path, monkeypatch, capsys):
    use_home(monkeypatch, tmp_path)
    folder, env = checked_session(tmp_path, monkeypatch, 'Space')
    styled(folder, 'workspace')
    inner = git_repo(folder / 'alpha')
    (inner / '.claude' / 'rules').mkdir(parents=True)
    (inner / '.claude' / 'rules' / 'sessions.md').write_text('<!-- /sessions agreement for: Robin -->\n',
                                                             encoding='utf-8')
    git_repo(folder / 'beta')
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    assert (f'FAIL  alpha keeps its own sessions agreement: sessions started there get a separate board. Open '
            f'sessions in {folder.as_posix()} instead; once its jobs are moved or closed, remove '
            'alpha/.claude/rules/sessions.md.') in capsys.readouterr().out


def test_check_from_a_workspaces_repository_names_the_folder_to_open(tmp_path, monkeypatch, capsys):
    use_home(monkeypatch, tmp_path)
    space = project(tmp_path, 'Space')
    styled(space, 'workspace')
    git_repo(space / 'alpha')  # a repository of its own: setup's top level is alpha, not the workspace
    inner, env = checked_session(tmp_path, monkeypatch, 'Space/alpha', own_board=True)
    capsys.readouterr()
    assert sessions.run_check(tmp_path, env) == 1
    assert (f'FAIL  this session\'s board is {inner.as_posix()}, inside the workspace {space.as_posix()}: open the '
            f'session in {space.as_posix()} to share its board.') in capsys.readouterr().out


def unset_check(root, monkeypatch, capsys, folder):
    """check from a session in `folder`, a folder not set up; the walk up stops at the temp root."""
    use_home(monkeypatch, root)
    monkeypatch.chdir(folder)
    live_record(root, cwd=str(folder))
    write_transcript(root, SID_A, jsonl(title(SID_A, 'guns')))
    capsys.readouterr()
    code = sessions.run_check(root, {'CLAUDE_CONFIG_DIR': str(root), 'CLAUDE_PID': str(os.getpid())})
    return code, capsys.readouterr().out


def test_check_from_an_unset_repository_in_a_workspace_names_the_workspace_not_setup(tmp_path, monkeypatch,
                                                                                         capsys):
    space = project(tmp_path, 'Space')  # j226 review I1: the common mistake: the workspace holds the agreement
    styled(space, 'workspace')
    inner = git_repo(space / 'alpha')
    code, out = unset_check(tmp_path, monkeypatch, capsys, inner)
    assert code == 1
    assert (f'FAIL  this session is in {inner.as_posix()}, a repository inside the workspace {space.as_posix()}: '
            f'open the session in {space.as_posix()} to share its board.\n'
            f'ok    project {inner.as_posix()} is not set up\n') in out
    assert '/sessions setup' not in out


def test_check_from_an_unset_repository_under_an_old_workspace_names_the_board(tmp_path, monkeypatch, capsys):
    space = project(tmp_path, 'Space')  # j229: set up before the Style line, so it has none
    inner = git_repo(space / 'alpha')
    code, out = unset_check(tmp_path, monkeypatch, capsys, inner)
    assert code == 1
    assert (f'FAIL  this session is in {inner.as_posix()}, a repository inside the board {space.as_posix()}: '
            f'open the session in {space.as_posix()} to share its board.\n') in out
    assert '/sessions setup' not in out


def test_check_from_an_unset_folder_with_no_workspace_above_says_only_not_set_up(tmp_path, monkeypatch, capsys):
    inner = git_repo(project(tmp_path, 'Loose', set_up=False) / 'alpha')
    code, out = unset_check(tmp_path, monkeypatch, capsys, inner)
    assert code == 0 and 'FAIL' not in out and 'board' not in out
    assert f'ok    project {inner.as_posix()} is not set up (/sessions setup)\n' in out


def agents_lines(root, monkeypatch, capsys, folder):
    """check's lines on AGENTS.md, run from `folder`; conftest's home folder (`root`) ends the walk up."""
    monkeypatch.chdir(folder)
    capsys.readouterr()
    sessions.run_check(root, {'CLAUDE_CONFIG_DIR': str(root)})
    return [line for line in capsys.readouterr().out.splitlines() if 'AGENTS.md' in line]


def agents_project(folder, **files):
    """A repository at `folder` with an AGENTS.md and the further files named: agents, claude, local."""
    (folder / '.git').mkdir(parents=True)
    names = {'agents': 'AGENTS.md', 'claude': 'CLAUDE.md', 'local': 'CLAUDE.local.md'}
    for key, text in {'agents': '# Guide\n', **files}.items():
        (folder / names[key]).write_text(text, encoding='utf-8')
    return folder


def test_check_fails_an_agents_md_hidden_by_a_file_above(tmp_path, monkeypatch, capsys):
    app = agents_project(tmp_path / 'work' / 'app')
    (tmp_path / 'work' / 'CLAUDE.md').write_text('# Workspace\n', encoding='utf-8')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == [
        'FAIL  Claude Code skips AGENTS.md because of ../CLAUDE.md: sessions.py instructions --link adds the CLAUDE.md '
        'line that loads it']
    (app / 'CLAUDE.md').write_text('@AGENTS.md\n', encoding='utf-8')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == []


def test_check_fails_an_agents_md_hidden_by_an_empty_file(tmp_path, monkeypatch, capsys):
    app = agents_project(tmp_path / 'app', claude='')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == [
        'FAIL  Claude Code skips AGENTS.md because of CLAUDE.md: delete that empty file']


def test_check_fails_an_agents_md_hidden_by_a_local_file_beside_it(tmp_path, monkeypatch, capsys):
    app = agents_project(tmp_path / 'app', local='mine\n')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == [
        'FAIL  Claude Code skips AGENTS.md because of CLAUDE.local.md: sessions.py instructions --link adds the CLAUDE.md '
        'line that loads it']


def test_check_says_who_reads_which_of_two_files_with_text(tmp_path, monkeypatch, capsys):
    app = agents_project(tmp_path / 'app', claude='# Claude\n')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == [
        'ok    Claude Code reads CLAUDE.md here, other tools AGENTS.md']


def test_check_is_silent_when_agents_md_holds_only_sinters_block(tmp_path, monkeypatch, capsys):
    block = '<!-- sinter agreement -->\n## Sinter in this project\n<!-- /sinter agreement -->\n'
    app = agents_project(tmp_path / 'app', agents=block, claude='# Claude\n')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == []


def test_check_is_silent_about_the_users_own_claude_md(tmp_path, monkeypatch, capsys):
    app = agents_project(tmp_path / 'home' / 'app')
    use_home(monkeypatch, tmp_path / 'home')
    (tmp_path / 'home' / '.claude').mkdir()
    (tmp_path / 'home' / '.claude' / 'CLAUDE.md').write_text('# Mine\n', encoding='utf-8')
    assert agents_lines(tmp_path, monkeypatch, capsys, app) == []


def test_check_in_a_linked_worktree_does_not_count_the_main_trees_files(tmp_path, monkeypatch, capsys):
    main = agents_project(tmp_path / 'app', claude='# Claude\n')
    store = main / '.git' / 'worktrees' / 'job'
    store.mkdir(parents=True)
    worktree = main / '.claude' / 'worktrees' / 'job'
    worktree.mkdir(parents=True)
    (worktree / '.git').write_text(f'gitdir: {store.as_posix()}\n', encoding='utf-8')
    (worktree / 'AGENTS.md').write_text('# Guide\n', encoding='utf-8')
    assert agents_lines(tmp_path, monkeypatch, capsys, worktree) == []
