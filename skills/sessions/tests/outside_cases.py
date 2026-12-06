"""The outside verb tests' harness fixture (Pi plan T4a): each case one sessions_outside.Harness and how a test reaches
it (CLI words, env id, row id, prefix file seam). AG only here; T4b adds Pi."""
from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

import sessions_ag
import sessions_outside


@dataclasses.dataclass(frozen=True)
class Case:
    harness: sessions_outside.Harness
    prefix_seam: tuple[object, str]  # (module, attribute): the prefix file every verb reads at call time
    board_key: str  # board --json's list of the harness's rows

    @property
    def texts(self) -> sessions_outside.Texts:
        return self.harness.texts

    @property
    def verb(self) -> str:
        return self.harness.verb

    def row(self, chat: str) -> str:
        return sessions_outside.row_id(chat, self.harness)

    def name(self, role: str) -> str:
        return self.harness.name_prefix + role

    def argv(self, *argv: str) -> list[str]:
        return [*self.harness.verb.split(), *argv]

    def env(self, chat: str) -> dict[str, str]:
        return {self.harness.env_id: chat}

    def use_prefix(self, monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
        monkeypatch.setattr(*self.prefix_seam, path)

    def prefix_file(self) -> Path:
        return getattr(*self.prefix_seam)


CASES = (Case(sessions_outside.AG, (sessions_ag, 'PREFIX_FILE'), 'antigravity'),)


@pytest.fixture(params=CASES, ids=[case.harness.key for case in CASES])
def harness(request: pytest.FixtureRequest) -> Case:
    return request.param
