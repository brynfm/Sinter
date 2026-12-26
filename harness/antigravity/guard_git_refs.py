"""Guard git half (Codex and Antigravity guards): G4 refs and the shared index (mods/guard/hooks/refs.ts and
rules.ts: the branch-switch spec's D2/D3, branch rename) ported, texts verbatim. Stdlib only, Python 3.10+, no subprocess, no sibling imports;
loaded by path before guard_git, which passes in the checkout guard_git_tree read.

- shared_head(tree): the shared tree's HEAD, read from the git common dir (no git run).
- ref_rule: update-ref, symbolic-ref, branch rename against that HEAD, from any worktree; why it refuses or None.
- read_tree_rule, private_index: read-tree into the shared index.
- g4_plumbing, SWITCH_ROUTE: the refusal texts. Codex has no typed-prompt proof (D1 not ported): no owner line.

Differs from the mod on purpose: no "rules off" HEAD (the mod's undefined: no /sessions tree). Codex has no /sessions
test; its callers skip scratch repos and read an unreadable checkout as unknown (rules on).
"""
import os
import re
from dataclasses import dataclass

REF_SUBS = ('update-ref', 'symbolic-ref', 'branch')
HEAD_LIMIT = 4096  # HEAD holds one line

# rules.ts OWNER_SWITCH_LINE (the sessions agreement's line) and SWITCH_ROUTE, word for word.
OWNER_SWITCH_LINE = ('Branch switch, `update-ref` without an old value, `symbolic-ref HEAD`, `read-tree` on the shared '
                     'index: only the owner at the PC, after the coordinator has every session commit or park.')
SWITCH_ROUTE = (
    f' {OWNER_SWITCH_LINE} Coordinated route: (1) the coordinator has every session in this tree commit or park; '
    '`git diff --cached --quiet` (nothing staged). (2) Same content, new history (orphan, re-root): check '
    '`git rev-parse <old>^{tree}` equals `git rev-parse <new>^{tree}`, then '
    '`git update-ref refs/heads/<b> <new> <old>` alone; index and files stay valid, no `read-tree`. (3) Different '
    'content: all other sessions idle; the owner runs `git switch <b>`.')


def g4_plumbing(sub: str, args: list[str], why: str) -> str:
    return f"guard G4: `git {' '.join([sub, *args])[:60]}` {why}. {OWNER_SWITCH_LINE}"


def shared_head(tree) -> str | None:
    """tree: guard_git_tree.GitTree or None. HEAD of its git common dir (the shared tree's, from a linked worktree
    too): a ref, or a lower-case commit id when detached. None = unknown (no checkout, unreadable, reftable's
    placeholder): any branch may be the shared one."""
    if tree is None:
        return None
    try:
        with open(os.path.join(tree.common, 'HEAD'), 'rb') as handle:
            data = handle.read(HEAD_LIMIT + 1)
        line = data.decode('utf-8').split('\n')[0].strip()
    except (OSError, ValueError):  # UnicodeDecodeError is a ValueError
        return None
    if len(data) > HEAD_LIMIT:
        return None
    ref = re.match(r'^ref:\s*(\S+)$', line)
    if ref:
        return None if ref.group(1) == 'refs/heads/.invalid' else ref.group(1)
    return line.lower() if re.fullmatch(r'[0-9a-fA-F]{40}([0-9a-fA-F]{24})?', line) else None


def _unknown(word: str) -> bool:
    return bool(re.search(r'[$`]', word))  # an expansion: may name anything, the current branch too


def _same(a: str, b: str) -> bool:
    return a.lower() == b.lower()  # Windows loose refs ignore case


def names_current(ref: str, head: str | None) -> bool:
    """Whether ref may name HEAD or the branch the shared HEAD names. HEAD unknown: any branch might be it."""
    if _unknown(ref) or _same(ref, 'HEAD'):
        return True
    if head is None:
        return bool(re.match(r'refs/heads/', ref, re.IGNORECASE)) or '/' not in ref
    return head.startswith('refs/') and (_same(ref, head) or _same(f'refs/heads/{ref}', head))


def _positionals(args: list[str], flags: set) -> list[str]:
    """The words that are not options. A short cluster is read letter by letter (`-dm x` = `-d -m x`); `m` takes the
    rest of its cluster, or the next word, as its value."""
    words, at = [], 0
    while at < len(args):
        word = args[at]
        if word.startswith('--'):
            flags.add(word)
        elif word.startswith('-') and len(word) > 1:
            for index in range(1, len(word)):
                if word[index] == 'm':
                    at += 1 if index == len(word) - 1 else 0
                    break
                flags.add('-' + word[index])
        else:
            words.append(word)
        at += 1
    return words


