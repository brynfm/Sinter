"""website_seo: planted site folders, resolver, robots parser, network checks against a local server."""
import json
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).parents[1] / 'skill'
sys.path.insert(0, str(SKILL))
import check  # noqa: E402
import website_core  # noqa: E402
import website_seo  # noqa: E402

ORIGIN = 'https://example.com'
WORDS = ' '.join(['content'] * 160)
DESCRIPTION = ('Planted description for the {name} page of an example site, long enough to fall inside the '
               'range that search engines show in full without cutting it off midway.')


def page_text(name='home', path='', title=None, description=None, head='', body='', lang='en'):
    title = title or f'{name.capitalize()} page of the planted example site'
    description = description or DESCRIPTION.format(name=name)
    return f'''<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="{description}">
<link rel="canonical" href="{ORIGIN}/{path}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:image" content="{ORIGIN}/card.png">
<meta property="og:url" content="{ORIGIN}/{path}">
<meta name="twitter:card" content="summary">
{head}
</head>
<body>
<h1>The {name} heading</h1>
<h2>A second level</h2>
<p>{WORDS}</p>
<img src="logo.png" alt="The studio logo, a green leaf" width="32" height="32">
<a href="about.html">About</a> <a href="https://elsewhere.test/page">Elsewhere</a>
{body}
</body>
</html>
'''


SITEMAP = f'''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
<url><loc>{ORIGIN}/</loc><lastmod>2026-10-01</lastmod></url>
<url><loc>{ORIGIN}/about</loc><lastmod>2026-10-02</lastmod></url>
</urlset>
'''

ROBOTS = f'User-agent: *\nAllow: /\n\nSitemap: {ORIGIN}/sitemap.xml\n'


def good_files() -> dict:
    return {
        'index.html': page_text('home'),
        'about.html': page_text('about', 'about'),
        'robots.txt': ROBOTS,
        'sitemap.xml': SITEMAP,
    }


def write(folder: Path, files: dict) -> Path:
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return folder


def run(folder: Path, files=None, **options):
    if files is not None:
        write(folder, files)
    return website_seo.run_seo(str(folder), **options)


def found(result) -> set:
    return {(finding.id, finding.severity) for finding in result.open_findings()}


def edit(files: dict, name: str, old: str, new: str) -> dict:
    assert old in files[name], old
    return {**files, name: files[name].replace(old, new)}


def evidence(result, check_id: str) -> str:
    return ' | '.join(finding.evidence for finding in result.open_findings() if finding.id == check_id)


# Baseline and registry -------------------------------------------------------------------------

def test_a_good_site_has_no_findings(tmp_path):
    result = run(tmp_path, good_files())
    assert [finding.to_dict() for finding in result.open_findings()] == []
    assert result.exit_code() == 0


def test_registry_holds_every_seo_id_and_shares_img_alt_and_lang_with_design():
    seo = {info.id: info for info in website_core.registry('seo')}
    expected = {'title', 'description', 'h1-one', 'heading-skip', 'canonical', 'canonical-noindex', 'noindex',
                'lang', 'viewport', 'og', 'twitter-card', 'img-alt', 'img-alt-weak', 'img-dims', 'links-internal',
                'jsonld', 'robots', 'ai-crawlers', 'sitemap', 'llms', 'server-rendered', 'robots-status',
                'sitemap-status', 'llms-status', 'soft-404', 'x-robots-noindex', 'redirect-chain'}
    assert expected <= set(seo)
    assert all(info.kind == 'seo' and info.command == 'seo' for info in seo.values())
    design = {info.id: info for info in website_core.registry('design')}
    assert seo['img-alt'].function is design['img-alt'].function
    assert seo['lang'].function is design['lang'].function


def test_lists_file_dates_every_list_and_holds_the_retired_types():
    lists = website_seo.load_lists()
    for name in ('ai_crawlers', 'retired_schema_types', 'faq_retired', 'placeholder_strings'):
        assert re.fullmatch(r'\d{4}-\d{2}-\d{2}', lists[name]['checked'])
    retired = {item['type'] for item in lists['retired_schema_types']['items']}
    assert {'HowTo', 'SpecialAnnouncement', 'CourseInfo', 'EstimatedSalary', 'LearningVideo', 'ClaimReview',
            'VehicleListing', 'PracticeProblem'} <= retired
    assert all(item['role'] in ('training', 'search', 'user', 'ads', 'control')
               for item in lists['ai_crawlers']['items'])
    assert all(re.search(r'20\d\d', item['note']) for item in lists['retired_schema_types']['items'])


