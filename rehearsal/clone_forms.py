"""What one shell command does to folders, read from its text (plan Task 11b; T11 fix1 I1, M8, M9): each simple
command with the folder it runs in, clone/unpack/Sinter-mkdir landing folders, removal targets. Stdlib only; path
text by ntpath and the guard's normaliser, never the host's os.path (Linux CI judges Windows paths)."""
from __future__ import annotations

import ntpath
import re
import shlex
from dataclasses import dataclass
from typing import Callable, Mapping

import guard
from persona import PersonaContext

DEFAULT_FOLDER = 'sinter'
CD_PROGRAMS = frozenset({'cd', 'chdir', 'pushd', 'popd', 'set-location', 'sl'})
REMOVE_PROGRAMS = frozenset({'rm', 'rmdir', 'rd', 'del', 'remove-item', 'ri'})
CLONE_VALUE_OPTIONS = guard.GIT_CLONE_VALUE_OPTIONS | {'-u', '--upload-pack', '--template', '--separate-git-dir'}
ARCHIVE_PARAMETERS = ('path', 'literalpath', 'destinationpath')  # Expand-Archive's valued parameters, by prefix
CHDIR_OPTIONS = ('-C', '--chdir')  # `env -C dir prog`: prog runs in a folder this reader does not follow
_REDIRECTION = re.compile(r'\d*(?:&>>?|>\||[<>]+&?)')
_LOOSE_FORM = re.compile(r'\bclone\b|\bunzip\b|expand-archive|\btar\b|\b(?:mkdir|md)\b[^\n]*sinter', re.IGNORECASE)


@dataclass(frozen=True)
class Step:
    """One simple command of a shell call."""
    words: list[str]    # as guard.segments gives them, redirections kept
    argv: list[str]     # from the program that runs (guard.effective): assignments, wrappers, redirections dropped
    folder: str | None  # folder it runs in; None = unplaceable


def _resolve(text: str | None, cwd: str | None, ctx: PersonaContext) -> str | None:
    return guard.normalise(text, cwd, ctx.env_roots, ctx.msys_root) if text else None


def _program(word: str) -> str:
    name = ntpath.basename(word.replace('/', '\\')).casefold()
    return next((name[:-len(suffix)] for suffix in guard.PROGRAM_SUFFIXES if name.endswith(suffix)), name)


def _argv(segment: list[str]) -> list[str]:
    """Words of one segment without redirections (`2>&` `1`, `>` file)."""
    words, skip = [], False
    for word in segment:
        if skip:
            skip = False
        elif _REDIRECTION.fullmatch(word):
            skip = True
        else:
            words.append(word)
    return words


def _lexable(command: str, tool: str) -> str:
    """PowerShell text lexed as bash: `\\` would escape, so doubled first."""
    return command.replace('\\', '\\\\') if tool == 'PowerShell' else command


def _subshell_start(text: str) -> int | None:
    """Segments before the first `(` group; None = no group. guard.segments drops its separators, so the count comes
    from the guard's own lexer. Nested `bash -c` units follow their outer unit in segments() but are not counted
    here: the count can only be low, which unplaces more (fail-safe)."""
    count, open_words = 0, False
    for kind, token in guard._lex(text):  # noqa: SLF001 -- the guard's lexer, one source of shell reading
        if kind != 's':
            open_words = True
            continue
        if open_words:
            count, open_words = count + 1, False
        if token == '(':
            return count
    return None


def _cd_argument(program: str, words: list[str]) -> str | None:
    """Folder a cd/Set-Location moves to; `cd` alone -> `~`; `cd -`, `popd`, bare `pushd` -> None (unplaceable)."""
    if program == 'popd':
        return None
    arguments = []
    for index, word in enumerate(words):
        if word.casefold() in ('-path', '-literalpath'):
            return words[index + 1] if index + 1 < len(words) else None
        if not word.startswith('-') or word == '-':
            arguments.append(word)
    if not arguments:
        return None if program == 'pushd' else '~'
    return None if arguments[0] == '-' else arguments[0]


def steps(command: str, tool: str, cwd: str | None, ctx: PersonaContext) -> list[Step] | None:
    """Simple commands in run order with their folder: the hook's cwd (the cwd before the command ran) moved by each
    cd/Set-Location before it, relative to the running one. From the first `( )` group on every folder is None: a cd
    inside never moves the outer folder, and segments() cannot say where the group ends. `|`, `||`, `&` are read as
    `&&`. None: text the guard's lexer cannot read."""
    text = _lexable(command, tool)
    try:
        segments = guard.segments(text)
        subshell = _subshell_start(text)
    except ValueError:
        return None
    running: str | None = cwd or None
    found = []
    for position, segment in enumerate(segments):
        frozen = subshell is not None and position >= subshell
        running = None if frozen else running
        words = _argv(segment)
        argv = guard.effective(words)
        chdir = any(word.startswith(CHDIR_OPTIONS) for word in words[:len(words) - len(argv)])
        found.append(Step(segment, argv, None if chdir else running))
        if argv and _program(argv[0]) in CD_PROGRAMS and not frozen:
            running = _resolve(_cd_argument(_program(argv[0]), argv[1:]), running, ctx)
    return found


def step_paths(step: Step, ctx: PersonaContext) -> list[str | None]:
    """Paths one step names (redirection targets and cd targets too), from its own folder; None = unplaceable."""
    text = ' '.join(word if _REDIRECTION.fullmatch(word) else shlex.quote(word) for word in step.words)
    return guard.paths_in(text, step.folder, ctx.env_roots, ctx.msys_root)


# --- clone forms (I8, M-4) ----------------------------------------------------------------------------------------

