"""The owner's recorded decisions that match a piece of work (j194 D4): go, grant and queue print them under one
header. The lookup is the knowledge skill's (knowledge_search.find_decisions), loaded from knowledge.py's folder; no
copy of its rules here. A knowledge error never changes the calling command's result: no lines, nothing printed."""
from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType

DECISIONS_HEADER = ('Decisions on this (work that redoes or contradicts one -> ask the user first; '
          'knowledge.py show <path>):')
_HERE = Path(os.path.abspath(__file__)).parent  # `..` folded lexically, never resolved (linked skills)
SEARCH_MODULE = 'cide_knowledge_search_for_sessions'
SIBLING = 'knowledge_notes'  # knowledge_search's own import: found in sys.modules while it loads


def _config(env: Mapping[str, str]) -> Path:
    return Path(env.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')


# Where knowledge.py may be, first found wins: installed beside this skill, the CIDE repo's layout, the config folder's.
KNOWLEDGE_CANDIDATES: list[Callable[[Mapping[str, str]], Path]] = [
    lambda env: _HERE.parent / 'knowledge' / 'knowledge.py',
    lambda env: _HERE.parent.parent / 'knowledge' / 'skill' / 'knowledge.py',
    lambda env: _config(env) / 'skills' / 'knowledge' / 'knowledge.py',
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
    saved_path, saved_sibling = list(sys.path), sys.modules.pop(SIBLING, None)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its dataclasses look their module up
    try:
        sys.path.insert(0, str(folder))
        spec.loader.exec_module(module)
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
    except Exception:  # noqa: BLE001 - go runs before every task: a broken lookup must never stop one
        return []


def print_decisions(project: Path, env: Mapping[str, str], words: str) -> None:
    """The header and the hit lines on stdout; nothing when there are none. A console that cannot encode a
    character gets it replaced, never an error."""
    lines = decision_lines(project, env, words)
    if not lines:
        return
    text = '\n'.join([DECISIONS_HEADER, *lines])
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, 'encoding', None) or 'ascii'
        print(text.encode(encoding, 'replace').decode(encoding))
    except OSError:
        pass