def _long_option(word: str, names, negatable) -> tuple[str, bool, bool] | None:
    """(name, negated, joined) as git's parse-options reads a long option: the exact name, `no-<name>` of a negatable
    one, or a unique prefix of either. None: unknown or ambiguous (git refuses the call)."""
    given = word[2:].split('=', 1)[0]
    spelled = [(name, False, name) for name in names] + [(name, True, f'no-{name}') for name in negatable]
    found = [option for option in spelled if option[2] == given] or [
        option for option in spelled if option[2].startswith(given)]
    if not given or len(found) != 1:
        return None
    return found[0][0], found[0][1], '=' in word


# `--sort` and `--format` take a word and mix with a rename (git 2.51 `git branch -h`); the other value options switch
# git to list or upstream mode, which refuses a rename.
BRANCH_LONG = (
    'verbose', 'quiet', 'track', 'set-upstream-to', 'unset-upstream', 'color', 'remotes', 'contains', 'no-contains',
    'abbrev', 'all', 'delete', 'move', 'omit-empty', 'copy', 'list', 'show-current', 'create-reflog',
    'edit-description', 'force', 'merged', 'no-merged', 'column', 'sort', 'points-at', 'ignore-case',
    'recurse-submodules', 'format')
BRANCH_NEGATABLE = (
    'verbose', 'quiet', 'track', 'set-upstream-to', 'unset-upstream', 'color', 'abbrev', 'delete', 'move', 'omit-empty',
    'copy', 'list', 'show-current', 'create-reflog', 'edit-description', 'force', 'column', 'sort', 'points-at',
    'ignore-case', 'recurse-submodules', 'format')
RENAMES = ('renames the shared branch; git points the shared HEAD at the new name, under every session in the shared '
           'tree')


def _branch_rule(args: list[str], head: str | None, caller_shared: bool) -> str | None:
    """git refuses `-f/-d/-D` of a checked-out branch and `-M/-C` onto one, but lets `-m/-M` rename it
    (docs/evidence/, git-branch-shared note of 2026-12-19). Two words: the first is renamed; one word: the caller's
    current branch, the shared one when the caller is the shared tree."""
    rename, words, at = False, [], 0
    while at < len(args):
        word = args[at]
        if word == '--':
            words.extend(args[at + 1:])
            break
        if word.startswith('--'):
            option = _long_option(word, BRANCH_LONG, BRANCH_NEGATABLE)
            rename = rename or option is not None and option[0] == 'move' and not option[1]
            if option is not None and not option[1] and not option[2] and option[0] in ('sort', 'format'):
                at += 1  # its value
        elif word.startswith('-') and len(word) > 1:
            for letter in word[1:]:
                if letter == 'u':
                    break  # `-u<upstream>`: the rest is its value
                rename = rename or letter in 'mM'
        else:
            words.append(word)
        at += 1
    if not rename:
        return None
    if len(words) >= 2:
        return RENAMES if names_current(words[0], head) else None
    current = head is None or head.startswith('refs/')  # detached: git has no branch to rename
    return RENAMES if len(words) == 1 and caller_shared and current else None


def ref_rule(sub: str, args: list[str], head: str | None, caller_shared: bool = False) -> str | None:
    """refs.ts refRule: no old value to check = the branch can move from under every session; `-d` and `--stdin` too.
    `update-ref <ref> NEW OLD` is compare-and-swap. caller_shared: the caller's own tree is the shared one."""
    if '-h' in args or '--help' in args:
        return None
    if sub == 'branch':
        return _branch_rule(args, head, caller_shared)
    flags: set = set()
    words = _positionals(args, flags)
    if sub == 'update-ref':
        if '--stdin' in flags:
            return 'reads its refs from stdin, so which branch it moves cannot be checked'
        if not words or not names_current(words[0], head):
            return None
        if '-d' in flags:
            return 'deletes HEAD or the shared branch'
        if len(words) >= 3:
            return None
        return 'moves HEAD or the shared branch with no old value to check. Give it: `git update-ref <ref> <new> <old>`'
    if sub != 'symbolic-ref' or not words or not (_unknown(words[0]) or _same(words[0], 'HEAD')):
        return None
    if '-d' in flags or '--delete' in flags:
        return 'deletes HEAD'
    return 'points the shared HEAD at another branch' if len(words) >= 2 else None


# ---- the shared index

INDEX = re.compile(r'^GIT_INDEX_FILE=(.*)$', re.IGNORECASE)
INDEX_NAME = re.compile(r'^GIT_INDEX_FILE$', re.IGNORECASE)


