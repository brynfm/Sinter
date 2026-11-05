"""Render checks through Playwright for Python (imported inside run(): optional dependency).
`run(result, args)` serves the site root (or maps pages onto --render-url), loads each HTML page once in one
browser, runs the 'design' checks registered with render=True, and adds their findings to the result.
Line numbers: each element is described in the page (tag, id, per-tag index, per-tag count); the index picks
the start tag in the parsed source when the tag counts match (and the id when there is one), else line 1."""
from __future__ import annotations

import contextlib
import functools
import http.server
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import quote, urlsplit

from website_core import DEFAULT_SEVERITY, Finding, Hit, Page, Result, check, clip, is_js_shell, registry
from website_html import iter_elements

OVERFLOW_WIDTHS = (320, 375, 414, 768, 1024, 1280, 1440, 1920)
SHOT_WIDTHS = (375, 1280)
DEFAULT_SIZE = (1280, 800)
TOTAL_SECONDS = 60
LOAD_TIMEOUT_MS = 15000
SCREEN_WINDOW_PX = 900
SCREEN_WORDS_WARN = 80
SCREEN_WORDS_FAIL = 95
WIDE_TEXT_PX = 1600
HERO_GUTTER_PX = 120
MAX_HITS_PER_CHECK = 100
INSTALL_HINT = 'pip install playwright && python -m playwright install chromium (on the user\'s yes)'
MIME_TYPES = {'.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
              '.svg': 'image/svg+xml', '.wasm': 'application/wasm', '.html': 'text/html', '.htm': 'text/html',
              '.webp': 'image/webp', '.avif': 'image/avif', '.woff2': 'font/woff2', '.woff': 'font/woff'}


class RenderStopped(Exception):
    """The total time cap ran out."""


# Local server ----------------------------------------------------------------------------------

class _QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):  # a closed page aborts connections: no traceback on stderr
        pass


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, **MIME_TYPES}

    def log_message(self, format, *args):  # noqa: A002
        pass


class LocalServer:
    """Serves a folder on 127.0.0.1:<free port> from a daemon thread."""

    def __init__(self, root: Path):
        handler = functools.partial(_QuietHandler, directory=str(root))
        self.httpd = _QuietServer(('127.0.0.1', 0), handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}'

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(5)


# In-page scripts -------------------------------------------------------------------------------

# describe(el): what Python needs to find the start tag and to print the element.
PRELUDE = r"""
const describe = (el) => {
  const tag = el.localName;  // SVG keeps camelCase (linearGradient); Python lowercases to match the parsed source
  const same = document.getElementsByTagName(tag);
  const classes = typeof el.className === 'string' ? el.className.trim().split(/\s+/).filter(Boolean) : [];
  return {tag, index: Array.prototype.indexOf.call(same, el), count: same.length, id: el.id || '',
          classes: classes.slice(0, 3).join('.'),
          text: (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 60)};
};
const isShown = (el) => {
  if (typeof el.checkVisibility === 'function') {
    return el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true, visibilityProperty: true});
  }
  return true;
};
const hasBox = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
"""

OVERFLOW_SCRIPT = "() => {" + PRELUDE + r"""
const root = document.documentElement;
const width = window.innerWidth;
if (root.scrollWidth <= width) return null;
const clipsX = (value) => value === 'hidden' || value === 'clip';
const clippedBy = clipsX(getComputedStyle(root).overflowX) ? 'html'
  : (clipsX(getComputedStyle(document.body).overflowX) ? 'body' : null);
let best = null;
for (const el of document.querySelectorAll('body *')) {
  const rect = el.getBoundingClientRect();
  if (rect.width === 0 || rect.right <= width + 0.5 || (best && rect.right <= best.right)) continue;
  const style = getComputedStyle(el);
  if (style.position === 'fixed' || style.display === 'none' || style.visibility === 'hidden') continue;
  let clipped = false;
  for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
    if (getComputedStyle(parent).overflowX !== 'visible') { clipped = true; break; }
  }
  if (!clipped) best = {el, right: rect.right};
}
return {scrollWidth: root.scrollWidth, innerWidth: width, clippedBy, right: best ? Math.round(best.right) : null,
        culprit: best ? describe(best.el) : null};
}"""