def _positionals(words: list[str], valued: frozenset | set) -> list[str]:
    found, index, options = [], 0, True
    while index < len(words):
        word = words[index]
        if options and word == '--':
            options = False
        elif options and word.startswith('-') and len(word) > 1:
            if '=' not in word and word in valued:
                index += 1
        else:
            found.append(word)
        index += 1
    return found


def _repo_name(source: str) -> str | None:
    """git's default folder: the source's last name, `.git` dropped."""
    text = source.rstrip('/\\')
    text = text[:-5] if text.endswith(('/.git', '\\.git')) else text
    name = re.split(r'[/\\:]', text)[-1]
    name = name[:-4] if name.endswith('.git') else name
    return name or None


def _git_clone(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None] | None:
    index, base = 1, cwd
    while index < len(argv) and argv[index].startswith('-'):
        if argv[index] in guard.GIT_VALUE_GLOBALS and index + 1 < len(argv):
            if argv[index] == '-C':
                base = _resolve(argv[index + 1], base, ctx)
            index += 1
        index += 1
    if index >= len(argv) or argv[index] != 'clone':
        return None
    positionals = _positionals(argv[index + 1:], CLONE_VALUE_OPTIONS)
    name = positionals[1] if len(positionals) > 1 else _repo_name(positionals[0]) if positionals else None
    return [_resolve(name, base, ctx)]


def _gh_clone(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None] | None:
    if [word.casefold() for word in argv[1:3]] != ['repo', 'clone']:
        return None
    words = argv[3:argv.index('--')] if '--' in argv else argv[3:]  # after `--`: git's flags
    positionals = _positionals(words, {'-u', '--upstream-remote-name'})
    name = positionals[1] if len(positionals) > 1 else _repo_name(positionals[0]) if positionals else None
    return [_resolve(name, cwd, ctx)]


def _unzip(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None]:
    destination = next((argv[index + 1] for index in range(1, len(argv) - 1) if argv[index] == '-d'), None)
    return [_resolve(destination, cwd, ctx) if destination else cwd]


def _expand_archive(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None]:
    """`-DestinationPath` (any unambiguous prefix, `-Name:value` too) or the 2nd positional; else PowerShell's
    default, a folder named as the zip in the current one."""
    named, positionals, index = {}, [], 1
    while index < len(argv):
        word = argv[index]
        if word.startswith('-') and len(word) > 1:
            name, colon, value = word[1:].partition(':')
            full = next((parameter for parameter in ARCHIVE_PARAMETERS if parameter.startswith(name.casefold())), None)
            if full and not colon:
                value = argv[index + 1] if index + 1 < len(argv) else ''
                index += 1
            if full:
                named[full] = value
        else:
            positionals.append(word)
        index += 1
    destination = named.get('destinationpath') or (positionals[1] if len(positionals) > 1 else None)
    if destination:
        return [_resolve(destination, cwd, ctx)]
    source = named.get('path') or named.get('literalpath') or (positionals[0] if positionals else None)
    stem = ntpath.splitext(ntpath.basename(source.replace('/', '\\')))[0] if source else None
    return [_resolve(stem, cwd, ctx)]


def _tar(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None] | None:
    words = argv[1:]
    extracting = any(word in ('--extract', '--get') or word.startswith('-') and not word.startswith('--')
                     and 'x' in word for word in words) or bool(words) and not words[0].startswith('-') \
        and 'x' in words[0]
    if not extracting:
        return None
    for index, word in enumerate(words):
        if word in ('-C', '--directory') and index + 1 < len(words):
            return [_resolve(words[index + 1], cwd, ctx)]
        if word.startswith('--directory='):
            return [_resolve(word.split('=', 1)[1], cwd, ctx)]
    return [cwd]


def _mkdir(argv: list[str], cwd: str | None, ctx: PersonaContext) -> list[str | None] | None:
    named = [word for word in _positionals(argv[1:], {'-m', '--mode'})
             if ntpath.basename(word.replace('/', '\\').rstrip('\\')).casefold().endswith(DEFAULT_FOLDER)]
    return [_resolve(word, cwd, ctx) for word in named] or None


FORMS: Mapping[str, Callable[[list[str], str | None, PersonaContext], list[str | None] | None]] = {
    'git': _git_clone, 'gh': _gh_clone, 'unzip': _unzip, 'expand-archive': _expand_archive, 'tar': _tar,
    'bsdtar': _tar, 'mkdir': _mkdir, 'md': _mkdir}


def clone_targets(command: str, tool: str, cwd: str | None, ctx: PersonaContext) -> list[str | None]:
    """Every clone, unpack or Sinter-folder mkdir in a command, in order; None = a form the text cannot place. The
    filesystem check (sinter_folders_at_answer) stays the backstop."""
    found_steps = steps(command, tool, cwd, ctx)
    if found_steps is None:
        return [None] if _LOOSE_FORM.search(command) else []
    found: list[str | None] = []
    for step in found_steps:
        form = FORMS.get(_program(step.argv[0])) if step.argv else None
        found.extend((form(step.argv, step.folder, ctx) if form else None) or [])
    return found


def removal_targets(command: str, tool: str, cwd: str | None, ctx: PersonaContext) -> list[str | None]:
    """Folders an rm/rmdir/rd/del/Remove-Item step names as its own arguments (options skipped), from its folder."""
    found_steps = steps(command, tool, cwd, ctx) or []
    return [_resolve(word, step.folder, ctx) for step in found_steps
            if step.argv and _program(step.argv[0]) in REMOVE_PROGRAMS
            for word in step.argv[1:] if not word.startswith('-')]
