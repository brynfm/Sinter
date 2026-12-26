"""Sinter as a Google Antigravity plugin: the files ~/.gemini/config/plugins/sinter gets (spec D2, D3; j215 D1: the board
hook and the one command prefix)."""
import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from sinterlib import apply as applying
from sinterlib import config, old_install, on_demand, process
from sinterlib import plan as planning
from sinterlib.config import Refusal, Want, context_list_label, posix

VALIDATE_TIMEOUT_S = 30
PLUGIN_DESCRIPTION = "Sinter's skills, rules and command guard for Antigravity."
HARNESS_SOURCE = 'harness/antigravity'
GUARD, HOOKS, RULES, PLUGIN = 'scripts/guard.py', 'hooks.json', 'rules/AGENTS.md', 'plugin.json'
GUARD_WINDOWS = 'scripts/guard_windows.py'  # guard.py imports it: written before guard.py (final review F1)
# G10, Codex's plain-read test, the lexer, the POSIX parse (j524), the git half (G2-G4): guard.py loads each by
# path and denies every call without one: written before it, removed after
GUARD_PARTS = ('guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py', 'guard_lexer.py',
               'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py')
BOARD_HOOK, PREFIX_FILE = 'scripts/ag_hook.py', 'scripts/ag-command.json'  # the hook reads only this copy, beside it
BOARD_CORE = 'scripts/outside_hook_core.py'  # ag_hook imports it from beside itself (j361): written before the hook
BOARD_PATHS = 'scripts/outside_hook_paths.py'  # its look at links; it imports the core
BOARD_BUDGET = 'scripts/pi_budget_start.py'  # j550 T11: the start line's spawn and parse, shared with the Pi hook
# Plugin path -> repo source of the board hook's files, in write order (the core before the hook that imports it)
BOARD_FILES = ((BOARD_CORE, 'skills/sessions/skill/outside_hook_core.py'),
               (BOARD_PATHS, 'skills/sessions/skill/outside_hook_paths.py'),
               (BOARD_BUDGET, 'skills/sessions/skill/pi/pi_budget_start.py'),
               (BOARD_HOOK, f'{HARNESS_SOURCE}/ag_hook.py'))
INBOX_SKILL = 'skills/sinter-inbox/SKILL.md'  # same path under HARNESS_SOURCE and in the plugin
SESSIONS_SCRIPT = 'skills/sessions/sessions.py'  # under the Claude config: every board command runs it
SESSIONS_SKILL_FILE = 'skills/sessions/SKILL.md'  # Claude: the prefix copy lands before it (it goes live last)
PREFIX_PLACEHOLDER = b'{sessions_command}'  # the inbox skill's command lines, expanded after _rewritten (spec D1, m10)
TOOL_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
# m4, review M3: the prefix is pasted unquoted into PowerShell lines (a quoted program is a parse error there) and cmd
# lines; each path keeps to characters both take as they are
PATH_CHARACTER = re.compile(r'[\w.:/~-]')
PREFIX_UNSAFE = ('The Antigravity command prefix {prefix} holds {character}: Antigravity runs board commands as '
                 'PowerShell lines with the prefix unquoted, so each of its two paths may hold only letters, digits, '
                 '_ . / : - and ~ past its first character. Set "python" in the machine list to an interpreter path made '
                 'of those (an 8.3 short name avoids a space), and keep the Claude config path to them too. Until then no '
                 'part of this plugin installs, its command guard included. Nothing was written.')
HOOK_PATH_SPACED = ('The Antigravity hook command {command} holds a space. On Windows Antigravity runs hooks through '
                    '`cmd /c`, which strips the outer quotes of a line holding more than two, so the command guard and '
                    'the board hook would fail on every command. Set "python" in the machine list to an interpreter path '
                    'without a space (an 8.3 short name avoids one); a home folder with a space cannot hold the plugin on '
                    'Windows yet. Until then no part of this plugin installs, its command guard included. Nothing was '
                    'written.')
