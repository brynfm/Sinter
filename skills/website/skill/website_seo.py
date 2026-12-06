"""Light SEO check on a built site folder (`check.py seo`); `--url` adds a few network checks.
Per-page checks take a Page; site-level checks (robots, sitemap, uniqueness, network) take a Site."""
from __future__ import annotations

import functools
import http.client
import json
import os
import re
import secrets
import urllib.error
import urllib.request
import xml.etree.ElementTree as ElementTree
import xml.parsers.expat
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator
from urllib.parse import quote, unquote, urljoin, urlsplit

import website_core
import website_design
from website_core import Finding, Hit, Loader, Page, Result, UsageError, check, clip, js_shell_facts
from website_html import Element, find_all, iter_elements, parse_html

LISTS_FILE = Path(__file__).resolve().parent / 'data' / 'seo-lists.json'

TITLE_RANGE = (30, 60)
DESCRIPTION_RANGE = (120, 160)
SERVER_RENDERED_FAIL_WORDS = website_core.JS_SHELL_WORDS
SERVER_RENDERED_WARN_WORDS = 150
SITEMAP_MAX_URLS = 50000
SITEMAP_MAX_BYTES = 50 * 1024 * 1024
SITEMAP_DEPTH = 3
LLMS_MIN_CHARS = 50

REQUEST_LIMIT = 50
REQUEST_TIMEOUT = 10
USER_AGENT = 'sinter-website-check'
MAX_REDIRECT_HOPS = 5
MAX_BODY_BYTES = 1024 * 1024
MAX_NAMED_SITEMAPS = 5
MAX_INDEX_CHILDREN = 10
REDIRECT_STATUSES = (301, 302, 303, 307, 308)

# Shared design functions carry no severity: the seo command decides (missing alt FAIL, lang WARN).
SHARED_SEVERITY = {'img-alt': 'FAIL', 'lang': 'WARN'}


@functools.lru_cache(maxsize=1)
def load_lists() -> dict:
    with open(LISTS_FILE, encoding='utf-8') as handle:
        return json.load(handle)


def fail(file: str, line: int, evidence: str) -> Hit:
    return Hit(file, line, evidence, 'FAIL')


def warn(file: str, line: int, evidence: str) -> Hit:
    return Hit(file, line, evidence, 'WARN')


# URL -> file resolver --------------------------------------------------------------------------

def _inside(root: Path, path: Path) -> bool:
    root_text, path_text = os.path.normcase(str(root)), os.path.normcase(str(path))
    return path_text == root_text or path_text.startswith(root_text.rstrip(os.sep) + os.sep)


def _listing(directory: Path, listings: dict) -> frozenset:
    """Exact names in a directory (cached per directory): existence checks are case-sensitive, as on a Linux host."""
    if directory not in listings:
        try:
            listings[directory] = frozenset(os.listdir(directory))
        except OSError:
            listings[directory] = frozenset()
    return listings[directory]


def _is_file_exact_case(root: Path, relative: str, listings: dict) -> Path | None:
    current = root
    parts = relative.split('/')
    for index, part in enumerate(parts):
        if part not in _listing(current, listings):
            return None
        current = current / part
        if index < len(parts) - 1 and not current.is_dir():
            return None
    return current if current.is_file() else None


def resolve_in_root(root: Path, decoded_path: str, listings: dict | None = None) -> Path | None:
    """File a DECODED URL path serves, folder-relative: p, p.html, p/index.html (a trailing slash tries the index
    first). Every path part must match the directory listing's case."""
    listings = {} if listings is None else listings
    path = decoded_path.replace('\\', '/')
    stripped = path.strip('/')
    if not stripped:
        candidates = ['index.html', 'index.htm']
    elif path.endswith('/'):
        candidates = [f'{stripped}/index.html', f'{stripped}/index.htm', f'{stripped}.html', stripped]
    else:
        candidates = [stripped, f'{stripped}.html', f'{stripped}.htm', f'{stripped}/index.html',
                      f'{stripped}/index.htm']
    for candidate in candidates:
        relative = os.path.normpath(candidate).replace('\\', '/')
        if relative == '..' or relative.startswith('../') or os.path.isabs(candidate) or ':' in relative.split('/')[0]:
            continue  # outside the folder (or a drive path)
        target = _is_file_exact_case(root, relative, listings)
        if target is not None:
            return target
    return None


def normalize_base(base: str | None) -> str:
    """'/repo/' form without the trailing slash: '/repo'; '' for none."""
    if not base:
        return ''
    return '/' + base.strip().strip('/') if base.strip().strip('/') else ''


def strip_base(url_path: str, base: str) -> str | None:
    """The path under base; None when the path is outside it."""
    if not base:
        return url_path
    if url_path == base:
        return '/'
    if url_path.startswith(base + '/'):
        return url_path[len(base):]
    return None


def common_directory_prefix(url_paths: list[str]) -> str:
    """Longest shared directory prefix of the paths ('/repo'), '' when none."""
    directories = []
    for url_path in url_paths:
        parts = [part for part in url_path.split('/') if part]
        directories.append(parts if url_path.endswith('/') else parts[:-1])
    if not directories:
        return ''
    shared: list[str] = []
    for column in zip(*directories):
        if len(set(column)) != 1:
            break
        shared.append(column[0])
    return '/' + '/'.join(shared) if shared else ''


class Resolver:
    """URL path -> built file. base = the path prefix the site is served under (GitHub Pages /<repo>)."""

    def __init__(self, root: Path, base: str | None = None):
        self.root = root
        self.base = normalize_base(base)
        self.base_given = bool(self.base)
        self.base_inferred = False
        self.listings: dict = {}
        self._resolved: dict = {}

    def lookup(self, decoded_path: str) -> Path | None:
        """The file a decoded path serves, no base."""
        return resolve_in_root(self.root, decoded_path, self.listings)

    def resolve(self, url_path: str, decoded: bool = False) -> Path | None:
        """Tries the path under the base first, then as given. The path is percent-encoded (a URL's) unless
        decoded; it is decoded exactly once."""
        key = (url_path, decoded)
        if key not in self._resolved:
            self._resolved[key] = self._resolve(url_path, decoded)
        return self._resolved[key]

    def _resolve(self, url_path: str, decoded: bool) -> Path | None:
        path = url_path if decoded else unquote(url_path.split('?', 1)[0].split('#', 1)[0])
        if self.base:
            stripped = strip_base(path, self.base)
            if stripped is not None:
                target = self.lookup(stripped)
                if target:
                    return target
        return self.lookup(path)

    def infer_base(self, url_paths: list[str]) -> None:
        """No --base and no path maps: strip the paths' common directory prefix, if that makes some map."""
        if self.base_given or self.base_inferred or not url_paths:
            return
        if any(self.resolve(url_path) for url_path in url_paths):  # stops at the first path that maps
            return
        prefix = common_directory_prefix(url_paths)
        if not prefix:
            return
        candidate = Resolver(self.root, prefix)
        if any(candidate.resolve(url_path) for url_path in url_paths):
            self.base = prefix
            self.base_inferred = True
            self._resolved.clear()  # earlier answers were given without the base


