"""website_render: planted pages served through the real code path (local server, one browser for the module)."""
import argparse
import re
import sys
import threading
import types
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
        '<header><a href="/" style="color:#ddd">Wordmark</a></header>'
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
    'wide_bad.html': page('<h1>Edge to edge</h1><p style="width:1700px;margin:0">' + words(400) + '</p>', wrap=False),
    'wide_footer_good.html': page('<main style="max-width:700px;margin:0 auto"><h1>Centred</h1><p>' + LOREM + '</p></main>'
                                  '<footer><p style="margin:0">Copyright 2026 Planted Studio. All rights reserved.</p></footer>',
                                  wrap=False),
    'wide_good.html': page('<h1>Centred</h1><p>' + LOREM + '</p>'),
    'words_fail.html': page(f'<h1>T</h1><p>{words(120)}</p>'),
    'words_warn.html': page(f'<h1>T</h1><p>{words(88)}</p>'),
    'words_good.html': page(f'<h1>T</h1><p>{words(20)}</p>'),
    'contrast_logo_good.html': page(
        '<h1>T</h1><a href="/" style="color:#ddd"><img alt="" src="data:image/gif;base64,R0lGODlhAQABAAAAACw="> Brand name</a>'
        '<nav><a href="/index.html" style="color:#ddd">Brand</a></nav>'),
    'contrast_logo_bad.html': page(
        '<h1>T</h1>\n<a href="/" style="color:#ddd">Loose home link</a>'
        '<nav><a href="/" style="color:#ddd">One two three four</a></nav>'),
    'contrast_edge.html': page('<h1>T</h1><p style="color:rgb(114,120,119)">ratio 4.498</p>'),
    'contrast_many_unsure.html': page(
        '<h1>T</h1><div style="background-image:linear-gradient(#000,#fff)">' + '<p>x</p>' * 320 + '</div>'
        '<p style="color:#aaa">the real failure</p>'),
    'contrast_hero.html': page(
        '<header style="position:absolute;top:0;left:0;right:0;color:#fff"><span>Menu</span></header>'
        '<section style="height:300px;padding-top:80px;background:#111"><h1 style="color:#fff">Hero</h1></section>',
        wrap=False),
    'contrast_hero_bad.html': page(
        '<header style="position:absolute;top:0;left:0;right:0;color:#222"><span>Menu</span></header>'
        '<section style="height:300px;padding-top:80px;background:#111"><h1 style="color:#fff">Hero</h1></section>',
        wrap=False),
    'contrast_hero_image.html': page(
        '<header style="position:absolute;top:0;left:0;right:0;color:#222"><span>Menu</span></header>'
        '<section style="height:300px;padding-top:80px;background:linear-gradient(#000,#333)"><h1>Hero</h1></section>',
        wrap=False),
    'overflow_clipped_html.html': page('<h1>Title</h1><div style="width:600px;background:#ccc">wide</div>',
                                       '<style>html{overflow-x:hidden}</style>'),
    'overflow_clipped_body.html': page('<h1>Title</h1><div style="width:600px;background:#ccc">wide</div>',
                                       '<style>body{overflow-x:hidden}</style>'),
    'sticky_noise.html': page(
        '<header style="position:sticky;top:0;background:#fff">one<div style="position:fixed;top:0">inner</div></header>'
        '<div style="position:fixed;top:0;left:0;width:100%;height:100%;z-index:-1;background:#eee"></div>'
        '<aside style="position:fixed;top:0;left:0;width:300px;height:100px;transform:translateX(-100%)">drawer</aside>'
        '<h1>T</h1>'),
    'hero_toggle.html': page(
        '<header><h1>T</h1><div style="height:900px"></div>'
        '<button aria-expanded="false" aria-label="Menu">menu</button></header>'),
    'cdn.html': page('<h1>T</h1><script src="https://cdn.example.test/lib.js"></script>'
                     '<script>$("body").hide()</script>'),
    'shell.html': page('<div id="root"></div><script src="/js/app.js"></script>'),
    'confirm_stale.html': page('<h1>T</h1><!-- website: confirm console-error the user traced it to a browser extension -->'),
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
    assert [note for note in rendered[1] if 'external requests blocked' not in note] == []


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
    widths = [int(width) for width in re.findall(r'line (\d+)px wide', text)]
    assert widths and 1600 < widths[0] <= 1700 and 'hero text starts' in text
    assert not hits(rendered, 'wide-text', 'wide_good.html')
    assert not hits(rendered, 'wide-text', 'wide_footer_good.html')  # full-width box, short line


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


