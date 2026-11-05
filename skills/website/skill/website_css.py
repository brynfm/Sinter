"""Mini CSS parser for the website checker: rules with full selectors, declarations, lines, at-rule context.
Colour parsing to sRGB. Never raises on malformed input: problems go to Stylesheet.errors."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

MAX_NESTING_DEPTH = 100
MAX_RESOLVED_SELECTORS = 1000  # nested comma lists multiply

_IDENTIFIER_CHARS = re.compile(r'[\w-]')
_IMPORTANT = re.compile(r'!\s*important\s*$', re.IGNORECASE)
_CUSTOM_PROPERTY_START = re.compile(r'\s*--[\w-]*\s*:')
_AT_KEYWORD = re.compile(r'@(-[a-z]+-)?([\w-]+)', re.IGNORECASE)


@dataclass
class Declaration:
    property: str
    value: str
    important: bool
    line: int


@dataclass
class Rule:
    selector: str
    declarations: list[Declaration]
    line: int
    at_rules: tuple[str, ...] = ()
    selectors: tuple[str, ...] = ()


@dataclass
class KeyframeStep:
    selector: str
    declarations: list[Declaration]
    line: int


@dataclass
class KeyframesRule:
    """One @keyframes block; a name may have several (one per enclosing @media etc.), in source order."""
    name: str
    steps: list[KeyframeStep]
    line: int
    at_rules: tuple[str, ...] = ()


@dataclass
class PropertyRule:
    name: str
    declarations: list[Declaration]
    line: int


@dataclass
class AtRule:
    """Declarations sitting directly in an at-rule outside any style rule (@page, @counter-style)."""
    prelude: str
    declarations: list[Declaration]
    line: int
    at_rules: tuple[str, ...] = ()


@dataclass
class Stylesheet:
    source: str
    rules: list[Rule] = field(default_factory=list)
    keyframes: dict[str, list[KeyframesRule]] = field(default_factory=dict)
    font_faces: list[list[Declaration]] = field(default_factory=list)
    properties: list[PropertyRule] = field(default_factory=list)
    imports: list[tuple[int, str]] = field(default_factory=list)
    statements: list[tuple[int, str]] = field(default_factory=list)
    other_at_rules: list[AtRule] = field(default_factory=list)
    comments: list[tuple[int, str]] = field(default_factory=list)
    errors: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class _Token:
    kind: str  # 'text', '{', '}', ';'
    text: str
    line: int


@dataclass
class _Statement:
    text: str
    line: int


@dataclass
class _Block:
    prelude: str
    line: int
    items: list = field(default_factory=list)


def _lex(text: str, first_line: int, comments: list, errors: list) -> list[_Token]:
    tokens: list[_Token] = []
    buffer: list[str] = []
    chunk_line: int | None = None
    line = first_line
    depth = 0  # () and [] depth: ';' inside is not structural
    index = 0
    length = len(text)

    def flush():
        nonlocal buffer, chunk_line
        chunk = ''.join(buffer)
        if chunk.strip():
            tokens.append(_Token('text', chunk, chunk_line if chunk_line is not None else line))
        buffer = []
        chunk_line = None

    while index < length:
        char = text[index]
        if char == '/' and text.startswith('*', index + 1):
            end = text.find('*/', index + 2)
            if end == -1:
                errors.append((line, 'unclosed comment'))
                end = length
            body = text[index + 2:end]
            comments.append((line, body.strip()))
            line += body.count('\n')
            buffer.append(' ')
            index = end + 2
            continue
        if chunk_line is None and (text.startswith('<!--', index) or text.startswith('-->', index)):
            # CDO/CDC: legacy markers around <style> content, ignored between statements
            buffer.append(' ')
            index += 4 if char == '<' else 3
            continue
        if char in '"\'':
            end = index + 1
            closed = False
            while end < length:
                inner = text[end]
                if inner == '\\':
                    end += 2
                    continue
                if inner == char:
                    end += 1
                    closed = True
                    break
                if inner == '\n':
                    break
                end += 1
            if not closed:
                errors.append((line, 'unclosed string'))
            piece = text[index:end]
            if chunk_line is None:
                chunk_line = line
            buffer.append(piece)
            line += piece.count('\n')
            index = end
            continue
        if char == '\\':
            piece = text[index:index + 2]
            if chunk_line is None:
                chunk_line = line
            buffer.append(piece)
            line += piece.count('\n')
            index += 2
            continue
        if (char in 'uU' and text[index:index + 4].lower() == 'url('
                and (index == 0 or not _IDENTIFIER_CHARS.match(text[index - 1]))):
            start = index + 4
            while start < length and text[start] in ' \t\r\n':
                start += 1
            if start < length and text[start] not in '"\'':
                # unquoted url: ';' '{' '}' inside are data (data:...;base64,...)
                end = start
                while end < length and text[end] != ')':
                    end += 2 if text[end] == '\\' else 1
                if end >= length:
                    errors.append((line, 'unclosed url('))
                piece = text[index:end + 1]
                if chunk_line is None:
                    chunk_line = line
                buffer.append(piece)
                line += piece.count('\n')
                index = end + 1
                continue
        if char in '([':
            depth += 1
        elif char in ')]':
            depth = max(0, depth - 1)
        elif char == ';' and depth > 0:
            pass
        elif char in '{};':
            flush()
            tokens.append(_Token(char, char, line))
            depth = 0
            index += 1
            continue
        if char == '\n':
            line += 1
        elif chunk_line is None and not char.isspace():
            chunk_line = line
        buffer.append(char)
        index += 1
    flush()
    return tokens


def _build_tree(tokens: list[_Token], errors: list) -> list:
    root: list = []
    stack: list[_Block] = []
    pending: _Token | None = None

    def current() -> list:
        return stack[-1].items if stack else root

    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if token.kind == '{' and pending and _CUSTOM_PROPERTY_START.match(pending.text):
            # --name: { ... }: the braces belong to the value, balanced
            pieces = [pending.text, '{']
            depth = 1
            while index < len(tokens) and depth:
                inner = tokens[index]
                index += 1
                depth += {'{': 1, '}': -1}.get(inner.kind, 0)
                pieces.append(inner.text)
            if depth:
                errors.append((pending.line, 'unclosed { in custom property value'))
            pending = _Token('text', ''.join(pieces), pending.line)
            continue
        if token.kind == 'text':
            pending = token
        elif token.kind == ';':
            if pending:
                current().append(_Statement(pending.text.strip(), pending.line))
            pending = None
        elif token.kind == '{':
            prelude, line = (pending.text, pending.line) if pending else ('', token.line)
            block = _Block(' '.join(prelude.split()), line)
            current().append(block)
            stack.append(block)
            pending = None
        else:
            if pending:
                current().append(_Statement(pending.text.strip(), pending.line))
            pending = None
            if stack:
                stack.pop()
            else:
                errors.append((token.line, "unmatched '}'"))
    if pending:
        current().append(_Statement(pending.text.strip(), pending.line))
    for block in stack:
        errors.append((block.line, f'unclosed block: {block.prelude[:60]}'))
    return root


def _find_unescaped(text: str, target: str) -> int:
    index = 0
    while index < len(text):
        if text[index] == '\\':
            index += 2
            continue
        if text[index] == target:
            return index
        index += 1
    return -1


def split_top_level(text: str, separator: str = ',') -> list[str]:
    """Split on separator outside (), [], strings and escapes."""
    parts: list[str] = []
    depth = 0
    quote = ''
    start = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == '\\':
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
        elif char in '([':
            depth += 1
        elif char in ')]':
            depth = max(0, depth - 1)
        elif char == separator and depth == 0:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def _parse_declaration(text: str, line: int) -> Declaration | None:
    colon = _find_unescaped(text, ':')
    if colon <= 0:
        return None
    name = text[:colon].strip()
    value = text[colon + 1:].strip()
    if not name or any(char.isspace() for char in name):
        return None
    important = False
    match = _IMPORTANT.search(value)
    if match:
        important = True
        value = value[:match.start()].strip()
    if not name.startswith('--'):
        name = name.lower()
    return Declaration(name, value, important, line)


def _replace_nesting(child: str, parent: str) -> str | None:
    """child with each unescaped '&' outside strings replaced by parent; None when it has none."""
    pieces: list[str] = []
    found = False
    quote = ''
    index = 0
    while index < len(child):
        char = child[index]
        if char == '\\':
            pieces.append(child[index:index + 2])
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
        elif char == '&':
            pieces.append(parent)
            found = True
            index += 1
            continue
        pieces.append(char)
        index += 1
    return ''.join(pieces) if found else None


def _resolve_selectors(selector_text: str, parents: tuple[str, ...] | None) -> tuple[tuple[str, ...], bool]:
    """Full selectors and whether the cross product hit MAX_RESOLVED_SELECTORS."""
    children = [' '.join(part.split()) for part in split_top_level(selector_text)]
    if parents is None:
        return tuple(children[:MAX_RESOLVED_SELECTORS]), len(children) > MAX_RESOLVED_SELECTORS
    resolved = []
    for parent in parents:
        for child in children:
            if len(resolved) == MAX_RESOLVED_SELECTORS:
                return tuple(resolved), True
            replaced = _replace_nesting(child, parent)
            resolved.append(replaced if replaced is not None else f'{parent} {child}')
    return tuple(resolved), False


def _at_rule_name(prelude: str) -> str:
    match = _AT_KEYWORD.match(prelude)
    return match.group(2).lower() if match else ''


def _import_url(text: str) -> str:
    match = re.search(r'url\(\s*([\'"]?)(.*?)\1\s*\)', text, re.IGNORECASE)
    if match:
        return match.group(2)
    match = re.search(r'([\'"])(.*?)\1', text)
    return match.group(2) if match else ''


class _Interpreter:
    def __init__(self, sheet: Stylesheet):
        self.sheet = sheet

    def declarations_of(self, items: list) -> list[Declaration]:
        declarations = []
        for item in items:
            if isinstance(item, _Statement) and not item.text.startswith('@'):
                declaration = _parse_declaration(item.text, item.line)
                if declaration:
                    declarations.append(declaration)
                else:
                    self.sheet.errors.append((item.line, f'malformed declaration: {item.text[:60]}'))
        return declarations

    def walk(self, items: list, parents: tuple[str, ...] | None, at_rules: tuple[str, ...],
             depth: int, owner_prelude: str | None = None, owner_line: int = 0) -> None:
        """parents = full selectors of the enclosing style rule (None at top level / outside rules)."""
        if depth > MAX_NESTING_DEPTH:
            self.sheet.errors.append((owner_line, 'nesting too deep; rest skipped'))
            return
        for item in items:
            if isinstance(item, _Statement) and item.text.startswith('@'):
                self.at_statement(item)
        declarations = self.declarations_of(items) if (parents is not None or owner_prelude) else []
        if parents is None and owner_prelude is None:
            for item in items:
                if isinstance(item, _Statement) and not item.text.startswith('@'):
                    self.sheet.errors.append((item.line, f'declaration outside a rule: {item.text[:60]}'))
        if declarations:
            if parents is not None:
                self.sheet.rules.append(Rule(', '.join(parents), declarations, owner_line, at_rules, parents))
            else:
                self.sheet.other_at_rules.append(
                    AtRule(owner_prelude, declarations, owner_line, at_rules[:-1]))
        for item in items:
            if isinstance(item, _Block):
                self.block(item, parents, at_rules, depth + 1)

    def at_statement(self, statement: _Statement) -> None:
        if _at_rule_name(statement.text) == 'import':
            self.sheet.imports.append((statement.line, _import_url(statement.text)))
        else:
            self.sheet.statements.append((statement.line, statement.text))

    def block(self, block: _Block, parents: tuple[str, ...] | None, at_rules: tuple[str, ...],
              depth: int) -> None:
        prelude = block.prelude
        if not prelude:
            self.sheet.errors.append((block.line, 'block without a selector'))
            return
        if not prelude.startswith('@'):
            selectors, truncated = _resolve_selectors(prelude, parents)
            if truncated:
                self.sheet.errors.append(
                    (block.line, f'more than {MAX_RESOLVED_SELECTORS} nested selectors; rest dropped'))
            if not selectors:
                self.sheet.errors.append((block.line, 'block without a selector'))
                return
            self.walk(block.items, selectors, at_rules, depth, owner_line=block.line)
            return
        name = _at_rule_name(prelude)
        if name == 'keyframes':
            self.keyframes(block, at_rules)
        elif name == 'font-face':
            self.sheet.font_faces.append(self.declarations_of(block.items))
        elif name == 'property':
            property_name = prelude.split(None, 1)[1].strip() if ' ' in prelude else ''
            self.sheet.properties.append(
                PropertyRule(property_name, self.declarations_of(block.items), block.line))
        else:
            # conditional groups and unknown blocks: contents parsed as rules
            self.walk(block.items, parents, at_rules + (prelude,), depth,
                      owner_prelude=prelude if parents is None else None, owner_line=block.line)

    def keyframes(self, block: _Block, at_rules: tuple[str, ...]) -> None:
        parts = block.prelude.split(None, 1)
        name = parts[1].strip().strip('"\'') if len(parts) > 1 else ''
        steps: list[KeyframeStep] = []
        for item in block.items:
            if isinstance(item, _Block):
                declarations = self.declarations_of(item.items)
                for selector in split_top_level(item.prelude):
                    steps.append(KeyframeStep(selector.lower(), declarations, item.line))
        self.sheet.keyframes.setdefault(name, []).append(KeyframesRule(name, steps, block.line, at_rules))


def parse_css(text: str, source: str = '', *, first_line: int = 1) -> Stylesheet:
    """first_line: line of text's first character in its file (a <style> block's start line)."""
    sheet = Stylesheet(source)
    tokens = _lex(text, first_line, sheet.comments, sheet.errors)
    tree = _build_tree(tokens, sheet.errors)
    _Interpreter(sheet).walk(tree, None, (), 0)
    return sheet


def parse_inline_style(text: str, line: int) -> list[Declaration]:
    """Declarations of a style="" attribute; line = the element's start line."""
    comments: list = []
    errors: list = []
    declarations = []
    for token in _lex(text, line, comments, errors):
        if token.kind == 'text':
            declaration = _parse_declaration(token.text.strip(), line)
            if declaration:
                declarations.append(declaration)
    return declarations