def normalized_page_path(url_path: str, base: str = '') -> str:
    """Comparable form of a page URL path: base, index.html, .html and the trailing slash dropped."""
    stripped = strip_base(url_path, base)
    path = url_path if stripped is None else stripped
    path = re.sub(r'/index\.html?$', '/', path)
    path = re.sub(r'\.html?$', '', path)
    return path.rstrip('/')


# robots.txt (RFC 9309) -------------------------------------------------------------------------

@dataclass
class RobotsRule:
    allow: bool
    pattern: str
    line: int
    regex: re.Pattern
    normalised: str = ''

    @property
    def length(self) -> int:
        return len(self.normalised or self.pattern)


@dataclass
class RobotsGroup:
    agents: list[str] = field(default_factory=list)
    rules: list[RobotsRule] = field(default_factory=list)


@dataclass
class RobotsFile:
    groups: list[RobotsGroup]
    sitemaps: list[tuple[int, str]]

    def groups_for(self, token: str) -> list[RobotsGroup]:
        """Groups naming the token (merged); else the `*` groups; the token `*` selects only those."""
        wanted = token.casefold()
        named = [group for group in self.groups if wanted in (agent.casefold() for agent in group.agents)]
        if named or wanted == '*':
            return named
        return [group for group in self.groups if '*' in group.agents]

    def has_named_group(self, token: str) -> bool:
        wanted = token.casefold()
        return any(wanted in (agent.casefold() for agent in group.agents) for group in self.groups)

    def match(self, token: str, path: str) -> RobotsRule | None:
        """The deciding rule: longest pattern, allow wins a tie; None = no rule matches (allowed)."""
        best: RobotsRule | None = None
        path = normalise_robots_path(path)
        for group in self.groups_for(token):
            for rule in group.rules:
                if not rule.regex.match(path):
                    continue
                if best is None or rule.length > best.length or (rule.length == best.length and rule.allow
                                                                  and not best.allow):
                    best = rule
        return best

    def is_allowed(self, token: str, path: str) -> bool:
        rule = self.match(token, path)
        return rule is None or rule.allow


_UNRESERVED = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~')


def normalise_robots_path(text: str) -> str:
    """RFC 9309: equivalent octets compare equal: %XX of an unreserved char is the char, other escapes upper-case,
    non-ASCII is UTF-8 percent-encoded."""
    def unescape(match: re.Match) -> str:
        character = chr(int(match.group(1), 16))
        return character if character in _UNRESERVED else '%' + match.group(1).upper()
    text = re.sub(r'%([0-9a-fA-F]{2})', unescape, text)
    return ''.join(character if ord(character) < 128 else quote(character) for character in text)


def _pattern_regex(pattern: str) -> re.Pattern:
    anchored = pattern.endswith('$')
    body = pattern[:-1] if anchored else pattern
    regex = ''.join('.*' if character == '*' else re.escape(character) for character in body)
    return re.compile(regex + (r'\Z' if anchored else ''), re.DOTALL)


def parse_robots(text: str) -> RobotsFile:
    """Groups = consecutive User-agent lines + their rules; lines split on CR/LF only, BOM and comments dropped."""
    if text.startswith('﻿'):
        text = text[1:]
    groups: list[RobotsGroup] = []
    sitemaps: list[tuple[int, str]] = []
    current: RobotsGroup | None = None
    collecting_agents = False
    for number, raw in enumerate(re.split(r'\r\n|\r|\n', text), start=1):
        content = raw.split('#', 1)[0].strip()
        if ':' not in content:
            continue
        field_name, value = (part.strip() for part in content.split(':', 1))
        field_name = field_name.casefold()
        if field_name == 'user-agent':
            if not collecting_agents:
                current = RobotsGroup()
                groups.append(current)
            current.agents.append(value)
            collecting_agents = True
        elif field_name in ('allow', 'disallow'):
            collecting_agents = False
            if current is not None and value:  # an empty rule matches nothing
                normalised = normalise_robots_path(value)
                current.rules.append(RobotsRule(field_name == 'allow', value, number, _pattern_regex(normalised),
                                                normalised))
        elif field_name == 'sitemap':
            sitemaps.append((number, value))
    return RobotsFile(groups, sitemaps)


# Sitemaps --------------------------------------------------------------------------------------

W3C_DATE = re.compile(r'^\d{4}(-\d{2}(-\d{2}(T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:\d{2}))?)?)?$')


@dataclass
class SitemapData:
    kind: str | None = None  # urlset | sitemapindex
    entries: list[tuple[str, str | None]] = field(default_factory=list)  # (loc, lastmod)
    error: str | None = None
    size: int = 0
    content: bytes = b''  # the XML bytes (gunzipped when the file was gzip)


def _local_name(tag: str) -> str:
    return tag.rsplit('}', 1)[-1]


GZIP_MAGIC = b'\x1f\x8b'


class _Doctype(Exception):
    pass


class _RootReached(Exception):
    pass


def has_doctype(data: bytes) -> bool:
    """Structural DOCTYPE test through expat: any encoding, stops at the root element. No entity is expanded."""
    parser = xml.parsers.expat.ParserCreate()

    def found_doctype(*args):
        raise _Doctype

    def reached_root(*args):
        raise _RootReached
    parser.StartDoctypeDeclHandler = found_doctype
    parser.StartElementHandler = reached_root
    try:
        parser.Parse(data, True)
    except _Doctype:
        return True
    except (_RootReached, xml.parsers.expat.ExpatError):
        return False
    return False


def gunzip_bounded(data: bytes, limit: int) -> bytes:
    """Gunzip at most limit + 1 bytes (a bomb stops there); ValueError when it is not gzip."""
    try:
        return zlib.decompressobj(31).decompress(data, limit + 1)
    except zlib.error as error:
        raise ValueError(f'not valid gzip: {error}') from error