CONTRAST_SCRIPT = "() => {" + PRELUDE + r"""
const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'TITLE', 'OPTION']);
const canvas = document.createElement('canvas'); canvas.width = canvas.height = 1;
const context = canvas.getContext('2d', {willReadFrequently: true});
const colorCache = new Map();
const parseColor = (text) => {  // -> [r, g, b, alpha 0-1] in sRGB; any CSS colour syntax via the canvas
  if (colorCache.has(text)) return colorCache.get(text);
  let result;
  const m = text.match(/^rgba?\(\s*([\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)(?:[ ,/]+([\d.]+%?))?\s*\)$/);
  if (m) {
    const a = m[4] === undefined ? 1 : (m[4].endsWith('%') ? parseFloat(m[4]) / 100 : parseFloat(m[4]));
    result = [+m[1], +m[2], +m[3], a];
  } else if (text === 'transparent') {
    result = [0, 0, 0, 0];
  } else {
    context.clearRect(0, 0, 1, 1); context.fillStyle = '#000'; context.fillStyle = text; context.fillRect(0, 0, 1, 1);
    const d = context.getImageData(0, 0, 1, 1).data;
    result = [d[0], d[1], d[2], d[3] / 255];
  }
  colorCache.set(text, result);
  return result;
};
const over = (top, bottom) => {  // top [r,g,b,a] over bottom [r,g,b,a]
  const alpha = top[3] + bottom[3] * (1 - top[3]);
  if (alpha === 0) return [0, 0, 0, 0];
  return [0, 1, 2].map((i) => (top[i] * top[3] + bottom[i] * bottom[3] * (1 - top[3])) / alpha).concat([alpha]);
};
const channel = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
const luminance = (c) => 0.2126 * channel(c[0]) + 0.7152 * channel(c[1]) + 0.0722 * channel(c[2]);
const hex = (c) => '#' + c.slice(0, 3).map((v) => Math.round(v).toString(16).padStart(2, '0')).join('');
const pseudoCache = new Map();
const hasPaintedPseudo = (el) => {  // an absolutely placed ::before/::after with a paint: may sit under the text
  if (pseudoCache.has(el)) return pseudoCache.get(el);
  let found = false;
  for (const which of ['::before', '::after']) {
    const s = getComputedStyle(el, which);
    if (s.content !== 'none' && s.content !== 'normal' && (s.position === 'absolute' || s.position === 'fixed')
        && (s.backgroundImage !== 'none' || parseColor(s.backgroundColor)[3] > 0)) found = true;
  }
  pseudoCache.set(el, found);
  return found;
};
const scrollX = window.scrollX, scrollY = window.scrollY;
const media = [];
for (const el of document.querySelectorAll('img, video, canvas, picture')) {
  if (getComputedStyle(el).position === 'static' || !hasBox(el)) continue;
  const r = el.getBoundingClientRect();
  media.push({el, left: r.left + scrollX, right: r.right + scrollX, top: r.top + scrollY, bottom: r.bottom + scrollY});
}
const firstHeader = document.querySelector('header'), firstNav = document.querySelector('nav');
const isLogo = (anchor) => {  // link to / holding an image or svg, or a short wordmark in the first header or nav
  try {
    const u = new URL(anchor.href);
    if (u.origin !== location.origin || (u.pathname !== '/' && u.pathname !== '/index.html')) return false;
  } catch (e) { return false; }
  if (anchor.querySelector('img, svg')) return true;
  const wordCount = (anchor.textContent || '').trim().split(/\s+/).filter(Boolean).length;
  return wordCount <= 3 && ((firstHeader && firstHeader.contains(anchor)) || (firstNav && firstNav.contains(anchor)));
};
const opacityCache = new Map();
const opacityOf = (node) => {  // cumulative opacity of a node and its ancestors
  if (!node || node.nodeType !== 1) return 1;
  if (!opacityCache.has(node)) opacityCache.set(node, parseFloat(getComputedStyle(node).opacity) * opacityOf(node.parentElement));
  return opacityCache.get(node);
};
// A positioned element can paint behind text that is not inside it (a transparent absolute header over a dark
// hero): the page's paint order at the text's centre says what is really behind. null = no such element.
const paintedBehind = (el, x, y) => {
  const stack = x >= 0 && y >= 0 && x < window.innerWidth && y < window.innerHeight ? document.elementsFromPoint(x, y) : [];
  const start = stack.findIndex((node) => el.contains(node));
  if (start < 0) return null;
  let foreign = false;
  for (let i = start; i < stack.length && !foreign; i++) {
    const node = stack[i];
    if (el.contains(node) || node.contains(el)) {
      if (node.contains(el) && !el.contains(node) && parseColor(getComputedStyle(node).backgroundColor)[3] * opacityOf(node) >= 0.999) break;
      continue;
    }
    const s = getComputedStyle(node);
    foreign = s.backgroundImage !== 'none' || parseColor(s.backgroundColor)[3] > 0;
  }
  if (!foreign) return null;
  const layers = [];
  for (let i = start; i < stack.length; i++) {
    const node = stack[i];
    if (node !== el && el.contains(node)) continue;
    const s = getComputedStyle(node);
    if (s.backgroundImage !== 'none') return {unsure: 'background image or gradient behind the text'};
    if (s.backdropFilter !== 'none' || s.filter !== 'none' || s.mixBlendMode !== 'normal') return {unsure: 'filter or blend'};
    if (hasPaintedPseudo(node)) return {unsure: 'positioned ::before/::after'};
    const bg = parseColor(s.backgroundColor);
    const alpha = bg[3] * opacityOf(node);
    if (alpha > 0) { layers.push([bg[0], bg[1], bg[2], alpha]); if (alpha >= 0.999) break; }
  }
  return {layers};
};
const results = [];
const counts = {fail: 0, unsure: 0};
for (const el of document.body.querySelectorAll('*')) {
  if (SKIP_TAGS.has(el.tagName) || el instanceof SVGElement) continue;
  let hasText = false;
  for (const node of el.childNodes) if (node.nodeType === 3 && node.nodeValue.trim()) { hasText = true; break; }
  if (!hasText) continue;
  if (!isShown(el) || el.closest('[aria-hidden="true"]') || el.closest(':disabled, [disabled], [aria-disabled="true"]')) continue;
  const box = el.getBoundingClientRect();
  if (box.width <= 1 || box.height <= 1) continue;  // sr-only
  const anchor = el.closest('a[href]');
  if (anchor && isLogo(anchor)) continue;  // logo / wordmark
  let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
  const range = document.createRange();
  for (const node of el.childNodes) {
    if (node.nodeType !== 3 || !node.nodeValue.trim()) continue;
    range.selectNodeContents(node);
    const r = range.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    left = Math.min(left, r.left); right = Math.max(right, r.right);
    top = Math.min(top, r.top); bottom = Math.max(bottom, r.bottom);
  }
  if (left === Infinity) continue;
  if (right + scrollX <= 0 || bottom + scrollY <= 0) continue;  // placed off the page
  const style = getComputedStyle(el);
  const fontSize = parseFloat(style.fontSize);
  const large = fontSize >= 24 || (fontSize >= 18.66 && parseInt(style.fontWeight, 10) >= 700);
  // ancestors: element first; cumulative opacity from each up to the root
  const chain = [];
  for (let node = el; node && node.nodeType === 1; node = node.parentElement) chain.push(node);
  const styles = chain.map((node) => node === el ? style : getComputedStyle(node));
  const opacity = new Array(chain.length);
  let product = 1;
  for (let i = chain.length - 1; i >= 0; i--) { product *= parseFloat(styles[i].opacity); opacity[i] = product; }
  if (opacity[0] === 0) continue;
  let unsure = '';
  const fill = parseColor(style.webkitTextFillColor || style.color);
  const textColor = parseColor(style.color);
  if (fill[3] === 0 && textColor[3] > 0) unsure = 'transparent text fill';
  let layers = [];
  let opaque = false;
  for (let i = 0; i < chain.length && !unsure; i++) {
    const s = styles[i];
    if (i > 0 && s.display === 'contents') continue;
    if (s.backgroundImage !== 'none') { unsure = 'background image or gradient'; break; }
    if (s.backdropFilter !== 'none' || s.filter !== 'none' || s.mixBlendMode !== 'normal') { unsure = 'filter or blend'; break; }
    if (hasPaintedPseudo(chain[i])) { unsure = 'positioned ::before/::after'; break; }
    const bg = parseColor(s.backgroundColor);
    const alpha = bg[3] * opacity[i];
    if (alpha > 0) { layers.push([bg[0], bg[1], bg[2], alpha]); if (alpha >= 0.999) { opaque = true; break; } }
  }
  if (!unsure) {
    const cx = (left + right) / 2 + scrollX, cy = (top + bottom) / 2 + scrollY;
    for (const item of media) {
      if (cx >= item.left && cx <= item.right && cy >= item.top && cy <= item.bottom && !item.el.contains(el)) {
        unsure = 'positioned media behind'; break;
      }
    }
  }
  if (!unsure) {
    const behind = paintedBehind(el, (left + right) / 2, (top + bottom) / 2);
    if (behind) {
      if (behind.unsure) unsure = behind.unsure; else layers = behind.layers;
    }
  }
  let base = [255, 255, 255, 1];
  for (let i = layers.length - 1; i >= 0; i--) base = over(layers[i], base);
  const ink = over([fill[0], fill[1], fill[2], fill[3] * opacity[0]], base);
  const light = Math.max(luminance(ink), luminance(base)), dark = Math.min(luminance(ink), luminance(base));
  const ratio = (light + 0.05) / (dark + 0.05);
  const threshold = large ? 3 : 4.5;
  if (!unsure && ratio >= threshold) continue;
  const kind = unsure ? 'unsure' : 'fail';
  if (counts[kind] >= 300) continue;  // each group capped on its own: unsure ones must not hide the fails
  counts[kind]++;
  // floored: a rounded 4.4996 would print as "4.5:1 < 4.5:1"
  results.push({unsure, ratio: Math.floor(ratio * 100) / 100, threshold, fg: hex(ink), bg: hex(base), element: describe(el)});
  if (counts.fail >= 300 && counts.unsure >= 300) break;
}
return results;
}"""