class Earlier:
    """The commands that ran earlier on a line, in order: those of the line its runner stands on (base), then its own.
    Append-only; the base does not grow while a program on it is judged."""

    def __init__(self, base=(), *own):
        self._base, self._own, self._folds = base, list(own), {}

    def __iter__(self):
        yield from self._base
        yield from self._own

    def append(self, argv):
        self._own.append(argv)

    def folded(self, key, start, step):
        """folded() below; only what came since the last call with this key is read."""
        state, read = self._folds.get(key) or (folded(self._base, key, start, step), 0)
        for at in range(read, len(self._own)):
            state = step(state, self._own[at])
        self._folds[key] = state, len(self._own)
        return state


def folded(before, key, start, step):
    """step(state, argv) over the earlier commands, from start: every command of a line asks, so an Earlier reads each
    once. key: names start and step. A state is never changed in place: an outer line keeps its own."""
    if isinstance(before, Earlier):
        return before.folded(key, start, step)
    for argv in before:
        start = step(start, argv)
    return start


def _assigned(state: bool, words: list[str]) -> bool:
    for word in words:
        value = INDEX.match(word)
        if value:
            state = value.group(1) != ''
        elif INDEX_NAME.match(word):
            state = True  # `export X` after a bare `X=v`
    return state


def _index_after(state: bool, argv: list[str]) -> bool:
    if not argv:
        return state
    first, rest = argv[0], list(argv[1:])
    if first in ('export', 'declare', 'typeset'):
        return _assigned(state, [word for word in rest if not word.startswith('-')])
    if first == 'unset' and any(INDEX_NAME.match(word) for word in rest):
        return False
    return _assigned(state, [first[5:]]) if first.lower().startswith('$env:') else state


def private_index(prefix: list[str], before=()) -> bool:
    """refs.ts privateIndex over a Codex line: GIT_INDEX_FILE exported by an earlier command (`export`/`declare`/
    `typeset`, `unset`, PowerShell `$env:X = v`), or set before git in its own command. Empty = unset."""
    return folded(before, 'index', False, _index_after) or any((INDEX.match(word) or [None, ''])[1] != '' for word in prefix)


READ_TREE_LONG = ('index-output', 'empty', 'verbose', 'trivial', 'aggressive', 'reset', 'prefix',
                  'exclude-per-directory', 'dry-run', 'sparse-checkout', 'no-sparse-checkout', 'debug-unpack',
                  'recurse-submodules', 'quiet')
READ_TREE_NEGATABLE = ('empty', 'verbose', 'trivial', 'aggressive', 'reset', 'dry-run', 'debug-unpack',
                       'recurse-submodules', 'quiet')
READ_TREE_VALUES = ('index-output', 'prefix', 'exclude-per-directory')


@dataclass
class ReadTree:
    dry_run: bool = False
    update: bool = False
    merge: bool = False
    reset: bool = False
    prefix: bool = False


def read_tree_options(args: list[str]) -> ReadTree:
    """refs.ts readTreeOptions: read-tree's options in order (git 2.51 `git read-tree -h`): clusters letter by letter,
    the value of `--index-output`, `--prefix`, `--exclude-per-directory` (or a unique prefix) skipped, `--no-dry-run`
    cancels `-n`, `--` ends them. A dry run only when that is the final state and no option was unknown."""
    read, unsure, at = ReadTree(), False, 0
    while at < len(args):
        word = args[at]
        at += 1
        if word == '--':
            break
        if word.startswith('--'):
            option = _long_option(word, READ_TREE_LONG, READ_TREE_NEGATABLE)
            if option is None:
                unsure = True
                continue
            name, negated, joined = option
            at += 1 if name in READ_TREE_VALUES and not joined else 0
            if name == 'dry-run':
                read.dry_run = not negated
            elif name == 'reset':
                read.reset = not negated
            elif name == 'prefix':
                read.prefix = True
        elif word.startswith('-') and len(word) > 1:
            for letter in word[1:]:
                if letter == 'n':
                    read.dry_run = True
                elif letter == 'u':
                    read.update = True
                elif letter == 'm':
                    read.merge = True
                elif letter not in 'viq':
                    unsure = True
    read.dry_run = read.dry_run and not unsure
    return read


def read_tree_rule(args: list[str], own_index: bool) -> str | None:
    """refs.ts readTreeRule: the shared index unless a private GIT_INDEX_FILE is set, `--prefix` adds under a folder,
    or `-n` only tries. `-u` also writes the files: refused whatever the index."""
    read = read_tree_options(args)
    if read.dry_run:
        return None
    if read.update:
        return 'writes the files in the shared tree from another tree (`-u`)'
    if own_index or read.prefix:
        return None
    return ("replaces the shared index, other sessions' staged work included. Read a tree into a private index: "
            '`GIT_INDEX_FILE=<file> git read-tree <tree>`')
