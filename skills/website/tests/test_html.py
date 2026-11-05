"""website_html: planted pages; tree shape, visible text masks, styles and head facts."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / 'skill'))
from website_css import parse_css  # noqa: E402
from website_html import find_all, iter_elements, iter_visible_text, parse_html, visible_text  # noqa: E402

PAGE = """<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title> Planted  page </title>
<link rel="preload stylesheet" href="/site.css"><link rel="icon" href="/i.png">
<style>
.hero { color: red; }
</style>
</head>
<body>
<!-- website: waive copy-dashes brand voice uses dashes on purpose -->
<p>First<p>Second
<ul><li>One<li>Two</ul>
<img src="a.png" alt="photo of a cat"><br>
<div style="color: #000; padding: 0">Shown <code>hidden_code</code> <span aria-hidden="true">decor</span>
<b>Jo</b>hn <section hidden>secret</section></div>
<script>var x = "<p>not a tag</p>";</script>
</body></html>
"""


def test_unclosed_paragraphs_and_list_items_close_implicitly():
    document = parse_html(PAGE, 'index.html')
    paragraphs = find_all(document, 'p')
    assert [p.text_content().strip() for p in paragraphs] == ['First', 'Second']
    assert [li.text_content() for li in find_all(document, 'li')] == ['One', 'Two']


def test_void_elements_take_no_children_and_lines_are_start_tags():
    document = parse_html(PAGE)
    image = find_all(document, 'img')[0]
    assert image.children == [] and image.line == 15
    assert image.parent.tag == 'body'


def test_duplicate_attribute_keeps_first_and_names_lowercased():
    element = find_all(parse_html('<a HREF="/one" href="/two" Hidden>x</a>'), 'a')[0]
    assert element.attrs == {'href': '/one', 'hidden': ''}


def test_visible_text_masks_code_script_aria_hidden_and_hidden():
    text = visible_text(parse_html(PAGE))
    assert 'Shown' in text and 'John' in text
    for masked in ('hidden_code', 'decor', 'secret', 'not a tag', '.hero', 'photo of a cat'):
        assert masked not in text


def test_iter_visible_text_names_the_owning_element():
    pieces = [(owner.tag, text.strip()) for owner, text in iter_visible_text(parse_html(PAGE))]
    assert ('b', 'Jo') in pieces and ('li', 'Two') in pieces


def test_script_content_kept_raw():
    script = find_all(parse_html(PAGE), 'script')[0]
    assert script.text_content() == 'var x = "<p>not a tag</p>";'
    assert script.children == []


def test_stylesheet_links_by_rel_token():
    assert parse_html(PAGE).stylesheet_links == [(6, '/site.css', '')]


def test_style_block_start_line_offsets_css_lines():
    line, css, _ = parse_html(PAGE).style_blocks[0]
    sheet = parse_css(css, 'index.html', first_line=line)
    assert sheet.rules[0].declarations[0].line == 8


def test_inline_styles_parsed_with_element_line():
    element, line, declarations = parse_html(PAGE).inline_styles[0]
    assert (element.tag, line) == ('div', 16)
    assert [(d.property, d.value) for d in declarations] == [('color', '#000'), ('padding', '0')]


def test_lang_title_meta_and_comments():
    document = parse_html(PAGE)
    assert document.lang == 'en-GB'
    assert document.title == 'Planted page'
    assert {'name': 'viewport', 'content': 'width=device-width'} in document.meta
    assert document.comments == [(12, 'website: waive copy-dashes brand voice uses dashes on purpose')]


def test_broken_markup_never_raises():
    document = parse_html('<div><span>a</div></p></table><p <<>> <img src=x')
    assert [element.tag for element in iter_elements(document)][:2] == ['div', 'span']


def test_head_and_title_text_not_visible():
    document = parse_html('<html><head><title>Home - Acme</title></head><body><p>Hi</p></body></html>')
    assert visible_text(document) == 'Hi'
    assert [text for _, text in iter_visible_text(document)] == ['Hi']
    assert document.title == 'Home - Acme'


def test_block_start_closes_paragraph_below_inline_child():
    document = parse_html('<p><span>s<div>block</div>')
    assert find_all(document, 'div')[0].parent.tag == '#document'


def test_list_item_closes_open_item_below_inline_child():
    items = find_all(parse_html('<ul><li>a<span>x<li>b</ul>'), 'li')
    assert [item.parent.tag for item in items] == ['ul', 'ul']


def test_self_closing_html_element_stays_open_svg_one_closes():
    document = parse_html('<div/><p>x</p><svg><path/><g></g></svg>')
    assert find_all(document, 'p')[0].parent.tag == 'div'
    assert find_all(document, 'g')[0].parent.tag == 'svg'


def test_parser_exception_recorded(monkeypatch):
    import website_html

    def explode(self, data):
        raise ValueError('boom')
    monkeypatch.setattr(website_html._TreeBuilder, 'feed', explode)
    assert parse_html('<p>x</p>').errors[0][1].startswith('html parser stopped')


def test_walk_from_element_under_masked_ancestor_gives_nothing():
    span = find_all(parse_html('<div aria-hidden="true"><span>decor</span></div>'), 'span')[0]
    assert visible_text(span) == '' and list(iter_visible_text(span)) == []


def test_template_content_skipped_unless_asked():
    document = parse_html('<template><p>later</p></template><p>now</p>')
    assert [p.text_content() for p in find_all(document, 'p')] == ['now']
    assert len(find_all(document, 'p', include_template=True)) == 2


def test_stylesheet_links_carry_media_and_include_preload_style():
    document = parse_html('<link rel="stylesheet" href="print.css" media="print">\n'
                          '<link rel="preload" as="style" href="late.css" onload="this.rel=\'stylesheet\'">\n'
                          '<link rel="preload" as="font" href="f.woff2">\n'
                          '<style media="screen">a{}</style>')
    assert document.stylesheet_links == [(1, 'print.css', 'print'), (2, 'late.css', '')]
    assert document.style_blocks == [(4, 'a{}', 'screen')]