HERO_FOLD_SCRIPT = "() => {" + PRELUDE + r"""
window.scrollTo(0, 0);
const fold = window.innerHeight;
const out = {fold, h1: null, cta: null};
const h1 = document.querySelector('h1');
if (h1 && hasBox(h1) && isShown(h1)) out.h1 = {bottom: Math.round(h1.getBoundingClientRect().bottom), element: describe(h1)};
const containers = Array.from(document.querySelectorAll('header, section')).slice(0, 2);
for (const container of containers) {
  const found = Array.from(container.querySelectorAll('button, a.btn, a.cta, a[class*="btn"], a[class*="cta"]'))
    .find((el) => !el.closest('nav, [role="navigation"]') && !el.matches('[aria-label], [aria-controls], [aria-expanded]')
                  && hasBox(el) && isShown(el));  // menu toggles are not the page's call to action
  if (found) { out.cta = {bottom: Math.round(found.getBoundingClientRect().bottom), element: describe(found)}; break; }
}
return out;
}"""

STICKY_SCRIPT = "() => {" + PRELUDE + r"""
const found = [], counted = [];
for (const el of document.querySelectorAll('body *')) {
  const style = getComputedStyle(el);
  if (style.position !== 'sticky' && style.position !== 'fixed') continue;
  if (style.top === 'auto' || parseFloat(style.top) > 0 || parseFloat(style.top) < -1) continue;
  if (el.closest('dialog, [aria-modal="true"], [hidden], table') || !hasBox(el) || !isShown(el)) continue;
  // a header is a bar on screen: not a full-screen backdrop, a layer under the page or an off-canvas drawer
  const rect = el.getBoundingClientRect();
  const centreX = (rect.left + rect.right) / 2, centreY = (rect.top + rect.bottom) / 2;
  if (centreX < 0 || centreX > window.innerWidth || centreY < 0 || centreY > window.innerHeight) continue;
  if (rect.height > window.innerHeight / 2) continue;
  const layer = parseInt(style.zIndex, 10);
  if (layer < 0) continue;
  if (counted.some((outer) => outer.contains(el))) continue;
  counted.push(el);
  found.push({position: style.position, element: describe(el)});
}
return found;
}"""

