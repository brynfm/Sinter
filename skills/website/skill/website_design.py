"""Static design checks: each a registered function over a Page; hard ones FAIL, warn ones WARN."""
from __future__ import annotations

import bisect
import functools
import json
import re
from pathlib import Path
from typing import Callable, Iterable, Iterator

from website_colour import srgb_to_oklch
from website_core import DeclarationSite, Hit, Page, check, clip, is_js_shell, js_shell_facts
from website_css import Declaration, Rule, find_colours, parse_colour, split_top_level
from website_html import (INLINE_ELEMENTS, MASKED_ELEMENTS, Document, Element, find_all, iter_elements,
                          iter_visible_text, visible_text)

DATA_DIRECTORY = Path(__file__).resolve().parent / 'data'

# Shared helpers --------------------------------------------------------------------------------


def text_blocks(document: Document, skip: Callable[[Element], bool] | None = None) -> list[tuple[Element, str]]:
    """(nearest block element, its visible text) in document order; inline children joined without a gap.
    skip(owner) true leaves that text piece out."""
    entries: dict[int, list] = {}
    order: list[list] = []
    previous = None
    for owner, text in iter_visible_text(document):
        if skip is not None and skip(owner):
            continue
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


_INLINE_HIDDEN = re.compile(r'(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b', re.IGNORECASE)


def _hidden(element: Element) -> bool:
    """Not rendered or not exposed: hidden/aria-hidden/template/noscript, or style="display:none" /
    "visibility:hidden" (a honeypot field), on it or an ancestor."""
    for node in (element, *element.ancestors()):
        if node.is_masked() and node.tag not in ('code', 'pre', 'kbd', 'samp'):
            return True
        if _INLINE_HIDDEN.search(node.attrs.get('style', '')):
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
_STATE_WORDS = r'(?:show|shown|active|open|visible|current|selected)'
_STATE_NOT = re.compile(rf':not\(\s*\.(?:is-)?{_STATE_WORDS}\b', re.IGNORECASE)
# the selector plus a state: .is-current, .selected, [aria-current], [aria-selected], [aria-expanded=true]
_STATE_SUFFIX = re.compile(rf'^(?:\.(?:is-)?{_STATE_WORDS}|\[aria-(?:current|selected)(?:=["\']?true["\']?)?\]'
                           rf'|\[aria-expanded=["\']?true["\']?\])+$', re.IGNORECASE)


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


def _shows(declaration: Declaration) -> bool:
    name = declaration.property.lower()
    if name == 'opacity':
        return not _is_zero(declaration.value)
    return name == 'visibility' and declaration.value.strip().lower() == 'visible'


def _state_restored(page: Page, selector: str) -> bool:
    """A rule on the selector plus a state class (.slide.is-current) shows it again: a slider or tab set whose
    current item is marked in the markup, not hidden until a script runs."""
    normal = ' '.join(selector.split())
    for _, rule in page.rules():
        for item in rule.selectors:
            item = ' '.join(item.split())
            if item.startswith(normal) and _STATE_SUFFIX.match(item[len(normal):]) \
                    and any(_shows(declaration) for declaration in rule.declarations):
                return True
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
            if _animated_in(page, selector, keyframes) or _state_restored(page, selector):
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
        control = next((ancestor for ancestor in element.ancestors() if ancestor.tag in ('a', 'button')), None)
        if control is not None and visible_text(control).strip():
            continue  # an icon beside the link's own words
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


# Taste checks (waivable) -----------------------------------------------------------------------

RuleHitOf = Callable[[str, str, list, 'Element | None'], Iterable[Hit]]


def rule_hits(page: Page, name: str, hit_of: RuleHitOf) -> Iterator[Hit]:
    """hit_of(file, selector, declarations, element) per rule (memoised per stylesheet set) and per style=""."""
    def scan_sheets() -> list[Hit]:
        hits: list[Hit] = []
        for source, rule in page.rules():
            hits.extend(hit_of(source.file, rule.selector, rule.declarations, None))
        return hits
    yield from page.memo(name, scan_sheets)
    if page.document is not None:
        for element, _, declarations in page.document.inline_styles:
            yield from hit_of(page.file, f'<{element.tag}> style', declarations, element)


def _is_token(declaration: Declaration) -> bool:
    return declaration.property.startswith('--')


_TAILWIND_PALETTE = re.compile(
    r'^--color-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo'
    r'|violet|purple|fuchsia|pink|rose)-(?:50|100|200|300|400|500|600|700|800|900|950)$', re.IGNORECASE)
_FRAMEWORK_TOKEN = re.compile(r'^--(?:tw-|color-(?:black|white|transparent|current|inherit)$)', re.IGNORECASE)
_HEADING_TAGS = ('h1', 'h2', 'h3', 'h4', 'h5', 'h6')