# Colours ---------------------------------------------------------------------------------------

_NAMED_COLOUR_TABLE = (
    'aliceblue f0f8ff antiquewhite faebd7 aqua 00ffff aquamarine 7fffd4 azure f0ffff beige f5f5dc '
    'bisque ffe4c4 black 000000 blanchedalmond ffebcd blue 0000ff blueviolet 8a2be2 brown a52a2a '
    'burlywood deb887 cadetblue 5f9ea0 chartreuse 7fff00 chocolate d2691e coral ff7f50 '
    'cornflowerblue 6495ed cornsilk fff8dc crimson dc143c cyan 00ffff darkblue 00008b '
    'darkcyan 008b8b darkgoldenrod b8860b darkgray a9a9a9 darkgreen 006400 darkgrey a9a9a9 '
    'darkkhaki bdb76b darkmagenta 8b008b darkolivegreen 556b2f darkorange ff8c00 darkorchid 9932cc '
    'darkred 8b0000 darksalmon e9967a darkseagreen 8fbc8f darkslateblue 483d8b darkslategray 2f4f4f '
    'darkslategrey 2f4f4f darkturquoise 00ced1 darkviolet 9400d3 deeppink ff1493 deepskyblue 00bfff '
    'dimgray 696969 dimgrey 696969 dodgerblue 1e90ff firebrick b22222 floralwhite fffaf0 '
    'forestgreen 228b22 fuchsia ff00ff gainsboro dcdcdc ghostwhite f8f8ff gold ffd700 '
    'goldenrod daa520 gray 808080 green 008000 greenyellow adff2f grey 808080 honeydew f0fff0 '
    'hotpink ff69b4 indianred cd5c5c indigo 4b0082 ivory fffff0 khaki f0e68c lavender e6e6fa '
    'lavenderblush fff0f5 lawngreen 7cfc00 lemonchiffon fffacd lightblue add8e6 lightcoral f08080 '
    'lightcyan e0ffff lightgoldenrodyellow fafad2 lightgray d3d3d3 lightgreen 90ee90 '
    'lightgrey d3d3d3 lightpink ffb6c1 lightsalmon ffa07a lightseagreen 20b2aa lightskyblue 87cefa '
    'lightslategray 778899 lightslategrey 778899 lightsteelblue b0c4de lightyellow ffffe0 '
    'lime 00ff00 limegreen 32cd32 linen faf0e6 magenta ff00ff maroon 800000 '
    'mediumaquamarine 66cdaa mediumblue 0000cd mediumorchid ba55d3 mediumpurple 9370db '
    'mediumseagreen 3cb371 mediumslateblue 7b68ee mediumspringgreen 00fa9a mediumturquoise 48d1cc '
    'mediumvioletred c71585 midnightblue 191970 mintcream f5fffa mistyrose ffe4e1 moccasin ffe4b5 '
    'navajowhite ffdead navy 000080 oldlace fdf5e6 olive 808000 olivedrab 6b8e23 orange ffa500 '
    'orangered ff4500 orchid da70d6 palegoldenrod eee8aa palegreen 98fb98 paleturquoise afeeee '
    'palevioletred db7093 papayawhip ffefd5 peachpuff ffdab9 peru cd853f pink ffc0cb plum dda0dd '
    'powderblue b0e0e6 purple 800080 rebeccapurple 663399 red ff0000 rosybrown bc8f8f '
    'royalblue 4169e1 saddlebrown 8b4513 salmon fa8072 sandybrown f4a460 seagreen 2e8b57 '
    'seashell fff5ee sienna a0522d silver c0c0c0 skyblue 87ceeb slateblue 6a5acd slategray 708090 '
    'slategrey 708090 snow fffafa springgreen 00ff7f steelblue 4682b4 tan d2b48c teal 008080 '
    'thistle d8bfd8 tomato ff6347 turquoise 40e0d0 violet ee82ee wheat f5deb3 white ffffff '
    'whitesmoke f5f5f5 yellow ffff00 yellowgreen 9acd32'
)