WIDE_TEXT_SCRIPT = "() => {" + PRELUDE + r"""
const out = {wide: [], hero: []};
// widest rendered line of the element's own text: a full-width box holding one short line reads fine
const widestLine = (el) => {
  const lines = [];
  const range = document.createRange();
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    range.selectNodeContents(node);
    for (const rect of range.getClientRects()) {
      if (rect.width < 1 || rect.height < 1) continue;
      const line = lines.find((item) => Math.min(item.bottom, rect.bottom) - Math.max(item.top, rect.top)
        > Math.min(item.bottom - item.top, rect.height) / 2);
      if (line) {
        line.left = Math.min(line.left, rect.left); line.right = Math.max(line.right, rect.right);
      } else {
        lines.push({left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom});
      }
    }
  }
  return lines.reduce((widest, line) => Math.max(widest, line.right - line.left), 0);
};
for (const el of document.querySelectorAll('p, h1, h2, h3, h4, h5, h6, li, blockquote')) {
  if (!hasBox(el) || !isShown(el) || el.closest('[aria-hidden="true"]')) continue;
  if ((el.innerText || '').trim().split(/\s+/).length < 4) continue;
  if (el.getBoundingClientRect().width <= %(wide)d) continue;
  const width = widestLine(el);
  if (width > %(wide)d) out.wide.push({width: Math.round(width), element: describe(el)});
}
const textLeft = (el) => { const r = document.createRange(); r.selectNodeContents(el); return r.getBoundingClientRect().left; };
const h1 = document.querySelector('h1');
if (h1 && hasBox(h1) && isShown(h1)) {
  const targets = [h1];
  const scope = h1.closest('section, header, main') || h1.parentElement;
  const paragraph = scope ? Array.from(scope.querySelectorAll('p')).find((p) => hasBox(p) && isShown(p)) : null;
  if (paragraph) targets.push(paragraph);
  for (const el of targets) {
    const left = textLeft(el);
    if (left < %(gutter)d) out.hero.push({left: Math.round(left), element: describe(el)});
  }
}
return out;
}""" % {'wide': WIDE_TEXT_PX, 'gutter': HERO_GUTTER_PX}