def _framework_token(declaration: Declaration) -> bool:
    """Tailwind's default palette and internals: shipped in every build, not the project's choice."""
    return bool(_TAILWIND_PALETTE.match(declaration.property) or _FRAMEWORK_TOKEN.match(declaration.property))


def _classes(element: Element) -> list[str]:
    return element.attrs.get('class', '').split()


def _length_pixels(value: str) -> float | None:
    match = re.fullmatch(r'\s*(\d*\.?\d+)(px|rem|em)\s*', value.lower())
    if not match:
        return None
    return float(match.group(1)) * (1 if match.group(2) == 'px' else 16)


# Motion and layout ---

_LAYOUT_PROPERTIES = frozenset('width height top left right bottom inset flex-basis grid-template-columns'.split())


def _layout_transition_hit(site: DeclarationSite) -> Hit | None:
    if property_name(site.declaration) not in ('transition', 'transition-property'):
        return None
    named = [word for word in _words(site.declaration.value) if word in _LAYOUT_PROPERTIES]
    if named:
        return Hit(site.file, site.line, f'{site.evidence()}: animates layout ({named[0]}); use transform or opacity')
    return None


def _scan_layout_keyframes(page: Page) -> list[Hit]:
    hits = []
    for source in page.styles:
        for name, variants in source.sheet.keyframes.items():
            for variant in variants:
                for step in variant.steps:
                    for declaration in step.declarations:
                        if property_name(declaration) in _LAYOUT_PROPERTIES:
                            hits.append(Hit(source.file, declaration.line,
                                            f'@keyframes {name} {{ {step.selector} {{ {declaration.property}: '
                                            f'{declaration.value} }} }}: animates layout'))
    return hits


@check('layout-animation', 'taste')
def layout_animation(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'layout-transitions', _layout_transition_hit)
    yield from page.memo('layout-keyframes', lambda: _scan_layout_keyframes(page))


def _focus_fade_hits(file: str, selector: str, declarations: list, element) -> list[Hit]:
    if element is not None or not _focus_selector(selector):
        return []
    hits = []
    for declaration in declarations:
        if property_name(declaration) not in ('transition', 'transition-property'):
            continue
        named = [word for word in _words(declaration.value)
                 if word.startswith('outline') or word in ('box-shadow', 'opacity', 'all')]
        if named:
            hits.append(Hit(file, declaration.line,
                            f'{selector} {{ {declaration.property}: {declaration.value} }}: the focus ring fades in'))
    return hits


@check('focus-ring-fade', 'taste')
def focus_ring_fade(page: Page) -> Iterator[Hit]:
    yield from rule_hits(page, 'focus-ring-fade', _focus_fade_hits)


_ROOT_SELECTOR = re.compile(r'(?:html|body|:root)(?:\s+body)?')  # bare only: body.menu-open is a scroll lock


def _on_root(site: DeclarationSite) -> bool:
    if site.element is not None:
        return site.element.tag in ('html', 'body')
    selectors = site.rule.selectors if site.rule is not None and site.rule.selectors else (site.selector or '',)
    return any(_ROOT_SELECTOR.fullmatch(selector.strip().lower()) for selector in selectors)


def _overflow_hidden_hit(site: DeclarationSite) -> Hit | None:
    declaration = site.declaration
    if property_name(declaration) in ('overflow', 'overflow-x') and 'hidden' in _words(declaration.value) \
            and _on_root(site):
        return Hit(site.file, site.line, f'{site.evidence()}: hides an overflow bug instead of fixing it')
    return None


@check('body-overflow-hidden', 'taste')
def body_overflow_hidden(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'body-overflow-hidden', _overflow_hidden_hit)


_HEADINGISH = re.compile(r'(?<![\w-])h[1-6](?![\w-])|title|heading|headline|display|hero|wordmark|masthead',
                         re.IGNORECASE)
_CAPS_FONT_SIZE = 28


def _tight_line_height(value: str) -> bool:
    match = re.fullmatch(r'\s*(\d*\.?\d+)(%|em|rem)?\s*', value.lower())
    if not match:
        return False
    return float(match.group(1)) < (100 if match.group(2) == '%' else 1.0)


def _caps_hits(file: str, selector: str, declarations: list, element) -> list[Hit]:
    if not any(property_name(d) == 'text-transform' and 'uppercase' in _words(d.value) for d in declarations):
        return []
    sizes = [_length_pixels(d.value) for d in declarations if property_name(d) == 'font-size']
    large = bool(sizes) and (sizes[-1] or 0) >= _CAPS_FONT_SIZE
    heading = bool(_HEADINGISH.search(selector)) or (element is not None and element.tag in _HEADING_TAGS)
    if not (heading or large):
        return []
    return [Hit(file, d.line, f'{selector} {{ line-height: {d.value} }} with uppercase: lines touch')
            for d in declarations if property_name(d) == 'line-height' and _tight_line_height(d.value)]


