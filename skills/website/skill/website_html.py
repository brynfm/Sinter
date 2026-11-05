"""html.parser wrapper for the website checker: element tree with start-tag lines, visible text, styles.
Forgiving like a browser for the cases checks meet (unclosed p/li, stray end tags); never raises."""
from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Iterator, Union

from website_css import Declaration, parse_inline_style

VOID_ELEMENTS = frozenset(
    'area base br col embed hr img input link meta param source track wbr keygen'.split())

# Text inside these never shows as page text (head/title: Document.title serves the title).
MASKED_ELEMENTS = frozenset(
    'script style noscript template code pre kbd samp svg head title'.split())

FOREIGN_ROOTS = frozenset({'svg', 'math'})

INLINE_ELEMENTS = frozenset(
    'a abbr b bdi bdo cite data dfn em i mark q s small span strong sub sup time u var label '
    'font'.split())

_CLOSES_PARAGRAPH = frozenset(
    'address article aside blockquote details dialog div dl dd dt fieldset figcaption figure footer '
    'form h1 h2 h3 h4 h5 h6 header hgroup hr li main menu nav ol p pre section table ul'.split())

# HTML spec "special" elements: an open li/dt/dd is not searched for past one of these.
_SPECIAL = frozenset(
    'address applet area article aside base basefont bgsound blockquote body br button caption center col '
    'colgroup dd details dir div dl dt embed fieldset figcaption figure footer form frame frameset h1 h2 h3 '
    'h4 h5 h6 head header hgroup hr html iframe img input keygen li link listing main marquee menu meta nav '
    'noembed noframes noscript object ol p param plaintext pre script search section select source style '
    'summary table tbody td template textarea tfoot th thead title tr track ul wbr xmp'.split())
_LIST_ITEM_BOUNDARIES = _SPECIAL - {'address', 'div', 'p'}
# Button scope: an open p is not searched for past one of these.
_PARAGRAPH_BOUNDARIES = frozenset(
    'applet caption html table td th marquee object template button svg math'.split())

# Open element (key) at the stack top closed implicitly by the start of any tag in its set.
IMPLIED_END = {
    'option': frozenset({'option', 'optgroup'}),
    'optgroup': frozenset({'optgroup'}),
    'tr': frozenset({'tr', 'tbody', 'thead', 'tfoot'}),
    'td': frozenset({'td', 'th', 'tr', 'tbody', 'thead', 'tfoot'}),
    'th': frozenset({'td', 'th', 'tr', 'tbody', 'thead', 'tfoot'}),
    'thead': frozenset({'tbody', 'tfoot'}),
    'tbody': frozenset({'tbody', 'tfoot'}),
}


@dataclass(eq=False)
class Element:
    tag: str
    attrs: dict[str, str]
    line: int
    parent: Element | None = None
    contents: list[Union['Element', str]] = field(default_factory=list)

    @property
    def children(self) -> list[Element]:
        return [node for node in self.contents if isinstance(node, Element)]

    @property
    def texts(self) -> list[str]:
        """Direct text pieces."""
        return [node for node in self.contents if isinstance(node, str)]

    def text_content(self) -> str:
        """All descendant text, raw, script and style included (DOM textContent)."""
        pieces: list[str] = []
        stack: list[Union[Element, str]] = [self]
        while stack:
            node = stack.pop()
            if isinstance(node, str):
                pieces.append(node)
            else:
                stack.extend(reversed(node.contents))
        return ''.join(pieces)

    def is_masked(self) -> bool:
        return (self.tag in MASKED_ELEMENTS or 'hidden' in self.attrs
                or self.attrs.get('aria-hidden', '').strip().lower() == 'true')

    def ancestors(self) -> Iterator[Element]:
        node = self.parent
        while node is not None and node.tag != '#document':
            yield node
            node = node.parent


@dataclass(eq=False)
class Document:
    source: str
    root: Element
    comments: list[tuple[int, str]] = field(default_factory=list)
    # (content start line, css text, media attribute or '')
    style_blocks: list[tuple[int, str, str]] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)

    @property
    def lang(self) -> str | None:
        for element in find_all(self, 'html'):
            return element.attrs.get('lang')
        return None

    @property
    def title(self) -> str | None:
        for element in find_all(self, 'title'):
            if not any(ancestor.tag == 'svg' for ancestor in element.ancestors()):
                return ' '.join(element.text_content().split())
        return None

    @property
    def meta(self) -> list[dict[str, str]]:
        return [element.attrs for element in find_all(self, 'meta')]

    @property
    def stylesheet_links(self) -> list[tuple[int, str, str]]:
        """(line, href, media or ''); rel=stylesheet, or preload as=style (async loading pattern)."""
        links = []
        for element in find_all(self, 'link'):
            relations = element.attrs.get('rel', '').lower().split()
            preloaded_style = 'preload' in relations and element.attrs.get('as', '').strip().lower() == 'style'
            if ('stylesheet' in relations or preloaded_style) and element.attrs.get('href'):
                links.append((element.line, element.attrs['href'], element.attrs.get('media', '').strip()))
        return links

    @property
    def inline_styles(self) -> list[tuple[Element, int, list[Declaration]]]:
        return [(element, element.line, parse_inline_style(element.attrs['style'], element.line))
                for element in iter_elements(self) if element.attrs.get('style', '').strip()]