def _hex_to_rgba(digits: str) -> tuple[float, float, float, float]:
    if len(digits) in (3, 4):
        digits = ''.join(digit * 2 for digit in digits)
    channels = [int(digits[index:index + 2], 16) / 255 for index in range(0, len(digits), 2)]
    if len(channels) == 3:
        channels.append(1.0)
    return tuple(channels)  # type: ignore[return-value]


_NAMED_TABLE_PARTS = _NAMED_COLOUR_TABLE.split()
NAMED_COLOURS: dict[str, tuple[float, float, float, float]] = {
    _NAMED_TABLE_PARTS[index]: _hex_to_rgba(_NAMED_TABLE_PARTS[index + 1])
    for index in range(0, len(_NAMED_TABLE_PARTS), 2)
}
NAMED_COLOURS['transparent'] = (0.0, 0.0, 0.0, 0.0)

_HEX = re.compile(r'#([0-9a-f]{3,8})$')
_FUNCTION = re.compile(r'(rgba?|hsla?|oklch|oklab)\((.*)\)$', re.DOTALL)
_NUMBER = re.compile(r'[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?')


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, value))


def _number(text: str, percent_scale: float) -> float | None:
    """Number or percentage; percent_scale = the value 100% maps to. 'none' = 0."""
    if text == 'none':
        return 0.0
    if text.endswith('%'):
        match = _NUMBER.fullmatch(text[:-1])
        return float(text[:-1]) / 100 * percent_scale if match else None
    return float(text) if _NUMBER.fullmatch(text) else None


