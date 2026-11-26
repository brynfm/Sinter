"""Tests for the decision lookup go, grant and queue print (j194 D4): the knowledge skill's find_decisions, loaded
from knowledge.py's folder, guarded so a knowledge error prints nothing."""
import sys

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
