"""The owner's recorded decisions that match a piece of work: go prints them under one header once the
command is saved (sessions_files.once_saved); grant, plan add and queue only how many. The lookup is the knowledge skill's
(knowledge_search.find_decisions), loaded from knowledge.py's folder; no copy of its rules here. A knowledge error
never changes the calling command's result: no lines, nothing printed."""
from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType

from sessions_base import config_root

DECISIONS_HEADER = ('Decisions on this (work that redoes or contradicts one -> ask the user first; '
                    'knowledge.py show <path>):')
_SKILL_FOLDER = Path(os.path.abspath(__file__)).parent  # `..` folded lexically, never resolved (linked skills)
SEARCH_MODULE = 'sinter_knowledge_search_for_sessions'
SIBLING = 'knowledge_notes'  # knowledge_search's own import: found in sys.modules while it loads


# Where knowledge.py may be, first found wins: installed beside this skill, the Sinter repo's layout, the config folder's.
KNOWLEDGE_CANDIDATES: list[Callable[[Mapping[str, str]], Path]] = [
    lambda env: _SKILL_FOLDER.parent / 'knowledge' / 'knowledge.py',
    lambda env: _SKILL_FOLDER.parent.parent / 'knowledge' / 'skill' / 'knowledge.py',
    lambda env: config_root(env) / 'skills' / 'knowledge' / 'knowledge.py',
]


def _search_module(env: Mapping[str, str]) -> ModuleType | None:
    """knowledge_search.py from the folder of the first knowledge.py found, under its own module name; None when
    none is. sys.path and the sibling module's sys.modules entry are put back as they were."""
    knowledge = next((path for path in (build(env) for build in KNOWLEDGE_CANDIDATES) if path.is_file()), None)
    if knowledge is None:
        return None
    folder = knowledge.parent
    spec = importlib.util.spec_from_file_location(SEARCH_MODULE, folder / 'knowledge_search.py')
    if spec is None or spec.loader is None:
        return None
    saved_path, saved_sibling = list(sys.path), sys.modules.get(SIBLING)
    module = importlib.util.module_from_spec(spec)
    try:
        sys.modules.pop(SIBLING, None)  # knowledge_search imports this folder's own copy
        sys.modules[spec.name] = module  # its dataclasses look their module up
        sys.path.insert(0, str(folder))
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)  # no half-loaded module left behind
        raise
    finally:
        sys.path[:] = saved_path
        sys.modules.pop(SIBLING, None)
        if saved_sibling is not None:
            sys.modules[SIBLING] = saved_sibling
    return module


def decision_lines(project: Path, env: Mapping[str, str], words: str) -> list[str]:
    """The hit lines (`path -- description -- decided <date>...`) for `words` in `project`'s library, best first, at
    most the knowledge skill's DECISION_LIMIT. Never raises: [] on no library, no knowledge.py or any error."""
    try:
        module = _search_module(env)
        if module is None:
            return []
        return [str(hit.line) for hit in module.find_decisions(project, words)]
    except KeyboardInterrupt:
        raise
    except BaseException:  # noqa: BLE001 - go runs before every task: a broken lookup, SystemExit too, never stops one
        return []


def print_decision_count(project: Path, env: Mapping[str, str], words: str) -> None:
    """How many there are, for the coordinator, who does not do the work; nothing when none."""
    if lines := decision_lines(project, env, words):
        print(f'Decisions on this: {len(lines)} (knowledge.py find --decisions shows them).')


def print_decisions(project: Path, env: Mapping[str, str], words: str) -> None:
    """The header and the hit lines on stdout; nothing when there are none. A console that cannot encode a
    character gets it replaced, never an error."""
    lines = decision_lines(project, env, words)
    if not lines:
        return
    text = '\n'.join([DECISIONS_HEADER, *lines])
    try:
        encoding = getattr(sys.stdout, 'encoding', None) or 'utf-8'
        print(text.encode(encoding, 'replace').decode(encoding))  # encoded once: the one print never re-tried
    except Exception:  # noqa: BLE001 - a closed pipe or an unknown encoding: the command's result stands
        pass
