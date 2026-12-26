"""Guard git half, shared by the Codex and Antigravity guards (W1, W2, lead rulings d348). Stdlib only,
Python 3.10+, no subprocess; guard.py loads it by path (a part: missing -> every call denied). When in doubt, on.

- git_tree(cwd): the checkout a folder sits in, read from disk as `git rev-parse --show-toplevel --git-common-dir`.
- git_rule: mods/guard/hooks/rules.ts gitRule (G2 whole-tree add, G3 commit without own paths, G4 discard or branch
  move) ported, texts and ids verbatim. On unless the tree the call ACTS ON (-C, --git-dir, --work-tree, a cd earlier
  in the line) resolves to a linked worktree; unreadable target, no checkout -> on. security=True (Codex, security
  area) adds G-6, G-13, the hidden-folder refusal and GIT_* env keeping the rules on; False (Antigravity, guard cut
  2026-12-17): the mod's accident rules only.
- push_refusal: C-PUSH, any git push, main checkout and worktree alike (Codex).
- git_rule, every harness: G7, a push that skips the pre-push scan in an autonomous project (rules.ts
  hookSkippingPushes). Who may push is the project's roles' question, asked by the pre-push hook.
- git_tree, own_codex_worktree: guard_git_tree.py (re-exported here).
- refs (branch-switch spec D2/D3, branch rename): guard_git_refs.py; update-ref, symbolic-ref, branch rename
  judged against the shared tree's HEAD from every tree but a scratch repo, the chat's own worktree included.
"""
import ntpath
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

tree = sys.modules['guard_git_tree']  # the checkout reader; guard.py loads it first (missing -> guard broken)
GitTree, is_link, git_tree = tree.GitTree, tree.is_link, tree.git_tree
own_codex_worktree, PAYLOAD_CWD, _anchor = tree.own_codex_worktree, tree.PAYLOAD_CWD, tree._anchor
_absolute, _norm, in_scratch_repo = tree._absolute, tree._norm, tree.in_scratch_repo
in_sessions_tree, in_linked_worktree, is_autonomous = tree.in_sessions_tree, tree.in_linked_worktree, tree.is_autonomous
refs = sys.modules['guard_git_refs']  # the ref and index rules; guard.py loads it first and checks its names


# ---- rules.ts folders.ts resolvePath, ported: an absolute `/`-joined path, or None when not known here

UNREADABLE = re.compile(r'[$`*?%]')  # variables (POSIX, PowerShell, cmd under --%), wildcards


def resolve_path(base: str | None, path: str, home: str | None = None, posix: bool | None = None) -> str | None:
    if UNREADABLE.search(path):
        return None
    if posix is None:
        posix = base is not None and base.startswith('/')
    if posix:
        p = path
        if p == '~' or p.startswith('~/'):
            if not home:
                return None
            p = home + p[1:]
        if not p.startswith('/'):
            if base is None:
                return None
            p = f'{base}/{p}'
        out: list[str] = []
        for part in p.split('/'):
            if part in ('', '.'):
                continue
            if part == '..':
                if out:
                    out.pop()
            else:
                out.append(part)
        return '/' + '/'.join(out)
    p = path.replace('\\', '/')
    if p == '~' or p.startswith('~/'):
        if not home:
            return None
        p = home.replace('\\', '/') + p[1:]
    p = re.sub(r'^/cygdrive/([a-zA-Z])(?=/|$)', r'\1:', p)
    p = re.sub(r'^/([a-zA-Z])(?=/|$)', r'\1:', p)
    if re.match(r'^[a-zA-Z]:', p):
        parts = [p[0].upper() + ':', *p[2:].split('/')]
    elif p.startswith('/') or base is None:
        return None
    else:
        parts = [*base.split('/'), *p.split('/')]
    out = []
    for part in parts:
        if part in ('', '.'):
            continue
        if part == '..':
            if len(out) > 1:
                out.pop()
            continue
        out.append(part)
    return out[0] + '/' if len(out) == 1 else '/'.join(out)


def _folder(cwd: str | None) -> str | None:
    """A folder (the payload's cwd, home) in resolve_path's form."""
    if not cwd:
        return None
    text = str(cwd)
    if text.startswith('/'):
        return resolve_path(text, '.', posix=True)
    return resolve_path(None, text, posix=False)


# ---- the git call: program word, global options, subcommand (rules.ts splitGit)

GIT_FLAGS = {
    '--no-pager', '-p', '--paginate', '-P', '--literal-pathspecs', '--glob-pathspecs', '--noglob-pathspecs',
    '--icase-pathspecs', '--bare', '--no-replace-objects', '--no-optional-locks', '--no-lazy-fetch', '--no-advice',
    '--exec-path', '--html-path', '--man-path', '--info-path',
}
GIT_ENV = re.compile(r'GIT_[A-Z_]', re.IGNORECASE)  # GIT_DIR, GIT_WORK_TREE, ... move the tree by environment
CD_NAMES = {'cd', 'chdir', 'sl', 'set-location', 'pushd', 'push-location'}
POP_NAMES = {'popd', 'pop-location'}
# A command that may move the folder in ways not read here: a cd word inside a program text (`bash -c "cd x"`, iex,
# a script block), dot-sourcing. Over-matching only keeps the rules on.
MOVES = re.compile(r'(?<![\w-])(cd|chdir|sl|set-?location|push-?location|pushd|popd|pop-?location)(?![\w-])',
                   re.IGNORECASE)