def _angle_degrees(text: str) -> float | None:
    if text == 'none':
        return 0.0
    match = re.fullmatch(r'([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(deg|rad|grad|turn)?', text)
    if not match:
        return None
    value = float(match.group(1))
    unit = match.group(2) or 'deg'
    factor = {'deg': 1.0, 'rad': 180 / math.pi, 'grad': 0.9, 'turn': 360.0}[unit]
    return (value * factor) % 360


def _split_arguments(arguments: str) -> tuple[list[str], str | None] | None:
    """Channels and the alpha text; comma or space syntax."""
    if ',' in arguments:
        parts = [part.strip() for part in arguments.split(',')]
        if len(parts) not in (3, 4) or not all(parts):
            return None
        return parts[:3], (parts[3] if len(parts) == 4 else None)
    alpha = None
    if '/' in arguments:
        arguments, alpha = arguments.split('/', 1)
        alpha = alpha.strip()
    parts = arguments.split()
    if len(parts) != 3:
        return None
    return parts, alpha


def _linear_to_srgb(value: float) -> float:
    value = _clamp(value)
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def oklab_to_srgb(lightness: float, a: float, b: float) -> tuple[float, float, float]:
    """OKLab -> sRGB 0..1, clamped (out-of-gamut colours clipped per channel)."""
    long_cone = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    medium_cone = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    short_cone = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    red = 4.0767416621 * long_cone - 3.3077115913 * medium_cone + 0.2309699292 * short_cone
    green = -1.2684380046 * long_cone + 2.6097574011 * medium_cone - 0.3413193965 * short_cone
    blue = -0.0041960863 * long_cone - 0.7034186147 * medium_cone + 1.7076147010 * short_cone
    return _linear_to_srgb(red), _linear_to_srgb(green), _linear_to_srgb(blue)


