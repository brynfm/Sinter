"""Own skill descriptions: loaded into every session and skill-bearing agent, so short; still fire on their trigger
words (`chat/triggers.json`, the prompt table the chat pack's shorter descriptions pass)."""

import json

import pytest

from helpers import ROOT
from sinterlib import chat_pack

DESCRIPTION_CAP = 300  # chars; the chat pack's descriptions (<= 200) proved this ample
SKILLS = sorted(ROOT.glob('skills/*/skill/SKILL.md')) + sorted(ROOT.glob('.claude/skills/*/SKILL.md'))
# Trigger rows the chat variant alone answers: its scope is wider than the source's.
CHAT_ONLY = {('website', 'html app'): 'chat variant covers internal HTML apps; the source leaves app screens out'}


def description(path) -> tuple[str, str]:
    fields = chat_pack.frontmatter(path.read_text(encoding='utf-8'), strict=False)
    assert fields and fields.get('name') and fields.get('description'), path
    return fields['name'], fields['description']


@pytest.mark.parametrize('path', SKILLS, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_each_own_description_is_within_the_cap(path):
    name, text = description(path)
    assert len(text) <= DESCRIPTION_CAP, (name, len(text))


def test_each_own_description_holds_its_trigger_keywords():
    found = dict(description(path) for path in SKILLS)
    rows = json.loads((ROOT / 'chat' / 'triggers.json').read_text(encoding='utf-8'))
    checked = [row for row in rows if row['skill'] in found and (row['skill'], row['keyword'].lower()) not in CHAT_ONLY]
    assert checked
    missing = [(row['skill'], row['keyword']) for row in checked if row['keyword'].lower() not in found[row['skill']].lower()]
    assert missing == []
    for skill, keyword in CHAT_ONLY:  # an exemption that stops applying is dropped, not kept by habit
        assert skill in found and keyword not in found[skill].lower(), (skill, keyword)


# A project phase's skill fires on the phase words the lead types.
PHASE_WORDS = {'project-analysis': 'p<id> analysis', 'project-design': 'p<id> design',
               'production-change': 'p<id> rollout', 'project-report': 'p<id>', 'project-tracker': 'p<id>'}


def test_project_skills_keep_their_phase_words():
    found = dict(description(path) for path in SKILLS)
    assert [skill for skill, words in PHASE_WORDS.items() if words not in found[skill]] == []