CLAUDE_COPY_DUE = ('{state} ({path}): run the Claude install after this one (sinter.py install {machine}--harness claude '
                   '--apply), which copies it there.')
CLAUDE_COPY_MISSING = 'The Claude tree has no copy of this command prefix yet'
# B7-R2: a Claude install ran from a list without the sessions skill: "run the Claude install" would copy nothing
CLAUDE_COPY_NO_SKILL = ("The Claude tree has no sessions skill ({path}): Antigravity's board commands run its sessions.py, "
                        'and the Claude install copies this command prefix only beside it. Add sessions to the skills of '
                        'the Claude machine list, then run the Claude install (sinter.py install {machine}--harness claude '
                        '--apply).')
PLUGIN_HOOK_DUE = ("The Antigravity plugin's board hook ({path}) differs from this Sinter's: run the Antigravity "
                   'install too (sinter.py install {machine}--harness antigravity --apply), or its chats lose '
                   'the board, their notices and the protected-path guard at the next sessions database change.')
APPROVAL_LINES = ('Antigravity command prefix: {prefix}', 'Antigravity File access read path: {read}')  # spec Approvals
# j391: rule blocks naming these go from an Antigravity-only install's rules (no Claude install: neither exists)
CLAUDE_TOOL_WORDS = ('sessions.py', '~/.claude/settings.json')
SKILL_DIR_VARIABLE = b'${CLAUDE_SKILL_DIR}'  # j391: Claude substitutes it; Antigravity does not
GEMINI_HOME_SHORTHAND = b'~/.gemini/'  # j391: skill text gets the absolute home: `~` never expands inside quotes
INBOX_DUE = ("The Antigravity plugin has no sinter-inbox skill ({path}): it ships only beside a Claude install with the "
             'sessions skill. Run the Antigravity install too (sinter.py install {machine}--harness antigravity --apply), '
             'so its chats get the board commands.')
CLAUDE_COPY_DIFFERS = "The Claude tree's copy of this command prefix differs"
SINTER_SKILL_TEXT = re.compile(r'skills/[^/]+/skill/.+\.md')  # Sinter's own skill text: rewritten; packs' copies are not
COMMIT = re.compile(r'[0-9a-f]{7,64}')
STORE_STUB_PARTS = ('appdata', 'local', 'microsoft', 'windowsapps')  # %LOCALAPPDATA%\Microsoft\WindowsApps: python.exe
# there is an alias that opens the Store; a real Store install lives in C:\Program Files\WindowsApps and passes


def find_interpreter(command: str, which=shutil.which) -> str | None:
    """The machine's Python as an absolute path, for the hook's command line; None when not on PATH (a hit in the
    starting folder does not count: it would run on every run_command). The Store stub refuses; a venv's is taken."""
    found = process.which_outside_start(command, which=which)
    if not found:
        return None
    path = posix(Path(found).absolute())
    if _holds_run(path.casefold().split('/'), STORE_STUB_PARTS):
        raise Refusal(f'Python "{command}" here is the Microsoft Store alias ({path}), and the guard hook needs a real '
                      'interpreter: set "python" in the machine list to the full path of the real interpreter (not the '
                      'WindowsApps alias), or install Python from python.org. Nothing was written.')
    return path


def _holds_run(parts: list, run: tuple) -> bool:
    return any(tuple(parts[at:at + len(run)]) == run for at in range(len(parts)))


def hook_command(interpreter: str, guard: str, isolated: bool = False) -> str:
    """The hook's command line: each path quoted only when it holds whitespace (a bare `cmd /c` strips the outer
    pair of a line with more than two quotes, so the common case carries none). isolated: `-I` after the interpreter
    (j431: no script folder, cwd, PYTHON* env or user site on sys.path, so a planted json.py beside a hook never
    loads); only for scripts that find their siblings themselves (guard.py by path, ag_hook.py appends its folder)."""
    quoted = [f'"{path}"' if any(char.isspace() for char in path) else path for path in (interpreter, guard)]
    return ' '.join([quoted[0], '-I', quoted[1]] if isolated else quoted)