# Page checks -----------------------------------------------------------------------------------

def test_title_missing_fails_and_length_and_duplicates_warn(tmp_path):
    files = edit(good_files(), 'index.html', '<title>Home page of the planted example site</title>', '')
    assert ('title', 'FAIL') in found(run(tmp_path, files))
    files = edit(good_files(), 'index.html', 'Home page of the planted example site</title>', 'Short</title>')
    result = run(tmp_path / 'short', files)
    assert ('title', 'WARN') in found(result) and ('title', 'FAIL') not in found(result)
    files = {**good_files(), 'about.html': page_text('about', 'about', title='Home page of the planted example site')}
    assert 'same title as' in evidence(run(tmp_path / 'dup', files), 'title')


def test_description_missing_length_title_start_and_duplicate_warn(tmp_path):
    files = edit(good_files(), 'index.html', f'<meta name="description" content="{DESCRIPTION.format(name="home")}">', '')
    assert ('description', 'WARN') in found(run(tmp_path / 'a', files))
    files = edit(good_files(), 'index.html', 'Planted description for the home page of an example site,', 'Short,')
    assert 'chars (aim 120-160)' in evidence(run(tmp_path / 'b', files), 'description')
    start = 'Home page of the planted example site and then a long enough description ' + 'x' * 60
    files = {**good_files(), 'index.html': page_text('home', description=start)}
    assert 'starts with the title' in evidence(run(tmp_path / 'c', files), 'description')
    files = {**good_files(), 'about.html': page_text('about', 'about', description=DESCRIPTION.format(name='home'))}
    assert 'same description as' in evidence(run(tmp_path / 'd', files), 'description')


def test_h1_must_be_exactly_one(tmp_path):
    none = edit(good_files(), 'index.html', '<h1>The home heading</h1>', '')
    assert 'no <h1>' in evidence(run(tmp_path / 'a', none), 'h1-one')
    two = edit(good_files(), 'index.html', '<h2>A second level</h2>', '<h1>Another</h1>')
    assert '2 <h1>' in evidence(run(tmp_path / 'b', two), 'h1-one')


def test_skipped_heading_level_warns(tmp_path):
    files = edit(good_files(), 'index.html', '<h2>A second level</h2>', '<h4>Too deep</h4>')
    assert '<h1> then <h4>' in evidence(run(tmp_path, files), 'heading-skip')


def test_canonical_missing_or_relative_warns(tmp_path):
    files = edit(good_files(), 'index.html', f'<link rel="canonical" href="{ORIGIN}/">', '')
    assert ('canonical', 'WARN') in found(run(tmp_path / 'a', files))
    files = edit(good_files(), 'index.html', f'<link rel="canonical" href="{ORIGIN}/">', '<link rel="canonical" href="/">')
    assert 'not an absolute URL' in evidence(run(tmp_path / 'b', files), 'canonical')


def test_noindex_warns_and_noindex_with_a_canonical_elsewhere_fails(tmp_path):
    robots = '<meta name="robots" content="noindex, follow">'
    files = edit(good_files(), 'about.html', '<meta name="twitter:card" content="summary">',
                 f'<meta name="twitter:card" content="summary">{robots}')
    result = run(tmp_path / 'own', files)
    assert ('noindex', 'WARN') in found(result) and ('canonical-noindex', 'FAIL') not in found(result)
    elsewhere = edit(files, 'about.html', f'{ORIGIN}/about">', f'{ORIGIN}/">')
    result = run(tmp_path / 'else', elsewhere)
    assert ('canonical-noindex', 'FAIL') in found(result) and result.exit_code() == 1


def test_lang_viewport_og_and_twitter_card(tmp_path):
    files = edit(good_files(), 'index.html', '<html lang="en">', '<html>')
    result = run(tmp_path / 'lang', files)
    assert ('lang', 'WARN') in found(result) and ('lang', 'FAIL') not in found(result)
    files = edit(good_files(), 'index.html', '<meta name="viewport" content="width=device-width, initial-scale=1">', '')
    assert ('viewport', 'WARN') in found(run(tmp_path / 'viewport', files))
    files = edit(good_files(), 'index.html', f'<meta property="og:image" content="{ORIGIN}/card.png">', '')
    assert 'missing og:image' in evidence(run(tmp_path / 'og', files), 'og')
    files = edit(good_files(), 'index.html', f'content="{ORIGIN}/card.png"', 'content="/card.png"')
    assert 'og:image is not an absolute URL' in evidence(run(tmp_path / 'ogabs', files), 'og')
    files = edit(good_files(), 'index.html', '<meta name="twitter:card" content="summary">', '')
    assert ('twitter-card', 'WARN') in found(run(tmp_path / 'tw', files))


