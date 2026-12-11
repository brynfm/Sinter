"""j454 task 1: Markdown subset renderer of the guide page (sinterlib/guide_markdown.py). Pure text in, text out; the
real-README test only reads."""
import re
from pathlib import Path

import pytest

from sinterlib import guide_markdown as md
from sinterlib.config import Refusal

ROOT = Path(__file__).resolve().parent.parent
SOURCE = 'README.md'
SECTIONS = ['Is it worth installing?', 'What it gives you', 'What is in it', 'Where it runs', 'Using it', 'Install',
            'Every day', 'Updates are proven on one machine first', 'Removing Sinter']


def test_paragraph_joins_lines():
    assert md.render('one two\nthree four\n\nnext', SOURCE) == '<p>one two\nthree four</p>\n<p>next</p>'


def test_bullets_with_continuation():
    html_out = md.render('- first item\n  goes on\n- second', SOURCE)
    assert html_out == '<ul><li>first item\ngoes on</li><li>second</li></ul>'


def test_ordered_list_with_continuation():
    html_out = md.render('1. one\n   more\n2. two', SOURCE)
    assert html_out == '<ol><li>one\nmore</li><li>two</li></ol>'


def test_table_with_empty_cell():
    html_out = md.render('| A | B |\n| --- | --- |\n| x | |\n| `a|b` | y |', SOURCE)
    assert '<th>A</th><th>B</th>' in html_out
    assert '<tr><td>x</td><td></td></tr>' in html_out
    assert '<td><code>a|b</code></td><td>y</td>' in html_out


def test_code_span_keeps_angle_text():
    assert md.inline('`<url>`', SOURCE) == '<code>&lt;url&gt;</code>'


def test_plain_text_is_escaped():
    assert md.inline('a < b & c', SOURCE) == 'a &lt; b &amp; c'


def test_relative_link_prefixed():
    assert md.inline('[INSTALL.md](INSTALL.md)', SOURCE, link_prefix='../') == '<a href="../INSTALL.md">INSTALL.md</a>'


def test_anchor_link_kept():
    assert md.inline('[below](#install)', SOURCE, link_prefix='../') == '<a href="#install">below</a>'


@pytest.mark.parametrize('target', ['https://example.org/x', 'mailto:a@b.c', '//example.org/x'])
def test_absolute_link_refused(target):
    with pytest.raises(Refusal, match='absolute link'):
        md.inline(f'[x]({target})', SOURCE)


def test_refuses_bold_names_source_and_line():
    with pytest.raises(Refusal) as caught:
        md.render('a\nb\nsome **bold** text', SOURCE, first_line=40)
    assert SOURCE in str(caught.value) and 'line 42' in str(caught.value)


def test_refuses_image():
    with pytest.raises(Refusal, match='image'):
        md.render('see ![logo](a.png)', SOURCE)


def test_refuses_html_tag():
    with pytest.raises(Refusal, match='HTML tag'):
        md.render('text <picture> more', SOURCE)


def test_refuses_nested_list():
    with pytest.raises(Refusal, match='nested list'):
        md.render('- outer\n  - inner', SOURCE)


@pytest.mark.parametrize('text', ['```\ncode\n```', '> quoted', '#### deep', '| A |\nplain'])
def test_refuses_other_constructs(text):
    with pytest.raises(Refusal, match=SOURCE):
        md.render(text, SOURCE)


def test_heading_ids_prefixed_and_offset():
    assert md.render('## A b', SOURCE, id_prefix='readme-', heading_offset=1) == '<h3 id="readme-a-b">A b</h3>'


def test_slug():
    assert md.slug('Is it worth installing?') == 'is-it-worth-installing'


def test_render_real_readme_sections():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8').splitlines()
    starts = [(i, line[3:].strip()) for i, line in enumerate(readme) if line.startswith('## ')]
    for position, (start, title) in enumerate(starts):
        if title not in SECTIONS:
            continue
        end = starts[position + 1][0] if position + 1 < len(starts) else len(readme)
        out = md.render('\n'.join(readme[start:end]), SOURCE, link_prefix='../', first_line=start + 1)
        assert re.search(r'<h3 id="[a-z0-9-]+">' + re.escape(title).replace(r'\ ', ' '), out)