SCREEN_WORDS_SCRIPT = "() => {" + PRELUDE + r"""
const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'TITLE']);
const shownCache = new Map();
const shown = (el) => {
  if (!shownCache.has(el)) {
    shownCache.set(el, !SKIP_TAGS.has(el.tagName) && isShown(el) && !el.closest('[aria-hidden="true"]'));
  }
  return shownCache.get(el);
};
const items = [];
const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
const range = document.createRange();
for (let node = walker.nextNode(); node; node = walker.nextNode()) {
  const text = node.nodeValue.trim();
  if (!text || !shown(node.parentElement)) continue;
  range.selectNodeContents(node);
  const rects = Array.from(range.getClientRects()).filter((r) => r.width > 1 && r.height > 1);
  if (!rects.length) continue;
  const words = text.split(/\s+/).length / rects.length;
  for (const r of rects) items.push({y: r.top + window.scrollY, words, el: node.parentElement});
}
items.sort((a, b) => a.y - b.y);
let best = {words: 0, y: 0, el: null}, sum = 0, tail = 0;
for (let head = 0; head < items.length; head++) {
  sum += items[head].words;
  while (items[head].y - items[tail].y >= %(window)d) { sum -= items[tail].words; tail++; }
  if (sum > best.words) best = {words: sum, y: items[tail].y, el: items[tail].el};
}
return {words: Math.round(best.words), y: Math.round(best.y), element: best.el ? describe(best.el) : null};
}""" % {'window': SCREEN_WINDOW_PX}


# Per-page context -----------------------------------------------------------------------------

@dataclass
class RenderContext:
    """What a render check sees: the loaded Playwright page plus what load collected."""
    model: Page
    browser_page: Any
    deadline: float
    page_errors: list[str] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    request_failures: list[str] = field(default_factory=list)
    blocked_script_hosts: list[str] = field(default_factory=list)  # offline run: external scripts aborted for this page
    _size: tuple[int, int] = DEFAULT_SIZE
    _cache: dict = field(default_factory=dict)
    _by_tag: dict | None = None

    def tick(self) -> None:
        if time.monotonic() > self.deadline:
            raise RenderStopped

    def resize(self, width: int, height: int) -> None:
        self.tick()
        if (width, height) != self._size:
            self.browser_page.set_viewport_size({'width': width, 'height': height})
            self._size = (width, height)
            self.browser_page.evaluate(
                '() => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))')

    def measure(self, key: str, script: str, width: int, height: int) -> Any:
        """Run an in-page script once per run of this page at a viewport size."""
        if key not in self._cache:
            self.resize(width, height)
            self._cache[key] = self.browser_page.evaluate(script)
        return self._cache[key]

    def line_of(self, described: dict | None) -> int:
        """Start-tag line of a described element: per-tag index when the tag count matches the source."""
        if not described or self.model.document is None:
            return 1
        if self._by_tag is None:
            self._by_tag = {}
            for element in iter_elements(self.model.document):
                self._by_tag.setdefault(element.tag, []).append(element)
        elements = self._by_tag.get(described['tag'].lower(), [])  # the parsed source lowercases tags
        if len(elements) == described['count'] and 0 <= described['index'] < len(elements):
            element = elements[described['index']]
            if not described['id'] or element.attrs.get('id') == described['id']:
                return element.line
        if described['id']:
            for element in elements:
                if element.attrs.get('id') == described['id']:
                    return element.line
        return 1

    def hit(self, described: dict | None, message: str, severity: str | None = None) -> Hit:
        evidence = message
        if described:
            name = described['tag'] + (f'#{described["id"]}' if described['id'] else '')
            name += f'.{described["classes"]}' if described['classes'] else ''
            evidence += f' {name}' + (f' "{described["text"]}"' if described['text'] else '')
        return Hit(self.model.file, self.line_of(described), evidence, severity)

    def page_hit(self, message: str, severity: str | None = None) -> Hit:
        return Hit(self.model.file, 1, message, severity)


