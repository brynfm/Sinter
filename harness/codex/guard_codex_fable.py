"""Codex guard profile, part 4: G8, headless claude with no explicit non-Fable model. Stdlib only, Python 3.10+.
Loaded by path after guard_codex_forms, before guard_codex (which takes it from sys.modules); missing -> the adapter
refuses every command. Port of the Claude Code guard's G8 (mods/guard/hooks/rules.ts): same cases, same text.

- Why: headless claude bills usage credits without asking when it runs Fable, and with no --model it runs the default
  model, which can be Fable. A tool call has no terminal: every run of claude's main command here is headless.
- Model variables: `export`/`declare`/`typeset`/`set` and PowerShell `$env:X = v` earlier on the line last for the
  rest of it; a prefix (`X=v claude`, `env X=v claude`) reaches its own command and, on an earlier shell runner, what
  that runner starts (`X=v bash -c "claude ..."`; a sibling runner over-refuses: safe side).
- is_fable: own copy (the hook side cannot import sessions_fable); a test keeps it equal to sessions_fable.is_fable.
"""
import re
import sys

guard = sys.modules['guard']
refs = sys.modules['guard_git_refs']
dialect = sys.modules['guard_windows']
forms = sys.modules['guard_codex_forms']

# Variables that choose a model: the main one, subagents', what an alias resolves to. Any case: Windows env names.
_MODEL_ENV = re.compile(r'^(?:ANTHROPIC_MODEL|CLAUDE_CODE_SUBAGENT_MODEL|ANTHROPIC_DEFAULT_[A-Z]+_MODEL)$', re.I)
# `claude --help` Commands, aliases included: these call no model of the session's choosing.
_SUBCOMMANDS = frozenset({
    'agents', 'attach', 'auth', 'auto-mode', 'doctor', 'gateway', 'import', 'install', 'logs', 'mcp', 'plugin',
    'plugins', 'purge', 'respawn', 'rm', 'setup-token', 'stop', 'kill', 'ultrareview', 'update', 'upgrade'})
# Aliases and ids provably not Fable; any other alias (`default`, `best`, unknown) can resolve to Fable.
_NOT_FABLE_ALIAS = re.compile(r'^(?:opus|sonnet|haiku|opusplan)(?:\[[^\]]*\])?$')
_NOT_FABLE_ID = re.compile(r'claude-(?:opus|sonnet|haiku)')
_PERSISTING = {'export', 'declare', 'typeset', 'set'}
_RUNNERS = guard.SHELL_RUNNERS | forms.UNREAD_RUNNERS | {'cmd', 'wsl', 'xargs', 'eval', 'source', '.', 'start-process',
                                                       'start', 'saps'}
_PS_ENV = re.compile(r'^\$env:([A-Za-z_]\w*)=(.*)$', re.I | re.S)
_ATTACHED = re.compile(r'^--(model|fallback-model)=(.*)$', re.S)
G8_TEXT = ('guard G8: headless claude bills usage credits without asking when it runs Fable (a tool call has no '
           'terminal, so any claude run here is headless; the default model can be Fable). Pass an explicit non-Fable '
           'model: --model opus. Here: {why}.')


def is_fable(model):
    """One rule in all the Fable predicates: trimmed, lowercase, a trailing `[...]` dropped; then `fable`,
    `fable-...`, or holding `claude-fable`."""
    if not isinstance(model, str):
        return False
    name = model.strip().lower()
    if name.endswith(']'):  # by index: a pattern reads a long run of `[` once per `[`
        at = name.find('[', name.rfind(']', 0, -1) + 1)
        name = name if at < 0 else name[:at]
    return name == 'fable' or name.startswith('fable-') or 'claude-fable' in name


def _proven_not_fable(model):
    name = model.strip().lower()
    return not is_fable(name) and bool(_NOT_FABLE_ALIAS.match(name) or _NOT_FABLE_ID.search(name))


def _put(env, words):
    for word in words:
        name, equals, value = word.partition('=')
        if equals and name and _MODEL_ENV.match(name):
            env[name.upper()] = value.strip('\'"')


