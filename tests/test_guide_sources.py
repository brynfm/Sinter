"""j454 task 2: source collectors of the guide page (sinterlib/guide_sources.py). Fixtures live in tmp_path; the real
repo is read only."""
import json
import re
from pathlib import Path

import pytest

from sinterlib import guide_sources as sources
from sinterlib.config import Refusal

ROOT = Path(__file__).resolve().parent.parent
BASE_ROLES = "CORE_ROLE_NAMES = frozenset({'b', 'a'})\n"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode('utf-8'))
    return path


def fixture_readme(tmp_path, text, newline='\n'):
    write(tmp_path / 'README.md', text.replace('\n', newline))
    return tmp_path


def refusal_of(call, *args):
    with pytest.raises(Refusal) as caught:
        call(*args)
    return str(caught.value)


def test_missing_readme_refused(tmp_path):
    assert 'README.md' in refusal_of(sources.readme_intro, tmp_path)


def test_crlf_normalised(tmp_path):
    readme = fixture_readme(tmp_path, '# Sinter\n\nintro\n\n## A\n\nline one\nline two\n', newline='\r\n')
    assert sources.readme_intro(readme).body == 'intro'


def test_intro_first_paragraph_only(tmp_path):
    readme = fixture_readme(tmp_path, '<img>\n\n# Sinter\n\nfirst line\nsecond line\n\nOpen guide/index.html.\n\n## A\n')
    intro = sources.readme_intro(readme)
    assert intro.body == 'first line\nsecond line' and intro.first_line == 5


def test_intro_real_readme_starts_with_sinter():
    intro = sources.readme_intro(ROOT).body
    assert intro.startswith('Sinter helps you run a software project')
    assert 'coordinator' in intro and 'evidence' in intro


def test_cross_reference_becomes_guide_heading_link():
    assert sources.cross_references('see "Install" below.', 'README.md', 1) == 'see [Installing](#installing).'


def test_cross_reference_wrapped_across_lines():
    text = 'sessions ("Where\nit  runs" below).'
    assert sources.cross_references(text, 'README.md', 1) == 'sessions\n([Where it runs](#where-it-runs)).'


def test_wrapped_cross_reference_keeps_later_refusal_lines():
    from sinterlib import guide_markdown
    text = 'see the "Where\nit runs"\nbelow and\nthen **bold**'
    out = sources.cross_references(text, 'README.md', 1)
    assert out.count('\n') == text.count('\n')
    with pytest.raises(Refusal, match='line 4'):
        guide_markdown.render(out, 'README.md')


def test_wrapped_cross_reference_in_list_item_renders():
    from sinterlib import guide_markdown
    out = sources.cross_references('- see "Where it runs"\n  below.\n- next', 'README.md', 1)
    assert guide_markdown.render(out, 'README.md') == \
        '<ul>\n<li>see <a href="#where-it-runs">Where it runs</a>.</li>\n<li>next</li>\n</ul>'


def test_wrapped_cross_reference_with_no_place_for_its_breaks_refused():
    message = refusal_of(sources.cross_references, 'a\n"Where\nit runs"\nbelow\n', 'README.md', 1)
    assert 'line 2' in message and 'Where it runs' in message


def test_code_span_across_lines_hides_cross_reference():
    text = 'run `"Unknown part"\nbelow` now'
    assert sources.cross_references(text, 'README.md', 1) == text


def test_cross_reference_never_crosses_a_blank_line():
    for text in ('"Install"\n\nbelow', '"Inst\n\nall" below'):
        assert sources.cross_references(text, 'README.md', 1) == text


def test_cross_reference_outside_guide_names_readme():
    text = 'see "For an AI agent asked to install Sinter" above.'
    assert sources.cross_references(text, 'README.md', 1) == \
        'see README.md, "For an AI agent asked to install Sinter".'


def test_unmapped_cross_reference_refused():
    message = refusal_of(sources.cross_references, 'a\nb "Unknown part" below', 'README.md', 10)
    assert 'README.md' in message and 'Unknown part' in message and '11' in message


def test_cross_reference_in_code_left():
    text = 'run `"Unknown part" below` and "Install" above'
    assert sources.cross_references(text, 'README.md', 1) == \
        'run `"Unknown part" below` and [Installing](#installing)'


def test_plain_quote_without_direction_left():
    text = 'the word "Unknown part" alone'
    assert sources.cross_references(text, 'README.md', 1) == text


def test_cross_reference_output_renders():
    from sinterlib import guide_markdown
    out = guide_markdown.render(sources.cross_references('x "Install" below', 'README.md', 1), 'README.md')
    assert '<a href="#installing">Installing</a>' in out


def test_roles_by_ast_only(tmp_path):
    write(tmp_path / 'skills/sessions/skill/sessions_base.py', 'import module_that_does_not_exist\n' + BASE_ROLES)
    assert sources.core_roles(tmp_path) == ['a', 'b']


def test_roles_missing_constant_refused(tmp_path):
    write(tmp_path / 'skills/sessions/skill/sessions_base.py', 'OTHER = 1\n')
    assert 'CORE_ROLE_NAMES' in refusal_of(sources.core_roles, tmp_path)


@pytest.mark.parametrize('text', ["CORE_ROLE_NAMES = frozenset({'a',\n", "CORE_ROLE_NAMES = frozenset({'a', 1})\n"])
def test_roles_unparseable_or_mixed_refused(tmp_path, text):
    write(tmp_path / 'skills/sessions/skill/sessions_base.py', text)
    assert 'sessions_base.py' in refusal_of(sources.core_roles, tmp_path)


def test_byte_order_mark_ignored(tmp_path):
    readme = fixture_readme(tmp_path, '\ufeff# Sinter\n\nintro\n')
    assert sources.readme_intro(readme).body == 'intro'