def short_commit(version: str) -> str:
    """sinter_version's first word: a commit -> its first 7 characters; anything else (`no git`) -> 'unknown'."""
    words = version.split()
    return words[0][:7] if words and COMMIT.fullmatch(words[0]) else 'unknown'


def plugin_version(version: str) -> str:
    """Semver pre-release carrying the commit, `g` first (git describe style): a numeric id with a leading zero is
    not semver."""
    commit = short_commit(version)
    return '0.0.0-unknown' if commit == 'unknown' else f'0.0.0-g{commit}'


_SHARED_TEXT = ('ANTIGRAVITY_REWRITES', 'CLAUDE_PATH_LEFTOVER', 'RULES_LIMIT_BYTES', 'leftover_lines',
                'rewrite_for_antigravity', 'text_blocks')  # in the sessions skill's sessions_ag_text: one source with its bridge


def _shared_text():
    """sessions_ag_text from this checkout's sessions skill. Loaded on first use: the notice hook's installed copy of
    sinterlib has no skills folder beside it and never needs these."""
    folder = str(Path(__file__).resolve().parents[1] / 'skills' / 'sessions' / 'skill')
    if folder not in sys.path:
        sys.path.append(folder)  # last: nothing already importable is shadowed
    import sessions_ag_text
    return sessions_ag_text


