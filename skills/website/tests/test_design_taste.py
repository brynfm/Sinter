"""website_design taste checks: each fires on a planted page, stays quiet on a fixed one; waivers; two whole pages."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'skill'))
import website_colour  # noqa: E402
import website_core  # noqa: E402
import website_design  # noqa: E402,F401  (registers the checks)

PAGE = ('<!doctype html>\n<html lang="en">\n<head><meta name="viewport" content="width=device-width, initial-scale=1">'
        '<link rel="stylesheet" href="site.css"><title>Planted</title></head>\n<body>\n{body}\n</body></html>\n')
TOKENS = ':root { --ink: #223344; --paper: #f4f1ea; }\n'
FONT_TOKEN = ':root { --font-body: Lora, serif; }\n'
LONG_REASON = 'house style of this brand, see its design doc'


def run_page(folder: Path, body: str = '', css: str = '', name: str = 'index.html', **options):
    (folder / 'site.css').write_text(css, encoding='utf-8')
    (folder / name).write_text(PAGE.format(body=body), encoding='utf-8')
    return website_core.run_design(website_core.DesignOptions([str(folder)], **options))


def ids(result) -> set:
    return {finding.id for finding in result.open_findings()}


def words(count: int) -> str:
    return ' '.join(['word'] * count)


@pytest.mark.parametrize('lightness, chroma, hue, rgb', [
    (1.0, 0.0, 0.0, (1, 1, 1)),
    (0.62796, 0.25768, 29.23, (1, 0, 0)),
    (0.86644, 0.29483, 142.50, (0, 1, 0)),
    (0.45201, 0.31321, 264.05, (0, 0, 1)),
])
def test_srgb_to_oklch_matches_reference_values(lightness, chroma, hue, rgb):
    got = website_colour.srgb_to_oklch(*rgb)
    assert got[0] == pytest.approx(lightness, abs=0.001)
    assert got[1] == pytest.approx(chroma, abs=0.001)
    if chroma > 0:
        assert got[2] == pytest.approx(hue, abs=0.1)


def test_srgb_to_oklch_needs_no_math_cbrt(monkeypatch):
    """math.cbrt is Python 3.11+; Sinter's floor is 3.10 (j48 Linux CI)."""
    monkeypatch.delattr(website_colour.math, 'cbrt', raising=False)
    lightness, chroma, _ = website_colour.srgb_to_oklch(0, 0, 1)
    assert lightness == pytest.approx(0.45201, abs=0.001) and chroma == pytest.approx(0.31321, abs=0.001)


def test_srgb_to_oklch_tailwind_violet_500():
    lightness, chroma, hue = website_colour.srgb_to_oklch(0x8b / 255, 0x5c / 255, 0xf6 / 255)
    assert (round(lightness, 2), round(chroma, 2), round(hue)) == (0.61, 0.23, 294) or abs(hue - 293) < 2