def _line_env(before):
    """The model variables the line's earlier commands set: persisting forms, and prefixes (safe side). A fresh dict."""
    return dict(refs.folded(before, 'model env', {}, _env_after))


def _env_after(env, argv):
    if not argv:
        return env
    words = []
    ps = _PS_ENV.match(''.join(argv))  # `$env:X = 'v'` reads as one word or as `$env:X`, `=`, `v`
    if ps:
        words = [f'{ps.group(1)}={ps.group(2)}']
    elif forms.stem(argv[0]) in _PERSISTING:
        words = argv[1:]
    elif _runs_children(argv):
        words = [word for word in argv if dialect.ASSIGNMENT.match(word)]
    after = dict(env)
    _put(after, words)
    return after


def _runs_children(argv):
    """A shell runner, wrappers followed: its prefix assignments reach what it starts."""
    words = argv
    while words:
        program = next((word for word in words if not dialect.ASSIGNMENT.match(word)), None)
        if program is None:
            return False
        if forms.stem(program) in _RUNNERS:
            return True
        words = forms.wrapped(words)
    return False


def _claude_at(argv):
    """Where claude runs in one command (wrappers followed, `command -v` a lookup); None."""
    words = argv
    while words:
        at = next((at for at, word in enumerate(words) if not dialect.ASSIGNMENT.match(word)), None)
        if at is None:
            return None
        program = words[at]
        if isinstance(program, dialect.StringWord):
            return None  # a quoted string PowerShell prints
        if forms.stem(program) == 'claude':  # claude, claude.exe/.cmd/.ps1/.bat, any folder
            return len(argv) - len(words) + at
        if forms.stem(program) == 'command' and any(word in ('-v', '-V') for word in words[at + 1:]):
            return None
        words = forms.wrapped(words)
    return None


def _why(args, env):
    if args and args[0] in _SUBCOMMANDS:
        return None
    models, fallbacks = [], []
    at = 0
    while at < len(args):
        word = args[at]
        if word == '--':
            break
        if word in ('-h', '--help', '-v', '--version'):
            return None
        attached = _ATTACHED.match(word)
        flag, value = (attached.group(1), attached.group(2)) if attached else (None, '')
        if not attached and word in ('--model', '--fallback-model'):
            at += 1
            flag, value = word[2:], args[at] if at < len(args) else ''
        if flag == 'model' and value.strip():
            models.append(value)
        elif flag == 'fallback-model':
            fallbacks += value.split(',')  # a comma list, tried in order
        at += 1
    fable_model = next((model for model in models if is_fable(model)), None)
    fable_fallback = next((model for model in fallbacks if is_fable(model)), None)
    env_fable = next(((name, value) for name, value in env.items() if is_fable(value)), None)
    unreadable = next((model for model in models if re.search(r'[$`]', model)), None)
    unproven = next((model for model in models if not _proven_not_fable(model)), None)
    if fable_model is not None:
        return f'--model {fable_model} is Fable'
    if fable_fallback is not None:
        return f'--fallback-model {fable_fallback} is Fable'
    if not models:
        if env_fable:
            return f'{env_fable[0]}={env_fable[1]} in the env is Fable; pass --model'
        return 'a model set in the env is not checked here; pass --model' if env else 'no --model'
    if unreadable is not None:
        return f'--model {unreadable} is not readable before it runs; pass a literal model'
    if unproven is not None:
        return (f'--model {unproven} can resolve to Fable (default and best name the default model); name opus, '
                'sonnet or haiku')
    return f'{env_fable[0]}={env_fable[1]} in the env is Fable' if env_fable else None


def fable_refusal(argv, windows, cwd=None, home=None, before=(), anchor=None):
    """G8 on one command (a context segment rule: `before` = the line's earlier argvs, for model variables)."""
    at = _claude_at(argv)
    if at is None:
        return None
    env = _line_env(before)
    _put(env, [word for word in argv[:at] if dialect.ASSIGNMENT.match(word)])
    why = _why(argv[at + 1:], env)
    return G8_TEXT.format(why=why) if why else None