@check('caps-line-height', 'taste')
def caps_line_height(page: Page) -> Iterator[Hit]:
    yield from rule_hits(page, 'caps-line-height', _caps_hits)


# Colour ---

def _is_literal(token: str) -> bool:
    return token.startswith('#') or token.lower().startswith(('rgb', 'hsl', 'oklch', 'oklab'))


_SHADOW_PROPERTIES = ('box-shadow', 'text-shadow', 'filter', 'backdrop-filter')
_ACHROMATIC = 0.02


def _colour_literals(value: str, name: str = '') -> list[str]:
    """Literal colours; a see-through black or grey in a shadow or filter is a neutral shadow, not a palette colour."""
    shadow = name in _SHADOW_PROPERTIES
    return [token for token, (red, green, blue, alpha) in find_colours(value)
            if alpha != 0 and _is_literal(token)
            and not (shadow and alpha < 1 and max(red, green, blue) - min(red, green, blue) < _ACHROMATIC)]


_GENERIC_FAMILIES = frozenset(
    'serif sans-serif monospace cursive fantasy system-ui ui-serif ui-sans-serif ui-monospace ui-rounded math emoji '
    'fangsong inherit initial unset revert revert-layer -apple-system blinkmacsystemfont'.split())


def _first_family(value: str) -> str | None:
    """First family, lower-cased and unquoted; None for an empty value or one holding var()."""
    if 'var(' in value.lower():
        return None
    parts = split_top_level(value)
    return parts[0].strip().strip('"\'').strip().lower() if parts and parts[0].strip() else None


def _has_colour_token(declarations: Iterable[Declaration]) -> bool:
    return any(_is_token(d) and not _framework_token(d) and find_colours(d.value) for d in declarations)


_MONOSPACE_SELECTOR = re.compile(r'(?<![\w-])(?:code|pre|kbd|samp)(?![\w-])', re.IGNORECASE)


def _monospace_site(site: DeclarationSite) -> bool:
    if 'monospace' in site.declaration.value.lower():
        return True
    if site.element is not None:
        return site.element.tag in ('code', 'pre', 'kbd', 'samp')
    return bool(_MONOSPACE_SELECTOR.search(site.selector or ''))


def _font_tokens(declarations: Iterable[Declaration]) -> bool:
    return any(_is_token(d) and _FONT_TOKEN.match(d.property) for d in declarations)


def _literal_hit(site: DeclarationSite, fonts: bool = False) -> Hit | None:
    """fonts: the project has a --font-* token, so a font-family literal has a token to use instead."""
    declaration = site.declaration
    if _is_token(declaration) or site.print_only:
        return None
    # pure black and white: pure-black-white reports them, one declaration gives one FAIL
    literals = [token for token in _colour_literals(declaration.value, property_name(declaration))
                if not _pure(token)]
    if literals:
        return Hit(site.file, site.line, f'{site.evidence()}: colour literal {literals[0]}, use a token')
    if fonts and property_name(declaration) == 'font-family' and not _monospace_site(site):
        family = _first_family(declaration.value)
        if family and family not in _GENERIC_FAMILIES and not _icon_family(family):
            return Hit(site.file, site.line, f'{site.evidence()}: font literal, use a token')
    return None


@check('colour-literal', 'taste')
def colour_literal(page: Page) -> Iterator[Hit]:
    """Only where the project has its own colour tokens: a page with no tokens has nothing to use instead.
    Font literals only where it also has a --font-* token."""
    if page.memo('colour-tokens', lambda: _has_colour_token(
            site.declaration for site in page.declarations(include_inline=False))):
        fonts = page.memo('font-tokens', lambda: _font_tokens(
            site.declaration for site in page.declarations(include_inline=False)))
        yield from declaration_hits(page, f'colour-literals-{fonts}', lambda site: _literal_hit(site, fonts))
        return
    inline = list(page.inline_declarations())
    if _has_colour_token(site.declaration for site in inline):
        fonts = _font_tokens(site.declaration for site in inline)
        for site in inline:
            hit = _literal_hit(site, fonts)
            if hit:
                yield hit


_COLOURED_PROPERTIES = ('color', 'background', 'background-color', 'outline', 'outline-color')


def _pure_kind(red: float, green: float, blue: float, alpha: float) -> str | None:
    if alpha > 0.999 and (min(red, green, blue) > 0.999 or max(red, green, blue) < 0.001):
        return 'white' if red > 0.5 else 'black'
    return None


def _pure(token: str) -> bool:
    return any(_pure_kind(*colour) for _, colour in find_colours(token))