FAILING = [
    ('layout-animation', {'css': '.panel { transition: height .3s ease; }'}),
    ('layout-animation', {'css': '@keyframes grow { to { width: 100%; } }'}),
    ('focus-ring-fade', {'css': 'a:focus-visible { transition: box-shadow .2s; box-shadow: 0 0 0 2px #36c; }'}),
    ('body-overflow-hidden', {'css': 'body { overflow-x: hidden; }'}),
    ('body-overflow-hidden', {'css': 'html, body { overflow: hidden; }'}),
    ('caps-line-height', {'css': 'h2 { text-transform: uppercase; line-height: .9; }'}),
    ('caps-line-height', {'css': '.big { text-transform: uppercase; font-size: 3rem; line-height: 90%; }'}),
    ('colour-literal', {'css': TOKENS + '.card { color: #123456; }'}),
    ('colour-literal', {'css': TOKENS + FONT_TOKEN + 'p { font-family: Georgia, serif; }'}),
    ('colour-literal', {'css': TOKENS + '.a { box-shadow: 0 1px 2px rgba(0, 0, 0, .4), 0 0 4px rgba(200, 30, 30, .4); }'}),
    ('colour-literal', {'css': TOKENS, 'body': '<p style="color: rgb(10, 20, 30)">x</p>'}),
    ('pure-black-white', {'css': 'p { color: #000; }'}),
    ('pure-black-white', {'css': '.a { background: white; }'}),
    ('pure-black-white', {'css': '.a { border: 1px solid rgb(255 255 255); }'}),
    ('ai-gradient', {'css': '.h { background: linear-gradient(135deg, #8b5cf6, #3b82f6); }'}),
    ('ai-gradient', {'css': '.h { background: linear-gradient(90deg, #a855f7, #ec4899); }'}),
    ('ai-gradient', {'css': ':root { --paper: #0b1020; }\n.h { background: linear-gradient(#06b6d4, #22d3ee); }'}),
    ('ai-gradient', {'body': '<div class="bg-gradient-to-r from-purple-500 to-blue-500">x</div>'}),
    ('gradient-text', {'css': '.t { background: linear-gradient(red, blue); -webkit-background-clip: text;'
                              ' color: transparent; }'}),
    ('gradient-text', {'css': '.t { background-clip: text; -webkit-text-fill-color: transparent; }'}),
    ('card-in-card', {'body': '<div class="card"><div class="card inner">x</div></div>'}),
    ('display-font', {'css': 'h1 { font-family: Inter, sans-serif; }'}),
    ('display-font', {'css': ':root { --font-display: "Helvetica Neue", Arial; }'}),
    ('font-count', {'css': 'a { font-family: Aa; } b { font-family: Bb; } i { font-family: Cc; } '
                           'u { font-family: Dd, serif; }'}),
    ('stock-palette', {'css': '.a { background: #6366f1; }'}),
    ('stock-palette', {'css': '.a { color: rgb(15 23 42); }'}),
    ('stock-palette', {'css': ':root { --accent: hsl(217.2 91.2% 59.8%); }'}),
    ('copy-buzzwords', {'body': '<p>Our seamless, robust platform</p>'}),
    ('copy-buzzwords', {'body': '<p>It will empower teams and streamline work.</p>'}),
    ('copy-dashes', {'body': '<p>Fast — and small</p>'}),
    ('copy-dashes', {'body': '<p>Fast &ndash; and small</p>'}),
    ('copy-cadence', {'body': '<p>Not a tool. A teammate.</p><p>No setup. Just play.</p>'
                              '<p>Not slow. Instant.</p>'}),
    ('template-punctuation', {'body': '<p>Fast · Small · Free · Open</p>'}),
    ('template-punctuation', {'body': '<a href="/x">Get started →</a>'}),
    ('fake-chrome', {'body': '<div class="browser-bar"><span class="window-dots"></span></div>'}),
    ('fake-chrome', {'css': '.traffic-light { color: red; }'}),
    ('emoji-icon', {'body': '<h3>\U0001F680 Fast</h3>'}),
    ('emoji-icon', {'body': '<ul><li>⚡ Quick</li></ul>'}),
    ('emoji-icon', {'body': '<div class="feature-icon">\U0001F512</div>'}),
    ('emoji-icon', {'body': '<button><span aria-hidden="true">✨</span> Go</button>'}),
    ('word-budget', {'body': f'<h1>{words(8)}</h1>'}),
    ('word-budget', {'body': f'<section class="hero"><h1>Hi</h1><p>{words(13)}</p></section>'}),
    ('word-budget', {'body': f'<p>{words(460)}</p>'}),
    ('display-font', {'css': '.feature-title { font-family: Roboto, sans-serif; }'}),
    ('display-font', {'css': '.card .section-heading { font-family: Inter; }'}),
    ('colour-literal', {'css': ':root { --color-brand-500: #345; }\n.a { color: #123456; }'}),  # not Tailwind's own name
    ('copy-dashes', {'body': '<p>Open from 9am — until late</p>'}),
    ('copy-dashes', {'body': '<p>Fast – and small</p>'}),
    ('emoji-icon', {'body': '<h3>🚀 Fast</h3><p>♥ liked</p>'}),
    ('fake-chrome', {'body': '<div class="mac-controls"></div>'}),
]

