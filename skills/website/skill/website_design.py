"""Static design checks: each a registered function over a Page; hard ones FAIL, warn ones WARN."""
from __future__ import annotations

import re
from typing import Callable, Iterator

from website_core import DeclarationSite, Hit, Page, check, clip, is_js_shell, js_shell_facts
from website_css import Declaration, Rule
from website_html import INLINE_ELEMENTS, Document, Element, find_all, iter_elements, iter_visible_text

# Shared helpers --------------------------------------------------------------------------------


def text_blocks(document: Document) -> list[tuple[Element, str]]:
    """(nearest block element, its visible text) in document order; inline children joined without a gap."""
    entries: dict[int, list] = {}
    order: list[list] = []
    previous = None
    for owner, text in iter_visible_text(document):
        block = owner
        while block.tag in INLINE_ELEMENTS and block.parent is not None and block.parent.tag != '#document':
            block = block.parent
        entry = entries.get(id(block))
        if entry is None:
            entry = [block, []]
            entries[id(block)] = entry
            order.append(entry)
        elif previous is not block:  # a child block came between: a word gap
            entry[1].append(' ')
        entry[1].append(text)
        previous = block
    blocks = []
    for block, pieces in order:
        text = ' '.join(''.join(pieces).split())
        if text:
            blocks.append((block, text))
    return blocks


def context(text: str, start: int, end: int, margin: int = 40) -> str:
    left = max(0, start - margin)
    return ('...' if left else '') + text[left:end + margin] + ('...' if end + margin < len(text) else '')


def tag_evidence(element: Element, names: tuple[str, ...] = ('id', 'class', 'src', 'href', 'type', 'name')) -> str:
    attributes = ''.join(f' {name}="{clip(element.attrs[name], 50)}"' for name in names if name in element.attrs)
    return f'<{element.tag}{attributes}>'


def _hidden(element: Element) -> bool:
    """Not rendered or not exposed: hidden/aria-hidden/template/noscript on it or an ancestor."""
    for node in (element, *element.ancestors()):
        if node.is_masked() and node.tag not in ('code', 'pre', 'kbd', 'samp'):
            return True
    return False


_VENDOR_PREFIX = re.compile(r'^-(webkit|moz|ms|o)-')


def property_name(declaration: Declaration) -> str:
    return _VENDOR_PREFIX.sub('', declaration.property.lower())


def _words(value: str) -> list[str]:
    return re.split(r'[\s,]+', value.lower().strip())


# Motion ----------------------------------------------------------------------------------------

def declaration_hits(page: Page, name: str, hit_of: Callable[[DeclarationSite], Hit | None]) -> Iterator[Hit]:
    """hit_of over every declaration: stylesheet ones memoised per stylesheet set, style="" ones per page."""
    def scan_sheets() -> list[Hit]:
        return [hit for site in page.declarations(include_inline=False) if (hit := hit_of(site))]
    yield from page.memo(name, scan_sheets)
    for site in page.inline_declarations():
        hit = hit_of(site)
        if hit:
            yield hit


def _transition_all_hit(site: DeclarationSite) -> Hit | None:
    if property_name(site.declaration) in ('transition', 'transition-property') \
            and 'all' in _words(site.declaration.value):
        return Hit(site.file, site.line, site.evidence() + ': name the properties')
    return None


@check('transition-all', 'hard')
def transition_all(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'transition-all', _transition_all_hit)


_REDUCED_MOTION = 'prefers-reduced-motion'


def _sheets_query_reduced_motion(page: Page) -> bool:
    """A prefers-reduced-motion query in an at-rule prelude of the page's CSS (never a comment or raw text)."""
    for sheet in page.sheets:
        preludes = [at_rule for rule in sheet.rules for at_rule in rule.at_rules]
        preludes += [at_rule for variants in sheet.keyframes.values() for variant in variants
                     for at_rule in variant.at_rules]
        preludes += [prelude for at_rule in sheet.other_at_rules for prelude in (at_rule.prelude, *at_rule.at_rules)]
        if any(_REDUCED_MOTION in prelude.lower() for prelude in preludes):
            return True
    return False


def _has_reduced_motion_query(page: Page) -> bool:
    if page.memo('reduced-motion-query', lambda: _sheets_query_reduced_motion(page)):
        return True
    if page.document is not None:  # <link media>, <style media>, <source media>
        for element in iter_elements(page.document):
            if _REDUCED_MOTION in element.attrs.get('media', '').lower():
                return True
    return False