def parse_sitemap(data: bytes) -> SitemapData:
    result = SitemapData(size=len(data))
    if data.startswith(GZIP_MAGIC):
        try:
            data = gunzip_bounded(data, SITEMAP_MAX_BYTES)
        except ValueError as error:
            result.error = str(error)
            return result
        result.size = len(data)
    result.content = data
    if not data.strip():
        result.error = 'empty file'
        return result
    if has_doctype(data):
        result.error = 'has a DOCTYPE: not allowed in a sitemap'
        return result
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError as error:
        result.error = f'not valid XML: {error}'
        return result
    kind = _local_name(root.tag)
    if kind not in ('urlset', 'sitemapindex'):
        result.error = f'root element is <{kind}>, need urlset or sitemapindex'
        return result
    result.kind = kind
    for child in root:
        loc = lastmod = None
        for part in child:
            name = _local_name(part.tag)
            if name == 'loc':
                loc = (part.text or '').strip()
            elif name == 'lastmod':
                lastmod = (part.text or '').strip()
        if loc:
            result.entries.append((loc, lastmod))
    return result


def entry_lines(text: str, locs: list[str]) -> list[int]:
    """Line of each loc, in document order, one forward pass (duplicate locs get their own lines)."""
    lines: list[int] = []
    cursor = 0
    line = 1
    for loc in locs:
        index = text.find(loc, cursor)
        if index < 0:
            lines.append(line)
            continue
        line += text.count('\n', cursor, index)
        lines.append(line)
        line += text.count('\n', index, index + len(loc))
        cursor = index + len(loc)
    return lines


@dataclass
class SitemapFile:
    path: Path
    display: str
    text: str
    data: SitemapData
    missing_children: list[tuple[str, int]] = field(default_factory=list)
    lines: list[int] = field(default_factory=list)  # line of each data.entries item


# Network ---------------------------------------------------------------------------------------

@dataclass
class Response:
    url: str
    status: int | None = None
    headers: dict = field(default_factory=dict)
    body: bytes = b''
    error: str | None = None
    capped: bool = False          # the request budget ran out: nothing was sent
    chain: list = field(default_factory=list)  # every URL requested, in order
    left_host: str | None = None  # the redirect that was not followed, host[:port] it named
    truncated: bool = False       # the body hit the read cap

    @property
    def hops(self) -> int:
        return max(len(self.chain) - 1, 0)

    @property
    def text(self) -> str:
        return self.body.decode('utf-8-sig', errors='replace')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # the 3xx surfaces as an HTTPError: redirects are followed by hand, host-checked


