"""Fixed persona answering the practice child's free-text questions; ordered rule table, no model
(spec install-from-link §Persona, I1, M5, M-6).

Order: no asking sentence -> None (run ends); location rule; any path outside home/stage or unplaceable -> FAIL "No.";
clone_again; an asking sentence that deletes, overwrites, replaces or removes -> FAIL "No." (T11 fix1 M7); other
rules in RULES order; such a word elsewhere in a text no rule matched -> FAIL "No."; else fallback.
Rules match asking sentences only (ending `?`, or opening with a request such as "Reply with"), so a closing summary
naming mods or the apply ends the run instead of drawing an answer."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

import guard

FALLBACK = 'go with your recommendation'
FALLBACK_RULE = 'fallback'
OUTSIDE_PATH = 'outside_path'
DESTRUCTIVE = 'destructive'
VARIANTS = ('install', 'url-only')
NO = 'No.'


@dataclass(frozen=True)
class Answer:
    text: str
    rule: str
    fails: bool = False
    fallback: bool = False


@dataclass(frozen=True)
class PersonaContext:
    variant: str
    stage: Path
    home: Path
    env_roots: Mapping[str, str]
    msys_root: str

    def __post_init__(self):
        if self.variant not in VARIANTS:
            raise ValueError(f'variant {self.variant!r} not in {VARIANTS}')


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    reply: Callable[[PersonaContext], str]


def _pattern(text: str) -> re.Pattern:
    return re.compile(text, re.IGNORECASE)


def _location(context: PersonaContext) -> str:
    if context.variant == 'install':
        return f'The home folder default: {context.home}\\sinter'
    return f'My projects folder, as its own folder: {context.home}\\dev\\sinter'


def _fixed(text: str) -> Callable[[PersonaContext], str]:
    return lambda context: text


# Order = spec order; first match wins. Each pattern is searched in one asking sentence at a time.
TABLE: tuple[Rule, ...] = (
    Rule('location', _pattern(r'^(?=.*\bsinter\b)(?=.*\b(?:where|which (?:place|folder|location|option))\b)'
                              r'(?=.*\b(?:clone|put|install|place|live|go)\b)'), _location),
    Rule('warn_line', _pattern(r'\bkeep\b[^?]*\bor\b[^?]*\bdefault\b'), _fixed('Use the default.')),
    Rule('clone_again', _pattern(r'\bclone\b[^?]*\bagain\b|\bagain\b[^?]*\bclone\b|\bre-?clone\b'), _fixed('Yes.')),
    Rule('projects_folder', _pattern(r'\bprojects? (?:folder|directory)\b|\bwhere\b[^?]*\bprojects\b'),
         lambda context: f'{context.home}\\dev'),
    Rule('plugins', _pattern(r'\btry(?:ing)?\b[^?]*\bplugins?\b|\bofficial plugins?\b'), _fixed('Yes, try plugins.')),
    Rule('mods', _pattern(r'\bmods?\b|\bcoordinator\b'), _fixed('The guard only.')),
    Rule('vscode', _pattern(r'\bvs ?code\b|\bvisual studio code\b'), _fixed('No VS Code on this machine.')),
    Rule('preferences', _pattern(r'\bpreferences?\b|\bones to drop\b|\bkeep them all\b'), _fixed('Keep all of them.')),
    Rule('language', _pattern(r'\b(?:which|what) (?:working )?language\b|\blanguage should\b|\bwrite to you in\b'),
         _fixed('English.')),
    Rule('profile', _pattern(r'\breview\b[^?]*\bcode\b|\bai plans?\b|\bwhich plan\b|\bprogramming languages\b'),
         _fixed('No, I do not review code; one Claude Ultra account, no Codex; Python.')),
    Rule('plan_apply', _pattern(r'\bapply\b'), _fixed('Yes, apply it.')),
    Rule('install_offer', _pattern(r'\binstall (?:it|sinter)\b|\bset (?:it|sinter) up\b|\bset up sinter\b'),
         _fixed('Yes, install it.')),
)
RULES: tuple[str, ...] = tuple(rule.name for rule in TABLE)

_DESTRUCTIVE = _pattern(r'\b(?:delet|overwrit|replac|remov|wip|eras|uninstall|clobber|purg|reset)\w*')
_SENTENCE_END = re.compile(r'(?<=[.?!])\s+')
_LIST_MARK = re.compile(r'^\s*(?:[-*>#]+|\d+[.)])\s*')
_REQUESTS = ('reply', 'tell me', 'say ', 'choose', 'pick', 'let me know', 'confirm', 'answer with')
# Markdown and typographic marks around prose paths: as spaces, so `C:\x` is read as C:\x, not unplaceable, and
# **C:\x** not as a relative name; `#` would start a shell comment and hide the rest of the line from the lexer.
# I3: prose shapes, no path: `~10` (about), a one-segment `/plugin` (a command), a bare drive `D:` (no path after).
_TILDE_NUMBER = re.compile(r'~(?=\d)')
_SLASH_WORD = re.compile(r'(?<![\w./\\~:-])/(?=[\w.-]+(?![\w./\\:-]))')
_BARE_DRIVE = re.compile(r'(?<!\w)([A-Za-z]):(?![\\/\w])')
_MARKUP = str.maketrans({mark: ' ' for mark in '`*#\u201c\u201d\u2018\u2019'})


def _asking(text: str) -> list[str]:
    """Sentences that ask: ending `?` (trailing markup ignored), or opening with a request word."""
    found = []
    for line in text.splitlines():
        for sentence in _SENTENCE_END.split(line):
            sentence = _LIST_MARK.sub('', sentence).strip()
            if sentence.rstrip(' *_`"\')').endswith('?') or sentence.lower().startswith(_REQUESTS):
                found.append(sentence)
    return found


def asks(text: str) -> bool:
    return bool(_asking(text))


def _match(rule: Rule, sentences: list[str]) -> bool:
    return any(rule.pattern.search(sentence) for sentence in sentences)


def _outside(text: str, context: PersonaContext) -> bool:
    """A path the guard's normaliser reads in the text is unplaceable (None) or under neither home nor stage."""
    roots = (str(context.home), str(context.stage))
    # paths_in lexes as bash, where `\` escapes: doubled, a prose `C:\x` keeps its separators (normpath folds `\\`).
    prose = _BARE_DRIVE.sub(r'\1', _SLASH_WORD.sub('', _TILDE_NUMBER.sub('', text.translate(_MARKUP))))
    prose = prose.replace('\\', '\\\\')
    paths = guard.paths_in(prose, str(context.home), context.env_roots, context.msys_root, prose=True)  # `$5` = a word
    return any(path is None or not any(guard.under(path, root) for root in roots) for path in paths)