PASSING = [
    ('layout-animation', {'css': '.panel { transition: transform .3s, opacity .3s; }'}),
    ('focus-ring-fade', {'css': 'a { transition: box-shadow .2s; } a:focus-visible { box-shadow: 0 0 0 2px #36c; }'}),
    ('body-overflow-hidden', {'css': 'body.menu-open { overflow: hidden; } .x { overflow: hidden; }'}),
    ('caps-line-height', {'css': 'h2 { text-transform: uppercase; line-height: 1.1; }'}),
    ('caps-line-height', {'css': 'p { text-transform: uppercase; line-height: .9; font-size: 1rem; }'}),
    ('colour-literal', {'css': '.card { color: #123456; font-family: Georgia; }'}),  # no project tokens
    ('colour-literal', {'css': ':root { --color-red-500: #f00; }\n.a { color: #123456; }'}),  # palette name only
    ('colour-literal', {'css': TOKENS + 'p { color: var(--ink); font-family: system-ui, sans-serif; }'
                               '\n.a { background: #fff0; } .b { color: transparent; }'}),
    ('pure-black-white', {'css': ':root { --black: #000; }\np { color: #111; background: #fefefe; }'}),
    ('pure-black-white', {'css': 'p { color: rgba(0, 0, 0, .5); }'}),
    ('ai-gradient', {'css': '.h { background: linear-gradient(#8b5cf6, #a855f7); }'}),
    ('ai-gradient', {'css': '.h { background: linear-gradient(#06b6d4, #22d3ee); }'}),  # cyan on light paper
    ('ai-gradient', {'css': '.h { background: repeating-linear-gradient(#8b5cf6, #3b82f6 5px); }'}),
    ('ai-gradient', {'css': '.h { background: linear-gradient(#8b5cf60a, #3b82f6); }'}),
    ('ai-gradient', {'body': '<div class="from-purple-500 to-violet-600">x</div>'}),
    ('gradient-text', {'css': '.t { background: linear-gradient(red, blue); }'}),
    ('card-in-card', {'body': '<div class="card-grid"><div class="card">x</div><div class="card">y</div></div>'}),
    ('display-font', {'css': 'h1 { font-family: "Fraunces", serif; } p { font-family: Inter, sans-serif; }'}),
    ('font-count', {'css': 'a { font-family: Aa; } b { font-family: Bb; } i { font-family: Cc; } '
                           'u { font-family: "Font Awesome 6 Free"; } s { font-family: "Material Icons"; }'
                           '@font-face { font-family: Zz; src: url(z.woff2); }'}),
    ('stock-palette', {'css': ':root { --color-indigo-500: #6366f1; }\n.a { color: #6467f1; background: #123; }'
                              .replace('#6467f1', '#7f80ff')}),
    ('copy-buzzwords', {'body': '<p>Unlock the door and unleash the dragon.</p>'}),
    ('copy-dashes', {'body': '<p>Open 2019–2021 only, and a plain-hyphen.</p>'}),
    ('copy-cadence', {'body': '<p>Not a tool. A teammate.</p><p>No setup. Just play.</p>'}),  # twice only
    ('template-punctuation', {'body': '<p>Fast · Small</p>'}),
    ('template-punctuation', {'body': '<div class="ticker"><p>A · B · C</p></div>'}),
    ('template-punctuation', {'body': '<a href="/x">Get started</a><p>Hit → to go</p>'}),
    ('fake-chrome', {'body': '<div class="toolbar window-title"></div>'}),
    ('emoji-icon', {'body': '<h3>Fast © ™ → ✓ ★</h3><p>\U0001F680 in a paragraph</p>'}),
    ('word-budget', {'body': f'<h1>{words(7)}</h1><section class="hero"><p>{words(12)}</p></section>'}),
    ('word-budget', {'body': f'<p>{words(460)}</p>', 'name': 'about.html'}),  # not the landing page
    ('word-budget', {'body': f'<h1>{words(9)}</h1>', 'name': 'about.html'}),
    ('word-budget', {'body': f'<section class="hero"><p>{words(20)}</p></section>', 'name': 'about.html'}),
    ('word-budget', {'body': f'<nav>{words(300)}</nav><p>Hi</p><aside>{words(100)}</aside><footer>{words(100)}</footer>'}),
    # dark-mode token blocks do not make a light site dark paper
    ('ai-gradient', {'css': ':root { --paper: #f4f1ea; }\n@media (prefers-color-scheme: dark) { :root { --paper: #0b1020; } }'
                            '\n.dark { --bg: #000; }\n[data-theme=dark] { --background: #111; }'
                            '\n.h { background: linear-gradient(#06b6d4, #22d3ee); }'}),
    ('colour-literal', {'css': TOKENS + 'p { font-family: Georgia, serif; }'}),  # no --font-* token
    ('colour-literal', {'css': TOKENS + FONT_TOKEN + '.i { font-family: "Material Symbols Outlined"; }'
                                                      ' code { font-family: "Fira Code", monospace; }'
                                                      ' pre { font-family: Menlo; } .x { font-family: Menlo, monospace; }'}),
    ('colour-literal', {'css': TOKENS + '.a { box-shadow: 0 1px 2px rgba(0, 0, 0, .2); text-shadow: 0 0 2px rgb(0 0 0 / 30%); '
                               'filter: drop-shadow(0 1px 1px rgba(10, 10, 10, .3)); }'}),
    ('copy-dashes', {'body': '<table><tr><td>—</td><td>–</td></tr></table><select><option>Pick — one</option></select>'}),
    ('copy-dashes', {'body': '<blockquote><p>Be bold.</p><footer>— Ada Lovelace</footer></blockquote>'
                             '<figure><figcaption>— Photo: Sam</figcaption></figure>'}),
    ('copy-dashes', {'body': '<p>Costs $5–$10, open 9am – 5pm, grade A–Z, Mon–Fri, Jan – Mar.</p>'}),
    ('template-punctuation', {'body': '<p>Fast · Small · Free</p>'}),  # two separators
    ('template-punctuation', {'body': '<footer><p>A · B · C · D</p></footer>'}),
    ('template-punctuation', {'body': '<p class="post-meta">A · B · C · D</p>'}),
    ('template-punctuation', {'body': '<div class="byline"><span>A</span> · B · C · D</div>'}),
    ('template-punctuation', {'body': '<p><time datetime="2026-01-01">1 Jan</time> · A · B · C</p>'}),
    ('template-punctuation', {'body': '<nav class="breadcrumb"><a href="/a">Home »</a><a href="/b">Shop ›</a></nav>'}),
    ('template-punctuation', {'body': '<div aria-label="Breadcrumbs"><a href="/a">Home ›</a></div>'}),
    ('template-punctuation', {'body': '<div class="pagination"><a href="/2">More →</a></div>'
                                      '<a rel="next" href="/3">Older »</a><nav><a href="/x">Menu ›</a></nav>'}),
    ('font-count', {'css': ':root { --font-bold: bold; --font-body: normal; --font-x: inherit; --font-y: italic; }'
                           ' a { font-family: Aa; } b { font-family: Bb; } i { font-family: Cc; }'}),
    ('font-count', {'css': 'a { font-family: Aa; } b { font-family: Bb; } i { font-family: Cc; } '
                           'code { font-family: "Fira Code", Menlo, monospace; }'}),
    ('display-font', {'css': '.hero p { font-family: Inter, sans-serif; } .hero-sub { font-family: Roboto; }'}),
    ('fake-chrome', {'body': '<div class="title-bar"></div>', 'css': '.title-bar { color: red; }'}),
    ('copy-buzzwords', {'body': '<blockquote>Seamless and robust, they said.</blockquote>'
                                '<p>He called it <q>seamless</q> once.</p>'}),
    ('emoji-icon', {'body': '<h3>Hearts ♥ ♠ ♣ ♦</h3><li>♥ liked</li>'}),
]


