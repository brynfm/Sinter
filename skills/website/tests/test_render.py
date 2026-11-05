"""website_render: planted pages served through the real code path (local server, one browser for the module)."""
import argparse
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).parents[1] / 'skill'
sys.path.insert(0, str(SKILL))
import website_core  # noqa: E402
import website_render  # noqa: E402

LOREM = 'lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor'


def words(count: int) -> str:
    return ' '.join(f'w{number}' for number in range(count))


def page(body: str, head: str = '', wrap: bool = True) -> str:
    """wrap: a centred 700px column, so the 1920 wide-text gutter rule passes unless a test wants it to fail."""
    inner = f'<main style="max-width:700px;margin:0 auto">\n{body}\n</main>' if wrap else body
    return (f'<!doctype html>\n<html lang="en">\n<head><meta charset="utf-8"><title>T</title>{head}</head>\n'
            f'<body style="margin:0">\n{inner}\n</body></html>\n')


SHELL_SCRIPT = (
    "document.getElementById('root').innerHTML = '<h1>Shell page</h1><p>' + "
    f"'{words(70)}' + '</p><img src=\"data:image/gif;base64,R0lGODlhAQABAAAAACw=\">';\n")

PAGES = {
    'overflow_bad.html': page('<h1>Title</h1>\n<div style="width:600px;background:#ccc">wide</div>'),
    'overflow_good.html': page('<h1>Title</h1><p>fits</p>'),
    'contrast_bad.html': page('<h1>Title</h1>\n<p style="color:#aaa">pale grey text on white</p>'),
    'contrast_good.html': page(
        '<h1>Title</h1><p style="color:#111">dark text</p>'
        '<p style="color:#ddd" aria-hidden="true">hidden from readers</p>'
        '<a href="/" style="color:#ddd">Wordmark</a>'
        '<p style="color:#ddd;opacity:0">invisible</p>'
        '<p style="color:#767676;font-size:30px">large text needs only 3:1</p>'),
    'contrast_unsure.html': page(
        '<div style="background-image:linear-gradient(#000,#fff)"><p style="color:#777">over a gradient</p></div>'),
    'css/served.html': page('<h1>Title</h1><p>readable on dark</p>', '<link rel="stylesheet" href="/css/site.css">'),
    'css/served_bad.html': page('<h1>Title</h1><p>pale</p>', '<link rel="stylesheet" href="/css/low.css">'),
    'hero_bad.html': page('<div style="height:900px"></div><h1>Title below the fold</h1>'),
    'hero_good.html': page('<h1>Title at the top</h1><p>lede</p>'),
    'sticky_bad.html': page(
        '<header style="position:sticky;top:0;background:#fff">one</header>'
        '<nav style="position:fixed;top:0;background:#fff">two</nav><h1>T</h1>'),
    'sticky_good.html': page('<header style="position:sticky;top:0;background:#fff">one</header><h1>T</h1>'),
    'script_bad.html': page('<h1>T</h1><script>throw new Error("boom on load")</script>'),
    'console_bad.html': page('<h1>T</h1><script>console.error("bad thing")</script><img src="/missing.png" alt="">'),
    'quiet_good.html': page('<h1>T</h1><p>nothing wrong</p><script>console.log("fine")</script>'),
    'wide_bad.html': page('<h1>Edge to edge</h1><p style="width:1700px;margin:0">' + LOREM + '</p>', wrap=False),
    'wide_good.html': page('<h1>Centred</h1><p>' + LOREM + '</p>'),
    'words_fail.html': page(f'<h1>T</h1><p>{words(120)}</p>'),
    'words_warn.html': page(f'<h1>T</h1><p>{words(88)}</p>'),
    'words_good.html': page(f'<h1>T</h1><p>{words(20)}</p>'),
    'shell.html': page('<div id="root"></div><script src="/js/app.js"></script>'),
    'css/site.css': 'body{background:#111;color:#f5f5f5}\n',
    'css/low.css': 'p{color:#bbb}\n',
    'js/app.js': SHELL_SCRIPT,
}