# Checks -----------------------------------------------------------------------------------------
# Registered in the order they run: load-time events, then by viewport size.

@check('script-error', 'hard', scopes=('page',), render=True)
def script_error(context: RenderContext) -> Iterator[Hit]:
    hosts = ', '.join(context.blocked_script_hosts)
    for message in context.page_errors:
        if hosts:  # "$ is not defined" after a blocked CDN script is our doing, not the page's
            yield context.page_hit(f'uncaught error on load: {clip(message, 120)} (offline: external scripts blocked from {hosts}; '
                                   f'may be caused by that, run with --render-url to load them)', 'WARN')
        else:
            yield context.page_hit(f'uncaught error on load: {clip(message, 120)}')


@check('console-error', 'warn', scopes=('page',), render=True)
def console_error(context: RenderContext) -> Iterator[Hit]:
    for message in context.console_errors:
        yield context.page_hit(f'console.error: {clip(message, 120)}')
    for message in context.request_failures:
        yield context.page_hit(f'request failed: {clip(message, 120)}')


@check('overflow', 'hard', scopes=('page',), render=True)
def overflow(context: RenderContext) -> Iterator[Hit]:
    failing: list[int] = []
    first = None
    for width in OVERFLOW_WIDTHS:
        measured = context.measure(f'overflow-{width}', OVERFLOW_SCRIPT, width, DEFAULT_SIZE[1])
        if measured:
            failing.append(width)
            first = first or measured
    if failing:
        message = f'horizontal scroll at {",".join(map(str, failing))}px (scrollWidth {first["scrollWidth"]} > {first["innerWidth"]})'
        clipped_by = first.get('clippedBy')
        if clipped_by:  # the page cannot scroll sideways, content is only cut off: not a hard failure
            message += f', clipped by overflow-x: hidden on <{clipped_by}>'
        if first['culprit']:
            message += f'; widest, right edge {first["right"]}px:'
        yield context.hit(first['culprit'], message, 'WARN' if clipped_by else None)


@check('wide-text', 'taste', scopes=('page',), render=True)
def wide_text(context: RenderContext) -> Iterator[Hit]:
    measured = context.measure('wide-text', WIDE_TEXT_SCRIPT, 1920, 1080)
    for item in measured['wide'][:3]:
        yield context.hit(item['element'], f'text line {item["width"]}px wide at 1920 (max {WIDE_TEXT_PX}):')
    for item in measured['hero']:
        yield context.hit(item['element'], f'hero text starts {item["left"]}px from the left at 1920 (min {HERO_GUTTER_PX}):')


@check('screen-words', 'taste', scopes=('page',), render=True)
def screen_words(context: RenderContext) -> Iterator[Hit]:
    measured = context.measure('screen-words', SCREEN_WORDS_SCRIPT, 1440, SCREEN_WINDOW_PX)
    words = measured['words']
    if words > SCREEN_WORDS_WARN:
        severity = 'FAIL' if words > SCREEN_WORDS_FAIL else 'WARN'
        yield context.hit(measured['element'], f'{words} words in a {SCREEN_WINDOW_PX}px window from y={measured["y"]} at 1440 '
                                               f'(WARN > {SCREEN_WORDS_WARN}, FAIL > {SCREEN_WORDS_FAIL}), from', severity)


def _contrast_results(context: RenderContext) -> list[dict]:
    return context.measure('contrast', CONTRAST_SCRIPT, *DEFAULT_SIZE)


@check('contrast', 'hard', scopes=('page',), render=True)
def contrast(context: RenderContext) -> Iterator[Hit]:
    for item in [item for item in _contrast_results(context) if not item['unsure']][:MAX_HITS_PER_CHECK]:
        yield context.hit(item['element'], f'{item["ratio"]}:1 < {item["threshold"]}:1 ({item["fg"]} on {item["bg"]})')


@check('contrast-unsure', 'warn', scopes=('page',), render=True)
def contrast_unsure(context: RenderContext) -> Iterator[Hit]:
    for item in [item for item in _contrast_results(context) if item['unsure']][:MAX_HITS_PER_CHECK]:
        yield context.hit(item['element'], f'contrast not decidable ({item["unsure"]}); look at it:')


@check('hero-fold', 'taste', scopes=('page',), render=True)
def hero_fold(context: RenderContext) -> Iterator[Hit]:
    measured = context.measure('hero-fold', HERO_FOLD_SCRIPT, *DEFAULT_SIZE)
    for name in ('h1', 'cta'):
        item = measured[name]
        if item and item['bottom'] > measured['fold']:
            yield context.hit(item['element'], f'{name} bottom {item["bottom"]}px below the fold ({measured["fold"]}px at 1280x800):')