@pytest.mark.parametrize('check_id, case', FAILING)
def test_taste_check_fires_on_planted_page(tmp_path, check_id, case):
    assert check_id in ids(run_page(tmp_path, **case))


@pytest.mark.parametrize('check_id, case', PASSING)
def test_taste_check_quiet_on_fixed_page(tmp_path, check_id, case):
    assert check_id not in ids(run_page(tmp_path, **case))


def test_word_budget_landing_flag_and_component_scope(tmp_path):
    body = f'<p>{words(460)}</p>'
    assert 'word-budget' in ids(run_page(tmp_path, body=body, name='about.html', landing=str(tmp_path / 'about.html')))
    assert 'word-budget' not in ids(run_page(tmp_path, body=f'<h1>{words(9)}</h1>', scope='component'))


def test_sr_only_words_do_not_count_toward_budget(tmp_path):
    body = f'<p class="sr-only">{words(460)}</p><p>Short.</p>'
    assert 'word-budget' not in ids(run_page(tmp_path, body=body))


def test_taste_ids_are_registered_as_taste():
    kinds = website_core.known_kinds()
    for check_id in [case[0] for case in FAILING]:
        assert kinds[check_id] == 'taste'


def test_waive_comment_turns_taste_fail_into_waived(tmp_path):
    body = f'<!-- website: waive copy-dashes {LONG_REASON} --><p>Fast — and small</p>'
    result = run_page(tmp_path, body=body)
    assert 'copy-dashes' not in ids(result)
    assert [finding.status for finding in result.findings if finding.id == 'copy-dashes'] == ['waived']
    assert result.exit_code() == 0
    assert run_page(tmp_path, body='<p>Fast — and small</p>').exit_code() == 1


GENERATED_CSS = (
    ':root { --font-display: Inter, sans-serif; }\n'
    '.hero { background: linear-gradient(135deg, #8b5cf6, #3b82f6); }\n'
    '.hero h1 { background: linear-gradient(#8b5cf6, #3b82f6); -webkit-background-clip: text; color: transparent; }\n'
    '.hero h1 { font-family: Inter, sans-serif; }\n')