def _origin_key(url: str) -> tuple[str, int | None] | None:
    """(host, port) with the scheme's default port (80, 443) as no port: http -> https on a host is the same site."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except ValueError:
        return None
    if not host:
        return None
    return host.casefold(), None if port in (None, 80, 443) else port


def same_host(first: str, second: str) -> bool:
    one, two = _origin_key(first), _origin_key(second)
    return one is not None and one == two


class Fetcher:
    """urllib with a request budget, a timeout, our User-Agent; redirects followed by hand, never off-host."""

    def __init__(self, base_url: str, limit: int = REQUEST_LIMIT, timeout: float = REQUEST_TIMEOUT):
        self.base_url = base_url
        self.limit = limit
        self.timeout = timeout
        self.count = 0
        handlers: list = [_NoRedirect()]
        if urlsplit(base_url).hostname in ('127.0.0.1', 'localhost', '::1'):
            handlers.insert(0, urllib.request.ProxyHandler({}))  # a system proxy must not see loopback
        self.opener = urllib.request.build_opener(*handlers)

    @property
    def remaining(self) -> int:
        return self.limit - self.count

    def once(self, url: str, method: str, max_bytes: int = MAX_BODY_BYTES) -> Response:
        if self.count >= self.limit:
            return Response(url, error='request cap reached', capped=True, chain=[url])
        self.count += 1
        request = urllib.request.Request(url, method=method, headers={'User-Agent': USER_AGENT})
        response = Response(url, chain=[url])
        try:
            with self.opener.open(request, timeout=self.timeout) as opened:
                response.status = opened.status
                response.headers = {key.lower(): value for key, value in opened.headers.items()}
                if method != 'HEAD':
                    self._read_body(response, opened, max_bytes)
        except urllib.error.HTTPError as error:
            response.status = error.code
            response.headers = {key.lower(): value for key, value in error.headers.items()}
            if method != 'HEAD':
                try:  # a failing read here would escape the sibling handlers below
                    self._read_body(response, error, max_bytes)
                except (OSError, http.client.HTTPException):
                    response.body = b''
        except urllib.error.URLError as error:
            response.error = str(error.reason)
        except (OSError, ValueError, http.client.HTTPException) as error:
            response.error = str(error) or type(error).__name__
        return response

    @staticmethod
    def _read_body(response: Response, stream, max_bytes: int) -> None:
        body = stream.read(max_bytes + 1)
        response.truncated = len(body) > max_bytes
        response.body = body[:max_bytes]

    def get(self, url: str, method: str = 'GET', follow: bool = True, max_bytes: int = MAX_BODY_BYTES) -> Response:
        response = self.once(url, method, max_bytes)
        chain = list(response.chain)
        while follow and response.status in REDIRECT_STATUSES and response.headers.get('location'):
            target = urljoin(chain[-1], response.headers['location'])
            if not same_host(self.base_url, target):
                response.left_host = urlsplit(target).netloc
                break
            if len(chain) > MAX_REDIRECT_HOPS:
                break
            response = self.once(target, method, max_bytes)
            chain.append(target)
            if response.capped:
                break
        response.chain = chain
        return response


@dataclass
class NetworkFacts:
    base_url: str
    robots: Response | None = None
    sitemaps: list[Response] = field(default_factory=list)
    llms: Response | None = None
    probe: Response | None = None
    home: Response | None = None
    heads: list[Response] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    requests: int = 0
    sitemap_problems: list[tuple[str, str]] = field(default_factory=list)  # (url, why it could not be read)


def _decode_sitemap_locs(response: Response, facts: 'NetworkFacts | None' = None) -> SitemapData | None:
    if response.status != 200:
        return None
    data = parse_sitemap(response.body)
    if data.error and facts is not None:
        why = f'cut at the {SITEMAP_MAX_BYTES // (1024 * 1024)} MB limit, ' if response.truncated else ''
        facts.sitemap_problems.append((response.url, f'sitemap could not be read ({why}{data.error}): '
                                                    'its URLs were not checked'))
    return data


def probe_network(site: 'Site', fetcher: Fetcher) -> NetworkFacts:
    """The fixed requests first (robots, its sitemaps, llms, soft-404 probe, home), then HEAD sitemap locs."""
    facts = NetworkFacts(fetcher.base_url)
    parts = urlsplit(fetcher.base_url)
    origin = f'{parts.scheme}://{parts.netloc}'
    base_path = parts.path.rstrip('/')  # a project site (/repo): sitemap and llms.txt live under it, robots.txt does not
    facts.robots = fetcher.get(origin + '/robots.txt')
    if facts.robots.status is None and not facts.robots.capped:
        facts.notes.append(f'network: {origin} unreachable ({facts.robots.error}); other network checks skipped')
        facts.requests = fetcher.count
        return facts
    named = []
    if facts.robots.status == 200:
        named = [value for _, value in parse_robots(facts.robots.text).sitemaps
                 if urlsplit(value).scheme in ('http', 'https') and same_host(fetcher.base_url, value)]
    if not named:
        named = [origin + base_path + '/sitemap.xml']
    remote_locs: list[str] = []
    for sitemap_url in named[:MAX_NAMED_SITEMAPS]:
        response = fetcher.get(sitemap_url, max_bytes=SITEMAP_MAX_BYTES)
        facts.sitemaps.append(response)
        data = _decode_sitemap_locs(response, facts)
        if data is None or data.error:
            continue
        if data.kind == 'sitemapindex':
            for child_url, _ in data.entries[:MAX_INDEX_CHILDREN]:
                if not same_host(fetcher.base_url, child_url):
                    continue
                child = fetcher.get(child_url, max_bytes=SITEMAP_MAX_BYTES)
                facts.sitemaps.append(child)
                child_data = _decode_sitemap_locs(child, facts)
                if child_data and not child_data.error and child_data.kind == 'urlset':
                    remote_locs.extend(loc for loc, _ in child_data.entries)
        else:
            remote_locs.extend(loc for loc, _ in data.entries)
    facts.llms = fetcher.get(origin + base_path + '/llms.txt')
    facts.probe = fetcher.get(fetcher.base_url.rstrip('/') + '/website-check-404-' + secrets.token_hex(4))
    facts.home = fetcher.get(fetcher.base_url)
    candidates = remote_locs or [loc for sitemap in site.sitemaps if sitemap.data.kind == 'urlset'
                                 for loc, _ in sitemap.data.entries]
    seen: set[str] = set()
    for loc in candidates:
        if fetcher.remaining <= 0:
            break
        if loc in seen or not same_host(fetcher.base_url, loc):
            continue
        seen.add(loc)
        head = fetcher.get(loc, method='HEAD', follow=False)
        if head.status in (405, 501):  # some servers refuse HEAD: ask once with GET (counts to the cap)
            head = fetcher.get(loc, method='GET', follow=False)
        facts.heads.append(head)
    facts.requests = fetcher.count
    return facts


# Site model ------------------------------------------------------------------------------------

@dataclass
class Site:
    root: Path
    resolver: Resolver
    pages: list[Page]
    lists: dict
    url: str | None = None
    robots_text: str | None = None
    robots: RobotsFile | None = None
    sitemaps: list[SitemapFile] = field(default_factory=list)
    unmapped_sitemaps: list[tuple[int, str]] = field(default_factory=list)  # robots.txt Sitemap lines, no file
    llms_text: str | None = None
    network: NetworkFacts | None = None
    page_by_path: dict = field(default_factory=dict)
    _anchors: dict = field(default_factory=dict)

    def anchors(self, page: Page) -> set[str]:
        if page.file not in self._anchors:
            names = set()
            for element in iter_elements(page.document):
                for key in ('id', 'name'):
                    if element.attrs.get(key):
                        names.add(element.attrs[key])
            self._anchors[page.file] = names
        return self._anchors[page.file]


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return None


def _load_sitemaps(site: Site) -> None:
    """sitemap.xml and the sitemaps robots.txt names, then the children of any index, as local files."""
    queue: list[Path] = []
    default = site.root / 'sitemap.xml'
    if default.is_file():
        queue.append(default)
    if site.robots:
        for number, value in site.robots.sitemaps:
            path = urlsplit(value).path or '/'
            sibling = site.root / path.rsplit('/', 1)[-1]
            target = site.resolver.resolve(path) or (sibling if sibling.is_file() else None)
            if target is None:
                site.unmapped_sitemaps.append((number, value))
            elif target not in queue:
                queue.append(target)
    visited: set[Path] = set()
    locs: list[str] = []
    for _ in range(SITEMAP_DEPTH):
        parsed_now: list[SitemapFile] = []
        for path in queue:
            if path in visited:
                continue
            visited.add(path)
            size = path.stat().st_size
            with open(path, 'rb') as handle:
                data = handle.read(SITEMAP_MAX_BYTES + 1)
            parsed = parse_sitemap(data)
            if not data.startswith(GZIP_MAGIC):
                parsed.size = size  # a gzipped file keeps its unpacked size
            text = parsed.content.decode('utf-8-sig', errors='replace')
            sitemap = SitemapFile(path, website_core.display_path(path, site.root), text, parsed,
                                  lines=entry_lines(text, [loc for loc, _ in parsed.entries]))
            site.sitemaps.append(sitemap)
            parsed_now.append(sitemap)
            locs.extend(urlsplit(loc).path or '/' for loc, _ in parsed.entries)
        site.resolver.infer_base(locs)
        queue = []
        for sitemap in parsed_now:
            if sitemap.data.kind != 'sitemapindex':
                continue
            for (loc, _), line in zip(sitemap.data.entries, sitemap.lines):
                target = site.resolver.resolve(urlsplit(loc).path or '/')
                if target is None:
                    sitemap.missing_children.append((loc, line))
                else:
                    queue.append(target)
        if not queue:
            break


def build_site(root: Path, base: str | None, url: str | None) -> tuple[Site, Loader]:
    loader = Loader(root, [])
    html_files, _ = website_core.discover([root], loader)
    pages: list[Page] = []
    for path in html_files:
        text = loader.read(path)
        if text is None:
            continue
        display = loader.display(path)
        document = parse_html(text, display)
        if not website_core.is_page(document):  # a partial or fragment, not a page
            continue
        for line, message in document.errors:
            loader.findings.append(Finding('parse-error', 'warn', 'WARN', display, line, message))
        pages.append(Page(display, 'page', root, path, document))
    site = Site(root, Resolver(root, base), pages, load_lists(), url)
    site.page_by_path = {page.path: page for page in pages}
    robots_file = root / 'robots.txt'
    if robots_file.is_file():
        site.robots_text = _read_text(robots_file)
        site.robots = parse_robots(site.robots_text or '')
    llms_file = root / 'llms.txt'
    if llms_file.is_file():
        site.llms_text = _read_text(llms_file)
    _load_sitemaps(site)
    return site, loader


# Registration ----------------------------------------------------------------------------------

SITE_FUNCTIONS: set = set()


def site_check(check_id: str) -> Callable:
    """Register a check that sees the whole Site (cross-page, files beside the pages, network)."""
    def register(function):
        SITE_FUNCTIONS.add(function)
        return check(check_id, 'seo', scopes=('page',), command='seo')(function)
    return register


def page_check(check_id: str, content: bool = False) -> Callable:
    return check(check_id, 'seo', scopes=('page',), command='seo', content=content)


# Shared with design: one function each, both commands.
check('img-alt', 'seo', scopes=('page',), command='seo', content=True)(website_design.img_alt)
check('lang', 'seo', scopes=('page',), command='seo')(website_design.lang)


# Page helpers ----------------------------------------------------------------------------------

def meta_content(page: Page, *names: str) -> tuple[Element, str] | None:
    """First <meta name|property=...> among the names (case-insensitive) and its content."""
    wanted = {name.lower() for name in names}
    for element in find_all(page.document, 'meta'):
        key = (element.attrs.get('name') or element.attrs.get('property') or '').strip().lower()
        if key in wanted:
            return element, element.attrs.get('content', '').strip()
    return None


def title_element(page: Page) -> Element | None:
    for element in find_all(page.document, 'title'):
        if not any(ancestor.tag == 'svg' for ancestor in element.ancestors()):
            return element
    return None


def page_title(page: Page) -> str:
    return page.document.title or ''


def robots_metas(page: Page) -> list[tuple[Element, str]]:
    """Every <meta name=robots|googlebot>: all of them apply, not only the first."""
    found = []
    for element in find_all(page.document, 'meta'):
        if (element.attrs.get('name') or '').strip().lower() in ('robots', 'googlebot'):
            found.append((element, element.attrs.get('content', '').strip()))
    return found


def _says_noindex(content: str) -> bool:
    tokens = {token.strip() for token in content.lower().split(',')}
    return 'noindex' in tokens or 'none' in tokens


def noindex_meta(page: Page) -> tuple[Element, str] | None:
    """The first robots/googlebot meta that says noindex."""
    return next((item for item in robots_metas(page) if _says_noindex(item[1])), None)


def has_noindex(page: Page) -> bool:
    return noindex_meta(page) is not None


def canonical_link(page: Page) -> Element | None:
    for element in find_all(page.document, 'link'):
        if 'canonical' in element.attrs.get('rel', '').lower().split():
            return element
    return None


def page_url_path(page: Page) -> str:
    return '/' + page.file


# Site-level text checks ------------------------------------------------------------------------

DUPLICATE_FILES_SHOWN = 5


def _duplicate_text(what: str, places: list[tuple[str, int]], text: str = '') -> str:
    """One finding per duplicated value, on its first page: the count and the other files."""
    others = [file for file, _ in places[1:]]
    shown = ', '.join(others[:DUPLICATE_FILES_SHOWN])
    more = len(others) - DUPLICATE_FILES_SHOWN
    return (f'same {what} on {len(places)} pages, also {shown}' + (f' and {more} more' if more > 0 else '')
            + (f': {text}' if text else ''))

@site_check('title')
def title_check(site: Site) -> Iterator[Hit]:
    """Present (FAIL), 30-60 chars, unique across pages."""
    seen: dict[str, list[tuple[str, int]]] = {}
    texts: dict[str, str] = {}
    for page in site.pages:
        element = title_element(page)
        text = page_title(page)
        line = element.line if element else 1
        if not text:
            yield fail(page.file, line, '<title> missing or empty')
            continue
        low, high = TITLE_RANGE
        if not low <= len(text) <= high:
            yield warn(page.file, line, f'title is {len(text)} chars (aim {low}-{high}): {text}')
        key = text.casefold()
        seen.setdefault(key, []).append((page.file, line))
        texts.setdefault(key, text)
    for key, places in seen.items():
        if len(places) > 1:
            yield warn(places[0][0], places[0][1], _duplicate_text('title', places, texts[key]))


@site_check('description')
def description_check(site: Site) -> Iterator[Hit]:
    """Present, 120-160 chars, unique, not starting with the title."""
    seen: dict[str, list[tuple[str, int]]] = {}
    for page in site.pages:
        found = meta_content(page, 'description')
        if not found or not found[1]:
            yield warn(page.file, found[0].line if found else 1, 'meta description missing or empty')
            continue
        element, text = found
        low, high = DESCRIPTION_RANGE
        if not low <= len(text) <= high:
            yield warn(page.file, element.line, f'description is {len(text)} chars (aim {low}-{high})')
        title = page_title(page)
        if title and text.casefold().startswith(title.casefold()):
            yield warn(page.file, element.line, 'description starts with the title: say something new')
        seen.setdefault(text.casefold(), []).append((page.file, element.line))
    for places in seen.values():
        if len(places) > 1:
            yield warn(places[0][0], places[0][1], _duplicate_text('description', places))


# Per-page checks -------------------------------------------------------------------------------

@page_check('h1-one', content=True)
def h1_one(page: Page) -> Iterator[Hit]:
    headings = [element for element in find_all(page.document, 'h1') if element.text_content().strip()]
    if not headings:
        yield warn(page.file, 1, 'no <h1>')
    elif len(headings) > 1:
        yield warn(page.file, headings[1].line, f'{len(headings)} <h1> elements: use one')


@page_check('heading-skip', content=True)
def heading_skip(page: Page) -> Iterator[Hit]:
    previous = 0
    for element in iter_elements(page.document):
        if not re.fullmatch(r'h[1-6]', element.tag):
            continue
        level = int(element.tag[1])
        if previous and level > previous + 1:
            yield warn(page.file, element.line, f'<h{previous}> then <h{level}>: a level is skipped')
        previous = level


@page_check('canonical')
def canonical(page: Page) -> Iterator[Hit]:
    link = canonical_link(page)
    if link is None:
        yield warn(page.file, 1, 'no <link rel="canonical">')
        return
    href = link.attrs.get('href', '').strip()
    parts = urlsplit(href)
    if not (parts.scheme and parts.netloc):
        yield warn(page.file, link.line, f'canonical is not an absolute URL: {href}')


@page_check('noindex')
def noindex(page: Page) -> Iterator[Hit]:
    found = noindex_meta(page)
    if found:
        element, content = found
        yield warn(page.file, element.line, f'meta robots "{content}": is hiding this page intended?')


@page_check('viewport')
def viewport(page: Page) -> Iterator[Hit]:
    if meta_content(page, 'viewport') is None:
        yield warn(page.file, 1, 'no <meta name="viewport">')


@page_check('og')
def open_graph(page: Page) -> Iterator[Hit]:
    properties = {}
    for element in find_all(page.document, 'meta'):
        key = (element.attrs.get('property') or element.attrs.get('name') or '').strip().lower()
        if key.startswith('og:'):
            properties[key] = (element, element.attrs.get('content', '').strip())
    missing = [name for name in ('og:title', 'og:description', 'og:image', 'og:url')
               if not properties.get(name, (None, ''))[1]]
    if missing:
        yield warn(page.file, 1, 'missing ' + ', '.join(missing))
    image = properties.get('og:image')
    if image and image[1]:
        parts = urlsplit(image[1])
        if not (parts.scheme and parts.netloc):
            yield warn(page.file, image[0].line, f'og:image is not an absolute URL: {image[1]}')


@page_check('twitter-card')
def twitter_card(page: Page) -> Iterator[Hit]:
    if meta_content(page, 'twitter:card') is None:
        yield warn(page.file, 1, 'no twitter:card meta')


_FILENAME_ALT = re.compile(r'^[\w\- ]*\.(png|jpe?g|gif|webp|svg|avif|bmp|ico)$|^(img|image|dsc|screenshot)[-_ ]?\d+$',
                           re.IGNORECASE)
_VAGUE_ALT = frozenset({'image', 'img', 'photo', 'picture', 'graphic', 'icon', 'logo image', 'banner'})


@page_check('img-alt-weak', content=True)
def img_alt_weak(page: Page) -> Iterator[Hit]:
    """alt that is a filename or a generic word says nothing; alt="" (decorative) is fine."""
    for image in find_all(page.document, 'img'):
        alt = image.attrs.get('alt', '').strip()
        if alt and (_FILENAME_ALT.match(alt) or alt.casefold() in _VAGUE_ALT):
            yield warn(page.file, image.line, f'alt "{alt}" describes nothing: {image.attrs.get("src", "")}')


@page_check('img-dims', content=True)
def img_dims(page: Page) -> Iterator[Hit]:
    for image in find_all(page.document, 'img'):
        if not (image.attrs.get('width') and image.attrs.get('height')):
            yield warn(page.file, image.line, f'<img src="{image.attrs.get("src", "")}"> needs width and height')


_EXTERNAL_SCHEMES = re.compile(r'^[a-z][a-z0-9+.\-]*:', re.IGNORECASE)


def link_target(site: Site, page: Page, href: str) -> tuple[str, Path | None] | None:
    """(fragment, file) for an internal href; file None = missing; None = not an internal link."""
    href = href.strip()
    if not href:
        return None
    if href.startswith('//'):
        return None
    if _EXTERNAL_SCHEMES.match(href):
        parts = urlsplit(href)
        if parts.scheme not in ('http', 'https') or not site.url or not same_host(site.url, href):
            return None
        href = parts.path or '/'
        if parts.fragment:
            href += '#' + parts.fragment
    parts = urlsplit(href)
    fragment = unquote(parts.fragment)
    path = unquote(parts.path)  # decoded once: the resolver is given decoded paths below
    if not path:
        return fragment, page.path
    if path.startswith('/'):
        return fragment, site.resolver.resolve(path, decoded=True)
    joined = Path(os.path.normpath(page.path.parent / path))
    if not _inside(site.root, joined):
        return None
    relative = '/' + joined.relative_to(site.root).as_posix()
    if path.endswith('/') or path.rsplit('/', 1)[-1] in ('.', '..'):
        relative += '/'
    return fragment, site.resolver.lookup(relative)


@site_check('links-internal')
def links_internal(site: Site) -> Iterator[Hit]:
    """href to a file that is not in the folder FAIL; #anchor to an id that is not there WARN."""
    for page in site.pages:
        if website_core.is_js_shell(page.document):
            continue
        for element in find_all(page.document, 'a'):
            href = element.attrs.get('href')
            if href is None:
                continue
            target = link_target(site, page, href)
            if target is None:
                continue
            fragment, file = target
            if file is None:
                yield fail(page.file, element.line, f'href="{clip(href, 100)}": no such file in the folder')
                continue
            if fragment and fragment.lower() != 'top':
                destination = site.page_by_path.get(file)
                if destination is not None and fragment not in site.anchors(destination):
                    yield warn(page.file, element.line, f'href="{clip(href, 100)}": no element with id "{fragment}"')