def test_error_after_a_blocked_cdn_script_warns_and_the_run_lists_the_blocked_hosts(rendered):
    found = hits(rendered, 'script-error', 'cdn.html')
    assert len(found) == 1 and found[0].severity == 'WARN' and 'cdn.example.test' in found[0].evidence
    blocked = [note for note in rendered[1] if 'external requests blocked' in note]
    assert len(blocked) == 1 and 'cdn.example.test' in blocked[0]
    assert hits(rendered, 'script-error', 'script_bad.html')[0].severity == 'FAIL'  # no blocked script there


def test_two_sticky_ignores_backdrops_drawers_and_nested_fixed_children(rendered):
    assert not hits(rendered, 'two-sticky', 'sticky_noise.html')


def test_text_in_a_transparent_header_is_measured_against_what_paints_behind_it(rendered):
    assert not hits(rendered, 'contrast', 'contrast_hero.html') and not hits(rendered, 'contrast-unsure', 'contrast_hero.html')
    found = hits(rendered, 'contrast', 'contrast_hero_bad.html')
    assert len(found) == 1 and found[0].severity == 'FAIL' and 'on #111111' in found[0].evidence and 'Menu' in found[0].evidence
    unsure = hits(rendered, 'contrast-unsure', 'contrast_hero_image.html')
    assert any('Menu' in f.evidence for f in unsure) and not hits(rendered, 'contrast', 'contrast_hero_image.html')


def test_home_link_skip_is_only_for_image_logos_and_short_wordmarks_in_the_first_header_or_nav(rendered):
    assert not hits(rendered, 'contrast', 'contrast_logo_good.html')
    text = ' '.join(f.evidence for f in hits(rendered, 'contrast', 'contrast_logo_bad.html'))
    assert 'Loose home link' in text and 'One two three four' in text


def test_overflow_clipped_by_the_viewport_is_a_warning(rendered):
    for name, who in (('overflow_clipped_html.html', 'html'), ('overflow_clipped_body.html', 'body')):
        found = hits(rendered, 'overflow', name)
        assert len(found) == 1 and found[0].severity == 'WARN', name
        assert f'clipped by overflow-x: hidden on <{who}>' in found[0].evidence and 'at 320px' in found[0].evidence


def test_contrast_fails_are_not_crowded_out_by_many_unsure_results(rendered):
    found = hits(rendered, 'contrast', 'contrast_many_unsure.html')
    assert len(found) == 1 and 'the real failure' in found[0].evidence
    assert hits(rendered, 'contrast-unsure', 'contrast_many_unsure.html')


def test_ratio_just_under_the_threshold_prints_below_it(rendered):
    found = hits(rendered, 'contrast', 'contrast_edge.html')
    assert len(found) == 1 and '4.49:1 < 4.5:1' in found[0].evidence


def test_hero_fold_ignores_menu_toggles(rendered):
    assert not hits(rendered, 'hero-fold', 'hero_toggle.html')