def __getattr__(name: str):
    """_SHARED_TEXT as antigravity.<name>: the same objects sessions_ag_text holds."""
    if name in _SHARED_TEXT:
        return getattr(_shared_text(), name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')


def _shared(name: str):
    """A shared name as callers see it: a value set on this module (a test's stand-in) first."""
    return globals()[name] if name in globals() else getattr(_shared_text(), name)


def _rewritten(data: bytes, source: str) -> bytes:
    """Rewrite, then refuse on any Claude path left (`source`: Sinter-relative, named in the refusal)."""
    data = _shared('rewrite_for_antigravity')(data)
    for line, text in _shared('leftover_lines')(data):
        raise Refusal(f'{source} line {line} still points at a Claude path ({text}): add its form to '
                      'sessions_ag_text.ANTIGRAVITY_REWRITES. Nothing was written.')
    return data


def _harness_file(ctx, name: str) -> tuple[bytes, str]:
    return _sinter_file(ctx, f'{HARNESS_SOURCE}/{name}')


def _sinter_file(ctx, source: str) -> tuple[bytes, str]:
    try:
        return (ctx.sinter / source).read_bytes(), source
    except OSError:
        raise Refusal(f'{source} is missing in {posix(ctx.sinter)}: the Antigravity install needs it. Nothing was '
                      'written.') from None


def _fitted(ctx, data: bytes) -> bytes:
    """Rewritten rule text without what this machine lacks, the home folder absolute."""
    if not claude_installed(ctx):
        data = _without_claude_tools(data)
    return _gemini_home_absolute(ctx, data)  # review M4: PowerShell 5.1 hands python a bare `~` as it is


def _rules(ctx) -> bytes:
    data = _fitted(ctx, b''.join(_rewritten(part, f'rules/{name}.md') for name, part in config.rule_parts(ctx)))
    size, limit = len(data), _shared('RULES_LIMIT_BYTES')
    if size > limit:
        from sinterlib import tool_list  # here: it imports codex, which imports this module
        fitting = tool_list.default_name(config.ANTIGRAVITY) or f'{config.ANTIGRAVITY}-linux'
        raise Refusal(f'The rules for Antigravity are {size:,} bytes, {size - limit:,} over the '
                      f'{limit:,}-byte limit (Antigravity cuts an always-on file at 24,000): install from the list made '
                      f'for it (--machine {fitting}, which leaves out the '
                      f'Claude-only rules), or drop rules from "rules" in {context_list_label(ctx)}. Nothing was '
                      f'written.')
    return data


def _gemini_home_absolute(ctx, data: bytes) -> bytes:
    """`~/.gemini/` as the absolute home (j391): `~` never expands inside quotes, nor on PowerShell 5.1."""
    return data.replace(GEMINI_HOME_SHORTHAND, f"{ctx.values['home']}/.gemini/".encode('utf-8'))


def _without_claude_tools(data: bytes) -> bytes:
    """Each block (the bridge's splitter: a bullet with its wraps, a paragraph) naming a CLAUDE_TOOL_WORDS word off,
    then each heading left with nothing under it before the next heading."""
    lines = data.decode('utf-8').split('\n')
    blocks = _shared('text_blocks')(list(enumerate(lines, start=1)))
    kept = [block for block in blocks
            if not any(word in ' '.join(' '.join(line for _, line in block).split()) for word in CLAUDE_TOOL_WORDS)]
    out: list[str] = []
    for index, block in enumerate(kept):
        if block[0][1].lstrip().startswith('#'):
            following = next((other for other in kept[index + 1:] if any(line.strip() for _, line in other)), None)
            if following is None or following[0][1].lstrip().startswith('#'):
                continue
        out += [line for _, line in block]
    text = '\n'.join(out)
    while '\n\n\n' in text:
        text = text.replace('\n\n\n', '\n\n')
    return text.lstrip('\n').encode('utf-8')


def _interpreter(ctx) -> str:
    python = ctx.values['python']
    interpreter = find_interpreter(python)
    if interpreter is None:
        raise Refusal(f'Python "{python}" is not on PATH here, and the guard hook runs it: set "python" in '
                      f'{context_list_label(ctx)}. Nothing was written.')
    return interpreter


def unsafe_character(path: str) -> str | None:
    """The first character of `path` that a PowerShell or cmd line breaks on with the path pasted unquoted; a leading
    `~` too (home shorthand: a native program never sees it expanded). None when the path is clean."""
    if path.startswith('~'):
        return '~'
    return next((character for character in path if not PATH_CHARACTER.fullmatch(character)), None)


def _shown(character: str) -> str:
    return 'a space' if character == ' ' else f'`{character}`' if character.isprintable() else repr(character)


def _prefix(ctx, interpreter: str) -> str:
    script = f"{ctx.values['claude_config']}/{SESSIONS_SCRIPT}"
    prefix = f'{interpreter} {script}'  # = hook_command's line: a clean path is never quoted
    if not claude_installed(ctx):  # j391: no board commands run it here; a spaced home or Python installs
        return prefix
    for path in (interpreter, script):
        character = unsafe_character(path)
        if character is not None:
            raise Refusal(PREFIX_UNSAFE.format(prefix=prefix, character=_shown(character)))
    return prefix


def _platform() -> str:
    return sys.platform  # tests stand in another system


def refuse_spaced_hook_paths(interpreter: str, plugin: str, platform: str) -> None:
    """j391 review I1: Windows only, whatever claude_installed says: hook_command quotes a spaced path and `cmd /c`
    breaks such lines. macOS and Linux run them through sh: spaced paths install."""
    if platform != 'win32':
        return
    if any(character.isspace() for character in interpreter + plugin):
        raise Refusal(HOOK_PATH_SPACED.format(command=hook_command(interpreter, f'{plugin}/{GUARD}', isolated=True)))


def sessions_command(ctx) -> str:
    """The one command prefix (spec D1): this machine's interpreter, then the Claude tree's sessions.py, never `~`. The
    inbox skill, both ag-command.json copies and the hook's lines carry it; beside a Claude install, a path a pasted
    line breaks on refuses."""
    return _prefix(ctx, _interpreter(ctx))


def prefix_json(prefix: str) -> bytes:
    """ag-command.json: {"prefix": <prefix>} and a newline; the Claude install copies these bytes as they are."""
    return (json.dumps({'prefix': prefix}) + '\n').encode('utf-8')


def claude_prefix_copy(ctx) -> Want | None:
    """Claude: the plugin's scripts/ag-command.json, to sit beside sessions.py (spec D1 m3). j215 T7 pick: the Claude
    install writes and records it, so its uninstall removes it (uninstall is Claude-only) and the plugin install writes
    only its plugin (claude_copy_lines says when this copy is due). Only a prefix the plugin side would make: two clean
    paths, the second this tree's sessions.py; else None, and a recorded copy goes."""
    try:
        data = (config.plugin_folder(ctx) / PREFIX_FILE).read_bytes()
        loaded = json.loads(data.decode('utf-8'))
    except (OSError, ValueError):
        return None
    prefix = loaded.get('prefix') if isinstance(loaded, dict) else None
    paths = prefix.split(' ') if isinstance(prefix, str) else []
    if len(paths) != 2 or paths[1] != f"{ctx.values['claude']}/{SESSIONS_SCRIPT}" or not paths[0] or \
            any(unsafe_character(path) for path in paths):
        return None
    return Want(data, config.GENERATED)


def with_claude_prefix_copy(ctx, wants: dict) -> dict:
    """Claude: `wants` with the prefix copy just before the sessions skill's SKILL.md (it goes live last); as given
    without the sessions skill or a copy to make."""
    copy = claude_prefix_copy(ctx) if SESSIONS_SKILL_FILE in wants else None
    if copy is None:
        return wants
    out = {}
    for rel, want in wants.items():
        if rel == SESSIONS_SKILL_FILE:
            out[config.AG_PREFIX_COPY] = copy
        out[rel] = want
    return out


def _machine_flag(data: Path) -> str:
    """`--machine <list> ` for the record under `data`; `--machine NAME ` when it names none; '' for a local list
    (B7-R2: a recorded local list needs no flag, as sinter.py's own `Write it:` line)."""
    try:
        name = planning.load_record(data).machine or 'NAME'
    except (Refusal, OSError, TypeError, ValueError):  # a damaged record: the line still prints
        name = 'NAME'
    return '' if name == config.LOCAL else f'--machine {name} '


def claude_installed(ctx) -> bool:
    """j391: a Claude install here (its record). The board's command lines and the inbox skill run its sessions.py:
    an Antigravity-only machine gets neither, so no line sends an agent to a Claude install that is not there."""
    claude_config = Path(ctx.values['claude_config'])  # review M5: an unmigrated old-layout record counts too
    return planning.record_path(claude_config).exists() or old_install.old_record_file(claude_config) is not None


def claude_copy_lines(ctx, items: list) -> list[str]:
    """The plugin install's plan and apply output (review I1): one line while the Claude tree's ag-command.json is
    missing or differs from this plugin's; read only. The Claude install makes it (claude_prefix_copy); until then
    sandboxed `ag` verbs print no prefix, or an old one. None without a Claude install (j391)."""
    if not claude_installed(ctx):
        return []
    planned = next((item.new for item in items if item.id == PREFIX_FILE), None)
    claude_config = Path(ctx.values['claude_config'])
    path = claude_config / config.AG_PREFIX_COPY
    try:
        live = path.read_bytes()
    except OSError:
        live = None
    if planned is None or live == planned:
        return []
    machine, skill = _machine_flag(claude_config), claude_config / SESSIONS_SKILL_FILE
    if planning.record_path(claude_config).exists() and not skill.is_file():
        return [CLAUDE_COPY_NO_SKILL.format(path=posix(skill), machine=machine)]
    return [CLAUDE_COPY_DUE.format(state=CLAUDE_COPY_MISSING if live is None else CLAUDE_COPY_DIFFERS,
                                   path=posix(path), machine=machine)]


def plugin_hook_lines(ctx, items: list = ()) -> list[str]:
    """The Claude install's plan and apply output (final review I1): one line while an installed Antigravity plugin's
    board hook or its core is missing or differs from this Sinter's: the installed copy pins the sessions database
    schema, so after a schema change it falls silent. j391: one line while this install brings the sessions skill and
    the plugin has no inbox skill (it was installed before any Claude install). Read only; no Antigravity record ->
    none."""
    data = Path(ctx.values['home']) / '.gemini'
    if not planning.record_path(data).exists():
        return []
    lines = []
    inbox = config.plugin_folder(ctx) / INBOX_SKILL
    if any(item.id == SESSIONS_SKILL_FILE and item.new is not None for item in items) and not inbox.is_file():
        lines.append(INBOX_DUE.format(path=posix(inbox), machine=_machine_flag(data)))
    for rel, source in BOARD_FILES:  # j361: the core beside the hook counts as the hook (one line, first stale file)
        path = config.plugin_folder(ctx) / rel
        try:
            repo = (ctx.sinter / source).read_bytes()
        except OSError:  # a Sinter without the file: nothing to compare
            continue
        try:
            live = path.read_bytes()
        except OSError:
            live = None
        if live != repo:
            return lines + [PLUGIN_HOOK_DUE.format(path=posix(path), machine=_machine_flag(data))]
    return lines


def approval_lines(ctx, items: list) -> list[str]:
    """The plugin install's plan and apply output (final review N3): the command prefix and the read path the user's
    Antigravity approvals name (spec Approvals; plan B Landing compares them). None without a planned prefix or a Claude
    install (j391: the prefix runs its sessions.py)."""
    if not claude_installed(ctx):
        return []
    planned = next((item.new for item in items if item.id == PREFIX_FILE), None)
    try:
        prefix = json.loads(planned.decode('utf-8'))['prefix']
    except (AttributeError, KeyError, TypeError, ValueError):
        return []
    script = prefix.split(' ')[-1]
    return [APPROVAL_LINES[0].format(prefix=prefix), APPROVAL_LINES[1].format(read=script.rsplit('/', 1)[0])]


def board_matcher(tools) -> str:
    """sinter-board's PreToolUse matcher: exactly the hook's WRITE_TOOLS (D7)."""
    return '^(' + '|'.join(re.escape(tool) for tool in tools) + ')$'


def _write_tools(data: bytes, source: str) -> tuple:
    """WRITE_TOOLS as the shipped hook names them: read from its text, never imported (no Sinter code runs to plan)."""
    try:
        value = next((ast.literal_eval(node.value) for node in ast.parse(data).body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == 'WRITE_TOOLS' for target in node.targets)),
                     None)
    except (SyntaxError, ValueError, TypeError):
        value = None
    if not isinstance(value, tuple) or not value or not all(isinstance(tool, str) and TOOL_NAME.fullmatch(tool)
                                                            for tool in value):
        raise Refusal(f'{source} names no WRITE_TOOLS tuple of tool names, and the board hook matcher is built from '
                      'it. Nothing was written.')
    return value