def _pure_hit(site: DeclarationSite) -> Hit | None:
    """Print-only rules and sheets skipped: black on white is right on paper."""
    declaration = site.declaration
    name = property_name(declaration)
    if _is_token(declaration) or site.print_only or not (name in _COLOURED_PROPERTIES or name.startswith('border')):
        return None
    for token, colour in find_colours(declaration.value):
        kind = _pure_kind(*colour)
        if kind:
            return Hit(site.file, site.line, f'{site.evidence()}: pure {kind} ({token}); tint it toward the palette')
    return None


@check('pure-black-white', 'taste')
def pure_black_white(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'pure-black-white', _pure_hit)


_GRADIENT_START = re.compile(r'(?<![\w-])(repeating-)?(?:linear|radial|conic)-gradient\(', re.IGNORECASE)
_CHROMATIC = 0.04
_VISIBLE_ALPHA = 0.05
_DARK_PAPER_LIGHTNESS = 0.4
_PAPER_TOKENS = ('--color-paper', '--paper', '--color-bg', '--bg', '--background', '--color-background')
_PURPLE_FAMILIES = frozenset({'purple', 'violet', 'fuchsia'})
_PARTNER_FAMILIES = frozenset({'blue', 'indigo', 'pink'})
_UTILITY_STOP = re.compile(r'(?:^|:)(?:from|via|to)-([a-z]+)-\d{2,3}(?:/\d+)?$')
# a purple verdict needs a clear purple stop or stops this far apart: deep blues (#1e3a8a, #172554) sit at
# 265-268 degrees, inside the purple band, so a one-hue blue ramp is not purple to blue; indigos sit at 277
_CLEAR_PURPLE_HUE = 274
_HUE_SEPARATION = 20


def _gradient_bodies(value: str) -> list[str]:
    """Text inside each non-repeating gradient( ) of a value."""
    bodies = []
    for match in _GRADIENT_START.finditer(value):
        depth, index = 1, match.end()
        while index < len(value) and depth:
            depth += {'(': 1, ')': -1}.get(value[index], 0)
            index += 1
        if not match.group(1):
            bodies.append(value[match.end():index - 1])
    return bodies


def _hue_names(hue: float) -> set[str]:
    names = set()
    if 265 <= hue <= 330:
        names.add('purple')
    if 200 <= hue < 265:
        names.add('blue')
    if 170 <= hue <= 230:
        names.add('cyan')
    if hue > 330 or hue <= 25:
        names.add('pink')
    return names


def _hue_gap(first: float, second: float) -> float:
    gap = abs(first - second) % 360
    return min(gap, 360 - gap)


def _gradient_verdict(body: str, dark_paper: bool) -> str | None:
    names: set[str] = set()
    hues: list[float] = []
    for _, (red, green, blue, alpha) in find_colours(body):
        if alpha <= _VISIBLE_ALPHA:
            continue
        _, chroma, hue = srgb_to_oklch(red, green, blue)
        if chroma > _CHROMATIC:
            hues.append(hue)
            names |= _hue_names(hue)
    separated = any(_CLEAR_PURPLE_HUE <= hue <= 330 for hue in hues) or any(
        _hue_gap(first, second) >= _HUE_SEPARATION for first in hues for second in hues)
    if 'purple' in names and 'blue' in names and separated:
        return 'purple to blue'
    if 'purple' in names and 'pink' in names and separated:
        return 'purple to pink'
    chromatic = len(hues)
    if 'cyan' in names and chromatic >= 2 and dark_paper:
        return 'cyan on dark'
    return None


_DARK_SCOPE = re.compile(r'dark', re.IGNORECASE)  # .dark, [data-theme=dark], [data-bs-theme=dark], [data-mode=dark]


def _dark_scoped(site: DeclarationSite) -> bool:
    """A prefers-color-scheme rule or a dark-theme selector: the dark variant of a site, not its paper."""
    rule = site.rule
    return rule is not None and (any('prefers-color-scheme' in at_rule.lower() for at_rule in rule.at_rules)
                                 or bool(_DARK_SCOPE.search(rule.selector)))


def _scan_dark_paper(page: Page) -> bool:
    for site in page.declarations(include_inline=False):
        if _dark_scoped(site):
            continue
        is_paper = site.declaration.property in _PAPER_TOKENS or (
            property_name(site.declaration) in ('background', 'background-color') and _on_root(site))
        colours = find_colours(site.declaration.value) if is_paper else []
        if colours and colours[0][1][3] > 0.5 and srgb_to_oklch(*colours[0][1][:3])[0] < _DARK_PAPER_LIGHTNESS:
            return True
    return False


def _gradient_hit(site: DeclarationSite, dark_paper: bool) -> Hit | None:
    value = site.declaration.value
    if 'gradient(' not in value.lower():
        return None
    for body in _gradient_bodies(value):
        verdict = _gradient_verdict(body, dark_paper)
        if verdict:
            return Hit(site.file, site.line, f'{site.evidence()}: {verdict} gradient')
    return None


