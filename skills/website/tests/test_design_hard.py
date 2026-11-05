"""website_design hard and warn checks: each fires on a planted page and stays quiet on a fixed one."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'skill'))
import website_core  # noqa: E402
import website_design  # noqa: E402,F401  (registers the checks)

PAGE = ('<!doctype html>\n<html{lang}>\n<head><meta name="viewport" content="{viewport}">'
        '<link rel="stylesheet" href="site.css"><title>{title}</title></head>\n<body>\n{body}\n</body></html>\n')


def run_page(folder: Path, body: str = '', css: str = '', lang: str = ' lang="en"',
             viewport: str = 'width=device-width, initial-scale=1', title: str = 'Planted') -> website_core.Result:
    (folder / 'site.css').write_text(css, encoding='utf-8')
    (folder / 'index.html').write_text(PAGE.format(lang=lang, viewport=viewport, title=title, body=body),
                                       encoding='utf-8')
    return website_core.run_design(website_core.DesignOptions([str(folder)]))


def hits(result: website_core.Result, check_id: str) -> list[website_core.Finding]:
    return [finding for finding in result.open_findings() if finding.id == check_id]


FAILING = [
    ('transition-all', {'css': '.btn { transition: all .2s ease; }'}),
    ('transition-all', {'body': '<p style="transition: opacity .2s, all 1s">x</p>'}),
    ('reduced-motion', {'css': '@keyframes spin { to { transform: rotate(1turn); } }'}),
    ('reduced-motion', {'css': '.card { transition: transform .3s; }'}),
    ('focus-removed', {'css': 'a:focus { outline: none; }'}),
    ('focus-removed', {'css': 'button { outline: 0; }'}),
    ('focus-default', {'body': '<button>Buy</button>'}),
    ('wide-100vw', {'css': '.band { width: 100vw; }'}),
    ('svg-label', {'body': '<svg viewBox="0 0 1 1"><path d="M0 0"/></svg>'}),
    ('svg-label', {'body': '<canvas width="9"></canvas>'}),
    ('hidden-until-js', {'css': '.reveal { opacity: 0; transform: translateY(1rem); }'}),
    ('hidden-until-js', {'css': '[data-aos] { visibility: hidden; }'}),
    ('hero-vh', {'css': '.hero { min-height: 100vh; }'}),
    ('hero-vh', {'css': '.hero { height: 100svh; height: calc(100vh - 4rem); }'}),
    ('autoplay-muted', {'body': '<video autoplay loop src="a.mp4"></video>'}),
    ('placeholder-names', {'body': '<p>Quote by John Doe, founder</p>'}),
    ('placeholder-names', {'body': '<p>Lorem ipsum dolor sit amet</p>'}),
    ('placeholder-names', {'body': '<p>Made by Acme</p>'}),
    ('leftover-text', {'body': '<p>Hello {{ name }}</p>'}),
    ('leftover-text', {'body': '<p>Price: undefined</p>'}),
    ('leftover-text', {'body': '<p>TODO: real copy</p>'}),
    ('leftover-text', {'body': '<img src="https://placehold.co/600x400" alt="x">'}),
    ('control-name', {'body': '<input type="email" name="email">'}),
    ('control-name', {'body': '<button><svg aria-hidden="true"></svg></button>'}),
    ('control-name', {'body': '<a href="/cart"></a>'}),
    ('zoom-blocked', {'viewport': 'width=device-width, user-scalable=no'}),
    ('zoom-blocked', {'viewport': 'width=device-width, maximum-scale=1'}),
    ('img-alt', {'body': '<img src="cat.png">'}),
    ('lang', {'lang': ''}),
    ('invented-metric', {'body': '<p>Ship 10x faster than before</p>'}),
    ('invented-metric', {'body': '<p>Loved by 12,000+ players</p>'}),
    ('fake-send', {'body': '<form><input aria-label="Email"><button type="submit">Join</button></form>'
                           '<script>form.onsubmit = e => { e.preventDefault(); box.textContent = '
                           '"Thanks for subscribing!"; };</script>'}),
    # T1b review fixes
    ('reduced-motion', {'css': '/* prefers-reduced-motion: later */\n@keyframes spin { to { opacity: 1; } }'}),
    ('focus-removed', {'css': 'a:focus { outline: none; }\na:focus { outline-offset: 2px; }'}),
    ('focus-removed', {'css': 'a:focus { outline: none; }\nform:focus-within { box-shadow: 0 0 0 2px #36c; }'}),
    ('focus-removed', {'css': ':focus:not(:focus-visible), button { outline: none; }'}),
    ('leftover-text', {'body': '<p>Total $NaN</p>'}),
    ('leftover-text', {'body': '<p>Score: NaN</p>'}),
    ('leftover-text', {'body': '<p><span>undefined</span> items</p>'}),
    ('leftover-tbd', {'body': '<p>Release date: TBD</p>'}),
    ('svg-label', {'body': '<svg><defs></defs><path d="M0 0"/></svg>'}),
]

PASSING = [
    # T1b review fixes
    ('reduced-motion', {'css': '@media (prefers-reduced-motion: no-preference) {\n'
                               '  @keyframes spin { to { opacity: 1; } }\n}'}),
    ('focus-removed', {'css': ':focus:not(:focus-visible) { outline: none; }'}),
    ('leftover-text', {'body': '<p>Reading an uninitialised value is undefined behaviour.</p>'
                               '<p>Division gives NaN in IEEE 754.</p><p>Release date: TBD.</p>'}),
    ('control-name', {'body': '<a href="/api"><code>parse()</code></a><button><kbd>Esc</kbd></button>'}),
    ('svg-label', {'body': '<svg style="display: none"><symbol id="i"><path d="M0 0"/></symbol></svg>'}),
    ('svg-label', {'body': '<svg><defs><symbol id="j"><path d="M0 0"/></symbol></defs></svg>'}),
    ('img-alt', {'body': '<noscript><img height="1" width="1" src="https://px.example.com/tr"></noscript>'}),
    ('hidden-until-js', {'css': '.js-enabled .reveal { opacity: 0; }'}),
    ('hidden-until-js', {'css': '@media (scripting: enabled) { .fade-up { opacity: 0; } }'}),
    ('transition-all', {'css': '.btn { transition: color .2s, background-color .2s; }'}),
    ('reduced-motion', {'css': '@keyframes spin { to { transform: rotate(1turn); } }\n'
                               '@media (prefers-reduced-motion: reduce) { * { animation: none; } }'}),
    ('focus-removed', {'css': 'a:focus { outline: none; }\na:focus-visible { outline: 2px solid; }'}),
    ('focus-removed', {'css': 'button:focus { outline: none; box-shadow: 0 0 0 3px #36c; }'}),
    ('focus-default', {'body': '<button>Buy</button>', 'css': 'button:focus-visible { outline: 2px solid; }'}),
    ('wide-100vw', {'css': '.band { width: 100%; }'}),
    ('svg-label', {'body': '<svg aria-hidden="true"></svg>'}),
    ('svg-label', {'body': '<svg role="img"><title>Logo</title></svg>'}),
    ('svg-label', {'body': '<a href="/" aria-label="Home"><svg></svg></a>'}),
    ('svg-label', {'body': '<canvas>A chart of sales by month</canvas>'}),
    ('hidden-until-js', {'css': '.js .reveal { opacity: 0; }'}),
    ('hidden-until-js', {'css': '.fade-in { opacity: 0; animation: fadeIn 1s forwards; }\n'
                                '@keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }'}),
    ('hidden-until-js', {'css': '.fade-enter-from, .fade-leave-to { opacity: 0; }'}),
    ('hidden-until-js', {'css': '.reveal:not(.show) { opacity: 0; }'}),
    ('hidden-until-js', {'css': '.modal-fade { opacity: 0; }\n.text-center { opacity: 0; }'}),
    ('hidden-until-js', {'css': '@starting-style { .reveal { opacity: 0; } }'}),
    ('hero-vh', {'css': '.hero { min-height: 100vh; min-height: 100svh; }'}),
    ('hero-vh', {'css': '.hero { min-height: 100vh; }\n'
                        '@supports (height: 100dvh) { .hero { min-height: 100dvh; } }'}),
    ('autoplay-muted', {'body': '<video autoplay muted loop playsinline src="a.mp4"></video>'}),
    ('placeholder-names', {'body': '<p>Built by Ana and Ben</p><code>john doe</code>'}),
    ('placeholder-names', {'body': '<p>Made by Acme</p>', 'title': 'Acme Rockets'}),
    ('placeholder-names', {'body': '<p>Acme</p><p>Acme tools</p><p>Acme forever</p>'}),
    ('leftover-text', {'body': '<p>Keep your todo list short</p><img src="cat.png" alt="">'}),
    ('control-name', {'body': '<label for="mail">Email</label><input id="mail" type="email">'}),
    ('control-name', {'body': '<label>Name <input name="n"></label><input type="hidden" name="t">'}),
    ('control-name', {'body': '<button aria-label="Close"><svg aria-hidden="true"></svg></button>'
                              '<a href="/"><img src="logo.png" alt="Home"></a><a id="top"></a>'}),
    ('zoom-blocked', {}),
    ('img-alt', {'body': '<img src="rule.png" alt="">'}),
    ('lang', {}),
    ('invented-metric', {'body': '<p>Ship faster with fewer steps</p>'}),
    ('fake-send', {'body': '<form><input aria-label="Email"><button type="submit">Join</button></form>'
                           '<script>form.onsubmit = async e => { e.preventDefault(); await fetch("/join");'
                           ' box.textContent = "Thanks for subscribing!"; };</script>'}),
]


def _case_id(case):
    check_id, parts = case
    return f'{check_id}-{"-".join(sorted(parts)) or "default"}'


@pytest.mark.parametrize('check_id, parts', FAILING, ids=[_case_id(case) for case in FAILING])
def test_planted_page_fails(tmp_path, check_id, parts):
    found = hits(run_page(tmp_path, **parts), check_id)
    assert found, f'{check_id} did not fire'
    expected_severity = 'WARN' if check_id in ('focus-default', 'wide-100vw', 'invented-metric', 'fake-send',
                                                    'leftover-tbd') \
        else 'FAIL'
    assert all(finding.severity == expected_severity and finding.line >= 1 for finding in found)


@pytest.mark.parametrize('check_id, parts', PASSING, ids=[_case_id(case) for case in PASSING])
def test_fixed_page_passes(tmp_path, check_id, parts):
    assert hits(run_page(tmp_path, **parts), check_id) == []


def test_css_finding_names_file_line_selector_and_declaration(tmp_path):
    finding = hits(run_page(tmp_path, css='\n\n.btn {\n  transition: all .2s;\n}'), 'transition-all')[0]
    assert (finding.file, finding.line) == ('site.css', 4)
    assert '.btn { transition: all .2s }' in finding.evidence


def test_html_finding_names_start_tag_line(tmp_path):
    finding = hits(run_page(tmp_path, body='<p>x</p>\n<img src="cat.png">'), 'img-alt')[0]
    assert (finding.file, finding.line) == ('index.html', 6)


def test_style_block_finding_carries_html_line(tmp_path):
    body = '<style>\n.btn { transition: all 1s; }\n</style>'
    finding = hits(run_page(tmp_path, body=body), 'transition-all')[0]
    assert (finding.file, finding.line) == ('index.html', 6)


def test_reduced_motion_query_in_link_media_counts(tmp_path):
    body = '<link rel="stylesheet" href="motion.css" media="(prefers-reduced-motion: no-preference)">'
    (tmp_path / 'motion.css').write_text('@keyframes spin { to { opacity: 1; } }', encoding='utf-8')
    assert hits(run_page(tmp_path, body=body), 'reduced-motion') == []


def test_nested_svg_reports_only_the_outer(tmp_path):
    found = hits(run_page(tmp_path, body='<svg><svg></svg></svg>'), 'svg-label')
    assert len(found) == 1


def test_focus_default_quiet_when_focus_removed_reports(tmp_path):
    result = run_page(tmp_path, body='<button>Buy</button>', css='button { outline: none; }')
    assert hits(result, 'focus-removed') and not hits(result, 'focus-default')


def test_component_css_runs_css_checks_only(tmp_path):
    (tmp_path / 'button.css').write_text('.btn { transition: all 1s; width: 100vw; }', encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path / 'button.css')]))
    assert {finding.id for finding in result.open_findings()} == {'transition-all', 'wide-100vw'}


def test_text_blocks_join_inline_pieces_and_skip_masked():
    from website_html import parse_html
    document = parse_html('<div>Jo<b>hn</b> Doe<p>Next</p>tail<code>x</code></div>')
    texts = [text for _, text in website_design.text_blocks(document)]
    assert texts == ['John Doe tail', 'Next']


def _shared_css_site(folder: Path, css: str, pages: int = 3) -> None:
    (folder / 'site.css').write_text(css, encoding='utf-8')
    for index in range(pages):
        (folder / f'p{index}.html').write_text(PAGE.format(
            lang=' lang="en"', viewport='width=device-width', title='T', body='<button>Buy</button>'),
            encoding='utf-8')


def test_css_work_runs_once_per_stylesheet_set(tmp_path, monkeypatch):
    _shared_css_site(tmp_path, 'a:focus { outline: none; }\n.hero { min-height: 100vh; }')
    calls = {'focus': 0, 'hero': 0}
    scan = website_design._scan_focus_removals

    def counted_scan(page):
        calls['focus'] += 1
        return scan(page)
    monkeypatch.setattr(website_design, '_scan_focus_removals', counted_scan)
    info = website_core._REGISTRY[('design', 'hero-vh')]
    hero = info.function

    def counted_hero(page):
        calls['hero'] += 1
        return hero(page)
    monkeypatch.setattr(info, 'function', counted_hero)
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    assert calls == {'focus': 1, 'hero': 1}
    assert hits(result, 'focus-removed') and hits(result, 'hero-vh')


def test_focus_default_reports_once_per_stylesheet_set(tmp_path):
    _shared_css_site(tmp_path, '.x { color: red; }')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    assert [finding.file for finding in hits(result, 'focus-default')] == ['p0.html']


# j37 final review fixes ------------------------------------------------------------------------

J37_FAILING = [
    ('hidden-until-js', {'css': '.slide { opacity: 0; }\n.slide-current { opacity: 1; }'}),  # no state class
    ('svg-label', {'body': '<button><svg viewBox="0 0 1 1"><path d="M0 0"/></svg></button>'}),
    ('control-name', {'body': '<div style="display: block"><input name="website"></div>'}),
]

J37_PASSING = [
    ('hidden-until-js', {'css': '.slide { opacity: 0; }\n.slide.is-current { opacity: 1; }'}),
    ('hidden-until-js', {'css': '.slide { visibility: hidden; }\n.slide[aria-current] { visibility: visible; }'}),
    ('hidden-until-js', {'css': '.slide { opacity: 0; }\n.slide.selected, .x { opacity: .9; }'}),
    ('hidden-until-js', {'css': '.slide { opacity: 0; }\n.slide[aria-expanded="true"] { opacity: 1; }'}),
    ('hidden-until-js', {'css': '.slide:not(.current) { opacity: 0; }\n.tab:not(.is-selected) { visibility: hidden; }'}),
    ('svg-label', {'body': '<a href="/cart"><svg viewBox="0 0 1 1"><path d="M0 0"/></svg> Cart</a>'
                           '<button><span><svg><path d="M0 0"/></svg></span>Menu</button>'}),
    ('control-name', {'body': '<input name="website" style="display:none">'
                              '<div style="visibility: hidden"><input name="company"></div>'}),
]


@pytest.mark.parametrize('check_id, parts', J37_FAILING, ids=[_case_id(case) for case in J37_FAILING])
def test_j37_planted_page_fails(tmp_path, check_id, parts):
    assert hits(run_page(tmp_path, **parts), check_id), f'{check_id} did not fire'


@pytest.mark.parametrize('check_id, parts', J37_PASSING, ids=[_case_id(case) for case in J37_PASSING])
def test_j37_fixed_page_passes(tmp_path, check_id, parts):
    assert hits(run_page(tmp_path, **parts), check_id) == []
