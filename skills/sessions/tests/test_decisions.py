"""Tests for the decision lookup go, grant and queue print (j194 D4): the knowledge skill's find_decisions, loaded
from knowledge.py's folder, guarded so a knowledge error prints nothing."""
import io
import sys
import types

import sessions_decisions
from helpers import DECISION_HEADER, decision_note, project


def env_of(root):
    return {'CLAUDE_CONFIG_DIR': str(root)}


def test_lines_for_a_matching_title(tmp_path):
    folder = project(tmp_path)
    path = decision_note(folder)
    lines = sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo')
    assert len(lines) == 1 and lines[0].startswith(f'{path} -- Logo uses the blue fox -- decided 2026-11-20')
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'fix the plan and update the job') == []


def test_nothing_without_a_library(tmp_path, capsys):
    folder = project(tmp_path)
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')
    assert capsys.readouterr().out == ''


def test_nothing_when_knowledge_py_is_missing(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    decision_note(folder)
    monkeypatch.setattr(sessions_decisions, 'KNOWLEDGE_CANDIDATES', [lambda env: tmp_path / 'none' / 'knowledge.py'])
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')
    assert capsys.readouterr().out == ''


def test_a_knowledge_error_returns_nothing(tmp_path, monkeypatch, capsys):
    folder = project(tmp_path)
    decision_note(folder)
    broken = tmp_path / 'broken'
    broken.mkdir()
    (broken / 'knowledge.py').write_text('', encoding='utf-8')
    (broken / 'knowledge_search.py').write_text('raise RuntimeError("broken install")\n', encoding='utf-8')
    monkeypatch.setattr(sessions_decisions, 'KNOWLEDGE_CANDIDATES', [lambda env: broken / 'knowledge.py'])
    before = list(sys.path)
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []
    assert sys.path == before  # the knowledge folder never stays on the import path
    (broken / 'knowledge_search.py').write_text('def find_decisions(root, words):\n    raise OSError("disk")\n',
                                               encoding='utf-8')
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')
    assert capsys.readouterr().out == '' and sys.path == before


def test_header_is_exact(tmp_path, capsys):
    folder = project(tmp_path)
    path = decision_note(folder)
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')
    out = capsys.readouterr().out.splitlines()
    assert out[0] == ('Decisions on this (work that redoes or contradicts one -> ask the user first; '
                      'knowledge.py show <path>):') == sessions_decisions.DECISIONS_HEADER == DECISION_HEADER
    assert len(out) == 2 and out[1].startswith(f'{path} -- ')


def broken_install(root, source):
    """A knowledge.py folder whose knowledge_search.py is `source`, the only candidate."""
    folder = root / 'broken'
    folder.mkdir(exist_ok=True)
    (folder / 'knowledge.py').write_text('', encoding='utf-8')
    (folder / 'knowledge_search.py').write_text(source, encoding='utf-8')
    return folder / 'knowledge.py'


def test_a_failed_load_leaves_sys_modules_as_it_was(tmp_path, monkeypatch):  # review Minor 1
    folder = project(tmp_path)
    decision_note(folder)
    knowledge = broken_install(tmp_path, 'raise RuntimeError("broken install")\n')
    monkeypatch.setattr(sessions_decisions, 'KNOWLEDGE_CANDIDATES', [lambda env: knowledge])
    sibling = types.ModuleType('knowledge_notes')
    monkeypatch.setitem(sys.modules, 'knowledge_notes', sibling)
    monkeypatch.delitem(sys.modules, sessions_decisions.SEARCH_MODULE, raising=False)
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []
    assert sys.modules['knowledge_notes'] is sibling and sessions_decisions.SEARCH_MODULE not in sys.modules


def test_a_system_exit_from_the_knowledge_module_returns_nothing(tmp_path, monkeypatch):
    # j194 final review M3: a SystemExit must not escape into the command's transaction
    folder = project(tmp_path)
    decision_note(folder)
    knowledge = broken_install(tmp_path, 'raise SystemExit(2)\n')
    monkeypatch.setattr(sessions_decisions, 'KNOWLEDGE_CANDIDATES', [lambda env: knowledge])
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []
    broken_install(tmp_path, 'import sys\ndef find_decisions(root, words):\n    sys.exit(3)\n')
    assert sessions_decisions.decision_lines(folder, env_of(tmp_path), 'Redraw the logo') == []


class ClosedPipe:
    """stdout of a console that encodes ASCII only and whose reader has gone: the first write of a non-ASCII text
    fails to encode, every write after fails with a broken pipe."""
    encoding = 'ascii'

    def write(self, text):
        text.encode('ascii')
        raise BrokenPipeError('reader gone')

    def flush(self):
        pass


class AsciiConsole(io.StringIO):
    encoding = 'ascii'

    def write(self, text):
        text.encode('ascii')
        return super().write(text)


def test_printing_never_raises_into_the_command(tmp_path, monkeypatch):  # review Minor 3
    folder = project(tmp_path)
    decision_note(folder, title='Café logo uses the blue fox', tags=('logo',))
    monkeypatch.setattr(sys, 'stdout', ClosedPipe())
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')  # no error escapes
    console = AsciiConsole()
    monkeypatch.setattr(sys, 'stdout', console)
    sessions_decisions.print_decisions(folder, env_of(tmp_path), 'Redraw the logo')
    assert 'Caf? logo uses the blue fox' in console.getvalue()