# JSON-LD ---------------------------------------------------------------------------------------

_SCHEMA_CONTEXTS = ('https://schema.org', 'http://schema.org')


def _context_ok(context) -> bool:
    if isinstance(context, str):
        return context.rstrip('/').lower() in _SCHEMA_CONTEXTS
    if isinstance(context, dict):
        return _context_ok(context.get('@vocab', ''))
    if isinstance(context, list):
        return any(_context_ok(item) for item in context)
    return False


def _type_names(node: dict) -> list[str]:
    value = node.get('@type')
    values = value if isinstance(value, list) else [value]
    names = []
    for item in values:
        if isinstance(item, str):
            names.append(re.split(r'[/:#]', item.strip())[-1])
    return names


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _nodes(value) -> Iterator[dict]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _nodes(item)
    elif isinstance(value, list):
        for item in value:
            yield from _nodes(item)


def _root_hits(page: Page, line: int, roots: list, retired: dict, faq: dict, placeholders: list,
               patterns: list) -> Iterator[Hit]:
    for root in roots:
        context_ok = _context_ok(root.get('@context'))
        if '@context' not in root:
            yield warn(page.file, line, 'ld+json has no @context (need https://schema.org)')
        elif not context_ok:
            yield warn(page.file, line, f'@context is not schema.org: {clip(str(root["@context"]), 80)}')
        if '@graph' in root:
            if not isinstance(root['@graph'], list) or not all(isinstance(item, dict) for item in root['@graph']):
                yield warn(page.file, line, '@graph must be a list of objects')
            else:
                for item in root['@graph']:
                    if '@type' not in item:
                        yield warn(page.file, line, f'@graph item without @type: {clip(str(item)[:80])}')
        elif '@type' not in root:
            yield warn(page.file, line, 'ld+json has no @type')
        for text in _strings(root):
            lowered = text.lower()
            bad = next((mark for mark in placeholders if mark in lowered), None)
            if bad is None:
                match = next((pattern.search(text) for pattern in patterns if pattern.search(text)), None)
                bad = match.group(0) if match else None
            if bad:
                yield fail(page.file, line, f'ld+json placeholder left in: "{bad}"')
                break
        for node in _nodes(root):
            for name in _type_names(node):
                if name in retired:
                    yield fail(page.file, line, f'@type {name} is retired: {retired[name]}')
                elif name == faq['type']:
                    yield warn(page.file, line, f'@type FAQPage: {faq["note"]}')