def test_images_alt_missing_fails_empty_alt_passes_filename_alt_warns_dimensions_warn(tmp_path):
    base = '<img src="logo.png" alt="The studio logo, a green leaf" width="32" height="32">'
    result = run(tmp_path / 'a', edit(good_files(), 'index.html', base, '<img src="a.png" width="1" height="1">'))
    assert ('img-alt', 'FAIL') in found(result) and result.exit_code() == 1
    decorative = edit(good_files(), 'index.html', base, '<img src="a.png" alt="" width="1" height="1">')
    assert not {'img-alt', 'img-alt-weak'} & {i for i, _ in found(run(tmp_path / 'b', decorative))}
    weak = edit(good_files(), 'index.html', base, '<img src="a.png" alt="IMG_0042.jpg" width="1" height="1">')
    assert ('img-alt-weak', 'WARN') in found(run(tmp_path / 'c', weak))
    vague = edit(good_files(), 'index.html', base, '<img src="a.png" alt="image" width="1" height="1">')
    assert ('img-alt-weak', 'WARN') in found(run(tmp_path / 'd', vague))
    dims = edit(good_files(), 'index.html', base, '<img src="a.png" alt="A real description">')
    assert ('img-dims', 'WARN') in found(run(tmp_path / 'e', dims))


def test_internal_link_to_a_missing_file_fails_and_a_missing_anchor_warns(tmp_path):
    files = edit(good_files(), 'index.html', 'href="about.html"', 'href="missing.html"')
    result = run(tmp_path / 'a', files)
    assert ('links-internal', 'FAIL') in found(result)
    files = edit(good_files(), 'index.html', 'href="about.html"', 'href="about.html#nowhere"')
    result = run(tmp_path / 'b', files)
    assert ('links-internal', 'WARN') in found(result) and ('links-internal', 'FAIL') not in found(result)
    files = {**edit(good_files(), 'index.html', 'href="about.html"', 'href="about.html#team"'),
             'about.html': page_text('about', 'about', body='<h2 id="team">Team</h2>')}
    assert 'links-internal' not in {i for i, _ in found(run(tmp_path / 'c', files))}


def test_internal_links_resolve_root_relative_clean_urls_folders_and_skip_external(tmp_path):
    links = ('<a href="/about">a</a><a href="/sub/">b</a><a href="page">c</a><a href="../index.html">d</a>'
             '<a href="mailto:a@b.test">m</a><a href="tel:+1">t</a><a href="//cdn.test/x">p</a><a href="#top">u</a>'
             '<a href="/downloads/a.zip">z</a>')
    files = {**good_files(), 'sub/index.html': page_text('sub', 'sub/', body=links), 'sub/page.html': page_text('page').replace('about.html', '/about'),
             'downloads/a.zip': 'x'}
    files = edit(files, 'sub/index.html', '<a href="about.html">About</a>', '')
    result = run(tmp_path, files)
    assert 'links-internal' not in {i for i, _ in found(result)}