@check('ai-gradient', 'taste')
def ai_gradient(page: Page) -> Iterator[Hit]:
    dark_paper = page.memo('dark-paper', lambda: _scan_dark_paper(page))
    yield from declaration_hits(page, f'ai-gradient-{dark_paper}', lambda site: _gradient_hit(site, dark_paper))
    if page.document is None:
        return
    for element in iter_elements(page.document):
        families = {match.group(1) for name in _classes(element) if (match := _UTILITY_STOP.search(name))}
        if families & _PURPLE_FAMILIES and families & _PARTNER_FAMILIES:
            yield Hit(page.file, element.line, f'{tag_evidence(element, ("class",))}: purple gradient utilities')


def _gradient_text_hits(file: str, selector: str, declarations: list, element) -> list[Hit]:
    clipped = [d for d in declarations if property_name(d) == 'background-clip' and 'text' in _words(d.value)]
    if not clipped:
        return []
    gradient = any(property_name(d) in ('background', 'background-image') and 'gradient(' in d.value.lower()
                   for d in declarations)
    transparent = any(property_name(d) in ('color', 'text-fill-color') and (
        d.value.strip().lower() == 'transparent' or (parse_colour(d.value) or (0, 0, 0, 1))[3] == 0)
        for d in declarations)
    if gradient or transparent:
        return [Hit(file, clipped[0].line, f'{selector} {{ background-clip: text }}: gradient or transparent text')]
    return []


@check('gradient-text', 'taste')
def gradient_text(page: Page) -> Iterator[Hit]:
    yield from rule_hits(page, 'gradient-text', _gradient_text_hits)


_STOCK_HEX = ('#0f172a', '#1e293b', '#6366f1', '#8b5cf6', '#3b82f6', '#f8fafc', '#64748b')
_STOCK_COLOURS = tuple((hex_value, parse_colour(hex_value)[:3]) for hex_value in _STOCK_HEX)
_CHANNEL_TOLERANCE = 1 / 255 + 1e-9


def _stock_hit(site: DeclarationSite) -> Hit | None:
    if _framework_token(site.declaration):
        return None
    for _, (red, green, blue, _) in find_colours(site.declaration.value):
        for hex_value, stock in _STOCK_COLOURS:
            if all(abs(a - b) <= _CHANNEL_TOLERANCE for a, b in zip((red, green, blue), stock)):
                return Hit(site.file, site.line, f'{site.evidence()}: stock Tailwind colour {hex_value}')
    return None


@check('stock-palette', 'taste')
def stock_palette(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'stock-palette', _stock_hit)


# Structure and type ---

_CARD_CONTAINER_WORDS = re.compile(r'grid|list|rail|row|wrap|deck|group|stack|container|section|scroller|track')


def _is_card(element: Element) -> bool:
    for name in _classes(element):
        name = re.sub(r'--.*$', '', name.lower())
        if re.search(r'(?:^|[-_])card$', name) and not _CARD_CONTAINER_WORDS.search(name):
            return True
    return False


