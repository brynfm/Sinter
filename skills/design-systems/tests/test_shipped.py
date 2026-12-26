"""What ships: the sinter system as installed passes verify; includes, machine lists and SKILL.md keep it reachable."""
# testing-select: reads machines/*.json, mods/design-system/sinter/**/*, mods/sinter-extension/fonts/**/*
import json

from conftest import REPO, includes
from design_system_core import verify

INVOCATION = 'python "$HOME/.claude/skills/design-systems/design_system.py" <command>'


def test_shipped_sinter_passes_verify_as_installed(shipped):
    assert verify(shipped / 'sinter') == []


def test_includes_cover_every_file_of_the_sinter_folder():
    sources = set(includes().values())
    files = [path for folder in ('mods/design-system/sinter', 'mods/sinter-extension/fonts')
             for path in (REPO / folder).rglob('*') if path.is_file()]
    assert files
    assert [path.relative_to(REPO).as_posix() for path in files
            if path.relative_to(REPO).as_posix() not in sources] == []


def test_every_machine_kind_lists_the_skill():
    machines = sorted((REPO / 'machines').glob('*.json'))
    assert machines
    missing = [path.name for path in machines
               if 'design-systems' not in json.loads(path.read_text(encoding='utf-8')).get('skills', [])]
    assert missing == []


def test_skill_md_names_the_invocation_line():
    text = (REPO / 'skills' / 'design-systems' / 'skill' / 'SKILL.md').read_text(encoding='utf-8')
    assert INVOCATION in text
