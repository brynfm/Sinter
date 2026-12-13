"""j454 task 1: Markdown subset renderer of the guide page (sinterlib/guide_markdown.py). Pure text in, text out; the
real-README test only reads."""
import re
from pathlib import Path

import pytest

from sinterlib import guide_markdown as md
from sinterlib.config import Refusal

ROOT = Path(__file__).resolve().parent.parent
SOURCE = 'README.md'
SECTIONS = ['Every day', 'Install', 'Is it worth installing?', 'Removing Sinter', 'Updates', 'Using it', 'What is in it',
            'What it gives you', 'Where it runs']  # j488: 'Updates are proven on one machine first' -> UPDATING.md


def refusal_for(text, **options):
    with pytest.raises(Refusal) as caught:
        md.render(text, SOURCE, **options)
    return str(caught.value)


def test_paragraph_joins_lines():
    assert md.render('one two\nthree four\n\nnext', SOURCE) == '<p>one two three four</p>\n<p>next</p>'


def test_bullets_with_continuation():
    html_out = md.render('- first item\n  goes on\n- second', SOURCE)
    assert html_out == '<ul>\n<li>first item goes on</li>\n<li>second</li>\n</ul>'


def test_ordered_list_with_continuation():
    html_out = md.render('1. one\n   more\n2. two', SOURCE)
    assert html_out == '<ol>\n<li>one more</li>\n<li>two</li>\n</ol>'


def test_table_with_empty_cell():
    html_out = md.render('| A | B |\n| --- | --- |\n| x | |\n| `a|b` | y |\n| p\\|q | z |', SOURCE)
    assert html_out == ('<table>\n<thead><tr><th>A</th><th>B</th></tr></thead>\n'
                        '<tr><td>x</td><td></td></tr>\n'
                        '<tr><td><code>a|b</code></td><td>y</td></tr>\n'
                        '<tr><td>p|q</td><td>z</td></tr>\n</table>')


def test_code_span_keeps_angle_text():
    assert md.inline('`<url>`', SOURCE) == '<code>&lt;url&gt;</code>'


def test_plain_text_is_escaped():
    assert md.inline('a < b & c', SOURCE) == 'a &lt; b &amp; c'


def test_crlf_text_renders_like_lf():
    assert md.render('a\r\nb\r\n\r\n- x\r\n  y', SOURCE) == md.render('a\nb\n\n- x\n  y', SOURCE)


def test_relative_link_prefixed():
    assert md.inline('[INSTALL.md](INSTALL.md)', SOURCE, link_prefix='../') == '<a href="../INSTALL.md">INSTALL.md</a>'


def test_anchor_link_kept():
    assert md.inline('[below](#install)', SOURCE, link_prefix='../') == '<a href="#install">below</a>'


def test_href_quote_is_escaped():
    assert md.inline('[a](#x"onmouseover=1)', SOURCE) == '<a href="#x&quot;onmouseover=1">a</a>'


@pytest.mark.parametrize('target', ['https://example.org/x', 'mailto:a@b.c', '//example.org/x', 'javascript:alert(1)'])
def test_absolute_link_refused(target):
    assert 'absolute link' in refusal_for(f'[x]({target})')


@pytest.mark.parametrize('target', ['/etc/passwd', '\\\\host\\share'])
def test_root_relative_link_refused(target):
    assert 'root-relative link' in refusal_for(f'[x]({target})')


@pytest.mark.parametrize('text', ['[x](a "title")', '[x](a b)', '[x](https://e.org "t")'])
def test_unparseable_link_refused(text):
    assert 'unparseable link' in refusal_for(text)


def test_empty_link_target_refused():
    assert 'empty target' in refusal_for('[x]()')


def test_unclosed_backtick_refused():
    assert 'unclosed backtick' in refusal_for('a `b')


def test_refuses_bold_names_source_and_line():
    message = refusal_for('a\nb\nsome **bold** text', first_line=40)
    assert SOURCE in message and 'line 42' in message and 'bold' in message


def test_refuses_image():
    assert 'image' in refusal_for('see ![logo](a.png)')


def test_refuses_html_tag():
    assert 'HTML tag' in refusal_for('text <picture> more')


def test_refuses_nested_list():
    assert 'nested list' in refusal_for('- outer\n  - inner')