RUNS_TEXT = {'.', 'source', 'iex', 'invoke-expression', 'invoke-command', 'icm', '&'}
# A command substitution: the line parser splits an unquoted one (Bash: `$` then its own command; PowerShell:
# `$(git`, ..., `x)`), so the words after it are no longer git's subcommand.
SUBSTITUTION = re.compile(r'^\$$|\$\(|`|^\(|\)$')


def program_name(word: str) -> str:
    return re.sub(r'\.(exe|bat|cmd|com)$', '', ntpath.basename(word.replace('/', '\\')).lower())


def _git_at(argv: list[str]) -> int | None:
    """The first word naming git, whatever precedes it (env, sudo, xargs, the call operator)."""
    return next((at for at, word in enumerate(argv) if program_name(word) == 'git'), None)


# ---- Start-Process (G-5, G-9): `Start-Process X -ArgumentList A` runs `X A`

START_PROCESS = {'start-process', 'saps', 'start'}
START_VALUES = ('credential', 'redirectstandarderror', 'redirectstandardinput', 'redirectstandardoutput', 'verb',
                'windowstyle', 'environment')  # its other value options (FilePath, ArgumentList, WorkingDirectory: read)


def _pieces(word: str) -> list[str]:
    """A Start-Process argument as the words it passes: an array (`'a','b'` parsed as `a,b`; `@(...)`) or a string."""
    return [piece for piece in re.split(r'[\s,]+', word.lstrip('@').strip('()')) if piece]


def launched(argv: list[str]) -> tuple[str | None, list[str], str | None] | None:
    """(program, its words, -WorkingDirectory or None) for `Start-Process [-FilePath] X [-ArgumentList] A` (also saps,
    start, cmd's start); None when argv starts nothing. A parameter prefix not read here is taken as a switch."""
    at = next((index for index, word in enumerate(argv) if program_name(word) in START_PROCESS), None)
    if at is None:
        return None
    program, args, folder, positional = None, [], None, []
    index = at + 1
    while index < len(argv):
        word = argv[index]
        if not re.match(r'^-[A-Za-z]', word):
            positional.append(word)
            index += 1
            continue
        name, colon, value = word[1:].partition(':')
        name = name.lower()
        takes = (name in ('path', 'pspath', 'args') or 'filepath'.startswith(name) or 'argumentlist'.startswith(name)
                 or (len(name) > 1 and 'workingdirectory'.startswith(name))
                 or any(option.startswith(name) for option in START_VALUES if len(name) > 1))
        if takes and not colon:
            value = argv[index + 1] if index + 1 < len(argv) else ''
            index += 1
        index += 1
        if name in ('path', 'pspath') or 'filepath'.startswith(name):
            program = value
        elif name == 'args' or 'argumentlist'.startswith(name):
            args += _pieces(value)
        elif takes and 'workingdirectory'.startswith(name):
            folder = value
    if program is None and positional:
        program = positional.pop(0)
    return program, [*(piece for word in positional for piece in _pieces(word)), *args], folder


def _git_words(argv: list[str]) -> list[str] | None:
    """git's words: from the first word naming git, `--%` dropped; Start-Process git: its arguments, its
    -WorkingDirectory as -C (G-5)."""
    started = launched(argv)
    if started and started[0] and program_name(started[0]) == 'git':
        program, args, folder = started
        return [program, *(['-C', folder] if folder is not None else []), *(word for word in args if word != '--%')]
    at = _git_at(argv)
    return None if at is None else [word for word in argv[at:] if word != '--%']


@dataclass
class _Call:
    dir: str | None  # rules.ts git.dir: the folder paths resolve against
    sub: str | None  # None: no subcommand read (an option git does not take, nothing after)
    args: list[str]
    configs: list[str]  # -c and --config-env values
    targets: list[str | None]  # every folder the call names as its tree or git dir; None = not readable
    hidden: bool = False  # a command substitution among git's options: what runs is not readable


def _split_git(words: list[str], start: str | None, home: str | None) -> _Call:
    """words[0] = git. rules.ts splitGit, plus the targets: the -C folder (cumulative, as git), each --git-dir and
    --work-tree; a relative one that a later -C would move -> not readable."""
    folder = dir_ = start
    hidden = False
    configs: list[str] = []
    named: list[tuple[str | None, bool]] = []  # (resolved, relative)
    at = 1
    while at < len(words):
        word = words[at]
        attached = re.match(r'^--(git-dir|work-tree)=(.*)$', word)
        if word in ('-C', '--git-dir', '--work-tree') or attached:
            value = attached.group(2) if attached else (words[at + 1] if at + 1 < len(words) else '')
            hidden = hidden or bool(SUBSTITUTION.search(value))
            dir_ = resolve_path(dir_, value, home)
            if word == '-C':
                folder = resolve_path(folder, value, home)
                named = [(None, True) if relative else (target, relative) for target, relative in named]
            else:
                relative = not re.match(r'^([\\/]|[a-zA-Z]:)', value)
                named.append((resolve_path(folder, value, home), relative))
            at += 1 if attached else 2
        elif word in ('-c', '--config-env'):
            configs.append(words[at + 1] if at + 1 < len(words) else '')
            hidden = hidden or bool(SUBSTITUTION.search(configs[-1]))
            at += 2
        elif word == '--namespace':
            at += 2
        elif word.startswith('--config-env='):
            configs.append(word[len('--config-env='):])
            at += 1
        elif re.match(r'^--(namespace|exec-path|super-prefix)=', word) or word in GIT_FLAGS:
            at += 1
        else:
            break
    targets = [folder, *(target for target, _ in named)]
    if at >= len(words) or words[at].startswith('-'):
        hidden = hidden or any(SUBSTITUTION.search(word) for word in words[1:])
        return _Call(dir_, None, [], configs, targets, hidden)
    return _Call(dir_, words[at], words[at + 1:], configs, targets, hidden)