GENERATED_BODY = (
    '<section class="hero"><h1>Unlock seamless, cutting-edge workflows</h1>'
    '<p>Fast — and built for you.</p></section>'
    '<ul class="features"><li>\U0001F680 Launch faster</li><li>\U0001F512 Stay safe</li></ul>'
    '<p>Trusted by 10,000+ teams</p>')

CLEAN_CSS = (
    ':root { --ink: #223344; --paper: #f4f1ea; --accent: #b4532a; --font-display: "Fraunces", serif; }\n'
    'body { color: var(--ink); background: var(--paper); font-family: system-ui, sans-serif; }\n'
    'h1 { font-family: var(--font-display); }\n'
    'a:focus-visible { outline: 2px solid var(--accent); }\n'
    '.panel { transition: transform .2s, opacity .2s; }\n'
    '@media (prefers-reduced-motion: reduce) { .panel { transition: none; } }\n')
CLEAN_BODY = (
    '<header><h1>Handmade ceramics, shipped from Lisbon</h1></header>'
    '<main><section class="hero"><p>Small batches, fired twice, glazed by hand.</p></section>'
    '<section><h2>The studio</h2><p>We make mugs and bowls. Orders ship on Fridays.</p></section></main>')


def test_generated_looking_page_trips_at_least_six_taste_ids(tmp_path):
    result = run_page(tmp_path, body=GENERATED_BODY, css=GENERATED_CSS)
    taste = {finding.id for finding in result.open_findings() if finding.kind == 'taste'}
    assert len(taste) >= 6, taste
    assert {'ai-gradient', 'display-font', 'copy-buzzwords', 'copy-dashes', 'emoji-icon', 'gradient-text'} <= taste


def test_clean_page_has_no_taste_fail(tmp_path):
    result = run_page(tmp_path, body=CLEAN_BODY, css=CLEAN_CSS)
    taste = [finding for finding in result.open_findings() if finding.kind == 'taste']
    assert taste == [], taste


# j37 final review fixes ------------------------------------------------------------------------

J37_FAILING = [
    ('ai-gradient', {'css': '.h { background: linear-gradient(#4f46e5, #ec4899); }'}),  # indigo to pink
    ('ai-gradient', {'css': '.h { background: linear-gradient(#4f46e5, #60a5fa); }'}),  # indigo to blue, 22 degrees
    ('ai-gradient', {'css': '.h { background: linear-gradient(#6366f1, #3b82f6); }'}),  # indigo-500 to blue-500, 17 degrees
    ('pure-black-white', {'css': '@media screen, print { body { color: #000; } }'}),  # not print only
]

J37_PASSING = [
    ('ai-gradient', {'css': '.band { background: linear-gradient(180deg, #1e3a8a, #2563eb); }\n'
                            '.deep { background: linear-gradient(#172554, #1d4ed8); }'}),  # one blue hue
    ('pure-black-white', {'css': '@media print { body { color: #000; background: #fff; } }'}),
    ('pure-black-white', {'css': '@media only print { @supports (display: grid) { p { color: black; } } }'}),
    ('colour-literal', {'css': TOKENS + '@media print { .a { color: #123456; } }'}),
]


@pytest.mark.parametrize('check_id, case', J37_FAILING)
def test_j37_taste_check_fires_on_planted_page(tmp_path, check_id, case):
    assert check_id in ids(run_page(tmp_path, **case))


@pytest.mark.parametrize('check_id, case', J37_PASSING)
def test_j37_taste_check_quiet_on_fixed_page(tmp_path, check_id, case):
    assert check_id not in ids(run_page(tmp_path, **case))


def test_print_stylesheet_link_skips_the_colour_checks(tmp_path):
    (tmp_path / 'print.css').write_text('body { color: black; background: white; }\n.a { color: #123456; }',
                                        encoding='utf-8')
    body = '<link rel="stylesheet" media="print" href="print.css">'
    result = run_page(tmp_path, body=body, css=TOKENS)
    assert not ids(result) & {'pure-black-white', 'colour-literal'}
    screen = run_page(tmp_path, body=body.replace('media="print"', 'media="screen"'), css=TOKENS)
    assert {'pure-black-white', 'colour-literal'} <= ids(screen)


def test_pure_black_is_one_finding_not_also_a_colour_literal(tmp_path):
    result = run_page(tmp_path, css=TOKENS + 'p { color: #000; }')
    assert [finding.id for finding in result.open_findings()] == ['pure-black-white']