@pytest.mark.parametrize('text, reason', [
    ('```\ncode\n```', 'fenced code block'),
    ('> quoted', 'block quote'),
    ('#### deep', 'level-4 heading'),
    ('| A |\nplain', 'header separator'),
    ('| A | B |\n| --- | --- |\n| x |', '1 cells under a 2-cell header'),
    ('| A | B |\n| --- |\n| x | y |', 'separator with 1 cells'),
    ('| A | B |\n| :--- | --- |\n| x | y |', 'column alignment'),
    ('| A | B |\n| :-- | --- |\n| x | y |', 'column alignment'),
    ('* item', r'"\*" or "\+" list marker'),
    ('+ item', r'"\*" or "\+" list marker'),
    ('1) item', r'"1\)" list marker'),
    ('---', 'horizontal rule'),
    ('***', 'horizontal rule'),
    ('    indented text', 'indented code block'),
    ('\tindented text', 'indented code block'),
    ('some *emphasis* here', 'emphasis'),
    ('- a\nwrapped', 'unindented line right after a list item'),
    ('- a\n\n- b', 'blank line inside a list'),
    ('1. a\n\n2. b', 'blank line inside a list'),
    ('- a\n\n  more', 'indented paragraph after a blank line in a list'),
    ('1. a\n\n   more', 'indented paragraph after a blank line in a list'),
    ('# ####', 'no letters or digits'),
    ('## Dup\n\ntext\n\n## Dup', 'duplicate heading id'),
])
def test_refuses_unsupported_constructs(text, reason):
    message = refusal_for(text)
    assert SOURCE in message and re.search(reason, message)


def test_short_separator_dashes_accepted():
    assert md.render('| A |\n| - |\n| x |', SOURCE) == '<table>\n<thead><tr><th>A</th></tr></thead>\n<tr><td>x</td></tr>\n</table>'


def test_table_cell_code_paths_break_at_slash():
    html_out = md.render('| `a/b` |\n| --- |\n| `mods/guard/x.py` and c/d |', SOURCE)
    assert '<th><code>a/b</code></th>' in html_out  # header: short labels, no break points
    assert '<td><code>mods/<wbr>guard/<wbr>x.py</code> and c/d</td>' in html_out
    assert md.render('`mods/guard/x.py`', SOURCE) == '<p><code>mods/guard/x.py</code></p>'  # prose untouched


def test_list_then_other_block_after_blank_is_fine():
    assert md.render('- a\n\ntext\n\n- b', SOURCE) == '<ul>\n<li>a</li>\n</ul>\n<p>text</p>\n<ul>\n<li>b</li>\n</ul>'


def test_asterisks_in_code_spans_are_fine():
    assert md.inline('`skills/*/tests/` and `mods/*/tests/`', SOURCE).count('<code>') == 2


def test_heading_ids_prefixed_and_offset():
    assert md.render('## A b', SOURCE, id_prefix='readme-', heading_offset=1) == '<h3 id="readme-a-b">A b</h3>'


def test_slug():
    assert md.slug('Is it worth installing?') == 'is-it-worth-installing'


@pytest.mark.parametrize('text, first_line, line', [
    ('- a\n- b **x**', 10, 11),
    ('- a\n  more **x**', 10, 11),
    ('| A |\n| --- |\n| **x** |', 5, 7),
    ('| A **x** |\n| --- |', 5, 5),
    ('# **x**', 3, 3),
    ('para\n\n[**x**](y)', 20, 22),
])
def test_refusal_line_numbers_outside_paragraphs(text, first_line, line):
    assert f'line {line}' in refusal_for(text, first_line=first_line)


def test_link_label_line_number():
    with pytest.raises(Refusal, match='line 9'):
        md.inline('a\n[**x**](y)', SOURCE, line=8)


def test_render_real_readme_sections():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8').splitlines()
    starts = [(i, line[3:].strip()) for i, line in enumerate(readme) if line.startswith('## ')]
    rendered = []
    for position, (start, title) in enumerate(starts):
        if title not in SECTIONS:
            continue
        end = starts[position + 1][0] if position + 1 < len(starts) else len(readme)
        out = md.render('\n'.join(readme[start:end]), SOURCE, link_prefix='../', first_line=start + 1)
        assert re.search(r'<h3 id="[a-z0-9-]+">' + re.escape(title).replace(r'\ ', ' '), out)
        rendered.append(title)
    assert sorted(rendered) == SECTIONS


def test_render_real_readme_intro_paragraph():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8').splitlines()
    title = readme.index('# Sinter')
    first = next(i for i in range(title + 1, len(readme)) if readme[i].strip())
    last = next(i for i in range(first, len(readme)) if not readme[i].strip())
    out = md.render('\n'.join(readme[first:last]), SOURCE, first_line=first + 1)
    assert out == '<p>' + ' '.join(readme[first:last]) + '</p>'
    assert out.startswith('<p>Sinter helps you run a software project')