@check('card-in-card', 'taste', content=True)
def card_in_card(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element in iter_elements(page.document):
        if _is_card(element):
            outer = next((ancestor for ancestor in element.ancestors() if _is_card(ancestor)), None)
            if outer is not None:
                yield Hit(page.file, element.line,
                          f'{tag_evidence(element, ("class",))} inside {tag_evidence(outer, ("class",))}')


_STOCK_DISPLAY = frozenset({'inter', 'roboto', 'open sans', 'poppins', 'lato', 'system-ui', '-apple-system',
                            'arial', 'helvetica', 'segoe ui'})
_FAMILY_SUFFIXES = ('var', 'variable', 'tight', 'display', 'neue')  # Inter Tight, Helvetica Neue
_DISPLAY_TOKEN = re.compile(r'^--font-(?:display|heading|title|hero)', re.IGNORECASE)


def _stock_family(family: str) -> bool:
    if family in _STOCK_DISPLAY:
        return True
    head, _, tail = family.rpartition(' ')
    return tail in _FAMILY_SUFFIXES and head in _STOCK_DISPLAY


_DISPLAY_TAGS = ('h1', 'h2', 'h3')
_DISPLAY_CLASS = re.compile(r'(?:^|-)(?:title|heading|headline|display)$', re.IGNORECASE)
_LAST_COMPOUND = re.compile(r'[^\s>+~]+$')


def _display_selector(selector: str) -> bool:
    """Some part of the selector list ends in h1-h3 or a class named like -title/-heading/-headline/-display."""
    for part in split_top_level(selector):
        compound = _LAST_COMPOUND.search(part.strip())
        if not compound:
            continue
        text = re.sub(r'::?[\w-]+(?:\([^)]*\))?', '', compound.group(0))
        tag = re.match(r'[a-zA-Z][\w-]*', text)
        if tag and tag.group(0).lower() in _DISPLAY_TAGS:
            return True
        classes = re.findall(r'\.([\w-]+)', text)
        if classes and _DISPLAY_CLASS.search(classes[-1]):
            return True
    return False


def _display_font_hit(site: DeclarationSite) -> Hit | None:
    declaration = site.declaration
    if _DISPLAY_TOKEN.match(declaration.property):
        wanted = True
    elif property_name(declaration) == 'font-family':
        wanted = (site.element is not None and site.element.tag in _DISPLAY_TAGS) or (
            site.selector is not None and _display_selector(site.selector))
    else:
        wanted = False
    family = _first_family(declaration.value) if wanted else None
    if family and _stock_family(family):
        return Hit(site.file, site.line, f'{site.evidence()}: {family} as the display face')
    return None


@check('display-font', 'taste')
def display_font(page: Page) -> Iterator[Hit]:
    yield from declaration_hits(page, 'display-font', _display_font_hit)


_MAX_FONT_FAMILIES = 3
_FONT_TOKEN = re.compile(r'^--font-(?!size|weight|leading|tracking|stretch|style|feature|variation)', re.IGNORECASE)


def _icon_family(family: str) -> bool:
    return 'icon' in family or 'awesome' in family or 'material symbols' in family


_FONT_KEYWORDS = frozenset(
    'normal bold bolder lighter italic oblique small-caps condensed expanded semi-condensed semi-expanded '
    'ultra-condensed ultra-expanded extra-condensed extra-expanded'.split())


def _monospace_stack(value: str) -> bool:
    parts = split_top_level(value)
    return bool(parts) and parts[-1].strip().lower() in ('monospace', 'ui-monospace')


def _family_entries(sites: Iterable[DeclarationSite]) -> list[tuple[str, str, int]]:
    entries = []
    for site in sites:
        declaration = site.declaration
        if _is_token(declaration):
            if not _FONT_TOKEN.match(declaration.property) or declaration.value.lstrip()[:1].isdigit():
                continue
        elif property_name(declaration) != 'font-family':
            continue
        if _monospace_stack(declaration.value):
            continue
        family = _first_family(declaration.value)
        if _is_token(declaration) and family in _FONT_KEYWORDS:
            continue
        if family and family not in _GENERIC_FAMILIES and not _icon_family(family):
            entries.append((family, site.file, site.line))
    return entries


@check('font-count', 'taste')
def font_count(page: Page) -> Iterator[Hit]:
    entries = page.memo('font-families', lambda: _family_entries(page.declarations(include_inline=False)))
    seen: dict[str, tuple[str, int]] = {}
    for family, file, line in [*entries, *_family_entries(page.inline_declarations())]:
        seen.setdefault(family, (file, line))
    if len(seen) > _MAX_FONT_FAMILIES:
        file, line = list(seen.values())[_MAX_FONT_FAMILIES]
        yield Hit(file, line, f'{len(seen)} font families ({", ".join(seen)}): keep to {_MAX_FONT_FAMILIES}')


_FAKE_CHROME = re.compile(
    r'(?<![a-z])(?:(?:browser|window|mac|osx)[-_]?(?:bar|chrome|dots|controls)|traffic[-_]?light'
    r'|window[-_]?(?:dots|buttons)|url[-_]?(?:bar|pill))', re.IGNORECASE)


@check('fake-chrome', 'taste')
def fake_chrome(page: Page) -> Iterator[Hit]:
    yield from page.memo('fake-chrome', lambda: [
        Hit(source.file, rule.line, f'{rule.selector}: drawn window chrome')
        for source, rule in page.rules() if _FAKE_CHROME.search(rule.selector)])
    if page.document is None:
        return
    for element in iter_elements(page.document):
        if _FAKE_CHROME.search(' '.join((*_classes(element), element.attrs.get('id', '')))):
            yield Hit(page.file, element.line, f'{tag_evidence(element, ("id", "class"))}: drawn window chrome')


# Copy ---

@functools.lru_cache(maxsize=1)
def load_words() -> dict:
    with open(DATA_DIRECTORY / 'words.json', encoding='utf-8') as handle:
        return json.load(handle)


def _buzzword_regex(pattern: str) -> str:
    body = ''
    for character in pattern.rstrip('*'):
        body += r'[-\s]' if character in ' -' else "['’]" if character == "'" else re.escape(character)
    return r'(?<!\w)' + body + (r'\w*' if pattern.endswith('*') else r'(?!\w)')


@functools.lru_cache(maxsize=1)
def _buzzwords() -> re.Pattern:
    return re.compile('|'.join(_buzzword_regex(pattern) for pattern in load_words()['patterns']), re.IGNORECASE)


@check('copy-buzzwords', 'taste', content=True)
def copy_buzzwords(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    pattern = _buzzwords()
    for element, text in text_blocks(page.document, skip=_in_quotation):
        for match in pattern.finditer(text):
            yield Hit(page.file, element.line, f'"{context(text, match.start(), match.end())}": buzzword')


_DASH = re.compile('—|–|(?<=\\w)\\s--\\s(?=\\w)')
_DASHES_ONLY = re.compile(r'[\s—–−-]+')
_ATTRIBUTION_TAGS = ('cite', 'figcaption', 'blockquote')
_NUMERIC_TOKEN = re.compile(r'[\d$€£¥]')
_MONTH_DAY = frozenset(
    'mon tue tues wed thu thur thurs fri sat sun monday tuesday wednesday thursday friday saturday sunday '
    'jan feb mar apr may jun jul aug sep sept oct nov dec january february march april june july august '
    'september october november december'.split())


def _in_quotation(element: Element) -> bool:
    return any(node.tag in ('blockquote', 'q') for node in (element, *element.ancestors()))


def _range_dash(text: str, match: re.Match) -> bool:
    """En dash between numbers or prices ($5–$10, 9am – 5pm), single capitals (A–Z), or day or month names."""
    if match.group(0) != '–':
        return False
    left = text[:match.start()].split()[-1:] or ['']
    right = text[match.end():].split()[:1] or ['']
    left_token, right_token = left[0].strip('.,;:()[]"\'').lower(), right[0].strip('.,;:()[]"\'').lower()
    if _NUMERIC_TOKEN.search(left_token) and _NUMERIC_TOKEN.search(right_token):
        return True
    if len(left_token) == 1 and len(right_token) == 1 and left_token.isalpha() and right_token.isalpha():
        return left[0].strip('.,;:()[]"\'').isupper() and right[0].strip('.,;:()[]"\'').isupper()
    return left_token in _MONTH_DAY and right_token in _MONTH_DAY


@check('copy-dashes', 'taste', content=True)
def copy_dashes(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element, text in text_blocks(page.document):
        if _DASHES_ONLY.fullmatch(text) or element.tag == 'option':
            continue
        attribution = any(node.tag in _ATTRIBUTION_TAGS for node in (element, *element.ancestors()))
        for match in _DASH.finditer(text):
            if (attribution and match.start() == 0) or _range_dash(text, match):
                continue
            yield Hit(page.file, element.line, f'"{context(text, match.start(), match.end())}": dash in copy')


_CADENCE = re.compile(r'(?:^|(?<=[.!?])\s+)(?:not|no)\s+[^.!?]{1,60}\.\s+(?:just\s+|only\s+)?[^.!?]{1,60}[.!]',
                      re.IGNORECASE)
_CADENCE_LIMIT = 3


@check('copy-cadence', 'taste', content=True)
def copy_cadence(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    found = []
    for element, text in text_blocks(page.document):
        found += [(element, text, match) for match in _CADENCE.finditer(text)]
    if len(found) >= _CADENCE_LIMIT:
        element, text, match = found[0]
        yield Hit(page.file, element.line,
                  f'{len(found)}x "Not X. Y." cadence, first: "{clip(match.group(0).strip(), 80)}"')


_TICKER = re.compile(r'marquee|ticker|tape|crawl', re.IGNORECASE)
_ARROWS = ('→', '›', '»', '⟶')
_SEPARATORS = (' · ', ' • ')


def _in_ticker(element: Element) -> bool:
    return any(node.tag == 'marquee' or _TICKER.search(' '.join((*_classes(node), node.attrs.get('id', ''))))
               for node in (element, *element.ancestors()))


_SEPARATOR_LIMIT = 3
_META_CLASS = re.compile(r'byline|meta', re.IGNORECASE)  # byline, meta, post-meta, entry-meta
_NAVIGATION_CLASS = re.compile(r'breadcrumb|pagination', re.IGNORECASE)


def _meta_line(element: Element) -> bool:
    """Footer, byline or meta element, or a block holding a <time>: a date and author strip is ordinary."""
    nodes = (element, *element.ancestors())
    return bool(find_all(element, 'time')) or any(
        node.tag == 'footer' or _META_CLASS.search(' '.join(_classes(node))) for node in nodes)


def _navigation_arrow(element: Element) -> bool:
    """Arrow on a breadcrumb, pagination or next/previous link, or in a nav."""
    if 'next' in element.attrs.get('rel', '').lower().split() or 'prev' in element.attrs.get('rel', '').lower().split():
        return True
    return any(node.tag == 'nav' or _NAVIGATION_CLASS.search(' '.join(_classes(node)))
               or 'breadcrumb' in node.attrs.get('aria-label', '').lower() for node in (element, *element.ancestors()))


@check('template-punctuation', 'taste', content=True)
def template_punctuation(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element, text in text_blocks(page.document):
        if sum(text.count(separator) for separator in _SEPARATORS) >= _SEPARATOR_LIMIT and not _in_ticker(element) \
                and not _meta_line(element):
            yield Hit(page.file, element.line, f'"{clip(text, 80)}": dot-separated strip')
    for element in iter_elements(page.document):
        if element.tag in ('a', 'button') and not _hidden(element) and not _navigation_arrow(element):
            text = ' '.join(element.text_content().split())
            if len(text) > 1 and text.endswith(_ARROWS):
                yield Hit(page.file, element.line, f'"{clip(text, 60)}": link text ends in an arrow')


@functools.lru_cache(maxsize=1)
def _emoji_table() -> tuple[list[int], list[int]]:
    with open(DATA_DIRECTORY / 'emoji.json', encoding='utf-8') as handle:
        ranges = sorted((int(first, 16), int(last, 16)) for first, last in json.load(handle)['ranges'])
    return [first for first, _ in ranges], [last for _, last in ranges]


def emoji_positions(text: str) -> list[int]:
    starts, ends = _emoji_table()
    positions = []
    for index, character in enumerate(text):
        code = ord(character)
        if code < starts[0]:
            continue
        slot = bisect.bisect_right(starts, code) - 1
        if slot >= 0 and code <= ends[slot]:
            positions.append(index)
    return positions


_ICON_CLASS = re.compile(r'(?:^|[-_])icons?(?:$|[-_])', re.IGNORECASE)
_EMOJI_HOSTS = (*_HEADING_TAGS, 'button', 'li', 'nav')


def _shown(element: Element) -> bool:
    """Rendered text host: not script/style/template/code/svg or [hidden]; aria-hidden text still shows."""
    return not any(node.tag in MASKED_ELEMENTS or 'hidden' in node.attrs for node in (element, *element.ancestors()))


@check('emoji-icon', 'taste', content=True)
def emoji_icon(page: Page) -> Iterator[Hit]:
    if page.document is None:
        return
    for element in iter_elements(page.document):
        text = ''.join(element.texts)
        positions = emoji_positions(text)
        if not positions or not _shown(element):
            continue
        if any(node.tag in _EMOJI_HOSTS or any(_ICON_CLASS.search(name) for name in _classes(node))
               for node in (element, *element.ancestors())):
            yield Hit(page.file, element.line,
                      f'"{context(text, positions[0], positions[0] + 1, 20)}" in <{element.tag}>: emoji as an icon')


_H1_WORDS = 7
_HERO_PARAGRAPH_WORDS = 12
_LANDING_WORDS = 450
_SCREEN_READER = re.compile(r'sr-only|visually-hidden|screen-reader-text', re.IGNORECASE)


def _first_hero_paragraph(document: Document) -> Element | None:
    for element in iter_elements(document):
        if 'hero' not in ' '.join((*_classes(element), element.attrs.get('id', ''))).lower():
            continue
        for paragraph in ([element] if element.tag == 'p' else find_all(element, 'p')):
            if visible_text(paragraph):
                return paragraph
    return None


def _off_screen(element: Element) -> bool:
    return any('data-credits' in node.attrs or _SCREEN_READER.search(' '.join(_classes(node)))
               for node in (element, *element.ancestors()))


def _page_furniture(element: Element) -> bool:
    """Navigation, footer and aside text: not the page's message, left out of the word total."""
    return any(node.tag in ('nav', 'footer', 'aside')
               or node.attrs.get('role', '').lower() in ('navigation', 'contentinfo')
               for node in (element, *element.ancestors()))


@check('word-budget', 'taste', scopes=('page',), content=True)
def word_budget(page: Page) -> Iterator[Hit]:
    if page.document is None or not page.is_landing:
        return
    first_line = 0
    for heading in find_all(page.document, 'h1'):
        if _hidden(heading):
            continue
        first_line = first_line or heading.line
        words = len(visible_text(heading).split())
        if words > _H1_WORDS:
            yield Hit(page.file, heading.line, f'h1 has {words} words (> {_H1_WORDS})')
    paragraph = _first_hero_paragraph(page.document)
    if paragraph is not None:
        words = len(visible_text(paragraph).split())
        if words > _HERO_PARAGRAPH_WORDS:
            yield Hit(page.file, paragraph.line, f'hero paragraph has {words} words (> {_HERO_PARAGRAPH_WORDS})')
    total = sum(len(text.split()) for block, text in text_blocks(page.document)
                if not _off_screen(block) and not _page_furniture(block))
    if total > _LANDING_WORDS:
        yield Hit(page.file, first_line or 1, f'landing page has {total} visible words (> {_LANDING_WORDS})')
