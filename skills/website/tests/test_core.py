"""website_core + check.py: discovery, page model, waivers, output, exit codes."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).parents[1] / 'skill'
sys.path.insert(0, str(SKILL))
import check  # noqa: E402
import website_core  # noqa: E402
import website_design  # noqa: E402,F401  (registers the checks)
from website_core import CheckInfo, DesignOptions, Finding, Hit, Result  # noqa: E402

LONG_REASON = 'brand guide section 4 sets this on purpose'
OTHER_REASON = 'the logo lockup needs this treatment always'


def page(head: str = '', body: str = '') -> str:
    return f'<!doctype html>\n<html lang="en">\n<head>{head}<title>T</title></head>\n<body>\n{body}\n</body></html>\n'


def write(folder: Path, files: dict) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return folder


def run(*paths, **options) -> Result:
    return website_core.run_design(DesignOptions([str(path) for path in paths], **options))


def open_ids(result: Result) -> list[str]:
    return [finding.id for finding in result.open_findings()]


@pytest.fixture
def taste_check(monkeypatch):
    """A planted taste check: one FAIL per rule whose selector contains 'planted'."""
    def planted(page_model):
        for source, rule in page_model.rules():
            if 'planted' in rule.selector:
                yield Hit(source.file, rule.line, rule.selector)
    info = CheckInfo('planted-taste', 'taste', website_core.SCOPES, 'design', planted)
    monkeypatch.setitem(website_core._REGISTRY, ('design', 'planted-taste'), info)
    return info


# Registry ------------------------------------------------------------------------------------

def test_registry_lists_design_checks_with_kinds():
    kinds = {info.id: info.kind for info in website_core.registry('design')}
    assert kinds['transition-all'] == 'hard' and kinds['img-alt'] == 'hard' and kinds['lang'] == 'hard'
    assert kinds['invented-metric'] == 'warn' and kinds['js-rendered'] == 'warn'
    assert all(info.command == 'design' for info in website_core.registry('design'))


def test_registering_a_second_function_under_one_id_is_refused(monkeypatch):
    monkeypatch.setattr(website_core, '_REGISTRY', dict(website_core._REGISTRY))
    with pytest.raises(ValueError):
        website_core.check('transition-all', 'hard')(lambda page_model: ())


# Discovery and page model ---------------------------------------------------------------------

def test_discovery_finds_pages_and_lone_css_and_skips_library_folders(tmp_path):
    write(tmp_path, {
        'index.html': page('<link rel="stylesheet" href="site.css">'),
        'blog/post.htm': page(),
        'site.css': '.a { color: red; }',
        'orphan.css': '.b { color: red; }',
        'node_modules/lib/x.html': page(),
        'vendor/v.css': '.c {}',
        '.git/y.html': page(),
    })
    result = run(tmp_path)
    scopes = {page_model.file: page_model.scope for page_model in result.pages}
    assert scopes == {'index.html': 'page', 'blog/post.htm': 'page', 'orphan.css': 'component'}


def test_page_links_relative_root_relative_import_style_block_and_inline(tmp_path):
    site = tmp_path / 'site'
    write(site, {
        'docs/page.html': page('<link rel="stylesheet" href="../css/a.css"><link rel="stylesheet" href="/css/b.css">'
                               '<link rel="stylesheet" href="https://cdn.example/x.css">',
                               '<style>\n.s { color: red; }\n</style><p style="color: blue">x</p>'),
        'css/a.css': '@import "c.css";\n.a { color: red; }',
        'css/b.css': '.b { color: red; }',
        'css/c.css': '.c { color: red; }',
    })
    result = run(site / 'docs' / 'page.html', root=str(site))
    page_model = result.pages[0]
    assert [(source.file, source.origin) for source in page_model.styles] == [
        ('css/c.css', 'import'), ('css/a.css', 'link'), ('css/b.css', 'link'), ('docs/page.html', 'style')]
    style_rule = page_model.styles[-1].sheet.rules[0]
    assert (style_rule.selector, style_rule.line) == ('.s', 6)
    inline = [site_model for site_model in page_model.declarations() if site_model.element is not None]
    assert [(item.declaration.value, item.line) for item in inline] == [('blue', 7)]


def test_root_defaults_to_first_folder_and_missing_link_warns(tmp_path):
    write(tmp_path, {'index.html': page('<link rel="stylesheet" href="/gone.css">')})
    result = run(tmp_path)
    assert [(finding.id, finding.file, finding.line) for finding in result.open_findings()] == [
        ('stylesheet-missing', 'index.html', 3)]


def test_exclude_glob_and_waivers_file_exclude_line_skip_and_count(tmp_path):
    write(tmp_path, {
        'index.html': page('<link rel="stylesheet" href="lib/bootstrap.css"><link rel="stylesheet" href="anim.css">'),
        'lib/bootstrap.css': '.btn { transition: all .2s; }',
        'anim.css': '.x { transition: all 1s; }',
        'website-waivers.txt': 'exclude anim.css\n',
    })
    result = run(tmp_path, excludes=['lib/*.css'])
    assert 'transition-all' not in open_ids(result)
    assert result.excluded == 2
    assert website_core.summary_line(result).endswith('2 excluded')


def test_file_over_size_cap_is_skipped_with_a_warn(tmp_path, monkeypatch):
    monkeypatch.setattr(website_core, 'MAX_FILE_BYTES', 200)
    write(tmp_path, {'big.html': page(body='<img src="a.png">' * 20)})
    result = run(tmp_path)
    assert open_ids(result) == ['file-too-large']
    assert result.pages == []


def test_js_shell_page_warns_and_skips_content_checks(tmp_path):
    write(tmp_path, {'index.html': '<html><body><div id="root"></div><img src="a.png">'
                                   '<script src="app.js"></script></body></html>'})
    result = run(tmp_path)
    assert 'js-rendered' in open_ids(result)
    assert 'img-alt' not in open_ids(result) and 'lang' in open_ids(result)


def test_js_shell_detector_counts_words_and_marker():
    from website_html import parse_html
    facts = website_core.js_shell_facts(parse_html('<noscript>Please enable JavaScript</noscript><p>Hi there</p>'))
    assert (facts.words, facts.marker) == (2, '"enable javascript"')
    assert not website_core.is_js_shell(parse_html('<div id="app"><h1>Real content</h1></div>'))


# Waivers -------------------------------------------------------------------------------------

def test_in_file_waiver_waives_taste_finding_for_that_page(tmp_path, taste_check):
    write(tmp_path, {'index.html': page('<link rel="stylesheet" href="s.css">',
                                        f'<!-- website: waive planted-taste {LONG_REASON} -->'),
                     's.css': '.planted { color: red; }'})
    result = run(tmp_path)
    assert open_ids(result) == []
    assert [finding.status for finding in result.findings] == ['waived']
    assert '(1 waived)' in website_core.summary_line(result)
    assert result.exit_code() == 0


def test_css_comment_waiver_applies_and_open_on_another_page_wins(tmp_path, taste_check):
    write(tmp_path, {
        'a.html': page('<link rel="stylesheet" href="s.css">', f'<!-- website: waive planted-taste {LONG_REASON} -->'),
        'b.html': page('<link rel="stylesheet" href="s.css">'),
        's.css': '.planted { color: red; }',
    })
    assert open_ids(run(tmp_path)) == ['planted-taste']
    write(tmp_path, {'s.css': f'/* website: waive planted-taste {OTHER_REASON} */\n.planted {{ color: red; }}'})
    assert open_ids(run(tmp_path)) == []


def test_project_waivers_file_at_root_and_named_file(tmp_path, taste_check):
    write(tmp_path, {'site/index.html': page('<style>.planted { color: red; }</style>')})
    assert open_ids(run(tmp_path / 'site')) == ['planted-taste']
    write(tmp_path, {'site/website-waivers.txt': f'# house style\nwaive planted-taste {LONG_REASON}\n'})
    assert open_ids(run(tmp_path / 'site')) == []
    write(tmp_path, {'other.txt': f'website: waive planted-taste {LONG_REASON}\n'})
    (tmp_path / 'site' / 'website-waivers.txt').unlink()
    assert open_ids(run(tmp_path / 'site', waivers=str(tmp_path / 'other.txt'))) == []


@pytest.mark.parametrize('line, why', [
    ('website: waive planted-taste too short', 'under 24'),
    (f'website: waive no-such-check {LONG_REASON}', 'unknown id'),
    (f'website: waive transition-all {LONG_REASON}', 'hard'),
    (f'website: waive invented-metric {LONG_REASON}', 'confirm'),
    (f'website: confirm img-alt {LONG_REASON}', 'WARN only'),
])
def test_in_file_waiver_refusals(tmp_path, taste_check, line, why):
    write(tmp_path, {'index.html': page(body=f'<!-- {line} -->')})
    refused = [finding for finding in run(tmp_path).open_findings() if finding.id == 'waiver-refused']
    assert len(refused) == 1 and why in refused[0].evidence and refused[0].line == 5


def test_same_reason_twice_in_one_file_refused(tmp_path, taste_check):
    write(tmp_path, {'index.html': page(body=f'<!-- website: waive planted-taste {LONG_REASON} -->\n'
                                             f'<!-- website: confirm invented-metric {LONG_REASON} -->')})
    refused = [finding for finding in run(tmp_path).open_findings() if finding.id == 'waiver-refused']
    assert [(finding.line, 'twice' in finding.evidence) for finding in refused] == [(6, True)]


def test_waivers_file_refusals_duplicate_reason_and_confirm(tmp_path, taste_check):
    write(tmp_path, {'index.html': page(), 'website-waivers.txt': (
        f'waive planted-taste {LONG_REASON}\nwaive planted-taste {LONG_REASON}\n'
        f'confirm invented-metric {OTHER_REASON}\nnonsense line\n')})
    refused = sorted((finding.line, finding.evidence) for finding in run(tmp_path).open_findings()
                     if finding.id == 'waiver-refused')
    assert [line for line, _ in refused] == [2, 3, 4]
    assert 'twice' in refused[0][1] and 'page' in refused[1][1] and 'unreadable' in refused[2][1]


def test_same_reason_in_two_files_warns_house_style(tmp_path, taste_check):
    waiver = f'<!-- website: waive planted-taste {LONG_REASON} -->'
    write(tmp_path, {'a.html': page(body=waiver), 'b.html': page(body=waiver)})
    house = [finding for finding in run(tmp_path).open_findings() if finding.id == 'house-style']
    assert len(house) == 1 and '2 files' in house[0].evidence


def test_more_than_three_waivers_on_a_page_warns_house_style(tmp_path, taste_check):
    body = '\n'.join(f'<!-- website: waive planted-taste reason number {index} for this brand -->'
                     for index in range(4))
    write(tmp_path, {'index.html': page(body=body)})
    house = [finding for finding in run(tmp_path).open_findings() if finding.id == 'house-style']
    assert len(house) == 1 and '4 waivers' in house[0].evidence


def test_confirm_silences_a_warn_on_that_page_only(tmp_path):
    write(tmp_path, {
        'a.html': page(body='<!-- website: confirm invented-metric '
                            'the user gave this benchmark from their tests -->\n<p>Ship 10x faster</p>'),
        'b.html': page(body='<p>Ship 10x faster</p>'),
    })
    result = run(tmp_path)
    assert [(finding.file, finding.status) for finding in result.findings if finding.id == 'invented-metric'] == [
        ('a.html', 'confirmed'), ('b.html', 'open')]


def _metric_status(result: Result) -> list[tuple[int, str, str]]:
    return [(finding.line, finding.evidence.split('"')[1], finding.status) for finding in result.findings
            if finding.id == 'invented-metric']


def test_confirm_with_quoted_text_silences_only_hits_containing_it(tmp_path):
    write(tmp_path, {'index.html': page(body='<p>Ship 10x faster</p>\n<p>Trusted by 500 teams</p>\n'
                                             '<!-- website: confirm invented-metric "10x faster" '
                                             'the user gave this benchmark from their tests -->')})
    assert _metric_status(run(tmp_path)) == [(5, '10x faster', 'confirmed'), (6, 'Trusted by 5', 'open')]


def test_confirm_without_text_silences_only_the_nearest_hit_after_it(tmp_path):
    write(tmp_path, {'index.html': page(body='<p>Ship 9x faster</p>\n<!-- website: confirm invented-metric '
                                             'the user gave this benchmark from their tests -->\n'
                                             '<p>Ship 10x faster</p>\n<p>Ship 2x faster</p>')})
    assert _metric_status(run(tmp_path)) == [
        (5, '9x faster', 'open'), (7, '10x faster', 'confirmed'), (8, '2x faster', 'open')]


def test_waiver_id_trailing_colon_and_multiline_reason(tmp_path, taste_check):
    write(tmp_path, {'index.html': page('<link rel="stylesheet" href="s.css">'),
                     's.css': '/* website: waive planted-taste: brand guide\n'
                              '   section 4 sets this on purpose */\n.planted { color: red; }'})
    result = run(tmp_path)
    assert open_ids(result) == [] and [finding.status for finding in result.findings] == ['waived']


def test_landing_is_root_index_only_unless_named(tmp_path):
    write(tmp_path, {'index.html': page(), 'blog/index.html': page(), 'about.html': page()})
    landing = {page_model.file: page_model.is_landing for page_model in run(tmp_path).pages}
    assert landing == {'index.html': True, 'blog/index.html': False, 'about.html': False}
    named = run(tmp_path, landing=str(tmp_path / 'about.html'))
    assert [page_model.file for page_model in named.pages if page_model.is_landing] == ['about.html']


def test_library_folder_files_and_excluded_scripts_count_as_excluded(tmp_path):
    write(tmp_path, {'index.html': page(body='<script src="lib/app.js"></script>'),
                     'lib/app.js': 'x = 1',
                     'node_modules/pkg/a.css': '.a {}', 'vendor/b.html': page(), 'vendor/notes.txt': 'x',
                     '.git/c.css': '.c {}'})
    assert run(tmp_path, excludes=['lib/*']).excluded == 3


# Output and exit codes -----------------------------------------------------------------------

def _finding(index: int, check_id: str = 'transition-all', file: str = 'a.css') -> Finding:
    return Finding(check_id, 'hard', 'FAIL', file, index, f'.x{index} {{ transition: all }}')


def test_same_id_and_file_group_into_one_line_with_count_and_three_lines():
    lines = website_core.finding_lines([_finding(line) for line in (9, 3, 5, 7, 1)])
    assert lines == ['FAIL transition-all a.css:1,3,5 (5 hits) .x1 { transition: all }']


def test_output_caps_at_forty_lines_and_json_is_uncapped():
    result = Result([_finding(1, file=f'f{index:02}.css') for index in range(45)])
    text = website_core.format_text(result).splitlines()
    assert len(text) == 42 and text[40] == '+5 more (--json)'
    assert text[-1] == 'Summary: hard 45 FAIL, taste 0 FAIL (0 waived), seo 0 FAIL, 0 WARN, 0 excluded'
    assert len(json.loads(website_core.format_json(result))['findings']) == 45


def test_evidence_is_clipped_to_160_chars():
    assert len(website_core.clip('x' * 500)) == 160


def test_cli_exit_codes_clean_fail_and_usage(tmp_path, capsys):
    write(tmp_path, {'clean/index.html': page(body='<p>Hello</p>'),
                     'bad/index.html': page(body='<img src="a.png">')})
    assert check.main(['design', str(tmp_path / 'clean')]) == 0
    assert check.main(['design', str(tmp_path / 'bad')]) == 1
    assert 'FAIL img-alt index.html:5' in capsys.readouterr().out
    assert check.main(['design', str(tmp_path / 'missing')]) == 2
    with pytest.raises(SystemExit) as raised:
        check.main(['design'])
    assert raised.value.code == 2


def test_cli_warn_only_exits_zero_and_json_lists_everything(tmp_path, capsys):
    write(tmp_path, {'index.html': page(body='<p>Ship 10x faster</p>')})
    assert check.main(['design', str(tmp_path), '--json']) == 0
    report = json.loads(capsys.readouterr().out)
    assert [finding['id'] for finding in report['findings']] == ['invented-metric']
    assert report['exit'] == 0


def test_cli_crash_exits_three_with_traceback(tmp_path, capsys, monkeypatch):
    def explode(page_model):
        raise RuntimeError('planted crash')
    info = next(item for item in website_core.registry('design') if item.id == 'lang')
    monkeypatch.setattr(info, 'function', explode)
    write(tmp_path, {'index.html': page()})
    assert check.main(['design', str(tmp_path)]) == 3
    assert 'planted crash' in capsys.readouterr().err


def test_cli_render_without_playwright_notes_the_skip_and_seo_runs(tmp_path, capsys, monkeypatch):
    write(tmp_path, {'index.html': page()})
    monkeypatch.setitem(sys.modules, 'playwright.sync_api', None)  # import fails
    assert check.main(['design', str(tmp_path), '--render']) == 0
    output = capsys.readouterr().out.splitlines()
    assert output[-2].startswith('render skipped: ')
    assert output[-1] == 'Summary: hard 0 FAIL, taste 0 FAIL (0 waived), seo 0 FAIL, 0 WARN, 0 excluded'
    assert check.main(['seo', str(tmp_path)]) in (0, 1)  # seo is built (test_seo.py)
    assert capsys.readouterr().out.splitlines()[-1].startswith('Summary: ')


def test_cli_runs_as_a_script_from_another_folder(tmp_path):
    write(tmp_path, {'index.html': page(body='<video autoplay src="a.mp4"></video>')})
    completed = subprocess.run([sys.executable, str(SKILL / 'check.py'), 'design', '.'], cwd=tmp_path,
                               capture_output=True, text=True, timeout=60)
    assert completed.returncode == 1, completed.stderr
    assert completed.stdout.splitlines()[0].startswith('FAIL autoplay-muted index.html:5')


def test_meta_findings_group_by_evidence_too():
    findings = [Finding('waiver-refused', 'warn', 'WARN', 'a.html', 3, 'waive x: unknown id x'),
                Finding('waiver-refused', 'warn', 'WARN', 'a.html', 5, 'waive y: unknown id y'),
                Finding('waiver-refused', 'warn', 'WARN', 'a.html', 7, 'waive y: unknown id y')]
    assert website_core.finding_lines(findings) == [
        'WARN waiver-refused a.html:3 waive x: unknown id x',
        'WARN waiver-refused a.html:5,7 (2 hits) waive y: unknown id y']