def _transform_transition_hit(site: DeclarationSite) -> Hit | None:
    if property_name(site.declaration) in ('transition', 'transition-property') \
            and 'transform' in _words(site.declaration.value):
        return Hit(site.file, site.line, site.evidence())
    return None


def _first_keyframes(page: Page) -> Hit | None:
    for source in page.styles:
        for name, variants in source.sheet.keyframes.items():
            return Hit(source.file, variants[0].line if variants else source.first_line, f'@keyframes {name}')
    return None


@check('reduced-motion', 'hard')
def reduced_motion(page: Page) -> Iterator[Hit]:
    first = page.memo('first-keyframes', lambda: _first_keyframes(page)) \
        or next(declaration_hits(page, 'transform-transitions', _transform_transition_hit), None)
    motion = (first.file, first.line, first.evidence) if first else None
    if motion and not _has_reduced_motion_query(page):
        file, line, what = motion
        yield Hit(file, line, f'{what}: no prefers-reduced-motion query in the page\'s CSS')


# Focus -----------------------------------------------------------------------------------------

_REMOVAL_VALUES = ('none', '0', '0px')
_FOCUS_TARGET_TYPES = ('*', 'a', 'button', 'input', 'select', 'textarea')


def _removes_outline(declaration: Declaration) -> bool:
    name = declaration.property.lower()
    words = _words(declaration.value)
    if name == 'outline':
        return any(word in _REMOVAL_VALUES for word in words)
    if name == 'outline-style':
        return 'none' in words
    if name == 'outline-width':
        return words[:1] in (['0'], ['0px'])
    return False


def _final_type(selector: str) -> str | None:
    compound = re.split(r'\s*[\s>+~]\s*', selector.strip())[-1]
    if '::' in compound:
        return None
    match = re.match(r'\*|[a-zA-Z][\w-]*', compound)
    return match.group(0).lower() if match else None


_FOCUS_PSEUDO = re.compile(r':focus(?:-visible)?(?![\w-])', re.IGNORECASE)  # :focus-within is not focus
_KEEPS_KEYBOARD_RING = re.compile(r':not\(\s*:focus-visible\s*\)', re.IGNORECASE)
_FOCUS_DRAWING = ('outline', 'outline-style', 'outline-width', 'outline-color')


def _focus_selector(selector: str) -> bool:
    return bool(_FOCUS_PSEUDO.search(selector))


def _scan_focus_style(page: Page) -> bool:
    """A :focus/:focus-visible rule that draws something: outline or box-shadow not removed."""
    for _, rule in page.rules():
        if not any(_focus_selector(selector) for selector in rule.selectors):
            continue
        for declaration in rule.declarations:
            name = declaration.property.lower()
            if name in _FOCUS_DRAWING and not _removes_outline(declaration):
                return True
            if name == 'box-shadow' and declaration.value.strip().lower() != 'none':
                return True
    return False


def _has_focus_style(page: Page) -> bool:
    return page.memo('focus-style', lambda: _scan_focus_style(page))


def _scan_focus_removals(page: Page) -> list[tuple[str, Rule, Declaration]]:
    removals = []
    for source, rule in page.rules():
        # :focus:not(:focus-visible) drops the mouse ring only: the browser keyboard ring stays
        targets = [selector for selector in rule.selectors
                   if (_focus_selector(selector) or _final_type(selector) in _FOCUS_TARGET_TYPES)
                   and not _KEEPS_KEYBOARD_RING.search(selector)]
        if not targets:
            continue
        for declaration in rule.declarations:
            if _removes_outline(declaration):
                removals.append((source.file, rule, declaration))
    return removals


def _focus_removals(page: Page) -> list[tuple[str, Rule, Declaration]]:
    return page.memo('focus-removals', lambda: _scan_focus_removals(page))


@check('focus-removed', 'hard', css_only=True)
def focus_removed(page: Page) -> Iterator[Hit]:
    if _has_focus_style(page):
        return
    for file, rule, declaration in _focus_removals(page):
        yield Hit(file, declaration.line,
                  f'{rule.selector} {{ {declaration.property}: {declaration.value} }} and no :focus-visible ring')


def _controls(document: Document) -> list[Element]:
    controls = []
    for element in iter_elements(document):
        tag = element.tag
        if (tag == 'a' and 'href' in element.attrs) or tag in ('button', 'select', 'textarea') \
                or (tag == 'input' and element.attrs.get('type', '').lower() != 'hidden') \
                or 'tabindex' in element.attrs or element.attrs.get('role') == 'button':
            if not _hidden(element):
                controls.append(element)
    return controls