def _hooks(ctx, interpreter: str, write_tools: tuple) -> Want:
    raw, source = _harness_file(ctx, HOOKS)
    try:
        template = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raise Refusal(f'{source} is not valid JSON ({error}). Nothing was written.') from None
    # Scripts by absolute path: a workspace cwd must never run a repo's own scripts/guard.py (plan deviation).
    plugin = ctx.values['claude']  # the plugin folder (config.harness_dirs)
    hooks = config.expand(template, {'command': hook_command(interpreter, f'{plugin}/{GUARD}', isolated=True),
                                     'board_command': hook_command(interpreter, f'{plugin}/{BOARD_HOOK}', isolated=True),
                                     'board_matcher': board_matcher(write_tools)})
    return Want((json.dumps(hooks, indent=2) + '\n').encode('utf-8'), source)


def _inbox_skill(ctx, prefix: str) -> Want:
    """Rewritten and scanned as Sinter's skill text, then {sessions_command} expanded: the scan passes the absolute Claude
    path (m10), and the rewrite never touches it."""
    raw, source = _harness_file(ctx, INBOX_SKILL)
    return Want(_rewritten(raw, source).replace(PREFIX_PLACEHOLDER, prefix.encode('utf-8')), source)


def _plugin_json(ctx) -> bytes:
    manifest = {'name': 'sinter', 'displayName': 'Sinter', 'description': PLUGIN_DESCRIPTION,
                'version': plugin_version(applying.installed_version(ctx))}
    return (json.dumps(manifest, indent=2) + '\n').encode('utf-8')