@check('two-sticky', 'hard', scopes=('page',), render=True)
def two_sticky(context: RenderContext) -> Iterator[Hit]:
    found = context.measure('two-sticky', STICKY_SCRIPT, *DEFAULT_SIZE)
    if len(found) >= 2:
        names = ' + '.join(f'{item["element"]["tag"]}{"." + item["element"]["classes"] if item["element"]["classes"] else ""}'
                           f' ({item["position"]})' for item in found[:3])
        yield context.hit(found[0]['element'], f'{len(found)} elements stick at top 0 at 1280: {names}; first:')


@check('render-stopped', 'warn', scopes=('page',), render=True)
def render_stopped(context: RenderContext) -> Iterator[Hit]:
    """Emitted by run() when the time cap ends the run; registered so the id is documented and waivable."""
    return iter(())


# Run ----------------------------------------------------------------------------------------------

def _skip_note(why: str) -> list[str]:
    return [f'render skipped: {why}; install: {INSTALL_HINT}']


def _launch(playwright) -> tuple[Any, str]:
    """(browser, '') or (None, why): Edge, then Chrome, then the bundled Chromium."""
    last = 'no browser found'
    for channel in ('msedge', 'chrome', None):
        try:
            return playwright.chromium.launch(channel=channel), ''
        except Exception as error:  # Playwright's Error, or a missing driver
            last = (str(error).strip().splitlines() or [type(error).__name__])[0]
    return None, last


def _page_url(base: str, model: Page) -> str | None:
    try:
        relative = model.path.relative_to(model.root)
    except (ValueError, AttributeError):
        return None
    return base.rstrip('/') + '/' + quote(relative.as_posix())


def _shot_names(pages: list[Page]) -> dict[str, str]:
    """page file -> shot stem: the file stem, with its folders when two pages share a stem."""
    stems: dict[str, list[Page]] = {}
    for model in pages:
        stems.setdefault(Path(model.file).stem, []).append(model)
    names = {}
    for stem, models in stems.items():
        for model in models:
            names[model.file] = stem if len(models) == 1 else '-'.join(Path(model.file).with_suffix('').parts)
    return names


def _attach_listeners(context: RenderContext, local_base: str | None) -> None:
    page = context.browser_page
    page.on('pageerror', lambda error: context.page_errors.append(str(error)))

    def on_console(message) -> None:
        if message.type == 'error' and 'Failed to load resource' not in message.text:
            context.console_errors.append(message.text)

    def shorten(url: str) -> str:
        return url[len(local_base):] if local_base and url.startswith(local_base) else url

    def on_response(response) -> None:
        if response.status >= 400:
            context.request_failures.append(f'{response.status} {shorten(response.url)}')

    def on_request_failed(request) -> None:
        if local_base is None or request.url.startswith(local_base):  # blocked external requests are ours
            context.request_failures.append(f'{shorten(request.url)} {request.failure or "failed"}')

    page.on('console', on_console)
    page.on('response', on_response)
    page.on('requestfailed', on_request_failed)


def _check_page(context: RenderContext, result: Result) -> None:
    infos = [info for info in registry('design') if info.render]
    found: list[Finding] = []
    try:
        for info in infos:
            if info.id == 'render-stopped':
                continue
            context.tick()
            for hit in list(info.function(context))[:MAX_HITS_PER_CHECK]:
                severity = hit.severity or DEFAULT_SEVERITY[info.kind]
                found.append(Finding(info.id, info.kind, severity, hit.file, hit.line, clip(hit.evidence)))
    finally:
        result.late(context.model, found)