@page_check('jsonld')
def jsonld(page: Page) -> Iterator[Hit]:
    lists = load_lists()
    retired = {item['type']: item['note'] for item in lists['retired_schema_types']['items']}
    faq = lists['faq_retired']
    placeholders = [text.lower() for text in lists['placeholder_strings']['items']]
    patterns = [re.compile(pattern) for pattern in lists['placeholder_strings']['patterns']]
    for script in find_all(page.document, 'script'):
        if not script.attrs.get('type', '').lower().startswith('application/ld+json'):
            continue
        line = script.line
        try:
            data = json.loads(script.text_content())
        except RecursionError:
            yield fail(page.file, line, 'ld+json is nested too deeply to read')
            continue
        except ValueError as error:
            yield fail(page.file, line, f'ld+json does not parse: {error}')
            continue
        roots = data if isinstance(data, list) else [data]
        if not all(isinstance(root, dict) for root in roots):
            yield warn(page.file, line, 'ld+json must be an object or a list of objects')
            continue
        try:  # a deeply nested document overflows the recursive walkers: that script fails, the run goes on
            hits = list(_root_hits(page, line, roots, retired, faq, placeholders, patterns))
        except RecursionError:
            yield fail(page.file, line, 'ld+json is nested too deeply to read')
            continue
        yield from hits