@pytest.fixture(scope='module')
def rendered(tmp_path_factory):
    """One run over every planted page: (result, notes, folder)."""
    folder = tmp_path_factory.mktemp('site')
    for name, text in PAGES.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    patch = pytest.MonkeyPatch()
    patch.setattr(website_render, 'OVERFLOW_WIDTHS', (320, 1280))  # 2 widths where widths matter
    try:
        result = website_core.run_design(website_core.DesignOptions([str(folder)]))
        args = argparse.Namespace(render=True, render_url=None, shots=None, root=None)
        notes = website_render.run(result, args)
    finally:
        patch.undo()
    if any(note.startswith('render skipped') for note in notes):
        pytest.skip(f'no Playwright browser here, render checks unverified: {notes[0]}')
    return result, notes, folder


def hits(rendered, check_id: str, page_name: str):
    result = rendered[0]
    return [f for f in result.findings if f.id == check_id and f.file == page_name and f.status == 'open']


def test_run_gives_no_notes_on_a_working_browser(rendered):
    assert rendered[1] == []


def test_registry_has_render_checks_that_run_checks_never_calls(rendered):
    ids = {info.id: info for info in website_core.registry('design') if info.render}
    assert {'overflow', 'contrast', 'contrast-unsure', 'hero-fold', 'two-sticky', 'script-error',
            'console-error', 'wide-text', 'screen-words', 'render-stopped'} <= set(ids)
    assert ids['overflow'].kind == 'hard' and ids['hero-fold'].kind == 'taste' and ids['console-error'].kind == 'warn'


def test_overflow_lists_the_failing_widths_in_one_finding(rendered):
    found = hits(rendered, 'overflow', 'overflow_bad.html')
    assert len(found) == 1 and found[0].severity == 'FAIL' and 'at 320px' in found[0].evidence
    assert 'div' in found[0].evidence and found[0].line == 7  # the culprit's start tag (best effort: tag index)
    assert not hits(rendered, 'overflow', 'overflow_good.html')


def test_contrast_fails_pale_text_and_skips_exempt_text(rendered):
    found = hits(rendered, 'contrast', 'contrast_bad.html')
    assert len(found) == 1 and found[0].severity == 'FAIL' and '2.3' in found[0].evidence and 'pale grey' in found[0].evidence
    assert found[0].line == 7
    assert not hits(rendered, 'contrast', 'contrast_good.html')
    assert not hits(rendered, 'contrast-unsure', 'contrast_good.html')


def test_contrast_over_a_gradient_warns_never_fails(rendered):
    assert not hits(rendered, 'contrast', 'contrast_unsure.html')
    found = hits(rendered, 'contrast-unsure', 'contrast_unsure.html')
    assert found and found[0].severity == 'WARN'


def test_root_relative_stylesheet_is_served(rendered):
    assert not hits(rendered, 'contrast', 'css/served.html')  # light on dark from /css/site.css
    assert not hits(rendered, 'console-error', 'css/served.html')  # the sheet did not 404
    assert hits(rendered, 'contrast', 'css/served_bad.html')  # /css/low.css really applied


def test_hero_fold_flags_an_h1_below_the_fold(rendered):
    found = hits(rendered, 'hero-fold', 'hero_bad.html')
    assert len(found) == 1 and found[0].kind == 'taste' and 'h1' in found[0].evidence
    assert not hits(rendered, 'hero-fold', 'hero_good.html')


def test_two_sticky_counts_sticky_and_fixed_at_top_zero(rendered):
    found = hits(rendered, 'two-sticky', 'sticky_bad.html')
    assert len(found) == 1 and found[0].severity == 'FAIL' and 'header' in found[0].evidence and 'nav' in found[0].evidence
    assert not hits(rendered, 'two-sticky', 'sticky_good.html')


def test_script_error_is_a_fail_with_the_message(rendered):
    found = hits(rendered, 'script-error', 'script_bad.html')
    assert len(found) == 1 and found[0].severity == 'FAIL' and 'boom on load' in found[0].evidence
    assert not hits(rendered, 'script-error', 'quiet_good.html')