def test_a_stalled_asset_does_not_lose_the_page(tmp_path, monkeypatch):
    (tmp_path / 'p.html').write_text(page('<h1>P</h1><p style="color:#aaa">pale</p><img src="/stall.png" alt="">'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    release = threading.Event()
    original = website_render._QuietHandler.do_GET

    def do_GET(self):
        if self.path.startswith('/stall.png'):
            release.wait(10)
            return
        original(self)

    monkeypatch.setattr(website_render._QuietHandler, 'do_GET', do_GET)
    monkeypatch.setattr(website_render, 'LOAD_TIMEOUT_MS', 800)
    monkeypatch.setattr(website_render, 'OVERFLOW_WIDTHS', (1280,))
    try:
        notes = website_render.run(result, argparse.Namespace(render=True, render_url=None, shots=None, root=None))
    finally:
        release.set()
    if any(note.startswith('render skipped') for note in notes):
        pytest.skip(f'no Playwright browser here: {notes[0]}')
    assert any('did not finish loading' in note and 'p.html' in note for note in notes)
    assert not any('not checked' in note for note in notes)
    assert any(f.id == 'contrast' and f.file == 'p.html' for f in result.findings)


def test_time_cap_during_shots_keeps_the_checked_page(tmp_path, monkeypatch):
    (tmp_path / 'a.html').write_text(page('<h1>A</h1><p style="color:#aaa">pale</p>'), encoding='utf-8')
    (tmp_path / 'b.html').write_text(page('<h1>B</h1>'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))
    original = website_render.RenderContext.resize

    def resize(self, width, height):
        if width == 111:
            raise website_render.RenderStopped
        original(self, width, height)

    monkeypatch.setattr(website_render.RenderContext, 'resize', resize)
    monkeypatch.setattr(website_render, 'SHOT_WIDTHS', (111,))
    monkeypatch.setattr(website_render, 'OVERFLOW_WIDTHS', (1280,))
    notes = website_render.run(result, argparse.Namespace(render=True, render_url=None, shots=str(tmp_path / 'shots'), root=None))
    if any(note.startswith('render skipped') for note in notes):
        pytest.skip(f'no Playwright browser here: {notes[0]}')
    assert any(f.id == 'contrast' and f.file == 'a.html' for f in result.findings)  # a.html was checked
    stopped = [f for f in result.findings if f.id == 'render-stopped']
    assert len(stopped) == 1 and 'b.html' in stopped[0].evidence and 'a.html' not in stopped[0].evidence.split('not checked:')[1]
    assert any('screenshots stopped at a.html' in note for note in notes)


def test_closed_connections_leave_nothing_on_stderr(tmp_path, capsys):
    server = website_render.LocalServer(tmp_path)
    try:
        try:
            raise ConnectionAbortedError('the browser closed the page')
        except ConnectionAbortedError:
            server.httpd.handle_error(None, ('127.0.0.1', 1))
    finally:
        server.close()
    assert capsys.readouterr().err == ''


def test_playwright_failing_to_start_is_a_skip_note_not_a_crash(tmp_path, monkeypatch):
    (tmp_path / 'p.html').write_text(page('<h1>P</h1>'), encoding='utf-8')
    result = website_core.run_design(website_core.DesignOptions([str(tmp_path)]))

    class Refuses:
        def __enter__(self):
            raise RuntimeError('It looks like you are using Playwright Sync API inside the asyncio loop.')

        def __exit__(self, *exc):
            return False

    monkeypatch.setitem(sys.modules, 'playwright', sys.modules.get('playwright') or types.ModuleType('playwright'))
    monkeypatch.setitem(sys.modules, 'playwright.sync_api', types.SimpleNamespace(sync_playwright=Refuses))
    notes = website_render.run(result, argparse.Namespace(render=True, render_url=None, shots=None, root=None))
    assert len(notes) == 1 and notes[0].startswith('render skipped: playwright could not start') and 'asyncio loop' in notes[0]


def test_svg_camel_case_tags_find_their_source_line(tmp_path):
    (tmp_path / 'p.html').write_text(page('<svg><defs>\n<linearGradient id="g"></linearGradient></defs></svg>'), encoding='utf-8')
    model = website_core.run_design(website_core.DesignOptions([str(tmp_path)])).pages[0]
    context = website_render.RenderContext(model, None, 0)
    line = context.line_of({'tag': 'linearGradient', 'index': 0, 'count': 1, 'id': 'g', 'classes': '', 'text': ''})
    assert line == 7


def test_a_render_check_confirm_that_matched_nothing_warns_after_the_render_pass(rendered):
    stale = [f for f in rendered[0].findings if f.id == 'waiver-refused' and f.file == 'confirm_stale.html']
    assert len(stale) == 1 and 'matched no hit' in stale[0].evidence