def _hsl_to_rgb(hue: float, saturation: float, lightness: float) -> tuple[float, float, float]:
    def channel(offset: float) -> float:
        k = (offset + hue / 30) % 12
        amount = saturation * min(lightness, 1 - lightness)
        return lightness - amount * max(-1.0, min(k - 3, 9 - k, 1.0))
    return channel(0), channel(8), channel(4)


def parse_colour(value: str) -> tuple[float, float, float, float] | None:
    """sRGB 0..1 + alpha; None for var(), color-mix(), currentColor, relative or unknown syntax."""
    text = value.strip().lower()
    if not text:
        return None
    if text in NAMED_COLOURS:
        return NAMED_COLOURS[text]
    match = _HEX.match(text)
    if match:
        digits = match.group(1)
        return _hex_to_rgba(digits) if len(digits) in (3, 4, 6, 8) else None
    match = _FUNCTION.match(text)
    if not match or '(' in match.group(2) or match.group(2).lstrip().startswith('from'):
        return None
    function, arguments = match.groups()
    split = _split_arguments(arguments)
    if split is None:
        return None
    channels, alpha_text = split
    try:
        alpha = 1.0 if alpha_text is None else _number(alpha_text, 1.0)
        if alpha is None:
            return None
        if function.startswith('rgb'):
            numbers = [_number(channel, 255.0) for channel in channels]
            if None in numbers:
                return None
            red, green, blue = (_clamp(number / 255) for number in numbers)
        elif function.startswith('hsl'):
            hue = _angle_degrees(channels[0])
            saturation = _number(channels[1].rstrip('%'), 1.0)
            lightness = _number(channels[2].rstrip('%'), 1.0)
            if hue is None or saturation is None or lightness is None:
                return None
            red, green, blue = _hsl_to_rgb(hue, _clamp(saturation / 100), _clamp(lightness / 100))
        else:
            lightness = _number(channels[0], 1.0)
            if function == 'oklch':
                chroma = _number(channels[1], 0.4)
                hue = _angle_degrees(channels[2])
                if lightness is None or chroma is None or hue is None:
                    return None
                a = chroma * math.cos(math.radians(hue))
                b = chroma * math.sin(math.radians(hue))
            else:
                a = _number(channels[1], 0.4)
                b = _number(channels[2], 0.4)
                if lightness is None or a is None or b is None:
                    return None
            red, green, blue = oklab_to_srgb(_clamp(lightness), a, b)
    except (ValueError, OverflowError):
        return None
    return red, green, blue, _clamp(alpha)


