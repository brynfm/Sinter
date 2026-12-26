"""`setup` where Sinter is installed for Codex: its block in the project's AGENTS.md, alone or beside the rule file."""
import contextlib
import json
import os
import re
import sqlite3
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import outside_hook_paths
import sessions
import sessions_agreement
import sessions_msg_members as members
import sessions_msg_store as msg_store
import sessions_setup_agents as agents
from helpers import cli, fresh_repo, setup
from sessions_base import Refusal

RULE = '.claude/rules/sessions.md'


def record(home, folder):
    path = home / folder / 'sinter' / 'installed.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'schema': 1, 'files': {}}), encoding='utf-8')


@pytest.fixture
def alone(tmp_path, monkeypatch):
    """(repository, setup's call) on a machine whose Sinter works from its own root."""
    record(tmp_path, '.codex')
    record(tmp_path, '.sinter')
    repo = fresh_repo(tmp_path, monkeypatch)
    root = tmp_path / '.sinter'
    return repo, lambda user=None, **more: sessions.run_setup(
        root, {}, user, None, more.pop('refresh', False), more.pop('dry_run', False), **more)


def ignored(repo, name):
    return subprocess.run(['git', '-C', str(repo), 'check-ignore', '-q', name]).returncode == 0


def test_setup_alone_writes_agreement_block_and_exclude(alone, tmp_path, capsys):
    repo, run = alone
    assert run(dry_run=True) == 0
    shown = capsys.readouterr().out
    assert sessions_agreement.agents_block() in shown and (repo / 'AGENTS.md').as_posix().lower() in shown.lower()
    assert sorted(path.name for path in repo.iterdir()) == ['.git']
    assert run() == 0
    text = (repo / 'AGENTS.md').read_text(encoding='utf-8')
    assert text == f'{agents.BEGIN}\n{sessions_agreement.agents_block()}\n{agents.END}\n'
    assert (repo / '.claude' / 'session-roles' / 'sessions.db').stat().st_size and ignored(repo, '.claude/session-roles/tests/runs.jsonl')
    assert not (repo / RULE).exists() and not (tmp_path / '.sinter' / 'settings.json').exists()


def test_setup_twice_changes_nothing(alone, capsys):
    repo, run = alone
    run()
    exclude = repo / '.git' / 'info' / 'exclude'
    store = repo / '.claude' / 'session-roles' / 'sessions.db'
    before = (repo / 'AGENTS.md').read_bytes(), exclude.read_bytes(), store.read_bytes()
    capsys.readouterr()
    for more in ({}, {'dry_run': True}, {'refresh': True}, {'user': 'Robin'}):
        assert run(**more) == 0 and 'Nothing to change' in capsys.readouterr().out
    assert before == ((repo / 'AGENTS.md').read_bytes(), exclude.read_bytes(), store.read_bytes())


@pytest.mark.parametrize('left', ['', 'CREATE TABLE a (b)'])
def test_setup_finishes_a_store_left_without_tables(alone, capsys, left):
    """Else the tool in Codex answers "no store" for good."""
    repo, run = alone
    run()
    store = repo / '.claude' / 'session-roles' / 'sessions.db'
    whole = store.read_bytes()[60:64]
    store.write_bytes(b'')
    if left:  # SQLite's own file, at version 0
        for statement in (left, 'DROP TABLE a'):
            with contextlib.closing(sqlite3.connect(store)) as conn:
                conn.execute(statement)
    capsys.readouterr()
    assert run() == 0 and store.read_bytes()[60:64] == whole != bytes(4)
    assert f'made {agents.STORE}' in capsys.readouterr().out


@pytest.mark.parametrize('dry_run', [True, False])
def test_a_store_that_cannot_be_opened_is_said(alone, monkeypatch, dry_run):
    repo, run = alone
    run()
    opened = Path.open

    def refused(path, *args, **options):
        if path.name == 'sessions.db':
            raise PermissionError('locked')
        return opened(path, *args, **options)
    monkeypatch.setattr(Path, 'open', refused)
    with pytest.raises(agents.WriteFailed, match=r'(?s)Could not set up .*locked.*Run setup again'):
        run(dry_run=dry_run)