def _cd_args(words: list[str], windows: bool) -> list[str] | None:
    """A cd's folder words (rules.ts folders.ts changeDir): PowerShell -Path/-LiteralPath values, -PassThru skipped;
    Bash -L/-P/-e/--, cmd's /d skipped. None: a flag not read here."""
    args: list[str] = []
    at = 1
    while at < len(words):
        word = words[at]
        if windows and re.match(r'^-pas(s(t(h(r(u)?)?)?)?)?$', word, re.IGNORECASE):
            at += 1
        elif windows and word.lower() == '/d' and at + 1 < len(words):  # cmd's `cd /d DIR`: a switch, not D:/
            at += 1
        elif windows and word.startswith('-'):
            flag, _, value = word.partition(':')
            if not re.match(r'^-(p|l)', flag, re.IGNORECASE):  # -Path, -PSPath, -LiteralPath, -LP, prefixes
                return None
            if value:
                args.append(value)
            elif at + 1 < len(words) and not words[at + 1].startswith('-'):
                args.append(words[at + 1])
                at += 1
            at += 1
        elif not windows and (re.match(r'^(-[LPe@]+|--)$', word) or (word.lower() == '/d' and at + 1 < len(words))):
            at += 1
        else:
            args.append(word)
            at += 1
    return args


def _step(argv: list[str], windows: bool, here: str | None, home: str | None) -> str | None:
    """The folder after one earlier command of the line; None = not known."""
    words = [word for word in argv if word != '--%']
    if not words:
        return here
    name = program_name(words[0])
    if name in POP_NAMES or name in RUNS_TEXT or any(word.startswith('{') for word in words):
        return None
    if name not in CD_NAMES:  # an earlier `env -C DIR cmd` moves only its own command: folder not known after it
        moved = any(MOVES.search(word) for word in words[1:]) or _chdir(words, here, home)[0]
        return None if moved else here
    args = _cd_args(words, windows)
    if args is None:
        return None
    if not args:
        if windows:
            return here
        return None if name == 'pushd' else _folder(home)
    if args[0] == '-' or re.fullmatch(r'/+', args[0]):
        return None
    return resolve_path(here, args[0], home)


CHDIR_LETTER = {'env': 'C', 'sudo': 'D'}  # G-12: `env -C DIR`, `sudo -D DIR` (and `--chdir`) move the folder


def _chdir(words: list[str], here: str | None, home: str | None) -> tuple[bool, str | None]:
    """(moved, folder) for every `env -C DIR` / `-CDIR` / `--chdir[=]DIR`, `sudo -D DIR` / `--chdir[=]DIR` among
    words, cumulative like cd. A short-flag cluster holding the letter (`-iC DIR`) or an unreadable value -> folder
    None (not known: rules on)."""
    moved, letter = False, None
    at = 0
    while at < len(words):
        word = words[at]
        name = program_name(word)
        if name in CHDIR_LETTER:
            letter = CHDIR_LETTER[name]
        elif letter and word.startswith('-') and word not in ('-', '--'):
            value = None
            if word in (f'-{letter}', '--chdir'):
                value = words[at + 1] if at + 1 < len(words) else ''
                at += 1
            elif word.startswith('--chdir='):
                value = word[len('--chdir='):]
            elif not word.startswith('--') and word[1] == letter:
                value = word[2:]
            elif not word.startswith('--') and letter in word[1:]:
                moved, here = True, None
            if value is not None:
                moved = True
                here = None if SUBSTITUTION.search(value) or not value else resolve_path(here, value, home)
        at += 1
    return moved, here


def _own_root(anchor) -> Path | None:
    """Root of the anchor's tree when it is a linked worktree: the one tree whose git calls run with rules off."""
    tree = git_tree(anchor) if anchor else None
    return tree.root if tree is not None and tree.linked else None


def _acts_on_linked(call: _Call, own_root: Path | None) -> bool:
    """Rules off only when every folder the call names is an existing folder of the session's own linked worktree
    (G-7: never another agent's worktree, never with no anchor)."""
    if own_root is None:
        return False
    for target in call.targets:
        if target is None or not os.path.isdir(target):
            return False
        tree = git_tree(target)
        if tree is None or not tree.linked or _norm(tree.root) != _norm(own_root):
            return False
    return True


# Commands that make no folder of a name among their words, and git's that may (rules.ts MAKES_NONE, GIT_MAKES)
MAKES_NONE = {*CD_NAMES, *POP_NAMES, 'echo', 'printf', 'write-host', 'write-output', 'ls', 'dir', 'test', '[', '[[', 'test-path',
              'rm', 'rmdir', 'rd', 'del', 'remove-item', 'cat', 'head', 'tail', 'grep', 'rg', 'sed', 'wc', 'export', 'get-content',
              'get-childitem', 'select-string'}
GIT_MAKES = {'clone', 'init', 'submodule', 'worktree add'}
ANY = object()  # among the words: any folder may be there now (unpacked)