class _TreeBuilder(HTMLParser):
    def __init__(self, document: Document):
        super().__init__(convert_charrefs=True)
        self.document = document
        self.stack: list[Element] = [document.root]
        self.style_start: int | None = None
        self.style_text: list[str] = []
        self.style_media = ''

    def _pop_through(self, targets: tuple[str, ...], boundaries: frozenset[str]) -> None:
        for depth in range(len(self.stack) - 1, 0, -1):
            tag = self.stack[depth].tag
            if tag in targets:
                del self.stack[depth:]
                return
            if tag in boundaries:
                return

    def _close_implied(self, tag: str) -> None:
        if tag == 'li':
            self._pop_through(('li',), _LIST_ITEM_BOUNDARIES)
        elif tag in ('dt', 'dd'):
            self._pop_through(('dt', 'dd'), _LIST_ITEM_BOUNDARIES)
        if tag in _CLOSES_PARAGRAPH:
            self._pop_through(('p',), _PARAGRAPH_BOUNDARIES)
        while len(self.stack) > 1 and tag in IMPLIED_END.get(self.stack[-1].tag, ()):
            self.stack.pop()

    def _style_done(self, fallback_line: int) -> None:
        if self.style_text:
            self.document.style_blocks.append(
                (self.style_start or fallback_line, ''.join(self.style_text), self.style_media))
        self.style_text = []

    def _open(self, tag: str, attrs: list[tuple[str, str | None]]) -> Element:
        attributes: dict[str, str] = {}
        for name, value in attrs:
            attributes.setdefault(name.lower(), value if value is not None else '')
        self._close_implied(tag)
        parent = self.stack[-1]
        element = Element(tag, attributes, self.getpos()[0], parent)
        parent.contents.append(element)
        return element

    def handle_starttag(self, tag, attrs):
        element = self._open(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.stack.append(element)
        if tag == 'style':
            self.style_start = None
            self.style_text = []
            self.style_media = element.attrs.get('media', '').strip()

    def handle_startendtag(self, tag, attrs):
        # '/>' closes only void and foreign (svg, math) elements; on <div/> browsers ignore it
        foreign = tag in FOREIGN_ROOTS or any(open_element.tag in FOREIGN_ROOTS for open_element in self.stack)
        if tag in VOID_ELEMENTS or foreign:
            self._open(tag, attrs)
        else:
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == 'style':
            self._style_done(self.getpos()[0])
        for depth in range(len(self.stack) - 1, 0, -1):
            if self.stack[depth].tag == tag:
                del self.stack[depth:]
                return
        # stray end tag: ignored, as browsers do

    def handle_data(self, data):
        current = self.stack[-1]
        if current.tag == 'style':
            if self.style_start is None:
                self.style_start = self.getpos()[0]
            self.style_text.append(data)
        if current.contents and isinstance(current.contents[-1], str):
            current.contents[-1] += data
        else:
            current.contents.append(data)

    def handle_comment(self, data):
        self.document.comments.append((self.getpos()[0], data.strip()))


def parse_html(text: str, source: str = '') -> Document:
    document = Document(source, Element('#document', {}, 1))
    builder = _TreeBuilder(document)
    try:
        builder.feed(text)
        builder.close()
    except Exception as error:  # a parser crash must not stop the checker: what was built stays
        document.errors.append((builder.getpos()[0], f'html parser stopped: {error}'))
    if builder.stack[-1].tag == 'style':
        builder._style_done(1)
    return document


def iter_elements(node: Document | Element, include_template: bool = False) -> Iterator[Element]:
    """Every element below node, document order; <template> content (inert markup) only when asked."""
    start = node.root if isinstance(node, Document) else node
    stack = list(reversed(start.children))
    while stack:
        element = stack.pop()
        yield element
        if include_template or element.tag != 'template':
            stack.extend(reversed(element.children))


def find_all(node: Document | Element, tag: str, include_template: bool = False) -> list[Element]:
    tag = tag.lower()
    return [element for element in iter_elements(node, include_template) if element.tag == tag]


def _masked_start(node: Document | Element) -> tuple[Element, bool]:
    """Walk start and whether it or an ancestor hides its text."""
    if isinstance(node, Document):
        return node.root, False
    return node, node.is_masked() or any(ancestor.is_masked() for ancestor in node.ancestors())


def iter_visible_text(node: Document | Element) -> Iterator[tuple[Element, str]]:
    """(owning element, text piece) for text a reader sees; masked subtrees skipped, attributes never."""
    start, masked = _masked_start(node)
    if masked:
        return
    stack: list[tuple[Element, Union[Element, str]]] = [(start, child) for child in reversed(start.contents)]
    while stack:
        owner, child = stack.pop()
        if isinstance(child, str):
            yield owner, child
        elif not child.is_masked():
            stack.extend((child, grandchild) for grandchild in reversed(child.contents))


def visible_text(node: Document | Element) -> str:
    """Visible text, whitespace collapsed; block elements separate words, inline ones do not."""
    start, masked = _masked_start(node)
    if masked:
        return ''
    pieces: list[str] = []
    stack: list[Union[Element, str, None]] = list(reversed(start.contents))
    while stack:
        child = stack.pop()
        if child is None:
            pieces.append(' ')
        elif isinstance(child, str):
            pieces.append(child)
        elif not child.is_masked():
            inline = child.tag in INLINE_ELEMENTS
            if not inline:
                pieces.append(' ')
                stack.append(None)
            stack.extend(reversed(child.contents))
        elif child.tag not in INLINE_ELEMENTS:
            pieces.append(' ')
    return ' '.join(''.join(pieces).split())