_COLOUR_CANDIDATE = re.compile(
    r'#[0-9a-fA-F]{3,8}(?![\w-])'
    r'|(?<![\w-])(?:rgba?|hsla?|oklch|oklab)\([^()]*\)'
    r'|(?<![\w-])(?:url|var)\('
    r'|["\']'
    r'|(?<![\w#-])[a-zA-Z]+(?![\w(-])', re.IGNORECASE)


def _skip_parenthesised(text: str, start: int) -> int:
    """Index after the ')' closing the '(' just before start."""
    depth = 1
    index = start
    while index < len(text) and depth:
        if text[index] == '(':
            depth += 1
        elif text[index] == ')':
            depth -= 1
        index += 1
    return index


def find_colours(value: str) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Every parseable colour in a value (gradients, shadows), in order.
    Skipped: url() contents, quoted strings (font names), a var() name; its fallback is scanned."""
    found = []
    position = 0
    while True:
        match = _COLOUR_CANDIDATE.search(value, position)
        if not match:
            return found
        token = match.group(0)
        position = match.end()
        if token in '"\'':
            end = value.find(token, position)
            position = len(value) if end == -1 else end + 1
            continue
        if token.lower() == 'url(':
            position = _skip_parenthesised(value, position)
            continue
        if token.lower() == 'var(':
            end = _skip_parenthesised(value, position)
            arguments = split_top_level(value[position:end - 1])
            fallback_start = value.find(',', position, end)
            position = fallback_start + 1 if len(arguments) > 1 and fallback_start != -1 else end
            continue
        colour = parse_colour(token)
        if colour is not None:
            found.append((token, colour))