def _unpacks(name: str, words: list[str]) -> bool:
    """Folders of any name: `tar` and `7z` only when they unpack."""
    how = words[1] if len(words) > 1 else ''
    return name in ('unzip', 'expand-archive') or (name == '7z' and how.lower() in ('x', 'e')) or (name == 'tar' and (
        re.match('[a-z]*x', how) is not None or any(re.match(r'-[a-z]*x|--(extract|get)$', word) for word in words)))


def _made_words(argv: list[str]) -> tuple:
    words = [word for word in argv if word != '--%']
    name = program_name(words[0]) if words else ''
    if _unpacks(name, words):
        return (ANY,)
    if not name or name in MAKES_NONE or name in RUNS_TEXT:
        return ()
    if name == 'git':
        call = _split_git(words, None, None)
        if call.sub not in GIT_MAKES and f'{call.sub} {(call.args or [""])[0]}' not in GIT_MAKES:
            return ()
    return tuple(word.lower() for word in words[1:])


def _holds_name(word: str, name: str) -> bool:
    at = word.find(name)
    while at >= 0:
        if not (word[at - 1:at].isalnum() or word[at + len(name):at + len(name) + 1].isalnum()):
            return True
        at = word.find(name, at + 1)
    return False


def _may_be_made(folder: str, made) -> bool:
    """made: the earlier commands' words, newest first, as nested pairs: a line of many commands copies none."""
    name = os.path.basename(folder.rstrip('/\\')).lower()
    while made:
        words, made = made
        if any(word is ANY or (name and _holds_name(word, name)) for word in words):
            return True
    return False


def _stays(before, windows: bool, here: str | None, home: str | None) -> tuple[str | None, str | None]:
    """(folder, gone): where the shell is when a `cd` to a folder that is not there, and that no earlier command may have
    made, failed; gone: that folder, None when there was none. The words hold no `&&`: a command after one counts too."""
    def step(state, earlier):
        folder, gone, made = state
        there = _step(list(earlier), windows, folder, home)
        if there is not None and there != folder and not os.path.isdir(there) and not _may_be_made(there, made):
            there, gone = folder, gone or there
        words = _made_words(list(earlier))
        return there, gone, (words, made) if words else made
    return refs.folded(before, ('stays', windows, here, home), (here, None, None), step)[:2]


def git_rule(argv: list[str], windows: bool, cwd: str, before=(), home: str | None = None,
             anchor=PAYLOAD_CWD, security: bool = True) -> str | None:
    """G2-G4, and G7 on a push, for one command. before: the argvs that ran earlier in the same command line, in order (a runner's inner
    commands: the outer ones plus the runner's own argv, then the inner ones). cwd = where the line runs; anchor = the
    session's cwd (default: cwd). Off when the tree the call acts on is the anchor's own linked worktree or every
    folder it names is a scratch repo below the temp folder (security: no GIT_* variable moving the tree).
    security False (AG, the mod's accident rules): no G-6, G-13, hidden-folder or inline-alias refusal, GIT_* words
    not read (j761 F3, F5); any linked worktree off (ref rules kept); on only where a target lies in a /sessions tree
    (in_sessions_tree) or is unreadable from a known folder (cwd None: an absolute -C or cd still judged)."""
    words = _git_words(argv)
    if words is None:
        return None
    at = _git_at(argv)
    prefix = argv[:at] if at is not None else argv[:1]
    here = _folder(cwd)
    base_known = here is not None
    env_moved = security and (any(GIT_ENV.search(word) for word in prefix) or refs.folded(
        before, 'git env', False, lambda moved, earlier: moved or any(GIT_ENV.search(word) for word in earlier)))
    there = refs.folded(before, ('folder', windows, here, home), here,
                        lambda folder, earlier: _step(list(earlier), windows, folder, home))

    def judged(folder: str | None) -> str | None:
        moved, moved_to = _chdir(prefix, folder, home)  # G-12: `env -C DIR git ...`
        call = _split_git(words, moved_to if moved else folder, home)
        if folder is not there and not any(target is None or git_tree(target) for target in call.targets):
            return None  # no repository where the shell stays: git stops
        folder = call.dir or here  # unreadable: the session's own, as the mod
        if folder and _skips_scan(call) and is_autonomous(folder):
            return SKIPPED_SCAN
        return _judge_call(call, words, prefix, before, home, _anchor(cwd, anchor), base_known, env_moved, security)
    refused = judged(there)
    stays, gone = (there, None) if refused else _stays(before, windows, here, home)
    if gone is None or stays == there:
        return refused
    refused = judged(stays)
    return refused and f'{refused} ({gone} is not there: after a failed `cd` the command runs where the shell was.)'


SKIPPED_SCAN = ('guard G7: this project is autonomous (its AGENTS.md or CLAUDE.md holds `## Decisions: autonomous project`): its '
                'pushes run unattended and the pre-push scan is their only secret check. Push without --no-verify or '
                'core.hooksPath.')
HOOKS_PATH = re.compile(r'core\.hookspath(=|$)', re.IGNORECASE)


def _skips_scan(call: _Call) -> bool:
    """rules.ts hookSkippingPushes: `--no-verify` or a prefix git takes for it, `core.hooksPath` set for this call."""
    return call.sub == 'push' and (any(len(word) >= len('--no-ver') and '--no-verify'.startswith(word) for word in call.args)
                                   or any(HOOKS_PATH.match(config) for config in call.configs))