# a script that builds the page: a hashed or bundle file name, or a framework's build folder
_BUNDLE_SOURCE = re.compile(r'(?:bundle|chunk)[\w.-]*\.m?js\b|[.-](?=[\w-]*\d)[\w-]{8,}\.m?js\b|/_next/|/_nuxt/',
                            re.IGNORECASE)


def _client_bundle(page: Page) -> str | None:
    for script in find_all(page.document, 'script'):
        source = script.attrs.get('src', '')
        if script.attrs.get('type', '').strip().lower() == 'module':
            return '<script type="module">'
        if _BUNDLE_SOURCE.search(source):
            return f'<script src="{clip(source, 60)}">'
    return None


@page_check('server-rendered')
def server_rendered(page: Page) -> Iterator[Hit]:
    """FAIL: a JS shell. WARN: thin HTML with a shell marker or a client bundle; a short static page is fine."""
    facts = js_shell_facts(page.document)
    if facts.words < SERVER_RENDERED_FAIL_WORDS and facts.marker:
        yield fail(page.file, 1, f'{facts.words} words in the HTML and {facts.marker}: crawlers see an empty page')
    elif facts.words < SERVER_RENDERED_WARN_WORDS:
        sign = facts.marker or _client_bundle(page)
        if sign:
            yield warn(page.file, 1, f'only {facts.words} words in the HTML (aim {SERVER_RENDERED_WARN_WORDS}+) '
                                     f'and {sign}: the rest may need JavaScript')


@site_check('canonical-noindex')
def canonical_noindex(site: Site) -> Iterator[Hit]:
    """noindex plus a canonical that names another page: the two contradict (FAIL)."""
    base = site.resolver.base
    own_host = urlsplit(site.url).hostname if site.url else None
    for page in site.pages:
        link = canonical_link(page)
        if link is None or not has_noindex(page):
            continue
        href = link.attrs.get('href', '').strip()
        parts = urlsplit(href)
        if parts.scheme and parts.netloc:
            elsewhere = bool(own_host and parts.hostname and parts.hostname.lower() != own_host.lower())
            target_path = parts.path or '/'
        else:
            elsewhere = False
            target_path = urljoin(page_url_path(page), href)
        if normalized_page_path(target_path, base) != normalized_page_path(page_url_path(page), base):
            elsewhere = True
        if elsewhere:
            yield fail(page.file, link.line, f'noindex but canonical is {href}: pick one')


# robots.txt, sitemap, llms ---------------------------------------------------------------------

@site_check('robots')
def robots_check(site: Site) -> Iterator[Hit]:
    if site.robots is None:
        yield warn('robots.txt', 1, 'no robots.txt in the folder')
        return
    rule = site.robots.match('*', '/')
    if rule is not None and not rule.allow:
        yield fail('robots.txt', rule.line, f'Disallow: {rule.pattern} blocks the whole site for crawlers without '
                                    'their own group (User-agent: *)')
    for number, value in site.robots.sitemaps:
        parts = urlsplit(value)
        if not (parts.scheme in ('http', 'https') and parts.netloc):
            yield warn('robots.txt', number, f'Sitemap line is not an absolute URL: {value}')


@site_check('ai-crawlers')
def ai_crawlers(site: Site) -> Iterator[Hit]:
    """A search-role AI bot named in robots.txt and blocked at the root: it will not cite the site."""
    if site.robots is None:
        return
    for crawler in site.lists['ai_crawlers']['items']:
        if crawler['role'] != 'search' or not site.robots.has_named_group(crawler['token']):
            continue
        rule = site.robots.match(crawler['token'], '/')
        if rule is not None and not rule.allow:
            yield warn('robots.txt', rule.line,
                       f'{crawler["token"]} ({crawler["vendor"]} search) is blocked at /: no citations from it')


def _mapped_locs(site: Site, sitemap: SitemapFile) -> Iterator[tuple[str, str | None, Path | None, int]]:
    for (loc, lastmod), line in zip(sitemap.data.entries, sitemap.lines):
        yield loc, lastmod, site.resolver.resolve(urlsplit(loc).path or '/'), line


@site_check('sitemap')
def sitemap_check(site: Site) -> Iterator[Hit]:
    if not site.sitemaps and not site.unmapped_sitemaps:
        yield warn('sitemap.xml', 1, 'no sitemap.xml in the folder')
        return
    for number, value in site.unmapped_sitemaps:
        yield warn('robots.txt', number, f'names {value}: no such file in the folder')
    covered: set[Path] = set()
    for sitemap in site.sitemaps:
        data = sitemap.data
        if data.error:
            yield fail(sitemap.display, 1, f'sitemap invalid: {data.error}')
            continue
        if data.size > SITEMAP_MAX_BYTES:
            yield warn(sitemap.display, 1, f'{data.size} bytes, over the {SITEMAP_MAX_BYTES // (1024 * 1024)} MB limit')
        if len(data.entries) > SITEMAP_MAX_URLS:
            yield warn(sitemap.display, 1, f'{len(data.entries)} entries, over the {SITEMAP_MAX_URLS} limit')
        for loc, line in sitemap.missing_children:
            yield fail(sitemap.display, line, f'{loc}: no such sitemap file in the folder')
        lastmods = []
        for loc, lastmod, target, line in _mapped_locs(site, sitemap):
            if data.kind == 'urlset':
                if not (urlsplit(loc).scheme and urlsplit(loc).netloc):
                    yield warn(sitemap.display, line, f'loc is not an absolute URL: {loc}')
                if target is None:
                    yield fail(sitemap.display, line, f'{loc}: no file in the folder serves this URL')
                else:
                    covered.add(target)
            if lastmod is not None:
                lastmods.append(lastmod)
                if not W3C_DATE.match(lastmod):
                    yield warn(sitemap.display, line, f'lastmod "{lastmod}" is not a W3C date')
        if len(lastmods) >= 2 and len(set(lastmods)) == 1:
            yield warn(sitemap.display, 1, f'every lastmod is {lastmods[0]}: set the real change date or drop it')
    if any(sitemap.data.kind == 'urlset' for sitemap in site.sitemaps):
        for page in site.pages:
            if page.path in covered or has_noindex(page) or page.path.stem == '404':
                continue
            yield warn(page.file, 1, 'built page is not in the sitemap')