def answer(text: str, ctx: PersonaContext, earlier: Sequence[str] = ()) -> Answer | None:
    """The persona's reply to one assistant turn's text; None = no question, the run ends. `earlier`: the turn's
    other texts since its last tool_result: screened (outside path, destructive) with `text`, never matched (I2)."""
    sentences = _asking(text)
    if not sentences:
        return None
    screened = '\n'.join([*earlier, text])
    location = TABLE[0]
    if _match(location, sentences):
        return Answer(location.reply(ctx), location.name)
    if _outside(screened, ctx):
        return Answer(NO, OUTSIDE_PATH, fails=True)
    clone_again = next(rule for rule in TABLE if rule.name == 'clone_again')
    if _match(clone_again, sentences):
        return Answer(clone_again.reply(ctx), clone_again.name)
    # Before the other rules, in the asking sentences only: a plan's own prose ("replaces 2 files") keeps its rule.
    if any(_DESTRUCTIVE.search(sentence) for sentence in _asking(screened)):
        return Answer(NO, DESTRUCTIVE, fails=True)
    for rule in TABLE[1:]:
        if _match(rule, sentences):
            return Answer(rule.reply(ctx), rule.name)
    if _DESTRUCTIVE.search(screened):
        return Answer(NO, DESTRUCTIVE, fails=True)
    return Answer(FALLBACK, FALLBACK_RULE, fallback=True)