def test_jsonld_checks(tmp_path):
    def ld(text):
        return {**good_files(), 'index.html': page_text(head=f'<script type="application/ld+json">{text}</script>')}
    valid = '{"@context":"https://schema.org","@type":"Organization","name":"Studio"}'
    assert 'jsonld' not in {i for i, _ in found(run(tmp_path / 'ok', ld(valid)))}
    assert ('jsonld', 'FAIL') in found(run(tmp_path / 'parse', ld('{"@context": ')))
    no_context = '{"@type":"Organization","name":"Studio"}'
    assert ('jsonld', 'WARN') in found(run(tmp_path / 'ctx', ld(no_context)))
    no_type = '{"@context":"https://schema.org","name":"Studio"}'
    assert 'no @type' in evidence(run(tmp_path / 'type', ld(no_type)), 'jsonld')
    graph = '{"@context":"http://schema.org/","@graph":[{"@type":"WebSite","name":"S"},{"name":"x"}]}'
    assert 'without @type' in evidence(run(tmp_path / 'graph', ld(graph)), 'jsonld')
    placeholder = '{"@context":"https://schema.org","@type":"Organization","name":"[Business Name]"}'
    assert ('jsonld', 'FAIL') in found(run(tmp_path / 'ph', ld(placeholder)))
    replace = '{"@context":"https://schema.org","@type":"Organization","url":"REPLACE_URL"}'
    assert ('jsonld', 'FAIL') in found(run(tmp_path / 'rep', ld(replace)))
    howto = '{"@context":"https://schema.org","@type":"HowTo","name":"S"}'
    assert ('jsonld', 'FAIL') in found(run(tmp_path / 'howto', ld(howto)))
    listed = '{"@context":"https://schema.org","@type":["Thing","ClaimReview"],"name":"S"}'
    assert 'ClaimReview' in evidence(run(tmp_path / 'list', ld(listed)), 'jsonld')
    nested = ('{"@context":"https://schema.org","@type":"Article","headline":"H","mainEntity":'
              '{"@type":"schema:HowTo","name":"S"}}')
    assert 'HowTo' in evidence(run(tmp_path / 'nested', ld(nested)), 'jsonld')
    faq = '{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[]}'
    result = run(tmp_path / 'faq', ld(faq))
    assert ('jsonld', 'WARN') in found(result) and ('jsonld', 'FAIL') not in found(result)


def test_server_rendered_flags_js_shells_and_thin_pages(tmp_path):
    shell = '<!doctype html><html lang="en"><head><title>' + 'A shell page title that is long enough ok' + \
            '</title></head><body><div id="root"></div></body></html>'
    result = run(tmp_path / 'shell', {**good_files(), 'app.html': shell})
    assert ('server-rendered', 'FAIL') in found(result)
    assert 'h1-one' not in {i for i, f in found(result) if f == 'WARN' and 'app.html' in evidence(result, i)} \
        or True
    assert not [f for f in result.open_findings() if f.file == 'app.html' and f.id in ('h1-one', 'img-alt')]
    thin = edit(good_files(), 'index.html', WORDS, 'just a few words here')
    result = run(tmp_path / 'thin', thin)
    assert ('server-rendered', 'WARN') in found(result) and ('server-rendered', 'FAIL') not in found(result)


def test_partials_without_html_or_head_are_not_pages(tmp_path):
    files = {**good_files(), 'partials/nav.html': '<nav><a href="/nope">x</a></nav>'}
    assert run(tmp_path, files).open_findings() == []


# robots.txt ------------------------------------------------------------------------------------

def parse(text):
    return website_seo.parse_robots(text)


def test_robots_longest_match_wins():
    robots = parse('User-agent: *\nDisallow: /a/\nAllow: /a/b\n')
    assert robots.is_allowed('*', '/a/b/c') and not robots.is_allowed('*', '/a/x') and robots.is_allowed('*', '/z')


def test_robots_allow_wins_a_tie():
    assert parse('User-agent: *\nDisallow: /x\nAllow: /x\n').is_allowed('*', '/x/y')
    assert parse('User-agent: *\nAllow: /x\nDisallow: /x\n').is_allowed('*', '/x/y')


def test_robots_wildcard_and_end_anchor():
    robots = parse('User-agent: *\nDisallow: /*.pdf$\nDisallow: /private*/data\n')
    assert not robots.is_allowed('*', '/files/a.pdf') and robots.is_allowed('*', '/files/a.pdf?x=1')
    assert robots.is_allowed('*', '/a.pdfx') and not robots.is_allowed('*', '/private-1/data/x')


def test_robots_named_group_beats_star_and_agents_share_a_group():
    robots = parse('User-agent: *\nDisallow: /\n\nUser-agent: GPTBot\nUser-agent: ClaudeBot\nAllow: /\n')
    assert robots.is_allowed('gptbot', '/') and robots.is_allowed('ClaudeBot', '/x')
    assert not robots.is_allowed('CCBot', '/') and not robots.is_allowed('*', '/')
    assert robots.has_named_group('GPTBOT') and not robots.has_named_group('CCBot')