def run(result: Result, args) -> list[str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        return _skip_note(f'playwright is not installed ({error})')
    pages = [model for model in result.pages if model.document is not None and model.path is not None]
    if not pages:
        return ['render: no HTML pages to check']
    notes: list[str] = []
    started = time.monotonic()
    deadline = started + TOTAL_SECONDS
    root = pages[0].root
    server = None if args.render_url else LocalServer(root)
    base = args.render_url.rstrip('/') if args.render_url else server.base
    shots = Path(args.shots) if args.shots else None
    try:
        with contextlib.ExitStack() as stack:
            try:
                playwright = stack.enter_context(sync_playwright())
            except Exception as error:  # e.g. the sync API called inside a running asyncio loop
                return _skip_note(f'playwright could not start ({(str(error).strip().splitlines() or [type(error).__name__])[0]})')
            browser, why = _launch(playwright)
            if browser is None:
                return _skip_note(why)
            try:
                notes.extend(_run_pages(browser, pages, result, base, server is not None, shots, deadline))
            finally:
                browser.close()
    finally:
        if server:
            server.close()
    return notes


def _run_pages(browser, pages: list[Page], result: Result, base: str, local: bool, shots: Path | None,
               deadline: float) -> list[str]:
    notes: list[str] = []
    shot_names = _shot_names(pages)
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    browser_context = browser.new_context(viewport={'width': DEFAULT_SIZE[0], 'height': DEFAULT_SIZE[1]},
                                          service_workers='block', ignore_https_errors=True)
    blocked_hosts: list[str] = []  # every external host aborted in this run, first seen first
    blocked_scripts: list[str] = []  # script hosts aborted since the current page started

    def block(route) -> None:
        host = urlsplit(route.request.url).hostname or route.request.url[:40]
        if host not in blocked_hosts:
            blocked_hosts.append(host)
        if route.request.resource_type == 'script' and host not in blocked_scripts:
            blocked_scripts.append(host)
        route.abort()

    if local:  # offline by default: only the served root loads
        local_origin = re.escape(base)
        browser_context.route(re.compile(rf'^(?!{local_origin}|data:|blob:|about:)'), block)
    unchecked: list[str] = []
    for index, model in enumerate(pages):
        url = _page_url(base, model)
        if url is None:
            notes.append(f'render: {model.file} is outside the root: not rendered')
            continue
        if time.monotonic() > deadline:
            unchecked = [other.file for other in pages[index:]]
            break
        blocked_scripts.clear()
        browser_page = browser_context.new_page()
        context = RenderContext(model, browser_page, deadline)
        context.blocked_script_hosts = blocked_scripts  # the same list: filled while the page loads
        _attach_listeners(context, base if local else None)
        try:
            response = None
            try:
                left_ms = int((deadline - time.monotonic()) * 1000)
                if left_ms <= 0:
                    raise RenderStopped
                response = browser_page.goto(url, wait_until='load', timeout=min(LOAD_TIMEOUT_MS, left_ms))
            except RenderStopped:
                raise
            except Exception as error:
                if type(error).__name__ != 'TimeoutError':
                    raise
                # a stalled asset kept the load event away: check the page as it stands once the DOM is parsed
                browser_page.wait_for_load_state('domcontentloaded', timeout=1000)
                notes.append(f'render: {model.file} did not finish loading in time (a stalled asset?): checked as it stood')
            if response is not None and response.status >= 400:
                notes.append(f'render: {model.file} answered {response.status} at {url}: not checked')
                continue
            shell = is_js_shell(model.document)
            if shell:
                try:
                    browser_page.wait_for_load_state('networkidle', timeout=5000)
                except Exception:  # a page that never idles is checked as it stands
                    pass
            browser_page.evaluate('() => document.fonts ? document.fonts.ready.then(() => 0) : 0')
            if shell and result.rendered:
                result.late(model, result.rendered(model, browser_page.content()))
            _check_page(context, result)
            if shots:
                try:
                    for width in SHOT_WIDTHS:
                        context.resize(width, DEFAULT_SIZE[1])
                        browser_page.screenshot(path=str(shots / f'{shot_names[model.file]}-{width}.png'), full_page=True)
                except RenderStopped:  # this page is checked: only its shots and the pages after it are lost
                    notes.append(f'render: screenshots stopped at {model.file}: {TOTAL_SECONDS}s cap')
                    unchecked = [other.file for other in pages[index + 1:]]
                    break
        except RenderStopped:
            unchecked = [other.file for other in pages[index:]]
            break
        except Exception as error:  # one page failing to load must not hide the others
            notes.append(f'render: {model.file} not checked: {(str(error).strip().splitlines() or [type(error).__name__])[0]}')
        finally:
            browser_page.close()
    if not unchecked and result.render_done:  # every page rendered: a render-check confirm that hit nothing warns
        result.render_done()
    if blocked_hosts:
        listed_hosts = ', '.join(blocked_hosts[:8]) + (f' (+{len(blocked_hosts) - 8} more)' if len(blocked_hosts) > 8 else '')
        notes.append(f'render: offline, external requests blocked to {listed_hosts}; '
                     f'pages that need them may look broken (use --render-url to load them)')
    if unchecked:
        listed = ', '.join(unchecked[:5]) + (f' (+{len(unchecked) - 5} more)' if len(unchecked) > 5 else '')
        result.late(pages[0], [Finding('render-stopped', 'warn', 'WARN', unchecked[0], 1,
                                       clip(f'{TOTAL_SECONDS}s render cap reached; not checked: {listed}'))])
    browser_context.close()
    return notes