def _judge_call(call: _Call, words: list[str], prefix: list[str], before, home: str | None, anchor, base_known: bool,
                env_moved: bool, security: bool) -> str | None:
    """git_rule for the call as read from one folder."""
    if call.hidden and security:
        return _hidden_text(words)
    if call.sub is None:
        return None
    if security:
        linked = not env_moved and _acts_on_linked(call, _own_root(anchor))
    else:
        linked = all(in_linked_worktree(target) for target in call.targets)
    own_index = refs.private_index(prefix, before)
    shared = _shared_refusal(call, linked, own_index) if security else None  # G-6: every tree
    if shared:
        return shared
    if not linked and not env_moved and all(in_scratch_repo(target, home) for target in call.targets):
        return None  # a throwaway repo: no other session's work to lose
    if not security and not any(in_sessions_tree(target) if target is not None else base_known
                                for target in call.targets):
        return None  # AG: no /sessions tree (the mod's sessionsProject), before the ref and tree rules alike
    moved = _ref_refusal(call)  # D3, branch rename: refs are the whole repository's, judged from every worktree
    if moved:
        return moved
    if linked:
        return _linked_refusal(call) if security else None  # G-13
    if security and any(re.match(r'^alias\.', config, re.IGNORECASE) for config in call.configs):
        return g4(call.sub, call.args)  # an alias set inline runs a command the rules cannot see
    return _rule(call.sub, call.args, call.dir, own_index)


def _ref_refusal(call: _Call) -> str | None:
    """update-ref, symbolic-ref, branch rename against the shared tree's HEAD (the common dir's). A folder not read
    (`-C $R`): HEAD unknown, the caller taken as the shared tree."""
    if call.sub not in refs.REF_SUBS:
        return None
    checkout = git_tree(call.dir) if call.dir else None
    caller_shared = checkout is None or not checkout.linked
    why = refs.ref_rule(call.sub, call.args, refs.shared_head(checkout), caller_shared)
    return None if why is None else refs.g4_plumbing(call.sub, call.args, why)


# ---- G-6 (every tree) and G-13 (a linked worktree): what reaches past the tree the call runs in

# Built-ins (and lfs, subtree) Codex may run. Any other word may be an alias or a git-* program hiding a discard.
GIT_COMMANDS = frozenset({
    'add', 'am', 'annotate', 'apply', 'archive', 'bisect', 'blame', 'branch', 'bundle', 'cat-file', 'check-attr',
    'check-ignore', 'check-mailmap', 'check-ref-format', 'checkout', 'checkout-index', 'cherry', 'cherry-pick', 'clean',
    'clone', 'commit', 'commit-graph', 'commit-tree', 'config', 'count-objects', 'describe', 'diff', 'diff-files',
    'diff-index', 'diff-tree', 'fetch', 'for-each-ref', 'format-patch', 'fsck', 'gc', 'grep', 'hash-object', 'help',
    'init', 'interpret-trailers', 'lfs', 'log', 'ls-files', 'ls-remote', 'ls-tree', 'merge', 'merge-base', 'merge-file',
    'merge-tree', 'mktree', 'mv', 'name-rev', 'notes', 'pack-refs', 'prune', 'pull', 'push', 'range-diff', 'read-tree',
    'rebase', 'reflog', 'remote', 'repack', 'request-pull', 'rerere', 'reset', 'restore', 'rev-list', 'rev-parse',
    'revert', 'rm', 'shortlog', 'show', 'show-branch', 'show-ref', 'stash', 'status', 'stripspace', 'submodule',
    'subtree', 'switch', 'symbolic-ref', 'tag', 'update-index', 'update-ref', 'var', 'verify-commit', 'verify-pack',
    'verify-tag', 'version', 'whatchanged', 'worktree', 'write-tree'})
CONFIG_VALUES = {'-f', '--file', '--blob', '--type', '--default', '--comment', '--value'}
CONFIG_READS = {'--get', '--get-all', '--get-regexp', '--get-urlmatch', '--get-color', '--get-colorbool', '-l', '--list'}
CONFIG_WRITES = {'--add', '--replace-all', '--unset', '--unset-all', '--rename-section', '--remove-section', '-e',
                 '--edit'}
CONFIG_VERBS = {'get': False, 'list': False, 'set': True, 'unset': True, 'rename-section': True,
                'remove-section': True, 'edit': True}  # git 2.46 `git config <verb>`: True = writes


def _unknown_text(sub: str) -> str:
    return (f'guard G4: `git {sub[:40]}` is no git command the guard knows: an alias or a git-* program can run a '
            'discard (`checkout -- .`) the rules never see. Run the git command itself.')


def _alias_write(args: list[str]) -> bool:
    """`git config` writing an alias (an alias.* key or the alias section), any file (--global, --system, -f)."""
    if not any(word.lower().startswith('alias.') or word.lower() == 'alias' for word in args):
        return False
    flags = {word.split('=', 1)[0] for word in args if word.startswith('-')}
    positional, at = [], 0
    while at < len(args):
        if args[at] in CONFIG_VALUES:
            at += 2
            continue
        if not args[at].startswith('-'):
            positional.append(args[at])
        at += 1
    if flags & CONFIG_WRITES:
        return True
    if positional and positional[0] in CONFIG_VERBS:
        return CONFIG_VERBS[positional[0]]
    return not flags & CONFIG_READS and len(positional) != 1