def test_refresh_alone_updates_an_old_block(alone, capsys):
    repo, run = alone
    assert run(refresh=True) == 2 and not (repo / 'AGENTS.md').exists()
    old = f'# Mine\n\n{agents.BEGIN}\n## Sinter in this project\n\nold\n{agents.END}\ntail'
    (repo / 'AGENTS.md').write_bytes(old.encode())
    assert run() == 0 and (repo / 'AGENTS.md').read_bytes() == old.encode()
    assert '--refresh' in capsys.readouterr().out
    assert run(refresh=True) == 0
    assert (repo / 'AGENTS.md').read_bytes().decode() == \
        f'# Mine\n\n{agents.BEGIN}\n{sessions_agreement.agents_block()}\n{agents.END}\ntail'


def test_coordinator_options_are_refused_alone(alone, capsys):
    repo, run = alone
    assert run('Robin', coordinator='add', style='workspace') == 2
    assert '--coordinator, --style' in capsys.readouterr().out and not (repo / '.claude').exists()


def test_agents_block_holds_no_path_or_name(alone, tmp_path):
    repo, run = alone
    run('Robin')
    text = (repo / 'AGENTS.md').read_text(encoding='utf-8')
    assert 'Robin' not in text and str(tmp_path) not in text and tmp_path.as_posix() not in text
    assert '<user>' not in text and '<script>' not in text and not re.search(r'[A-Za-z]:[\\/]|/home/|/Users/|\bj\d', text)


@pytest.mark.parametrize('before, joint', [
    ('', ''), ('# Mine\n', '\n'), ('# Mine', '\n\n'), ('\ufeff# Mine\r\n\r\ntext\r\n', '\r\n'), ('a\r\nb', '\r\n\r\n'),
    ('- ```\n  a\n  ```\n> ~~~\n> b\n>~~~\n1.\t```\n\tc\n\t```\n', '\n')])
def test_setup_keeps_the_users_agents_text(alone, before, joint):
    repo, run = alone
    path = repo / 'AGENTS.md'
    path.write_bytes(before.encode('utf-8'))
    assert run() == 0
    first = path.read_bytes().decode('utf-8')
    assert first.startswith(before + joint + agents.BEGIN)
    assert ('\r\n' in before) == ('\n' not in first[len(before):].replace('\r\n', ''))
    path.write_bytes((first.rstrip() + ' ').replace('refreshes it', 'old').encode('utf-8'))
    assert run(refresh=True) == 0
    assert path.read_bytes().decode('utf-8') == first.rstrip() + ' '


B, E = agents.BEGIN, agents.END


@pytest.mark.parametrize('text, line', [
    (f'a\n{B}\nx\n', 2), (f'a\n\n{E}\n', 3), (f'{E}\n{B}\n', 1), (f'{B}\n{B}\nx\n{E}\n', 2),
    (f'{B}\nx\n{E}\n{B}\n{E}\n', 4), (f'{B}\nx\n{E}\n{E}\n', 4), (f'a\nbetween `{B}` and `{E}` here\n', 2),
    (f'a\n{B}\nnot from Sinter\n{E}\n', 2), (f'a\n    {B}\n    x\n    {E}\n', 2), (f'a\n```\n{B}\nx\n{E}\n', 2),
    (f'- ```\n  {B}\n  x\n  {E}\n  ```\n', 1), ('a\n~~~\nopen to the end\n```\n', 2),
    (f'    ```\n{B}\nx\n{E}\n    ```\n', 1),
    *((f'{above}\n```\n{B}\nmine\n{E}\n```\n', line) for above, line in (  # that line opens the real fence, or ends one
        ('    ```\n', 1), ('> ```\n> quoted\n', 1), ('- ```\n  listed\n', 1), ('<!--\n```\n-->\n', 9)))])
def test_marks_out_of_place_refuse_and_name_the_line(alone, text, line):
    repo, run = alone
    (repo / 'AGENTS.md').write_text(text, encoding='utf-8', newline='')
    with pytest.raises(sessions.Refusal, match=f'AGENTS.md line {line}:'):
        run(refresh=True)
    assert (repo / 'AGENTS.md').read_bytes() == text.encode() and not (repo / '.claude').exists()