@check('focus-default', 'warn', scopes=('page',))
def focus_default(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    reported = page.memo('focus-default-reported', list)  # once per stylesheet set: the fix is in its CSS
    if reported:
        return
    if page.memo('any-focus-rule', lambda: any(
            _focus_selector(selector) for _, rule in page.rules() for selector in rule.selectors)):
        return
    if _focus_removals(page):
        return  # focus-removed reports it
    controls = _controls(page.document)
    if not controls:
        return
    reported.append(page.file)
    yield Hit(page.file, controls[0].line,
              f'{len(controls)} controls and no :focus or :focus-visible rule: browser ring only')


def _wide_100vw_hit(site: DeclarationSite) -> Hit | None:
    if property_name(site.declaration) in ('width', 'min-width') \
            and re.search(r'(?<![\d.])100vw\b', site.declaration.value.lower()):
        return Hit(site.file, site.line, site.evidence() + ': 100vw includes the scrollbar (overflow)')
    return None


@check('wide-100vw', 'warn')
def wide_100vw(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'wide-100vw', _wide_100vw_hit)


# Hidden content, hero ---------------------------------------------------------------------------

_REVEAL = re.compile(r'(?<![a-z])(reveal|fade|animate|aos|in-view|appear|enter|rise|slide|stagger|observe)',
                     re.IGNORECASE)
_JS_SCOPED = re.compile(r'\.js(?![\w-])|\.js-[\w-]|\[data-js|no-js', re.IGNORECASE)
_SCRIPTING_QUERY = re.compile(r'scripting\s*:\s*enabled', re.IGNORECASE)
_HIDE_ALLOWED = re.compile(r'tooltip|modal|menu|dialog|toast|:hover|:focus|\[open|sr-only', re.IGNORECASE)
_FRAMEWORK_TRANSITION = re.compile(r'-(enter-from|leave-to|enter-active|leave-active)\b', re.IGNORECASE)
_STATE_NOT = re.compile(r':not\(\s*\.(?:is-)?(show|shown|active|open|visible)\b', re.IGNORECASE)


def _is_zero(value: str) -> bool:
    try:
        return float(value.strip().rstrip('%')) == 0
    except ValueError:
        return False


def _hides(declaration: Declaration) -> bool:
    name = declaration.property.lower()
    if name == 'opacity':
        return _is_zero(declaration.value)
    return name == 'visibility' and declaration.value.strip().lower() == 'hidden'


def _ends_visible(steps) -> bool:
    final = [step for step in steps if step.selector in ('to', '100%')]
    if not final:
        return False
    for declaration in reversed(final[-1].declarations):
        if declaration.property.lower() == 'opacity':
            try:
                value = declaration.value.strip()
                return (float(value.rstrip('%')) / 100 if value.endswith('%') else float(value)) >= 1
            except ValueError:
                return False
    return False


def _animated_in(page: Page, selector: str, keyframes: dict) -> bool:
    """A rule on the same selector runs an animation whose keyframes end at opacity 1 (CSS-only fade-in)."""
    normal = ' '.join(selector.split())
    for _, rule in page.rules():
        if normal not in (' '.join(item.split()) for item in rule.selectors):
            continue
        for declaration in rule.declarations:
            if property_name(declaration) in ('animation', 'animation-name'):
                for word in _words(declaration.value):
                    variants = keyframes.get(word.strip('"\''), ())
                    if any(_ends_visible(variant.steps) for variant in variants):
                        return True
    return False


@check('hidden-until-js', 'hard', css_only=True)
def hidden_until_js(page: Page) -> Iterator[Hit]:
    keyframes = {name.lower(): variants for name, variants in page.keyframes().items()}
    for source, rule in page.rules():
        if any(at_rule.lower().startswith('@starting-style') or _SCRIPTING_QUERY.search(at_rule)
               for at_rule in rule.at_rules):
            continue
        hiding = [declaration for declaration in rule.declarations if _hides(declaration)]
        if not hiding:
            continue
        for selector in rule.selectors:
            if not _REVEAL.search(selector) or _JS_SCOPED.search(selector) or _HIDE_ALLOWED.search(selector) \
                    or _FRAMEWORK_TRANSITION.search(selector) or _STATE_NOT.search(selector):
                continue
            if _animated_in(page, selector, keyframes):
                continue
            declaration = hiding[0]
            yield Hit(source.file, declaration.line,
                      f'{selector} {{ {declaration.property}: {declaration.value} }}: hidden until a script runs')
            break


_VIEWPORT_HEIGHT = re.compile(r'(?<![\w.])(?:\d*\.)?\d+vh\b', re.IGNORECASE)
_SMALL_VIEWPORT_HEIGHT = re.compile(r'(?<![\w.])(?:\d*\.)?\d+[sdl]vh\b', re.IGNORECASE)


@check('hero-vh', 'hard', css_only=True)
def hero_vh(page: Page) -> Iterator[Hit]:
    all_rules = list(page.rules())
    for position, (source, rule) in enumerate(all_rules):
        hero_selectors = [selector for selector in rule.selectors if 'hero' in selector.lower()]
        if not hero_selectors:
            continue
        for index, declaration in enumerate(rule.declarations):
            name = declaration.property.lower()
            if name not in ('height', 'min-height') or not _VIEWPORT_HEIGHT.search(declaration.value):
                continue
            if any(later.property.lower() == name and _SMALL_VIEWPORT_HEIGHT.search(later.value)
                   for later in rule.declarations[index + 1:]):
                continue
            # a later same-selector rule (an @supports fallback) fixes it too
            if any(set(hero_selectors) & set(other.selectors) and any(
                    later.property.lower() == name and _SMALL_VIEWPORT_HEIGHT.search(later.value)
                    for later in other.declarations) for _, other in all_rules[position + 1:]):
                continue
            yield Hit(source.file, declaration.line,
                      f'{rule.selector} {{ {name}: {declaration.value} }}: add a later {name} in svh/dvh')


# Media, labels ---------------------------------------------------------------------------------

def _has_accessible_label(element: Element) -> bool:
    attrs = element.attrs
    return (attrs.get('aria-hidden', '').strip().lower() == 'true' or 'hidden' in attrs
            or bool(attrs.get('aria-label', '').strip()) or bool(attrs.get('aria-labelledby', '').strip())
            or attrs.get('role', '').strip().lower() in ('img', 'presentation', 'none'))


_DISPLAY_NONE = re.compile(r'(?:^|;)\s*display\s*:\s*none\b', re.IGNORECASE)
_SPRITE_PARTS = frozenset({'defs', 'symbol', 'style', 'title'})


def _svg_draws_nothing(svg: Element) -> bool:
    """display:none, or a sprite sheet: element children only defs/symbol/style/title."""
    if _DISPLAY_NONE.search(svg.attrs.get('style', '')):
        return True
    children = svg.children
    return bool(children) and all(child.tag in _SPRITE_PARTS for child in children)


@check('svg-label', 'hard', content=True)
def svg_label(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element in iter_elements(page.document):
        if element.tag not in ('svg', 'canvas'):
            continue
        if any(ancestor.tag == 'svg' for ancestor in element.ancestors()):
            continue  # the outer svg answers for it
        if element.tag == 'svg' and _svg_draws_nothing(element):
            continue
        if _has_accessible_label(element) or any(_has_accessible_label(ancestor) for ancestor in element.ancestors()):
            continue
        if element.tag == 'svg' and any(child.tag == 'title' and child.text_content().strip()
                                        for child in element.children):
            continue
        if element.tag == 'canvas' and element.text_content().strip():
            continue
        yield Hit(page.file, element.line,
                  f'{tag_evidence(element)}: add aria-hidden="true" (decorative) or role="img" + aria-label')


@check('autoplay-muted', 'hard', content=True)
def autoplay_muted(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for video in find_all(page.document, 'video'):
        if 'autoplay' in video.attrs and 'muted' not in video.attrs:
            yield Hit(page.file, video.line, f'{tag_evidence(video)} autoplay without muted')


def _aria_named(element: Element) -> bool:
    return bool(element.attrs.get('aria-label', '').strip() or element.attrs.get('aria-labelledby', '').strip()
                or element.attrs.get('title', '').strip())


_NAME_MASKED = frozenset({'script', 'style', 'template'})


def _content_named(element: Element) -> bool:
    """Name from content: any text (code/kbd/samp/pre count), img alt, svg <title>, a descendant's
    aria-label(ledby) or title; script, style, template and aria-hidden/hidden subtrees give nothing."""
    stack = list(reversed(element.contents))
    while stack:
        node = stack.pop()
        if isinstance(node, str):
            if node.strip():
                return True
            continue
        if node.tag in _NAME_MASKED or 'hidden' in node.attrs \
                or node.attrs.get('aria-hidden', '').strip().lower() == 'true':
            continue
        if _aria_named(node) or (node.tag == 'img' and node.attrs.get('alt', '').strip()):
            return True
        stack.extend(reversed(node.contents))
    return False


@check('control-name', 'hard', content=True)
def control_name(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    labelled_ids = {label.attrs.get('for', '') for label in find_all(page.document, 'label')} - {''}
    for element in iter_elements(page.document):
        tag = element.tag
        if tag not in ('input', 'select', 'textarea', 'a', 'button') or _hidden(element):
            continue
        if tag in ('input', 'select', 'textarea'):
            kind = element.attrs.get('type', 'text').strip().lower() if tag == 'input' else tag
            if kind in ('hidden', 'submit', 'button', 'reset'):
                continue
            if kind == 'image':
                named = bool(element.attrs.get('alt', '').strip()) or _aria_named(element)
            else:
                named = (_aria_named(element) or element.attrs.get('id', '') in labelled_ids
                         or any(ancestor.tag == 'label' for ancestor in element.ancestors()))
            if not named:
                yield Hit(page.file, element.line, f'{tag_evidence(element)} has no label')
        else:
            if tag == 'a' and 'href' not in element.attrs:
                continue
            if not (_aria_named(element) or _content_named(element)):
                yield Hit(page.file, element.line, f'{tag_evidence(element)} has no text or aria-label')


@check('zoom-blocked', 'hard', scopes=('page',))
def zoom_blocked(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for meta in find_all(page.document, 'meta'):
        if meta.attrs.get('name', '').strip().lower() != 'viewport':
            continue
        content = meta.attrs.get('content', '').lower()
        settings = dict(
            (part.split('=', 1)[0].strip(), part.split('=', 1)[1].strip())
            for part in re.split(r'[,;]', content) if '=' in part)
        blocked = settings.get('user-scalable') in ('no', '0')
        try:
            blocked = blocked or float(settings.get('maximum-scale', '10')) < 2
        except ValueError:
            pass
        if blocked:
            yield Hit(page.file, meta.line, f'<meta name="viewport" content="{content}">: let users zoom')


@check('img-alt', 'hard', content=True)
def img_alt(page: Page) -> Iterator[Hit]:
    """Shared with seo: missing alt fails; alt="" marks a decorative image and passes."""
    if page.document is None:
        return
    for image in find_all(page.document, 'img'):
        if any(ancestor.tag == 'noscript' for ancestor in image.ancestors()):
            continue  # a no-JS tracking pixel, never shown with scripts on
        if 'alt' not in image.attrs:
            yield Hit(page.file, image.line, f'{tag_evidence(image, ("src", "class"))} has no alt')


@check('lang', 'hard', scopes=('page',))
def lang(page: Page) -> Iterator[Hit]:
    """Shared with seo: <html> needs a lang."""
    if page.document is None:
        return
    elements = find_all(page.document, 'html')
    if not elements or not elements[0].attrs.get('lang', '').strip():
        yield Hit(page.file, elements[0].line if elements else 1, '<html> has no lang')


# Copy ------------------------------------------------------------------------------------------

_PLACEHOLDER_NAMES = re.compile(r'\b(jane doe|john smith|john doe|example user|lorem ipsum)\b', re.IGNORECASE)
_ACME = re.compile(r'\bAcme\b')
_ACME_ALLOWED_USES = 3


@check('placeholder-names', 'hard', content=True)
def placeholder_names(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    blocks = text_blocks(page.document)
    acme_uses = sum(len(_ACME.findall(text)) for _, text in blocks)
    acme_allowed = bool(_ACME.search(page.document.title or '')) or acme_uses >= _ACME_ALLOWED_USES
    for element, text in blocks:
        for match in _PLACEHOLDER_NAMES.finditer(text):
            yield Hit(page.file, element.line, f'"{context(text, match.start(), match.end())}": a placeholder name')
        if not acme_allowed:
            for match in _ACME.finditer(text):
                yield Hit(page.file, element.line, f'"{context(text, match.start(), match.end())}": Acme placeholder')


_LEFTOVER = re.compile(r'\{\{|\[object Object\]|\bTODO\b|\bFILL ME\b'
                       r'|(?:[:=$]|\d)\s*(?:undefined|NaN)\b')  # a value slot: "Price: undefined", "$NaN"
_EMPTY_VALUES = ('undefined', 'NaN')  # a text node of only this = an unfilled value
_TBD = re.compile(r'\bTBD\b')
_PLACEHOLDER_IMAGE = re.compile(r'placehold\.co|via\.placeholder\.com|dummyimage\.com|source\.unsplash\.com/random',
                                re.IGNORECASE)


@check('leftover-text', 'hard', content=True)
def leftover_text(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element, text in text_blocks(page.document):
        for match in _LEFTOVER.finditer(text):
            yield Hit(page.file, element.line, f'"{context(text, match.start(), match.end())}": leftover text')
    for owner, text in iter_visible_text(page.document):
        if text.strip() in _EMPTY_VALUES:
            yield Hit(page.file, owner.line, f'<{owner.tag}>{text.strip()}</{owner.tag}>: leftover text')
    for image in find_all(page.document, 'img'):
        source = image.attrs.get('src', '') + ' ' + image.attrs.get('srcset', '')
        if _PLACEHOLDER_IMAGE.search(source):
            yield Hit(page.file, image.line, f'{tag_evidence(image, ("src",))}: placeholder image service')


@check('leftover-tbd', 'warn', content=True)
def leftover_tbd(page: Page) -> Iterator[Hit]:
    """TBD may be deliberate: WARN; "to be announced" is the honest form of an empty slot."""
    if page.document is None:
        return
    for element, text in text_blocks(page.document):
        for match in _TBD.finditer(text):
            yield Hit(page.file, element.line,
                      f'"{context(text, match.start(), match.end())}": write "to be announced", or confirm')


_INVENTED_METRICS = re.compile('|'.join((
    r'\b\d+(?:\.\d+)?x faster\b',
    r'\btrusted by \d',
    r'\b99\.9\d*\s?%',
    r'\b\d[\d,]*\+\s*(?:teams|users|customers|developers|companies|players)\b',
    r'\b\d+(?:\.\d+)?%\s+(?:faster|uptime|conversion|growth|more|less|fewer)\b',
    r'\bsaves \d+ hours\b',
)), re.IGNORECASE)


@check('invented-metric', 'warn', content=True)
def invented_metric(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element, text in text_blocks(page.document):
        for match in _INVENTED_METRICS.finditer(text):
            yield Hit(page.file, element.line,
                      f'"{match.group(0)}": a real figure from the user? then confirm it')


_SUCCESS_WORDS = re.compile(r"\b(sent|thanks|thank you|subscribed|received|confirmed|signed up|you['’]re in)\b",
                            re.IGNORECASE)
_NEGATION = re.compile(r'\b(not|nothing|never|failed|soon)\b', re.IGNORECASE)
_REQUEST = re.compile(r'fetch\s*\(|XMLHttpRequest|sendBeacon|\.submit\s*\(|axios|\$\.(?:ajax|post)\b')
_STRING_LITERAL = re.compile(r'''(["'`])((?:\\.|(?!\1)[^\\\n]){4,140})\1''')


@check('fake-send', 'warn', scopes=('page',), content=True)
def fake_send(page: Page) -> Iterator[Hit]:
    document = page.document
    if document is None:
        return
    forms = find_all(document, 'form')
    submits = [element for element in iter_elements(document)
               if element.tag in ('button', 'input') and element.attrs.get('type', '').lower() == 'submit']
    if not forms and not submits:
        return
    scripts = [script for script in page.scripts
               if 'json' not in (script.element.attrs.get('type', '') if script.element else '').lower()]
    if any(_REQUEST.search(script.text) for script in scripts):
        return
    native = any(form.attrs.get('action', '').strip() not in ('', '#') for form in forms)
    if native and not any('preventDefault' in script.text for script in scripts):
        return  # the browser posts the form itself
    for script in scripts:
        for match in _STRING_LITERAL.finditer(script.text):
            words = match.group(2).split()
            if len(words) < 2 or not _SUCCESS_WORDS.search(' '.join(words[:4])) or _NEGATION.search(match.group(2)):
                continue
            line = script.first_line + script.text.count('\n', 0, match.start())
            yield Hit(script.file, line, f'"{clip(match.group(2), 80)}" shown with no request sent')


# Page state ------------------------------------------------------------------------------------

@check('js-rendered', 'warn', scopes=('page',))
def js_rendered(page: Page) -> Iterator[Hit]:
    if page.document is None or not is_js_shell(page.document):
        return
    facts = js_shell_facts(page.document)
    yield Hit(page.file, 1, f'content checks skipped, run --render ({facts.marker}, {facts.words} words)')
