"""website_css: planted stylesheets; parser shape, nesting, tokenizer edge cases, colour parsing."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'skill'))
from website_css import find_colours, parse_colour, parse_css, parse_inline_style  # noqa: E402

TAILWIND_LIKE = (
    '/*! tailwindcss v4 */@layer theme{:root,:host{--color-red-50:oklch(97.1% .013 17.38);'
    '--Font-Display:"Inter"}}@layer utilities{.md\\:flex{display:flex}.w-\\[100vw\\]{width:100vw}}'
)


def rule_for(sheet, selector):
    return next(rule for rule in sheet.rules if rule.selector == selector)


def test_minified_layer_rules_keep_at_rule_context_and_line_one():
    sheet = parse_css(TAILWIND_LIKE, 'tw.css')
    root = rule_for(sheet, ':root, :host')
    assert root.selectors == (':root', ':host')
    assert root.at_rules == ('@layer theme',)
    assert root.line == 1
    assert root.declarations[0].property == '--color-red-50'
    assert root.declarations[0].value == 'oklch(97.1% .013 17.38)'


def test_custom_property_keeps_case_and_raw_value():
    root = rule_for(parse_css(TAILWIND_LIKE), ':root, :host')
    assert root.declarations[1].property == '--Font-Display'
    assert root.declarations[1].value == '"Inter"'


def test_escaped_selectors_stay_whole():
    sheet = parse_css(TAILWIND_LIKE)
    assert rule_for(sheet, '.md\\:flex').declarations[0].value == 'flex'
    wide = rule_for(sheet, '.w-\\[100vw\\]')
    assert (wide.declarations[0].property, wide.at_rules) == ('width', ('@layer utilities',))


def test_nesting_flattens_ampersand_descendant_and_comma_cross_product():
    sheet = parse_css('a, b { color: red; &:hover { color: blue } .x & { top: 0 } .c, .d { left: 0 } }')
    selectors = [rule.selector for rule in sheet.rules]
    assert selectors == ['a, b', 'a:hover, b:hover', '.x a, .x b', 'a .c, a .d, b .c, b .d']


def test_media_nested_in_rule_applies_to_parent_selector():
    sheet = parse_css('.card { padding: 1rem; @media (min-width: 600px) { padding: 2rem } }')
    nested = sheet.rules[1]
    assert (nested.selector, nested.at_rules) == ('.card', ('@media (min-width: 600px)',))


def test_string_with_structural_characters_is_one_value():
    sheet = parse_css('.q::before { content: "a;{b}c"; color: red }')
    declarations = sheet.rules[0].declarations
    assert [d.value for d in declarations] == ['"a;{b}c"', 'red']
    assert not sheet.errors


def test_unquoted_data_url_with_semicolon():
    sheet = parse_css('.i{background:url(data:image/png;base64,iVBOR==) no-repeat;color:red}')
    values = [d.value for d in sheet.rules[0].declarations]
    assert values == ['url(data:image/png;base64,iVBOR==) no-repeat', 'red']


def test_media_inside_supports_stacks_at_rules():
    sheet = parse_css('@supports (display: grid) {\n  @media (max-width: 600px) {\n    .g { display: grid }\n  }\n}')
    rule = sheet.rules[0]
    assert rule.at_rules == ('@supports (display: grid)', '@media (max-width: 600px)')
    assert rule.line == 3


def test_keyframes_steps_kept_apart_from_rules():
    sheet = parse_css('@keyframes fade { from { opacity: 0 } 50% { opacity: .5 } to { opacity: 1 } }')
    assert [step.selector for step in sheet.keyframes['fade']] == ['from', '50%', 'to']
    assert sheet.keyframes['fade'][-1].declarations[0].value == '1'
    assert sheet.rules == []


def test_font_face_property_import_and_layer_statement():
    sheet = parse_css('@import url("base.css") layer(base);\n@layer reset, base;\n'
                      '@font-face { font-family: "Brand"; src: url(brand.woff2) }\n'
                      '@property --angle { syntax: "<angle>"; inherits: false }')
    assert sheet.imports == [(1, 'base.css')]
    assert sheet.statements == [(2, '@layer reset, base')]
    assert sheet.font_faces[0][0].value == '"Brand"'
    assert sheet.properties[0].name == '--angle'


def test_important_stripped_into_flag_and_property_lowercased():
    declaration = parse_css('a { COLOR: Red !IMPORTANT }').rules[0].declarations[0]
    assert (declaration.property, declaration.value, declaration.important) == ('color', 'Red', True)


def test_unbalanced_braces_never_raise_and_record_errors():
    sheet = parse_css('a { color: red }\n}\n.b { color: blue;\n.c { top: 0')
    assert [rule.selector for rule in sheet.rules] == ['a', '.b', '.b .c']
    assert len(sheet.errors) == 3


def test_comments_kept_with_lines_for_waivers():
    sheet = parse_css('a { color: red }\n/* website: waive pure-black-white brand uses pure black */\nb{}')
    assert sheet.comments == [(2, 'website: waive pure-black-white brand uses pure black')]


def test_declaration_lines_and_first_line_offset():
    sheet = parse_css('\na {\n  color: red;\n  top: 0;\n}', first_line=10)
    assert [d.line for d in sheet.rules[0].declarations] == [12, 13]


def test_inline_style_declarations():
    declarations = parse_inline_style('color: #fff; background: url(data:x;y)', 7)
    assert [(d.property, d.value, d.line) for d in declarations] == [
        ('color', '#fff', 7), ('background', 'url(data:x;y)', 7)]


def close(colour, expected, tolerance=1 / 255):
    return colour is not None and all(abs(a - b) <= tolerance for a, b in zip(colour, expected))


@pytest.mark.parametrize('text, expected', [
    ('#f00', (1, 0, 0, 1)),
    ('#f008', (1, 0, 0, 0x88 / 255)),
    ('#00FF00', (0, 1, 0, 1)),
    ('#0000ff80', (0, 0, 1, 0x80 / 255)),
    ('rgb(255, 0, 0)', (1, 0, 0, 1)),
    ('rgba(0, 0, 255, 0.5)', (0, 0, 1, 0.5)),
    ('rgb(0 128 0 / 50%)', (0, 128 / 255, 0, 0.5)),
    ('rgb(100% 0% 0%)', (1, 0, 0, 1)),
    ('hsl(120, 100%, 50%)', (0, 1, 0, 1)),
    ('hsla(240 100% 50% / .25)', (0, 0, 1, 0.25)),
    ('oklch(100% 0 0)', (1, 1, 1, 1)),
    ('oklch(0 0 0)', (0, 0, 0, 1)),
    ('RebeccaPurple', (0x66 / 255, 0x33 / 255, 0x99 / 255, 1)),
    ('transparent', (0, 0, 0, 0)),
])
def test_colour_parse_table(text, expected):
    assert close(parse_colour(text), expected)


@pytest.mark.parametrize('text', ['var(--brand)', 'color-mix(in srgb, red, blue)', 'currentColor',
                                  'rgb(var(--r) 0 0)', '#12345', 'notacolour', 'rgb(from red r g b)'])
def test_unparseable_colours_are_none(text):
    assert parse_colour(text) is None


@pytest.mark.parametrize('text, expected_hex', [
    ('oklch(62.8% 0.2577 29.23)', 'ff0000'),
    ('oklch(45.2% 0.313 264.05)', '0000ff'),
    ('oklch(60.6% 0.25 292.717)', '8e51ff'),  # Tailwind v4 violet-500
])
def test_oklch_matches_reference_srgb(text, expected_hex):
    expected = tuple(int(expected_hex[index:index + 2], 16) / 255 for index in (0, 2, 4)) + (1,)
    assert close(parse_colour(text), expected, tolerance=1.5 / 255)


def test_oklch_purple_is_blue_led_violet():
    red, green, blue, _ = parse_colour('oklch(62% 0.2 290)')
    assert blue > red > green


def test_find_colours_in_gradient_and_shadow_skips_var_and_words():
    found = find_colours('linear-gradient(to right, #7c3aed 0%, rgb(59 130 246 / .8)), '
                         '0 1px 2px var(--shadow, black), white')
    assert [text for text, _ in found] == ['#7c3aed', 'rgb(59 130 246 / .8)', 'white']