def desired(ctx) -> dict:
    """Plugin path -> Want, in write order: skills (SKILL.md last per skill), the inbox skill, guard (guard_windows.py
    and GUARD_PARTS first: guard.py imports them, F1, j436; a removal goes by sorted path, guard.py first), board hook
    (its core first) and its prefix (before hooks.json names them), hooks.json, the rules' full texts, rules, plugin.json last (the
    plugin is complete before its manifest changes). The Claude tree's ag-command.json is the Claude install's
    (claude_prefix_copy)."""
    out = {}
    for rel, want in config.skills_wanted(ctx).items():
        if SINTER_SKILL_TEXT.fullmatch(want.source):
            folder = f"{ctx.values['claude']}/skills/{rel.split('/')[1]}".encode('utf-8')  # absolute: `~` in quotes stays
            data = _rewritten(want.data, want.source).replace(SKILL_DIR_VARIABLE, folder)
            want = Want(_gemini_home_absolute(ctx, data), want.source)  # scripts keep theirs
        out[rel] = want
    interpreter = _interpreter(ctx)
    refuse_spaced_hook_paths(interpreter, ctx.values['claude'], _platform())
    prefix = _prefix(ctx, interpreter)
    if claude_installed(ctx):  # j58 T9: whatever the list; not a rule. j391: its commands run the Claude sessions.py
        out[INBOX_SKILL] = _inbox_skill(ctx, prefix)
    out[GUARD_WINDOWS] = Want(*_harness_file(ctx, 'guard_windows.py'))
    for part in GUARD_PARTS:
        out[f'scripts/{part}'] = Want(*_harness_file(ctx, part))
    out[GUARD] = Want(*_harness_file(ctx, 'guard.py'))
    for rel, source in BOARD_FILES:
        out[rel] = Want(*_sinter_file(ctx, source))
    board = out[BOARD_HOOK]
    out[PREFIX_FILE] = Want(prefix_json(prefix), config.GENERATED)
    out[HOOKS] = _hooks(ctx, interpreter, _write_tools(board.data, board.source))
    for rel, want in on_demand.files(ctx).items():
        out[rel] = Want(_fitted(ctx, _rewritten(want.data, want.source)), want.source)
    out[RULES] = Want(_rules(ctx), 'rules')
    out[PLUGIN] = Want(_plugin_json(ctx), 'plugin.json')
    return out


def validate(root: Path, which=shutil.which, run=process.run_bounded) -> list[str]:
    """`agy plugin validate --strict <root>` when agy is on PATH (not the starting folder): its result as lines,
    read-only; never refuses, never raises. run_bounded: the timeout holds on Windows (tree kill, no pipe wait)."""
    agy = process.which_outside_start('agy', which=which)
    if agy is None:
        return ['agy is not on PATH: plugin validate skipped.']
    try:
        done = run([agy, 'plugin', 'validate', '--strict', str(root)], timeout=VALIDATE_TIMEOUT_S)
    except (subprocess.SubprocessError, OSError, ValueError):
        done = None
    if done is None:
        return [f'agy plugin validate did not finish within {VALIDATE_TIMEOUT_S} s, or did not start.']
    lines = [f'agy plugin validate --strict: exit {done.code}']
    for text in (done.out, done.err):
        lines += [f'  {line.rstrip()}' for line in text.splitlines() if line.strip()]
    return lines
