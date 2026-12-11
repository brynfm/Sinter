"""The website skill's text: frontmatter, size caps (each use reads these), every check id documented once and every
documented id a real check, every file SKILL.md names present, no machine path, installed on every machine."""
import json
import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / 'skill'
SINTER = SKILL.parents[2]
sys.path.insert(0, str(SKILL))
import website_core  # noqa: E402

CAPS = {'SKILL.md': 9000, 'references/gates.md': 8000, 'references/craft.md': 8000, 'references/audit.md': 4000,
        'references/seo.md': 4000}  # plan 2026-11-05: a build reads ~1/4 of Hallmark's ~120k characters
DOC_LINE = re.compile(r'^- `([a-z0-9-]+)` (hard|taste|warn|seo)\b', re.MULTILINE)
MACHINE_PATH = re.compile(r'(?<![A-Za-z])[A-Za-z]:[\/]|/home/|Users/')


def read(name: str) -> str:
    return (SKILL / name).read_text(encoding='utf-8')


def test_frontmatter():
    _, head, _ = read('SKILL.md').split('---\n', 2)
    fields = dict(line.split(': ', 1) for line in head.strip().splitlines())
    assert fields['name'] == 'website'
    assert 0 < len(fields['description']) <= 400
    assert 'Hallmark' in fields['description']  # the heavier option is named, so a session can offer it
    # j90B M4: the description cut its Not-for; the body keeps it so a loaded skill still routes app screens away
    assert 'Not for app screens, dashboards or game UI.' in read('SKILL.md').split('---\n', 2)[2]


def test_each_file_stays_under_its_cap():
    over = {name: len(read(name)) for name, cap in CAPS.items() if len(read(name)) > cap}
    assert not over


def documented(name: str) -> dict[str, str]:
    found = DOC_LINE.findall(read(name))
    ids = [check_id for check_id, _ in found]
    assert len(ids) == len(set(ids)), name  # each id documented once
    return dict(found)


def test_design_checks_match_gates_md():
    registry = {info.id: info.kind for info in website_core.registry('design')}
    assert documented('references/gates.md') == registry


def test_seo_checks_match_seo_md():
    registry = {info.id: info.kind for info in website_core.registry('seo')}
    assert documented('references/seo.md') == registry


def test_every_file_skill_md_names_exists():
    named = re.findall(r'\$\{CLAUDE_SKILL_DIR\}/([\w./-]+\.(?:md|py))', read('SKILL.md'))
    assert named and all((SKILL / name).is_file() for name in named)


def test_no_machine_path():
    for path in [*SKILL.glob('*.md'), *SKILL.glob('references/*.md')]:
        assert not MACHINE_PATH.search(path.read_text(encoding='utf-8')), path.name


def test_every_machine_installs_the_skill():
    for machine in sorted((SINTER / 'machines').glob('*.json')):
        assert 'website' in json.loads(machine.read_text(encoding='utf-8'))['skills'], machine.stem


def test_the_screenshot_review_follows_the_agents_rule_row():
    # j388 (owner 2026-12-08): the fresh-context screenshot review runs on Opus (Fable only for final reviews).
    step = ' '.join(read('SKILL.md').split('7. Fresh-context review', 1)[1].split('\n8.', 1)[0].split())
    assert 'screenshot row' in step and '`opus`, high' in step and 'fable' not in step.casefold()