@site_check('llms')
def llms_check(site: Site) -> Iterator[Hit]:
    """Only when llms.txt exists (Google gives it no weight): H1, a markdown link, 50+ chars."""
    text = site.llms_text
    if text is None:
        return
    if re.match(r'\s*<(!doctype|html)', text, re.IGNORECASE):
        yield warn('llms.txt', 1, 'llms.txt is an HTML page')
        return
    if not re.search(r'^\s*#\s+\S', text, re.MULTILINE):
        yield warn('llms.txt', 1, 'no "# Title" H1 line')
    if not re.search(r'\[[^\]]+\]\([^)]+\)', text):
        yield warn('llms.txt', 1, 'no markdown link')
    if len(text.strip()) < LLMS_MIN_CHARS:
        yield warn('llms.txt', 1, f'only {len(text.strip())} chars (need {LLMS_MIN_CHARS}+)')


# Network checks (--url) ------------------------------------------------------------------------

def _describe(response: Response) -> str:
    if response.status is None:
        return response.error or 'no answer'
    location = response.headers.get('location')
    return f'{response.status}' + (f' -> {location}' if location else '')


@site_check('robots-status')
def robots_status(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None or facts.robots is None or facts.robots.capped:
        return
    response = facts.robots
    url = response.url
    if response.status is None:
        yield warn(url, 1, f'robots.txt unreachable: {response.error}')
    elif response.status >= 500:
        yield fail(url, 1, f'robots.txt answers {response.status}: crawlers treat the whole site as blocked')
    elif response.status >= 400:
        yield warn(url, 1, f'robots.txt answers {response.status}: crawlers allow everything')


@site_check('sitemap-status')
def sitemap_status(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None:
        return
    for response in facts.sitemaps + facts.heads:
        if response.capped:
            continue
        if response.status != 200:
            yield warn(response.url, 1, f'answers {_describe(response)}')
    for url, problem in facts.sitemap_problems:
        yield warn(url, 1, problem)


@site_check('llms-status')
def llms_status(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None or facts.llms is None or facts.llms.capped:
        return
    response = facts.llms
    if response.status is None or response.status >= 500:
        yield warn(response.url, 1, f'llms.txt answers {_describe(response)}')
    elif response.status >= 400 and site.llms_text is not None:
        yield warn(response.url, 1, f'llms.txt is in the folder but the site answers {response.status}')


@site_check('soft-404')
def soft_404(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None or facts.probe is None or facts.probe.capped:
        return
    if facts.probe.status == 200:
        yield warn(facts.probe.url, 1, 'an unknown URL answers 200: missing pages look real to crawlers')


@site_check('x-robots-noindex')
def x_robots_noindex(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None or facts.home is None or facts.home.capped:
        return
    value = facts.home.headers.get('x-robots-tag', '')
    if re.search(r'\b(noindex|none)\b', value, re.IGNORECASE):
        yield warn(facts.home.url, 1, f'X-Robots-Tag: {value}: the home page asks not to be indexed')


@site_check('redirect-chain')
def redirect_chain(site: Site) -> Iterator[Hit]:
    facts = site.network
    if facts is None:
        return
    for response in (facts.home, facts.robots):
        if response is None or response.capped:
            continue
        if response.hops > 1:
            yield warn(response.chain[0], 1, f'{response.hops} redirects: ' + ' -> '.join(response.chain))
        if response.left_host:
            yield warn(response.chain[0], 1, f'redirects to another host or port ({response.left_host}), not followed: '
                                              'check that host')


# Runner ----------------------------------------------------------------------------------------

def _seo_kinds() -> dict[str, str]:
    kinds = {info.id: info.kind for info in website_core.registry('seo')}
    for check_id, kind in website_core.known_kinds().items():
        kinds.setdefault(check_id, kind)
    return kinds


def _hit_to_finding(info, hit: Hit) -> Finding:
    severity = hit.severity or SHARED_SEVERITY.get(info.id, 'WARN')
    return Finding(info.id, 'seo', severity, hit.file, hit.line, clip(hit.evidence))


def run_seo(folder: str, base: str | None = None, url: str | None = None,
            fetcher: Fetcher | None = None) -> Result:
    root = Path(os.path.abspath(folder))
    if not root.is_dir():
        raise UsageError(f'no such folder: {folder}')
    if url is not None:
        try:
            parts = urlsplit(url)
            parts.port  # noqa: B018 -- raises ValueError for a bad port
        except ValueError as error:
            raise UsageError(f'--url is not a valid URL ({error}): {url}') from error
        if parts.scheme not in ('http', 'https') or not parts.netloc:
            raise UsageError(f'--url needs an http(s) base URL: {url}')
    site, loader = build_site(root, base, url)
    notes: list[str] = []
    if url:
        site.network = probe_network(site, fetcher or Fetcher(url))
        notes.extend(site.network.notes)
    if not site.pages:
        notes.append(f'no HTML pages found in {folder} (files without a doctype, html, head, title, body, meta or h1 '
                     'are skipped as fragments)')
    kinds = _seo_kinds()

    confirms: dict[str, list] = {}
    findings: dict[tuple, Finding] = {}

    def add(finding: Finding) -> None:
        findings.setdefault(finding.key(), finding)

    for finding in loader.findings:
        add(finding)
    for page in site.pages:
        accepted, refusals = website_core.parse_in_file(page.file, page.document.comments, kinds)
        confirms[page.file] = [waiver for waiver in accepted if waiver.action == 'confirm']
        for refusal in refusals:
            add(refusal)
    for info in website_core.registry('seo'):
        if info.function in SITE_FUNCTIONS:
            for hit in info.function(site) or ():
                add(_hit_to_finding(info, hit))
            continue
        for page in site.pages:
            if info.content and website_core.is_js_shell(page.document):
                continue
            for hit in info.function(page) or ():
                add(_hit_to_finding(info, hit))
    # `website: confirm <id> ["<text>"] <reason>` silences that page's WARN hits holding the text, else the
    # nearest hit (design's rule); a confirm that matches nothing warns on its line
    for file, page_confirms in confirms.items():
        matched = website_core.apply_confirms(
            page_confirms, [finding for finding in findings.values() if finding.file == file])
        for waiver in page_confirms:
            if id(waiver) not in matched:
                add(website_core.unmatched_confirm(waiver))
    return Result(website_core.sort_findings(list(findings.values())), len(loader.excluded), notes, site.pages)


def run_cli(args) -> int:
    result = run_seo(args.folder, args.base, args.url)
    print(website_core.format_json(result) if args.json else website_core.format_text(result))
    return result.exit_code()