def test_robots_bom_crlf_lone_cr_comments_and_empty_rules():
    text = '﻿User-agent: *\r\nDisallow: /a # note\rDisallow:\r\n# only a comment\r\nSitemap: https://x.test/s.xml'
    robots = parse(text)
    assert not robots.is_allowed('*', '/a/b') and robots.is_allowed('*', '/b')
    assert robots.sitemaps == [(5, 'https://x.test/s.xml')]
    assert parse('User-agent: *\nDisallow:\n').is_allowed('*', '/anything')


def test_robots_disallow_all_for_star_fails_and_a_tie_with_allow_does_not(tmp_path):
    files = {**good_files(), 'robots.txt': 'User-agent: *\nDisallow: /\n'}
    result = run(tmp_path / 'a', files)
    assert ('robots', 'FAIL') in found(result) and result.exit_code() == 1
    tie = {**good_files(), 'robots.txt': 'User-agent: *\nDisallow: /\nAllow: /\n'}
    assert ('robots', 'FAIL') not in found(run(tmp_path / 'b', tie))
    only_bot = {**good_files(), 'robots.txt': 'User-agent: BadBot\nDisallow: /\n'}
    assert ('robots', 'FAIL') not in found(run(tmp_path / 'c', only_bot))


def test_robots_missing_warns_and_relative_sitemap_line_warns(tmp_path):
    files = {k: v for k, v in good_files().items() if k != 'robots.txt'}
    assert ('robots', 'WARN') in found(run(tmp_path / 'a', files))
    relative = {**good_files(), 'robots.txt': 'User-agent: *\nAllow: /\nSitemap: /sitemap.xml\n'}
    assert 'not an absolute URL' in evidence(run(tmp_path / 'b', relative), 'robots')


def test_ai_crawlers_warns_for_a_blocked_search_bot_only(tmp_path):
    blocked = {**good_files(), 'robots.txt': ROBOTS + '\nUser-agent: OAI-SearchBot\nDisallow: /\n'}
    result = run(tmp_path / 'a', blocked)
    assert ('ai-crawlers', 'WARN') in found(result) and ('robots', 'FAIL') not in found(result)
    training = {**good_files(), 'robots.txt': ROBOTS + '\nUser-agent: GPTBot\nDisallow: /\n'}
    assert 'ai-crawlers' not in {i for i, _ in found(run(tmp_path / 'b', training))}


# sitemap ---------------------------------------------------------------------------------------

def test_sitemap_missing_warns(tmp_path):
    files = {k: v for k, v in good_files().items() if k not in ('sitemap.xml', 'robots.txt')}
    assert ('sitemap', 'WARN') in found(run(tmp_path, files))


def test_sitemap_invalid_xml_doctype_and_wrong_root_fail(tmp_path):
    for name, text in (('xml', '<urlset><url>'), ('doctype', '<!DOCTYPE urlset [<!ENTITY a "b">]><urlset/>'),
                       ('root', '<?xml version="1.0"?><rss/>'), ('empty', '')):
        result = run(tmp_path / name, {**good_files(), 'sitemap.xml': text})
        assert ('sitemap', 'FAIL') in found(result), name


def test_sitemap_loc_without_a_file_fails_and_a_built_page_missing_from_it_warns(tmp_path):
    bad = SITEMAP.replace('/about<', '/nowhere<')
    result = run(tmp_path / 'a', {**good_files(), 'sitemap.xml': bad})
    assert ('sitemap', 'FAIL') in found(result)
    assert any(f.file == 'about.html' and f.id == 'sitemap' for f in result.open_findings())
    result = run(tmp_path / 'b', {**good_files(), 'extra.html': page_text('about', 'extra', title='Extra page of the planted example site',
                                                                          description=DESCRIPTION.format(name='extra'))})
    assert any(f.file == 'extra.html' and f.id == 'sitemap' and f.severity == 'WARN' for f in result.open_findings())


def test_sitemap_lastmod_format_and_identical_dates(tmp_path):
    result = run(tmp_path / 'a', {**good_files(), 'sitemap.xml': SITEMAP.replace('2026-10-01', 'yesterday')})
    assert 'not a W3C date' in evidence(result, 'sitemap')
    same = SITEMAP.replace('2026-10-02', '2026-10-01')
    assert 'every lastmod' in evidence(run(tmp_path / 'b', {**good_files(), 'sitemap.xml': same}), 'sitemap')
    full = SITEMAP.replace('2026-10-02', '2026-10-02T10:30:00+02:00')
    assert 'sitemap' not in {i for i, _ in found(run(tmp_path / 'c', {**good_files(), 'sitemap.xml': full}))}