def _shared_refusal(call: _Call, linked: bool = False, own_index: bool = False) -> str | None:
    """G-6, main checkout and worktree alike: a subcommand not known (alias), `worktree remove` (another chat's
    files), `read-tree` with -u/--reset/-m (overwrites the tree or index; -n only tries), an alias written to config.
    Outside the chat's own worktree a read-tree refusal gives the mod's reason (refs.read_tree_rule) when it has one."""
    sub, args = call.sub, call.args
    if sub not in GIT_COMMANDS:
        return _unknown_text(sub)
    if '-h' in args or '--help' in args:
        return None
    if sub == 'worktree' and next((word for word in args if not word.startswith('-')), None) == 'remove':
        return WORKTREE_REMOVE.format(words=' '.join([sub, *args])[:60])
    read = refs.read_tree_options(args) if sub == 'read-tree' else None  # the one read-tree parser (refs.ts too)
    if read is not None and (read.update or read.reset or read.merge) and not read.dry_run:
        why = None if linked else refs.read_tree_rule(args, own_index)
        return g4(sub, args) if why is None else refs.g4_plumbing(sub, args, why)
    if sub == 'config' and _alias_write(args):
        return g4(sub, args)
    return None


def _linked_refusal(call: _Call) -> str | None:
    """G-13, the chat's own worktree: the stash and branch refs are still the whole repo's. stash clear/drop/pop, and
    update-ref of any ref but HEAD, refs/worktree/*, refs/bisect/* (or --stdin), stay refused."""
    sub, args = call.sub, call.args
    if sub == 'stash':
        verb = args[0] if args and not args[0].startswith('-') else 'push'
        return g4(sub, args) if verb in ('clear', 'drop', 'pop') else None
    if sub == 'update-ref':
        refs = [word for word in args if not word.startswith('-')]
        own = bool(refs) and (refs[0] == 'HEAD' or refs[0].startswith(('refs/worktree/', 'refs/bisect/')))
        return None if own and '--stdin' not in args else g4(sub, args)
    return None


# ---- C-PUSH

PUSH_TEXT = ('guard C-PUSH: from Codex, pushing belongs to the session that lands the work. Commit by pathspec and '
             'say it is ready.')
PUSH_SUBS = {'push', 'send-pack', 'http-push'}


def _hidden_text(words: list[str]) -> str:
    return (f"guard G4: `{' '.join(words)[:60]}` names its folder or config through a command substitution, so "
            'what git runs is not readable here (it could discard shared work or push). Name the folder literally: '
            '`git -C <dir> ...`.')


def push_refusal(argv: list[str], windows: bool) -> str | None:
    """Any git push (also via -C, -c, --%, git.exe, Start-Process git); runner programs (`bash -c "git push"`) reach
    here through the guard's segment hook. An inline alias naming push, or `push` as any later word -> too."""
    words = _git_words(argv)
    if words is None:
        return None
    call = _split_git(words, None, None)
    if call.hidden:
        return _hidden_text(words)
    if call.sub in PUSH_SUBS:
        return PUSH_TEXT
    # G-5: `push` as any word after git (submodule foreach, subtree, an alias set up): in doubt, refused. R2-1: a
    # commit's -m/--message value is data, never run. `^` and backticks dropped (cmd, PowerShell escapes); `git stash
    # push` is the one push that is no remote push.
    message = _message_values(call.args) if call.sub == 'commit' else set()
    tail = len(words) - len(call.args)
    pieces = [re.sub(r'[\^`]', '', piece).lower() for at, word in enumerate(words[1:], 1) if at - tail not in message
              for piece in _pieces(word)]
    if call.sub == 'stash' and call.args and call.args[0] == 'push':
        pieces.remove('push')
    if any(piece in PUSH_SUBS for piece in pieces):
        return PUSH_TEXT
    if call.sub == 'submodule' and 'foreach' in call.args and any(re.search(r'[$`%]', word) for word in call.args):
        return PUSH_TEXT  # foreach runs shell text built at run time: what it pushes is not readable
    if any(re.match(r'^alias\.', config, re.IGNORECASE) and 'push' in config.lower() for config in call.configs):
        return PUSH_TEXT
    return None


def _message_values(args: list[str]) -> set[int]:
    """R2-1: indexes in commit's args of each -m/--message value (cluster `-qm`, `-mtext`, `--message=`, a unique
    prefix); other value options' values skipped; stops at `--` (paths after it)."""
    out: set[int] = set()
    at = 0
    while at < len(args):
        word = args[at]
        if word == '--':
            break
        name = word.split('=', 1)[0]
        if len(name) > 3 and '--message'.startswith(name):
            out |= {at} if '=' in word else {at, at + 1}
            at += '=' not in word
        elif word in COMMIT_LONG_VALUES:
            at += 1
        elif re.match(r'^-[^-]', word):
            letter_at = next((index for index, letter in enumerate(word) if index and letter in 'mFCct'), None)
            if letter_at is not None:
                out |= {at} if word[letter_at] == 'm' else set()
                if letter_at == len(word) - 1:
                    out |= {at + 1} if word[letter_at] == 'm' else set()
                    at += 1
        at += 1
    return out


# ---- rules.ts G2-G4, ported

@dataclass
class _Opts:
    flags: set
    paths: list
    dash_dash: bool


def _options(args: list[str], short_values: str, long_values: list[str]) -> _Opts:
    """A subcommand's options and paths: short clusters expanded (`-am` = `-a -m`); short_values and long_values name
    the options whose value is the next word (or, for a short one, the rest of its cluster)."""
    flags: set[str] = set()
    paths: list[str] = []
    at = 0
    while at < len(args):
        word = args[at]
        if word == '--':
            paths.extend(args[at + 1:])
            return _Opts(flags, paths, True)
        if word.startswith('--'):
            name = word.split('=', 1)[0]
            flags.add(name)
            if '=' not in word and name in long_values:
                at += 1
        elif word.startswith('-') and len(word) > 1:
            for index in range(1, len(word)):
                flags.add('-' + word[index])
                if word[index] in short_values:
                    if index == len(word) - 1:
                        at += 1
                    break
        else:
            paths.append(word)
        at += 1
    return _Opts(flags, paths, False)