@pytest.mark.parametrize('fence, end', [('```', '```'), ('~~~~ md', '~~~~~'), ('  ```html', '   ```')])
def test_marks_in_a_code_fence_are_the_users_example(alone, fence, end):
    repo, run = alone
    path = repo / 'AGENTS.md'
    mine = f'How it looks:\n{fence}\n{B}\nmine\n{E}\n{end}\n'
    path.write_text(mine, encoding='utf-8', newline='')
    assert run() == 0
    first = path.read_bytes().decode()
    assert first == f'{mine}\n{B}\n{sessions_agreement.agents_block()}\n{E}\n'
    path.write_bytes(first.replace('refreshes it', 'old').encode())
    assert run(refresh=True) == 0 and path.read_bytes().decode() == first


def seen_as_link(monkeypatch, name):
    """os.lstat says a file `name` is a link: this machine may not be allowed to make one."""
    real = os.lstat

    def lstat(asked, *more, **named):
        found = real(asked, *more, **named)
        return SimpleNamespace(st_mode=stat.S_IFLNK | 0o777) if Path(asked).name == name else found
    monkeypatch.setattr(os, 'lstat', lstat)


@pytest.mark.parametrize('how', ['on disk', 'in git'])
def test_a_linked_agents_file_is_refused(alone, monkeypatch, how):
    repo, run = alone
    path = repo / 'AGENTS.md'
    path.write_bytes(b'CLAUDE.md')  # how Git for Windows checks a link out
    if how == 'on disk':
        seen_as_link(monkeypatch, 'AGENTS.md')
    else:
        blob = subprocess.run(['git', '-C', str(repo), 'hash-object', '-w', 'AGENTS.md'], capture_output=True,
                              text=True, check=True).stdout.strip()
        subprocess.run(['git', '-C', str(repo), 'update-index', '--add', '--cacheinfo', f'120000,{blob},AGENTS.md'],
                       check=True)
    with pytest.raises(sessions.Refusal, match='is a link'):
        run()
    assert path.read_bytes() == b'CLAUDE.md' and not (repo / '.claude').exists()


def test_a_refused_agents_file_stops_no_rule_file(tmp_path, monkeypatch, capsys):
    """Claude Code's setup and refresh worked before Codex came: they still do, and say what Codex lacks."""
    repo = fresh_repo(tmp_path, monkeypatch)
    record(tmp_path, '.codex')
    (repo / 'AGENTS.md').write_bytes(b'caf\xe9\n')
    assert setup(tmp_path, 'Robin') == 0
    out = capsys.readouterr().out
    assert 'WARNING: AGENTS.md is as it was' in out and 'as UTF-8 text' in out and 'Nothing was written' not in out
    rule = repo / RULE
    fresh = rule.read_text(encoding='utf-8')
    rule.write_text(fresh.replace('answer it at once', 'old words'), encoding='utf-8')
    assert cli(tmp_path, 'setup', '--refresh') == 0 and rule.read_text(encoding='utf-8') == fresh
    assert 'WARNING: AGENTS.md is as it was' in capsys.readouterr().out
    assert (repo / 'AGENTS.md').read_bytes() == b'caf\xe9\n'
    with pytest.raises(sessions.Refusal, match='Nothing was written'):  # the block is all this one would write
        setup(tmp_path)


def test_setup_says_when_codex_would_not_read_the_whole_text(alone, tmp_path, capsys):
    repo, run = alone
    (tmp_path / '.codex' / 'AGENTS.md').write_text('x' * (agents.DOC_CAP_BYTES - 1000), encoding='utf-8')
    for more in ({'dry_run': True}, {}, {'refresh': True}):
        assert run(**more) == 0 and f'Codex reads the first {agents.DOC_CAP_BYTES}' in capsys.readouterr().out
    (tmp_path / '.codex' / 'AGENTS.md').write_text('x', encoding='utf-8')
    assert run(refresh=True) == 0 and 'WARNING' not in capsys.readouterr().out