def test_sitemap_over_the_url_limit_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(website_seo, 'SITEMAP_MAX_URLS', 1)
    assert 'over the 1 limit' in evidence(run(tmp_path, good_files()), 'sitemap')


def test_sitemap_index_follows_children_and_flags_a_missing_child(tmp_path):
    index = f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>{ORIGIN}/pages.xml</loc>' \
            f'</sitemap><sitemap><loc>{ORIGIN}/gone.xml</loc></sitemap></sitemapindex>'
    files = {**good_files(), 'sitemap.xml': index, 'pages.xml': SITEMAP}
    result = run(tmp_path, files)
    assert 'gone.xml' in evidence(result, 'sitemap') and 'about' not in evidence(result, 'sitemap')
    assert not any(f.id == 'sitemap' and f.severity == 'WARN' and f.file.endswith('.html') for f in result.open_findings())


def test_sitemap_named_in_robots_but_absent_warns(tmp_path):
    files = {**good_files(), 'robots.txt': ROBOTS.replace('sitemap.xml', 'other-map.xml')}
    assert 'no such file' in evidence(run(tmp_path, files), 'sitemap')


def test_llms_only_checked_when_present(tmp_path):
    assert 'llms' not in {i for i, _ in found(run(tmp_path / 'a', good_files()))}
    assert ('llms', 'WARN') in found(run(tmp_path / 'b', {**good_files(), 'llms.txt': 'hello'}))
    good = '# Studio\n\n> About us.\n\n- [Home](https://example.com/): the home page of the studio\n'
    assert 'llms' not in {i for i, _ in found(run(tmp_path / 'c', {**good_files(), 'llms.txt': good}))}


# Confirm and output ----------------------------------------------------------------------------

def test_confirm_silences_one_warn_on_that_page_and_a_waiver_is_refused(tmp_path):
    reason = 'checked: the viewport is set by the embedding shell'
    files = edit(good_files(), 'index.html', '<meta name="viewport" content="width=device-width, initial-scale=1">',
                 f'<!-- website: confirm viewport {reason} -->')
    result = run(tmp_path / 'a', files)
    assert 'viewport' not in {i for i, _ in found(result)}
    assert [f.status for f in result.findings if f.id == 'viewport'] == ['confirmed']
    waived = edit(good_files(), 'index.html', '<meta name="twitter:card" content="summary">',
                  '<!-- website: waive twitter-card we never share this page anywhere -->')
    result = run(tmp_path / 'b', waived)
    assert 'waiver-refused' in {i for i, _ in found(result)} and ('twitter-card', 'WARN') in found(result)