def test_roles_real():
    assert 'coordinator' in sources.core_roles(ROOT)


def machine(tmp_path, name, skills):
    write(tmp_path / 'machines' / f'{name}.json', json.dumps({'system': name, 'skills': skills}))


def skill_file(tmp_path, name, text):
    write(tmp_path / 'skills' / name / 'skill/SKILL.md', text)


def test_skills_union_sorted_with_missing_on(tmp_path):
    machine(tmp_path, 'win', ['zeta', 'alpha'])
    machine(tmp_path, 'cloud', ['alpha'])
    skill_file(tmp_path, 'alpha', '---\r\nname: alpha\r\ndescription: Does a.\r\n---\r\nbody\r\n')
    skill_file(tmp_path, 'zeta', '---\nname: zeta\ndescription: Does z.\n---\nbody\n')
    assert sources.skills(tmp_path) == [sources.Skill('alpha', ()), sources.Skill('zeta', ('cloud',))]


def test_skill_without_description_still_listed(tmp_path):
    machine(tmp_path, 'win', ['alpha'])
    skill_file(tmp_path, 'alpha', 'no front matter here\n')
    assert sources.skills(tmp_path) == [sources.Skill('alpha', ())]


def test_skill_file_missing_refused(tmp_path):
    machine(tmp_path, 'win', ['alpha'])
    assert 'alpha' in refusal_of(sources.skills, tmp_path)


def test_no_machine_lists_refused(tmp_path):
    (tmp_path / 'machines').mkdir()
    assert 'machines' in refusal_of(sources.skills, tmp_path)


def test_real_skills_sorted():
    found = sources.skills(ROOT)
    assert found and [item.name for item in found] == sorted(item.name for item in found)


INDEX = ('# Stacks index\n\n## web\n\n- [one](stacks/one.md) stack, proven: First: with colon.\n'
         '- [p1](pieces/p1.md) piece, tried: A piece.\n- [p2](pieces/p2.md) piece, gap: Another.\n\n'
         '## any\n\n- [two](stacks/two.md) stack, suggested: Second.\n')


def test_stack_areas_order_and_counts(tmp_path):
    write(tmp_path / 'skills/stacks/skill/INDEX.md', INDEX.replace('\n', '\r\n'))
    assert sources.stack_areas(tmp_path) == [
        sources.Area('web', (sources.Stack('one', 'proven', 'First: with colon.'),), 2),
        sources.Area('any', (sources.Stack('two', 'suggested', 'Second.'),), 0)]


def test_bad_index_line_refused(tmp_path):
    write(tmp_path / 'skills/stacks/skill/INDEX.md', INDEX + '- [three](stacks/three.md) stack proven no colon\n')
    message = refusal_of(sources.stack_areas, tmp_path)
    assert 'INDEX.md' in message and 'three' in message and 'line 12' in message


@pytest.mark.parametrize('line', ['-[x](s/x.md) stack, proven: X.', '* [x](s/x.md) stack, proven: X.',
                                  '+ [x](s/x.md) piece, tried: X.'])
def test_malformed_index_entry_refused(tmp_path, line):
    write(tmp_path / 'skills/stacks/skill/INDEX.md', INDEX + line + '\n')
    assert 'line 12' in refusal_of(sources.stack_areas, tmp_path)


def test_index_line_before_area_refused(tmp_path):
    write(tmp_path / 'skills/stacks/skill/INDEX.md', '# Stacks index\n\n- [x](s/x.md) stack, proven: X.\n')
    assert 'INDEX.md' in refusal_of(sources.stack_areas, tmp_path)


def test_every_index_status_has_legend():
    legend = dict(sources.statuses(ROOT))
    assert 'proven' in legend and legend['proven'].startswith('in real use')
    used = {stack.status for area in sources.stack_areas(ROOT) for stack in area.stacks}
    assert used and used <= set(legend)


def test_statuses_missing_refused(tmp_path):
    write(tmp_path / 'skills/stacks/skill/SKILL.md', '---\nname: stacks\n---\nnothing\n')
    assert 'SKILL.md' in refusal_of(sources.statuses, tmp_path)


def test_tokens_without_font_face():
    css = sources.tokens_css(ROOT)
    assert '@font-face' not in css and '--accent' in css


def test_tokens_font_face_blocks_cut(tmp_path):
    write(tmp_path / 'mods/design-system/sinter/build/tokens.css',
          '@font-face {\n  src: url("f.ttf");\n}\n\n:root {\n  --accent: red;\n}\n')
    assert sources.tokens_css(tmp_path) == ':root {\n  --accent: red;\n}\n'


def test_real_intro_cross_references_mapped():
    intro = sources.readme_intro(ROOT)
    sources.cross_references(intro.body, 'README.md', intro.first_line)


def test_every_guide_section_heading_is_a_real_readme_heading():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    headings = set(re.findall(r'^#{2,3} (.+?)\s*$', readme, re.M))
    assert set(sources.GUIDE_SECTIONS) <= headings
    assert re.fullmatch(r'[A-Za-z ]+', sources.GUIDE_SECTIONS['Install'])


@pytest.mark.parametrize('name', ['README.md', 'mods/README.md', 'guide/source.md'])
def test_project_guides_distinguish_role_handoffs_from_terminal_pickers(name):
    prose = ' '.join((ROOT / name).read_text(encoding='utf-8').split())
    for label in ('Sinter: Continue a Role', 'Copy prompt', 'Claude sessions', 'Continue a past chat in a terminal'):
        assert label in prose, f'{name} does not explain {label}'
    for retired in ('Resume in tool', 'Resume in terminal', 'Codex sidebar', 'New terminal chat'):
        assert retired not in prose, f'{name} still names {retired}'