def test_console_error_and_failed_request_warn(rendered):
    found = hits(rendered, 'console-error', 'console_bad.html')
    text = ' '.join(f.evidence for f in found)
    assert found and all(f.severity == 'WARN' for f in found) and 'bad thing' in text and '404 /missing.png' in text
    assert not hits(rendered, 'console-error', 'quiet_good.html')


def test_wide_text_flags_wide_blocks_and_edge_hugging_hero(rendered):
    text = ' '.join(f.evidence for f in hits(rendered, 'wide-text', 'wide_bad.html'))
    assert '1700px wide' in text and 'hero text starts' in text
    assert not hits(rendered, 'wide-text', 'wide_good.html')


def test_screen_words_warn_over_80_fail_over_95(rendered):
    fail = hits(rendered, 'screen-words', 'words_fail.html')
    warn = hits(rendered, 'screen-words', 'words_warn.html')
    assert [f.severity for f in fail] == ['FAIL'] and [f.severity for f in warn] == ['WARN']
    assert not hits(rendered, 'screen-words', 'words_good.html')


def test_js_shell_page_gets_the_content_checks_on_its_rendered_dom(rendered):
    found = hits(rendered, 'img-alt', 'shell.html')
    assert found and found[0].evidence.startswith('(rendered DOM)')
    assert not hits(rendered, 'js-rendered', 'shell.html')


def test_time_cap_names_the_pages_not_checked(tmp_path, monkeypatch):
    (tmp_path / 'a.html').write_text(page('<h1>A</h1>'), encoding='utf-8')
    (tmp_path / 'b.html').write_text(page('<h1>B</h1>'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    monkeypatch.setattr(website_render, 'TOTAL_SECONDS', -1)
    notes = website_render.run(result, argparse.Namespace(render=True, render_url=None, shots=None, root=None))
    if any(note.startswith('render skipped') for note in notes):
        pytest.skip(f'no Playwright browser here: {notes[0]}')
    stopped = [f for f in result.findings if f.id == 'render-stopped']
    assert len(stopped) == 1 and stopped[0].severity == 'WARN' and 'a.html' in stopped[0].evidence and 'b.html' in stopped[0].evidence


def test_render_url_maps_pages_onto_a_running_server_and_shots_are_written(tmp_path):
    site = tmp_path / 'site'
    site.mkdir()
    (site / 'p.html').write_text(page('<h1>P</h1><p style="color:#aaa">pale</p>'), encoding='utf-8')
    (site / 'q.html').write_text(page('<h1>Q</h1>'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(site)]))
    server = website_render.LocalServer(site)  # stands in for the session's preview server
    shots = tmp_path / 'shots'
    try:
        args = argparse.Namespace(render=True, render_url=server.base, shots=str(shots), root=None)
        notes = website_render.run(result, args)
    finally:
        server.close()
    if any(note.startswith('render skipped') for note in notes):
        pytest.skip(f'no Playwright browser here: {notes[0]}')
    assert any(f.id == 'contrast' and f.file == 'p.html' for f in result.findings)
    for name in ('p-375.png', 'p-1280.png', 'q-375.png', 'q-1280.png'):
        assert (shots / name).read_bytes()[1:4] == b'PNG'


def test_missing_playwright_gives_one_skip_note_and_keeps_static_results(tmp_path, monkeypatch):
    (tmp_path / 'p.html').write_text(page('<h1>P</h1>'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    before = list(result.findings)
    monkeypatch.setitem(sys.modules, 'playwright.sync_api', None)  # import raises ImportError
    notes = website_render.run(result, argparse.Namespace(render=True, render_url=None, shots=None, root=None))
    assert len(notes) == 1 and notes[0].startswith('render skipped: ')
    assert notes[0].endswith('install: pip install playwright && python -m playwright install chromium (on the user\'s yes)')
    assert result.findings == before