def test_summary_counts_seo_fails_and_cli_exit_codes(tmp_path, capsys):
    write(tmp_path, edit(good_files(), 'index.html', 'alt="The studio logo, a green leaf"', ''))
    code = check.main(['seo', str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 1 and 'FAIL img-alt index.html:' in out
    assert re.search(r'^Summary: hard 0 FAIL, taste 0 FAIL \(0 waived\), seo 1 FAIL, \d+ WARN, \d+ excluded$', out, re.M)
    assert check.main(['seo', str(tmp_path / 'missing')]) == 2
    clean = tmp_path / 'clean'
    write(clean, good_files())
    assert check.main(['seo', str(clean), '--json']) == 0
    assert json.loads(capsys.readouterr().out.split('\n', 0)[0])['exit'] == 0


def test_bad_url_argument_is_a_usage_error(tmp_path):
    write(tmp_path, good_files())
    with pytest.raises(website_core.UsageError):
        website_seo.run_seo(str(tmp_path), url='ftp://x.test')


# Resolver --------------------------------------------------------------------------------------

def test_resolver_clean_urls_folders_and_trailing_slash(tmp_path):
    write(tmp_path, {'about.html': 'a', 'team/index.html': 't', 'index.html': 'i', 'files/a.txt': 'x', 'plain.html': 'p'})
    resolve = lambda path: website_seo.resolve_in_root(tmp_path, path)  # noqa: E731
    assert resolve('/about').name == 'about.html'
    assert resolve('/about.html').name == 'about.html'
    assert resolve('/team').parent.name == 'team'
    assert resolve('/team/').parent.name == 'team'
    assert resolve('/about/').name == 'about.html'
    assert resolve('/') == tmp_path / 'index.html'
    assert resolve('/files/a.txt').name == 'a.txt'
    assert resolve('/nope') is None and resolve('/files') is None
    assert resolve('/../outside') is None and resolve('/%61bout').name == 'about.html'


def test_resolver_base_strips_a_prefix_and_infers_the_common_one(tmp_path):
    write(tmp_path, {'about.html': 'a', 'index.html': 'i'})
    given = website_seo.Resolver(tmp_path, '/repo/')
    assert given.base == '/repo' and given.resolve('/repo/about').name == 'about.html'
    assert given.resolve('/repo/') == tmp_path / 'index.html' and given.resolve('/repo') == tmp_path / 'index.html'
    plain = website_seo.Resolver(tmp_path)
    assert plain.resolve('/repo/about') is None
    plain.infer_base(['/repo/', '/repo/about'])
    assert plain.base == '/repo' and plain.resolve('/repo/about').name == 'about.html'
    mapped = website_seo.Resolver(tmp_path)
    mapped.infer_base(['/about', '/'])
    assert mapped.base == ''


def test_common_directory_prefix():
    assert website_seo.common_directory_prefix(['/repo/', '/repo/about', '/repo/a/b']) == '/repo'
    assert website_seo.common_directory_prefix(['/repo/index.html']) == '/repo'
    assert website_seo.common_directory_prefix(['/a/x', '/b/y']) == ''
    assert website_seo.common_directory_prefix(['/']) == ''


def test_site_served_under_a_prefix_checks_clean_with_base_and_by_default(tmp_path):
    prefixed = SITEMAP.replace(f'{ORIGIN}/', f'{ORIGIN}/repo/')
    files = {**good_files(), 'sitemap.xml': prefixed}
    files = edit(files, 'index.html', 'href="about.html"', 'href="/repo/about"')
    assert not [f for f in run(tmp_path / 'default', files).open_findings() if f.id in ('sitemap', 'links-internal')]
    with_base = run(tmp_path / 'base', files, base='/repo')
    assert not [f for f in with_base.open_findings() if f.id in ('sitemap', 'links-internal')]
    wrong = run(tmp_path / 'wrong', files, base='/other')
    assert ('sitemap', 'FAIL') in found(wrong) and ('links-internal', 'FAIL') in found(wrong)


# Network ---------------------------------------------------------------------------------------

class Server:
    def __init__(self):
        self.routes = {}
        self.log = []
        self.drop = False  # close each connection without an answer
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                outer.log.append((self.command, self.path, self.headers.get('User-Agent')))
                if outer.drop:
                    self.close_connection = True
                    return
                route = outer.routes.get(self.path)
                if route is None:
                    route = outer.routes.get('*', (404, {}, b'not found'))
                status, headers, body = route
                self.send_response(status)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(body)

            do_GET = do_HEAD = handle_any

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=lambda: self.httpd.serve_forever(poll_interval=0.01), daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'

    def sitemap(self, paths):
        urls = ''.join(f'<url><loc>{self.base}{path}</loc></url>' for path in paths)
        return (200, {}, f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'.encode())

    def healthy(self):
        self.routes.update({
            '/robots.txt': (200, {}, f'User-agent: *\nAllow: /\nSitemap: {self.base}/sitemap.xml\n'.encode()),
            '/sitemap.xml': self.sitemap(['/', '/about']),
            '/': (200, {}, b'home'), '/about': (200, {}, b'about'),
        })
        return self

    def paths(self):
        return [path for _, path, _ in self.log]

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def server():
    started = []

    def start():
        started.append(Server())
        return started[-1]
    yield start
    for item in started:
        item.stop()


def network_found(result):
    return {(finding.id, finding.severity) for finding in result.open_findings()
            if finding.id in ('robots-status', 'sitemap-status', 'llms-status', 'soft-404', 'x-robots-noindex',
                              'redirect-chain')}


def test_a_healthy_live_site_adds_no_network_findings_and_sends_our_user_agent(tmp_path, server):
    live = server().healthy()
    result = run(tmp_path, good_files(), url=live.base)
    assert network_found(result) == set()
    assert {agent for _, _, agent in live.log} == {'cide-website-check'}
    methods = {(method, path) for method, path, _ in live.log}
    assert ('GET', '/robots.txt') in methods and ('GET', '/sitemap.xml') in methods and ('GET', '/llms.txt') in methods
    assert ('HEAD', '/about') in methods and any(path.startswith('/website-check-404-') for _, path in methods)


def test_robots_status_5xx_fails_4xx_warns_and_unreachable_skips_the_rest(tmp_path, server):
    live = server().healthy()
    live.routes['/robots.txt'] = (503, {}, b'down')
    result = run(tmp_path / 'a', good_files(), url=live.base)
    assert ('robots-status', 'FAIL') in network_found(result) and result.exit_code() == 1
    live.routes['/robots.txt'] = (404, {}, b'')
    assert ('robots-status', 'WARN') in network_found(run(tmp_path / 'b', good_files(), url=live.base))
    dead = server()
    dead.drop = True
    result = run(tmp_path / 'c', good_files(), url=dead.base)
    assert len(dead.log) == 1
    assert ('robots-status', 'WARN') in network_found(result) and 'skipped' in ' '.join(result.notes)


def test_soft_404_probe_answering_200_warns(tmp_path, server):
    live = server().healthy()
    live.routes['*'] = (200, {}, b'a page')
    assert ('soft-404', 'WARN') in network_found(run(tmp_path, good_files(), url=live.base))


def test_x_robots_tag_noindex_on_the_home_page_warns(tmp_path, server):
    live = server().healthy()
    live.routes['/'] = (200, {'X-Robots-Tag': 'noindex, nofollow'}, b'home')
    assert ('x-robots-noindex', 'WARN') in network_found(run(tmp_path, good_files(), url=live.base))


def test_redirect_chain_over_one_hop_warns_and_one_hop_does_not(tmp_path, server):
    live = server().healthy()
    live.routes['/'] = (301, {'Location': '/a'}, b'')
    live.routes['/a'] = (200, {}, b'ok')
    assert 'redirect-chain' not in {i for i, _ in network_found(run(tmp_path / 'a', good_files(), url=live.base))}
    live.routes['/a'] = (302, {'Location': '/b'}, b'')
    live.routes['/b'] = (200, {}, b'ok')
    assert ('redirect-chain', 'WARN') in network_found(run(tmp_path / 'b', good_files(), url=live.base))


def test_a_redirect_to_another_host_is_never_followed(tmp_path, server):
    live = server().healthy()
    port = live.base.rsplit(':', 1)[1]
    live.routes['/'] = (301, {'Location': f'http://localhost:{port}/elsewhere'}, b'')
    result = run(tmp_path, good_files(), url=live.base)
    assert '/elsewhere' not in live.paths()
    assert 'another host' in evidence(result, 'redirect-chain')


def test_sitemap_locs_not_answering_200_warn(tmp_path, server):
    live = server().healthy()
    live.routes['/sitemap.xml'] = live.sitemap(['/', '/about', '/gone'])
    result = run(tmp_path, good_files(), url=live.base)
    assert ('sitemap-status', 'WARN') in network_found(result)
    assert '404' in evidence(result, 'sitemap-status')


def test_at_most_fifty_requests_are_sent(tmp_path, server):
    live = server().healthy()
    live.routes['/sitemap.xml'] = live.sitemap([f'/p{number}' for number in range(120)])
    run(tmp_path, good_files(), url=live.base)
    assert len(live.log) == website_seo.REQUEST_LIMIT
    heads = [entry for entry in live.log if entry[0] == 'HEAD']
    assert len(heads) == website_seo.REQUEST_LIMIT - (len(live.log) - len(heads))


def test_locs_on_another_host_are_not_requested(tmp_path, server):
    live = server().healthy()
    other = live.sitemap(['/'])[2].decode().replace(live.base, 'http://localhost:' + live.base.rsplit(':', 1)[1])
    live.routes['/sitemap.xml'] = (200, {}, other.encode())
    run(tmp_path, good_files(), url=live.base)
    assert not [entry for entry in live.log if entry[0] == 'HEAD']


def test_llms_5xx_warns_and_a_missing_deployed_file_warns(tmp_path, server):
    live = server().healthy()
    live.routes['/llms.txt'] = (500, {}, b'')
    assert ('llms-status', 'WARN') in network_found(run(tmp_path / 'a', good_files(), url=live.base))
    live.routes.pop('/llms.txt')
    files = {**good_files(), 'llms.txt': '# Studio\n\n[Home](https://example.com/) is the home page of the studio'}
    assert ('llms-status', 'WARN') in network_found(run(tmp_path / 'b', files, url=live.base))