def _has(opts: _Opts, *names: str) -> bool:
    return any(name in opts.flags for name in names)


SWEEP = {'.', './', '.\\', '*', '**', '**/*', '*.*', ':', ':/', ':/*', ':/.', ':(top)', ':(top).', ':(top)*'}


def _bare(path: str) -> str:
    """A trailing `/*`, `/**` or backslash-star names what is in the folder before it: `./*` is `.` (D-F7)."""
    return re.sub(r'(?:[\\/]\*\*?)+$', '', path) or path


def _climbs(path: str, dir_: str | None) -> bool:
    """A path naming the working folder or a folder above it takes in the whole folder, like `.`."""
    to = resolve_path(dir_, path)
    if to is None or dir_ is None:
        return False
    target = re.sub(r'/$', '', to.lower())
    here = re.sub(r'/$', '', dir_.lower())
    return here == target or here.startswith(target + '/')


def _sweeping(opts: _Opts, dir_: str | None) -> str | None:
    return next((p for p in opts.paths if _bare(p) in SWEEP or _climbs(_bare(p), dir_)), None)


def kind_of(path: str) -> str | None:
    """'file', 'dir', 'other' or None (not there): os.path on the resolved path."""
    try:
        if os.path.isfile(path):
            return 'file'
        if os.path.isdir(path):
            return 'dir'
        return 'other' if os.path.lexists(path) else None
    except (OSError, ValueError):
        return None


def _kind_at(dir_: str | None, path: str) -> str | None:
    to = resolve_path(dir_, path)
    return None if to is None else kind_of(re.sub(r'/$', '', to))


def _rule(sub: str, args: list[str], dir_: str | None, own_index: bool = False) -> str | None:
    if '-h' in args or '--help' in args:
        return None
    if sub == 'add':
        return _add(args, dir_)
    if sub == 'commit':
        return _commit(args, dir_)
    if sub == 'checkout':
        rest = [word for word in args if word not in ('-q', '--quiet', '--progress', '--no-progress')]
        if not rest:
            return None
        return g4('checkout', args) + ('' if '--' in args else refs.SWITCH_ROUTE)  # D2: a switch's route
    if sub == 'read-tree':
        why = refs.read_tree_rule(args, own_index)  # D3
        return None if why is None else refs.g4_plumbing(sub, args, why)
    if sub == 'restore':
        opts = _options(args, 's', ['--source', '--pathspec-from-file'])
        # Unstaging your own files is fine; unstaging the whole tree drops other sessions' staged new files.
        own = _has(opts, '-S', '--staged') and not _has(opts, '-W', '--worktree') and not _sweeping(opts, dir_)
        return None if own else g4('restore', args)
    if sub == 'reset':
        return _reset(args, dir_)
    if sub == 'stash':
        return _stash(args, dir_)
    if sub == 'clean':
        opts = _options(args, 'e', ['--exclude'])
        return g4('clean', args) if _has(opts, '-f', '--force') and not _has(opts, '-n', '--dry-run') else None
    if sub == 'merge':
        return _merge(args)
    if sub == 'switch':
        return g4(sub, args) + refs.SWITCH_ROUTE
    if sub in ('rebase', 'pull'):
        return g4(sub, args)
    if sub == 'rm':
        # D-F7: deletes and stages; recursive or the whole tree takes other sessions' files.
        opts = _options(args, '', ['--pathspec-from-file'])
        if _has(opts, '-n', '--dry-run'):
            return None
        return g4('rm', args) if _has(opts, '-r') or _sweeping(opts, dir_) else None
    if sub == 'checkout-index':
        # D-F7: `-f` overwrites unstaged edits, `-a` writes every file. An export to another folder leaves the tree.
        opts = _options(args, '', [])
        if not _has(opts, '-f', '--force', '-a', '--all'):
            return None
        prefix = next((word[len('--prefix='):] for word in args if word.startswith('--prefix=')), None)
        if prefix and resolve_path(dir_, prefix) is not None and not _climbs(prefix, dir_):
            return None
        return g4('checkout-index', args)
    if sub == 'bisect':
        # D-F7: every step moves HEAD under the other sessions; reading the log does not.
        return None if not args or args[0] in ('log', 'view', 'visualize', 'help', 'terms') else g4('bisect', args)
    return None


def _add(args: list[str], dir_: str | None) -> str | None:
    opts = _options(args, '', ['--chmod', '--pathspec-from-file'])
    if _has(opts, '-n', '--dry-run'):
        return None
    # -A / -u with paths stage only under those paths (M9); with none, the whole tree.
    sweeps = ('-A', '--all', '--no-ignore-removal', '-u', '--update')
    flag = None if opts.paths else next((name for name in sweeps if name in opts.flags), None)
    what = flag or _sweeping(opts, dir_)
    if what is None:
        return None
    return (f"guard G2: `git add {what}` stages every change in the shared working tree, other sessions' work "
            'included. Stage only your own new files, by name (`git add <file>...`), then commit by pathspec '
            '(`git commit -m "..." -- <paths>`).')