def test_setup_with_claude_and_no_codex_is_unchanged(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin') == 0
    assert not (repo / 'AGENTS.md').exists() and agents.AGENTS not in capsys.readouterr().out
    assert not (repo / agents.DATABASE).exists()
    assert agents.BEGIN not in (repo / RULE).read_text(encoding='utf-8')
    assert setup(tmp_path) == 2 and 'exists already' in capsys.readouterr().out


def test_setup_beside_claude_makes_the_store_a_codex_chat_cannot(tmp_path, monkeypatch, capsys):
    """No Claude chat may ever register there, and the tool refuses each call until the store is there."""
    repo = fresh_repo(tmp_path, monkeypatch)
    assert agents.REGISTER_MAKES in agents.setup_first(tmp_path, repo)  # no Sinter for Codex: setup makes none
    record(tmp_path, '.codex')
    assert agents.REGISTER_MAKES not in agents.setup_first(tmp_path, repo)
    store = repo / agents.DATABASE
    assert setup(tmp_path, 'Robin', dry_run=True) == 0 and not store.exists()
    assert f'{agents.STORE}, would be made.' in capsys.readouterr().out
    assert setup(tmp_path, 'Robin') == 0 and store.stat().st_size and f'made {agents.STORE}' in capsys.readouterr().out
    said = members.script_command(tmp_path, for_chat=True)  # the one form the skill lets a Codex chat run
    assert said.endswith(' "$HOME/.codex/sinter/run.py" sessions/sessions.py') and '.codex' not in members.script_command(tmp_path)
    for again in ((), ('--refresh',)):  # set up before Codex came
        store.unlink()
        assert cli(tmp_path, 'setup', *again) == 0 and store.stat().st_size and agents.STORE in capsys.readouterr().out
        assert cli(tmp_path, 'setup', *again) == 0 and agents.STORE not in capsys.readouterr().out
    store.unlink()
    monkeypatch.setattr(agents, 'exclude_from_git', lambda top: (_ for _ in ()).throw(OSError('denied')))
    assert cli(tmp_path, 'setup', '--refresh') == 0 and "WARNING: Sinter's store was not made" in capsys.readouterr().out


def test_a_linked_tree_uses_the_main_trees_store_for_codex_alone(alone, tmp_path, monkeypatch, capsys):
    """The user types `msg admit CODE` where the chat works; its own empty store there would lose the code."""
    repo, run = alone
    assert run() == 0
    git = ['git', '-C', str(repo), '-c', 'user.name=x', '-c', 'user.email=x@example.invalid']
    for words in (['add', '-A'], ['commit', '-q', '-m', 'x'], ['worktree', 'add', '-q', str(tmp_path / 'tree')]):
        subprocess.run([*git, *words], check=True)
    monkeypatch.chdir(tmp_path / 'tree')
    capsys.readouterr()
    assert msg_store.msg_root(tmp_path / 'tree') == repo.resolve()
    assert cli(tmp_path / '.sinter', 'msg', 'members') == 0 and 'no sessions database' not in capsys.readouterr().out
    with monkeypatch.context() as patch:  # a link to another host is not followed: Windows would log in there
        patch.setattr(outside_hook_paths, 'leads_to_network', lambda path, opened=None: path == repo.resolve() / 'AGENTS.md')
        with pytest.raises(Refusal, match='AGENTS.md cannot be read'):
            msg_store.msg_root(tmp_path / 'tree')
    (repo / 'AGENTS.md').write_text('Ours.', encoding='utf-8')  # not set up: nothing of another tree's is used
    assert msg_store.msg_root(tmp_path / 'tree') == tmp_path / 'tree'


def test_setup_with_both_writes_both_from_one_text(tmp_path, monkeypatch, capsys):
    repo = fresh_repo(tmp_path, monkeypatch)
    assert setup(tmp_path, 'Robin') == 0
    rule = (repo / RULE).read_bytes()
    record(tmp_path, '.codex')  # Codex comes to a project that is set up
    assert setup(tmp_path) == 0 and (repo / RULE).read_bytes() == rule
    both = (repo / 'AGENTS.md').read_bytes()
    (repo / RULE).unlink()
    (repo / 'AGENTS.md').unlink()
    assert setup(tmp_path, 'Robin') == 0
    assert ((repo / RULE).read_bytes(), (repo / 'AGENTS.md').read_bytes()) == (rule, both)
    source = sessions_agreement._skill_file('agreement.md')
    assert both.decode('utf-8').split('\n', 1)[1].rsplit('\n', 2)[0] in source and sessions_agreement._template() in source


def test_a_codex_chat_cannot_run_setup(alone, tmp_path, capsys):
    repo, _ = alone
    assert cli(tmp_path / '.sinter', 'setup', CODEX_THREAD_ID='x') != 0
    assert not (repo / 'AGENTS.md').exists()
