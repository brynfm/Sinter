"""One moment of planning: the same git question asked again gets the first answer, so the plan's parts agree and git
starts less often. Ends (`end`) before anything that waits, writes or runs a test: what comes after asks git anew."""
from __future__ import annotations

from typing import Any, Callable, Hashable

_answers: dict[Hashable, Any] | None = None


def begin() -> None:
    global _answers
    _answers = {}


def end() -> None:
    global _answers
    _answers = None


def once(question: Hashable, ask: Callable[[], Any]) -> Any:
    """A None (git failed) is not kept: the next one to ask tries again."""
    if _answers is not None and question in _answers:
        return _answers[question]
    answer = ask()
    if _answers is not None and answer is not None:
        _answers[question] = answer
    return answer