COMMIT_LONG_VALUES = [
    '--message', '--file', '--reuse-message', '--reedit-message', '--fixup', '--squash', '--author', '--date',
    '--cleanup', '--trailer', '--template', '--pathspec-from-file',
]


def _commit(args: list[str], dir_: str | None) -> str | None:
    opts = _options(args, 'mFCct', COMMIT_LONG_VALUES)
    if _has(opts, '--dry-run'):
        return None
    # D-F7: matches files in any folder. `[` is a class only when the path is not a file on disk (M4).
    wildcard = next((p for p in opts.paths
                     if re.search(r'[*?]', p) or ('[' in p and _kind_at(dir_, p) != 'file')), None)
    folder = wildcard if wildcard is not None else next((p for p in opts.paths if _kind_at(dir_, p) == 'dir'), None)
    sweep = _sweeping(opts, dir_)
    why = None
    if _has(opts, '-a', '--all'):
        why = 'takes every tracked change in the shared tree (`-a`)'
    elif _has(opts, '--amend'):
        why = "rewrites the last commit, which may be another session's (`--amend`)"
    elif _has(opts, '-i', '--include', '--interactive', '-p', '--patch'):
        why = 'takes the shared index as well as your paths'
    elif sweep:
        why = f'names the whole tree as its pathspec (`{sweep}`)'
    elif not opts.paths and not _has(opts, '--pathspec-from-file'):
        why = "names no paths, so it takes the whole shared index, other sessions' staged files included"
    elif folder is not None:
        is_wildcard = folder == wildcard
        why = (f"names a {'wildcard' if is_wildcard else 'folder'} (`{folder}`), which takes every change "
               f"{'it matches' if is_wildcard else 'under it'}, other sessions' edits included; name your files")
    if why is None:
        return None
    return (f'guard G3: this `git commit` {why}. Commit by pathspec: `git commit -m "..." -- <your paths>` '
            '(or `-F <file> -- <paths>`).')


WORKTREE_REMOVE = ("guard G4: `git {words}` can take another session's files, and delete files outside the tree: git goes "
                   'through a junction or a mount in it. Run `sessions.py worktrees --remove <path>` (the /sessions '
                   "skill's script, where it is installed): it takes the links away first and keeps a tree with uncommitted changes. Refused "
                   'here too: leave the tree and give the user that command.')


def g4(sub: str, args: list[str]) -> str:
    return (f"guard G4: `git {' '.join([sub, *args])[:60]}` can overwrite or discard other sessions' uncommitted "
            'work in the shared tree, or move the branch under them. To commit a file another session is also '
            "editing, follow this project's rule for shared files (the .claude/rules/sessions.md of this repository "
            'or a folder above it). To undo your own edit, read `git diff -- <path>` and reverse only your lines with '
            'the Edit tool. To make a build recompile a file, `touch` it. To unstage your own file, '
            '`git restore --staged <path>`.')


# `--ff-only` of one branch only moves the branch forward; git refuses when a file it would change has uncommitted
# edits, and with `--no-overwrite-ignore` when an ignored file is in the way. Any other flag (strategy, squash,
# autostash, abort) is G4.
KEEPS_FILES = {'--ff-only', '--no-overwrite-ignore'}
MERGE_QUIET = {*KEEPS_FILES, '-q', '--quiet', '-v', '--verbose', '--stat', '-n', '--no-stat', '--progress',
               '--no-progress'}


MERGE_ROUTE = (' A fast-forward merge of one branch is allowed: `git merge --ff-only --no-overwrite-ignore <branch>`; without '
               'the second option git replaces ignored files. Two cases git still does not refuse: a submodule that becomes '
               'a file, and a file staged but never committed in a folder that becomes a file. For those land the branch '
               'with `sessions.py land`.')


def _merge(args: list[str]) -> str | None:
    refs = [word for word in args if not word.startswith('-')]
    flags = [word for word in args if word.startswith('-')]
    if KEEPS_FILES <= {*flags} <= MERGE_QUIET and len(refs) == 1:
        return None
    return g4('merge', args) + MERGE_ROUTE


def _looks_like_ref(word: str) -> bool:
    return bool(re.search(r'[~^@]', word) or re.fullmatch(r'[0-9a-fA-F]{7,40}', word)
                or not re.search(r'[./\\]', word))


def _reset(args: list[str], dir_: str | None) -> str | None:
    """`git reset <word>` moves the branch when the word is a commit, unstages when it is a path; git refuses the
    ambiguous case, so a word on disk is a path (M9)."""
    opts = _options(args, '', ['--pathspec-from-file'])
    if _has(opts, '--hard', '--merge', '--keep', '--soft'):
        return g4('reset', args)
    if _has(opts, '--pathspec-from-file'):
        return None
    if not opts.paths or _sweeping(opts, dir_):
        return g4('reset', args)
    word = opts.paths[0]
    if len(opts.paths) == 1 and not opts.dash_dash and _looks_like_ref(word) and _kind_at(dir_, word) is None:
        return g4('reset', args)
    return None


def _stash(args: list[str], dir_: str | None) -> str | None:
    named = bool(args) and not args[0].startswith('-')
    sub = args[0] if named else 'push'
    if sub in ('list', 'show', 'pop', 'apply', 'branch', 'create', 'store'):
        return None
    if sub == 'push':
        opts = _options(args[1:] if named else args, 'm', ['--message', '--pathspec-from-file'])
        if (opts.paths and not _sweeping(opts, dir_)) or _has(opts, '--pathspec-from-file'):
            return None
    return g4('stash', args)
