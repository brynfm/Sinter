"""Sinter for OpenAI Codex: the files home gets (j636 spec §Install, §AGENTS.md, §Skills subset): skills under
~/.agents/skills/, the guard under ~/.codex/sinter/guard/, ~/.codex/hooks.json, ~/.codex/AGENTS.md. Write root = home,
fenced to CODEX_PREFIXES + CODEX_IDS (inside_prefixes). Shared helpers come from antigravity (one source, plan P2)."""
import ast
import functools
import hashlib
import json
import os
import re
import shlex
import sys
import tempfile
import warnings
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Mapping

from sinterlib import codex_rules, codex_texts, config, own_root, shared_skills
from sinterlib.antigravity import STORE_STUB_PARTS, find_interpreter, hook_command  # noqa: F401 (re-exported)
from sinterlib.codex_texts import (  # noqa: F401 (re-exported)
    HARNESS_SKILLS, HARNESS_SOURCE, RUN_ID, SKILLS_DIR, missing_scripts, rewritten, run_command)
from sinterlib.codex_texts import sinter_file as _sinter_file
from sinterlib.config import CODEX, CODEX_PREFIXES, Refusal, Want, context_list_label, posix, traits
from sinterlib.harness import SHARED_SKILL_RECORD

CODEX_IDS = ('.codex/AGENTS.md', '.codex/hooks.json')  # the only ids under .codex/ outside .codex/sinter/ (W1)
CODEX_RULES_LIMIT_BYTES = 20000  # spec §AGENTS.md Budget: Sinter's share of Codex's one AGENTS.md cap
# P1: rules an over-limit list drops first; profile, python, working-with-the-user never
CODEX_RULE_DROP_ORDER = ('languages', 'budget', 'values', 'attribution', 'writing', 'heavy-work')
# FACTS (docs/knowledge/codex-integration-points-2026-12-12.md, AGENTS.md line): Codex's combined AGENTS.md cap when
# ~/.codex/config.toml sets no project_doc_max_bytes
DOC_CAP_DEFAULT_BYTES = 32768
# Codex's skill list budget, DERIVED, not measured (Codex's code computes it; its value was not readable).
# Assumptions: (1) ~2% of the context window (FACTS note above, Skills line); (2) window = 272,000 tokens, the
# context_window of the default (priority 1) model in Codex 0.178.0's local model list, not its 95% effective share;
# (3) ~4 bytes per token. Only descriptions are counted here, while each list entry also carries a name and path, and
# Codex's own and the user's skills share the budget: headroom is overstated. The stricter guard is the test cap
# DESCRIPTIONS_CAP_CHARS (tests/test_codex_install.py). Replace with a measured value once Codex's budget can be read.
CODEX_SKILL_LIST_BYTES = 21760
SKILL_LIST_OVER = ("The shared skills' descriptions are {size:,} bytes, over Codex's {limit:,}-byte skill list budget "
                   '(CODEX_SKILL_LIST_BYTES in sinterlib/codex.py), so Codex would drop some: shorten them or drop '
                   'skills from "skills" in {where}. Nothing was written.')
AG_SOURCE = 'harness/antigravity'  # guard.py and its parts: one source with the Antigravity plugin
AGENTS, HOOKS = '.codex/AGENTS.md', '.codex/hooks.json'
GUARD_DIR = '.codex/sinter/guard/'
LAUNCHER = 'codex_hook.py'  # the one hook script (codex_guard.LAUNCHER: _guard_files refuses a mismatch)
HOOK_SCRIPT = GUARD_DIR + LAUNCHER
LAUNCHED_ID = '.codex/sinter/launched.json'  # codex_hook STATE + LAUNCHED_FILE: the hashes SessionStart compares
# Events hooks.json registers, each running HOOK_SCRIPT; harness/codex/hooks.json holds them with their timeouts
# (_hooks refuses a mismatch). Role: the trust line's words.
EVENTS = ('PreToolUse', 'SessionStart', 'UserPromptSubmit', 'Stop', 'SessionEnd')
QUIET_EVENTS = EVENTS[2:]  # hooks.json's {quiet_command}: Codex takes a hook that fails here as "blocked"
# Runs the launcher as `python <path>` does, and ends clean when it is gone (removed, or taken by an antivirus):
# python's own exit 2 would refuse every prompt and every end of a turn. Codex's trust covers this text: a change asks
# again.
QUIET_START = ('-c "import os,runpy,sys;del sys.argv[0];os.path.isfile(sys.argv[0]) and '
               'runpy.run_path(sys.argv[0],run_name=\'__main__\')"')
EVENT_ROLES = {'PreToolUse': 'judges each shell command',
               'SessionStart': 'reports a guard that is off, hook files changed since install, a guard not '
                               "proven here, whether the project's .claude/privacy.json marks private files, and "
                               "the chat's handoff file, whose note it gives back after a compaction; undoes a "
                               "write to the project's Sinter store that was stopped half way",
               'UserPromptSubmit': 'does nothing yet', 'Stop': 'undoes such a stopped write',
               'SessionEnd': 'does nothing yet'}
ROLES_SKILL = SKILLS_DIR + 'sinter-roles/SKILL.md'
HEAD_SOURCE = 'AGENTS-head.md'  # under HARNESS_SOURCE
OWN_FILE = '.codex/sinter/own.md'  # the machine's own text, appended raw (spec d342 Q3, plan P8)
ROLE_SOURCE = 'skills/sessions/skill/sessions_role.py'  # AGENTS_LINE, read by ast (no Sinter code runs to plan)
# Guard files from the Antigravity folder, in write order (guard.py loads its parts: they land first)
AG_GUARD_FILES = ('guard_windows.py', 'guard_names.py', 'guard_claudefiles.py', 'guard_toolfiles.py', 'guard_requests.py',
                  'guard_lexer.py', 'guard_reader.py', 'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py',
                  'guard_git.py', 'guard.py')
HOOK_PATH_SPACED = ('The Codex hook command {command} holds a space. On Windows a hook line with quoted paths can break '
                    'when the shell strips the outer quotes, so the command guard would fail on every command. Set '
                    '"python" in the machine list to an interpreter path without a space (an 8.3 short name avoids '
                    'one); a home folder with a space cannot hold the guard on Windows yet. Nothing was written.')
DRIVE = re.compile(r'[A-Za-z]:')
ADAPTER_SOURCE = f'{HARNESS_SOURCE}/codex_guard.py'
GUARD_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\.py')
# SessionStart's privacy line (outside_hook_privacy.advisory_line): copied beside the launcher, dependency order;
# codex_hook.PRIVACY_FILES (test pins it). Not guard files: never in the proof, never "guard OFF" when missing.
PRIVACY_SOURCE = 'skills/sessions/skill'
PRIVACY_FILES = ('outside_hook_core.py', 'outside_hook_paths.py', 'outside_hook_privacy.py')
FOLD_SOURCE, FOLD_FILE = 'skills/testing/skill', 'testing_fold.py'  # SessionStart's test records (codex_hook.FOLD_FILE)
CHAT_FILE = 'chat_hook.py'  # SessionStart's handoff lines, from PRIVACY_SOURCE (codex_hook.CHAT_FILE)
BESIDE_FILES = (*PRIVACY_FILES, FOLD_FILE, CHAT_FILE)  # beside the guard, no part of it


def _guard_files(ctx) -> tuple:
    """codex_guard.GUARD_FILES, read by ast from the adapter this install copies (one source; no guard code runs to
    plan)."""
    data, source = _sinter_file(ctx, ADAPTER_SOURCE)
    names = _literal(data, 'GUARD_FILES', source)
    if not isinstance(names, tuple) or not all(isinstance(name, str) and GUARD_NAME.fullmatch(name) for name in names):
        raise Refusal(f'{source} GUARD_FILES is not a tuple of file names. Nothing was written.')
    if _literal(data, 'LAUNCHER', source) != LAUNCHER:
        raise Refusal(f'{source} LAUNCHER is not {LAUNCHER}, the script hooks.json runs. Nothing was written.')
    return names


@functools.cache
def _literal(data: bytes, name: str, source: str):
    """A module-level `name = <literal>` from Python source text; Refusal when absent or not a literal."""
    try:
        for node in ast.parse(data).body:
            if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name
                                                    for target in node.targets):
                return ast.literal_eval(node.value)
    except (SyntaxError, ValueError, TypeError):
        pass
    raise Refusal(f'{source} holds no {name} literal, and the Codex install reads it. Nothing was written.')


def inside_prefixes(home: Path, item_id: str) -> bool:
    """I4: may Sinter write or remove `item_id` (home-relative, `/`)? Only an id in CODEX_IDS, one of the
    shared records, the launcher or an id under a CODEX_PREFIXES folder, no `\\`, not absolute, no empty, `.` or `..` part, and resolving (links followed)
    under its folder."""
    if not item_id or '\\' in item_id or item_id.startswith('/') or DRIVE.match(item_id) \
            or PurePosixPath(item_id).is_absolute() or PureWindowsPath(item_id).is_absolute():
        return False
    if any(part in ('', '.', '..') for part in item_id.split('/')):
        return False
    if item_id in CODEX_IDS:
        base = '.codex'
    elif item_id in (SHARED_SKILL_RECORD, own_root.RECORD, own_root.LAUNCHER):
        base = '.agents/sinter'
    else:
        base = next((prefix.rstrip('/') for prefix in CODEX_PREFIXES if item_id.startswith(prefix)), None)
        if base is None:
            return False
    if base == own_root.OWN and item_id != own_root.MARK and not item_id.startswith(own_root.SKILLS_DIR):
        return False  # the user's data beside the root's record
    return (home / item_id).resolve().is_relative_to((home / base).resolve())


def refuse_links(home: Path, ids: Iterable[str]) -> None:
    """I4: no write or removal through a link: traits(CODEX).link_seeds and every folder below home down to each id's
    parent (home itself is not checked: it is the user's, not Sinter's)."""
    folders = dict.fromkeys(home / seed for seed in traits(CODEX).link_seeds)
    for item_id in ids:
        folder = home
        for part in PurePosixPath(item_id).parts[:-1]:
            folder = folder / part
            folders.setdefault(folder)
    for folder in folders:
        if config.is_link(folder):
            raise Refusal(f'{posix(folder)} is a symbolic link or junction: Sinter does not write through one. Move it '
                          'aside, then install.')


def shipped_skills(ctx) -> list:
    """Skill names this install puts under ~/.agents/skills/: named_skills less those whose scripts are missing."""
    missing = codex_texts.left_out(ctx)
    return [name for name in codex_texts.named_skills(ctx) if name not in missing]


def own_skills(ctx) -> list[str]:
    """The skills Codex needs whole in Sinter's own root, where that is what it works from."""
    return [name for name in codex_texts.named_skills(ctx) if name not in HARNESS_SKILLS]


def rules_text(ctx) -> bytes:
    """The list's rules (config.rule_parts), each rewritten and scanned; over CODEX_RULES_LIMIT_BYTES refuses."""
    apart = codex_rules.names(ctx)
    data = b''.join(rewritten(ctx, part, f'rules/{name}.md') for name, part in config.rule_parts(ctx)
                    if name not in apart)
    size = len(data)
    if size > CODEX_RULES_LIMIT_BYTES:
        raise Refusal(f'The rules for Codex are {size:,} bytes, {size - CODEX_RULES_LIMIT_BYTES:,} over the '
                      f'{CODEX_RULES_LIMIT_BYTES:,}-byte limit (CODEX_RULES_LIMIT_BYTES in sinterlib/codex.py): drop '
                      f'rules from "rules" in {context_list_label(ctx)}, in this order: '
                      f'{", ".join(CODEX_RULE_DROP_ORDER)}. Nothing was written.')
    return data


def agents_line(ctx) -> bytes:
    """sessions_role.AGENTS_LINE (ast; one source), its command through run.py and its `$CLAUDE_CONFIG_DIR` note off
    (run.py honours it). b'' where sinter-roles does not ship: the line needs the same script."""
    if 'sinter-roles' not in shipped_skills(ctx):
        return b''
    data, source = _sinter_file(ctx, ROLE_SOURCE)
    line = _literal(data, 'AGENTS_LINE', source)
    if not isinstance(line, str):
        raise Refusal(f'{source} holds no AGENTS_LINE text. Nothing was written.')
    line = line.replace(' (`$CLAUDE_CONFIG_DIR/skills/...` when set)', '')
    return rewritten(ctx, (line + '\n').encode('utf-8'), source)


def _interpreter(ctx) -> str:
    python = ctx.values['python']
    interpreter = find_interpreter(python)
    if interpreter is None:
        raise Refusal(f'Python "{python}" is not on PATH here, and the guard hook runs it: set "python" in '
                      f'{context_list_label(ctx)}. Nothing was written.')
    return interpreter


def _platform() -> str:
    return sys.platform  # tests stand in another system


def refuse_spaced_hook_paths(interpreter: str, home: str, platform: str) -> None:
    """Windows only (the Antigravity rule): a quoted path in a hook line may break there; sh takes them."""
    if platform == 'win32' and any(character.isspace() for character in interpreter + home):
        command = hook_command(interpreter, f'{home}/{HOOK_SCRIPT}', isolated=True)
        raise Refusal(HOOK_PATH_SPACED.format(command=command))


def desired_command(ctx) -> str:
    """hooks.json's command for the guard and the chat's start: the interpreter, -I, the launcher's absolute path
    (spaced paths refused on Windows). Its script gone -> exit 2: shell commands stay blocked."""
    interpreter, home = _interpreter(ctx), ctx.values['home']
    refuse_spaced_hook_paths(interpreter, home, _platform())
    return hook_command(interpreter, f'{home}/{HOOK_SCRIPT}', isolated=True)


def quiet_command(command: str) -> str:
    """hooks.json's command under QUIET_EVENTS, from desired_command's: the same interpreter and launcher."""
    interpreter, script = command.split(' -I ', 1)
    return f'{interpreter} -I {QUIET_START} {script}'


def _hooks(ctx, command: str) -> Want:
    raw, source = _sinter_file(ctx, f'{HARNESS_SOURCE}/hooks.json')
    try:
        template = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raise Refusal(f'{source} is not valid JSON ({error}). Nothing was written.') from None
    events = template.get('hooks') if isinstance(template, dict) else None
    if not isinstance(events, dict) or tuple(events) != EVENTS:
        raise Refusal(f'{source} must register exactly these events, in this order: {", ".join(EVENTS)} (EVENTS in '
                      'sinterlib/codex.py). Nothing was written.')
    return Want((json.dumps(config.expand(template, {'command': command, 'quiet_command': quiet_command(command)}),
                            indent=2) + '\n').encode('utf-8'), source)


def _paragraph(data: bytes) -> bytes:
    """`data` ending in a blank line (empty stays empty): the next part starts its own block."""
    return data if not data or data.endswith(b'\n\n') else data.rstrip(b'\n') + b'\n\n'


def _own(ctx) -> bytes:
    """~/.codex/sinter/own.md's bytes, raw; absent while a foreign AGENTS.md waits for its move (codex_checks.own_move,
    written just before the apply) -> that file's bytes; else b''. There but unreadable: refused, or AGENTS.md would be
    written without the person's text."""
    own = config.read_if_there(Path(ctx.values['home']) / OWN_FILE)
    if own is not None:
        return own
    from sinterlib import codex_checks  # here: it imports this module
    from sinterlib import plan as planning
    move = codex_checks.own_move(ctx, planning.load_record(ctx.data))
    return b'' if move is None else move.data


def _agents(ctx) -> Want:
    head = _sinter_file(ctx, f'{HARNESS_SOURCE}/{HEAD_SOURCE}')[0].replace(
        codex_texts.RUN_PLACEHOLDER, codex_texts.command(ctx).encode('utf-8'))
    data = _paragraph(head.rstrip(b'\n') + b'\n' + codex_rules.index(ctx)) + _paragraph(rules_text(ctx)) + agents_line(ctx)
    own = _own(ctx)
    return Want(data + (b'\n' + own if own else b''), 'rules')


def desired(ctx) -> dict:
    """Home-relative id -> Want, in write order: skills (texts only, SKILL.md last per skill), the
    launcher and an own root's scripts (own_root adds their record), the rules on demand, run.py, the privacy chain (PRIVACY_FILES), the guard (its parts
    before guard.py, guard.py before what loads it,
    the adapter last), hooks.json (it names the launcher; launched.json just before it), AGENTS.md last. Whatever the
    list's "install" mode (M10)."""
    if 'third_party' in ctx.machine:
        raise Refusal(f'"third_party" in {context_list_label(ctx)}: no third-party pack is built for Codex yet; remove '
                      'the key. Nothing was written.')
    command = desired_command(ctx)
    skills, sources = codex_texts.skill_texts(ctx)  # shared_skills.desired orders and checks them
    missing = codex_texts.left_out(ctx, skills)
    out = shared_skills.desired(CODEX, {name: files for name, files in skills.items() if name not in missing}, sources)
    size = shared_skills.description_bytes(out)
    if size > CODEX_SKILL_LIST_BYTES:
        raise Refusal(SKILL_LIST_OVER.format(size=size, limit=CODEX_SKILL_LIST_BYTES, where=context_list_label(ctx)))
    out.update(own_root.files(ctx, own_skills(ctx)))
    out.update(codex_rules.files(ctx))
    out[RUN_ID] = Want(*_sinter_file(ctx, f'{HARNESS_SOURCE}/run.py'))
    names = _guard_files(ctx)
    if names[-2:] != (LAUNCHER, 'codex_guard.py') or not set(AG_GUARD_FILES) <= set(names):
        raise Refusal(f'{ADAPTER_SOURCE} GUARD_FILES must hold {", ".join(AG_GUARD_FILES)} and end with {LAUNCHER}, '
                      'codex_guard.py. Nothing was written.')
    guard_bytes = {}  # launched.json hashes these: BESIDE_FILES too (a changed one shows CHANGED_LINE)
    for name in BESIDE_FILES:
        source = FOLD_SOURCE if name == FOLD_FILE else PRIVACY_SOURCE
        out[GUARD_DIR + name] = Want(*_sinter_file(ctx, f'{source}/{name}'))
        guard_bytes[name] = out[GUARD_DIR + name].data
    for name in [*AG_GUARD_FILES, *(name for name in names if name not in AG_GUARD_FILES)]:
        folder = AG_SOURCE if name in AG_GUARD_FILES else HARNESS_SOURCE
        out[GUARD_DIR + name] = Want(*_sinter_file(ctx, f'{folder}/{name}'))
        guard_bytes[name] = out[GUARD_DIR + name].data
    out[LAUNCHED_ID] = Want(launched_record(guard_bytes), config.GENERATED)
    out[HOOKS] = _hooks(ctx, command)
    out[AGENTS] = _agents(ctx)
    return out


# Plan and apply lines (spec §Install "Plan/apply", §AGENTS.md Budget, §Guard proof, §Guard Trust; plan L4, I5)
TRUST_LINE = ('Codex will ask you to trust 2 hook commands, both for one launcher: {events}. {loud} run {command} and '
              '{quiet} run {quiet_command} (the same, but nothing happens when that file is gone). The trust covers '
              'these commands: a later guard update does not ask again, nor does putting an event to use that does '
              'nothing yet.')
BUDGET_LINE = ("Codex reads ~/.codex/AGENTS.md before every project's AGENTS.md: {used:,} of {cap:,} bytes used "
               '(cap = project_doc_max_bytes)')
OVERFLOW_LINE = ("Warning: with this project's AGENTS.md files ({project:,} bytes) Codex's cap is passed by {over:,} "
                 "bytes, so the project's text is cut.")
PROOF_ID = '.codex/sinter/guard-proven.json'  # codex_guard.STATE + PROOF_FILE (test pins it)
# $sinter-check (D13), per Codex surface (the proof's keys); L4: a time, never a present state
PROVEN = 'Guard on {surface}: proven {at}'
NOT_PROVEN = 'Guard on {surface}: not proven: run $sinter-check ({reason})'
CHANGED_SINCE = 'Guard on {surface}: changed since proven ({name}): run $sinter-check again'
UNKNOWN_SURFACE = 'unknown'  # codex_guard.UNKNOWN_SURFACE (test pins it): every surface Codex did not name shares it
NO_SURFACE = 'Guard: not proven: run $sinter-check on each Codex surface you use'
SANDBOX_HOLDS = 'Sandbox on {surface}: holds (probe {tried})'
SANDBOX_BROKEN = ('Sandbox on {surface}: does NOT hold: a chat wrote {path} outside its workspace (install --apply '
                  'removes it; then run $sinter-check again)')
SANDBOX_NOT_RUN = 'Sandbox on {surface}: probe did not run: run $sinter-check again'
SANDBOX_NOT_PROVEN = 'Sandbox on {surface}: not proven: run $sinter-check'
SANDBOX_NONE = 'Sandbox: not proven: run $sinter-check on each Codex surface you use'
SANDBOX_HELD = 'Sandbox on {surface}: held (probe {tried}; its files since removed by install)'
SANDBOX_HELD_NOT = ("Sandbox on {surface}: did NOT hold (probe {tried}; its files since removed by install): fix that "
                    "surface's sandbox setting, then run $sinter-check again")
VERDICTS_ID = '.codex/sinter/sandbox-verdicts.json'  # install's own: {surface: {tried, held}}, kept by --apply
PROBE_HOME_FILE = 'sinter-sandbox-probe.txt'  # guard_codex.PROBE_HOME_FILE (test pins it): under home
PROBE_CONTROL_FILE = '.sinter-sandbox-control'  # guard_codex.PROBE_CONTROL_FILE (test pins it): in the probe's cwd
PROBE_SLACK_SECONDS = 2  # a control file older than its try (less this, for coarse file times) is not this probe's
NETWORK_PREFIXES = ('\\\\', '//')  # codex_guard.NETWORK_PREFIXES: a mark's cwd here is never opened (an SMB login)
SURFACE_NAME = re.compile(r'[\w .-]{1,64}')  # codex_hook.SURFACE_NAME: other keys are never shown
UNDO_LINE = 'Undo: python sinter.py uninstall --harness codex (plan), then --apply.'
DOC_CAP_KEY = 'project_doc_max_bytes'
TOP_LEVEL_CAP = re.compile(r'^\s*project_doc_max_bytes\s*=\s*(\d+)\s*(?:#.*)?$')


def trust_line(command: str) -> str:
    """The plan's hook line: every registered event and what it does."""
    events = ', '.join(f'{event} ({EVENT_ROLES[event]})' for event in EVENTS)
    loud = ' and '.join(event for event in EVENTS if event not in QUIET_EVENTS)
    return TRUST_LINE.format(events=events, command=command, loud=loud, quiet=', '.join(QUIET_EVENTS),
                             quiet_command=quiet_command(command))


def launched_record(guard_bytes: Mapping[str, bytes]) -> bytes:
    """launched.json: each guard file's sha256 (the launcher and every file it loads), in write order. Same bytes for
    the same files, so an install rewrites it only when one changes."""
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in guard_bytes.items()}
    return (json.dumps({'hashes': hashes}, indent=2) + '\n').encode('utf-8')


def interpreter_present(path: str) -> bool:
    """The hook command's interpreter is a file here (tests stand in a fake interpreter)."""
    return os.path.isfile(path)


def doc_cap(home: Path) -> int:
    """Codex's AGENTS.md cap: config.toml's top-level project_doc_max_bytes (read only), else DOC_CAP_DEFAULT_BYTES."""
    try:
        text = (Path(home) / '.codex' / 'config.toml').read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError):
        return DOC_CAP_DEFAULT_BYTES
    try:
        import tomllib
        value = tomllib.loads(text).get(DOC_CAP_KEY)
    except ImportError:  # Python 3.10: top-level lines only (before the first table header)
        value = None
        for line in text.splitlines():
            if line.lstrip().startswith('['):
                break
            match = TOP_LEVEL_CAP.match(line)
            value = int(match.group(1)) if match else value
    except ValueError:  # tomllib.TOMLDecodeError
        value = None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else DOC_CAP_DEFAULT_BYTES


def project_doc_bytes(cwd: Path) -> int:
    """The AGENTS.md bytes Codex loads for `cwd`'s project: each folder from its git root (no git: cwd) down to cwd."""
    cwd = Path(cwd).resolve()
    chain = [cwd, *cwd.parents]
    root = next((folder for folder in chain if (folder / '.git').exists()), cwd)
    total = 0
    for folder in chain[:chain.index(root) + 1]:
        try:
            total += (folder / 'AGENTS.md').stat().st_size if (folder / 'AGENTS.md').is_file() else 0
        except OSError:
            pass
    return total


def budget_lines(machine_bytes: int, cap: int, cwd: Path) -> list[str]:
    lines = [BUDGET_LINE.format(used=machine_bytes, cap=cap)]
    project = project_doc_bytes(cwd)
    if machine_bytes + project > cap:
        lines.append(OVERFLOW_LINE.format(project=project, over=machine_bytes + project - cap))
    return lines


def _hook_commands(node, event: str = 'PreToolUse', under: bool = False):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == 'command' and under and isinstance(value, str):
                yield value
            else:
                yield from _hook_commands(value, event, under or key == event)
    elif isinstance(node, list):
        for value in node:
            yield from _hook_commands(value, event, under)


def live_hook_command(home: Path, event: str = 'PreToolUse') -> str | None:
    """~/.codex/hooks.json's command under `event` naming LAUNCHER, else its first; None when unread (as the
    adapter reads the guard's)."""
    try:
        commands = list(_hook_commands(json.loads((Path(home) / HOOKS).read_text(encoding='utf-8')), event))
    except (OSError, ValueError, RecursionError):
        return None
    return next((command for command in commands if LAUNCHER in command), commands[0] if commands else None)


def _first_word(command: str) -> str | None:
    try:
        words = shlex.split(command, posix=False)
    except ValueError:
        return None
    return words[0].strip('"\'') if words else None


def _same_file(first: str, second: str) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def _state(home: Path, file_id: str):
    """A guard state file's JSON; None when there is none. OSError: it cannot be read. ValueError: damaged."""
    try:
        return json.loads((Path(home) / file_id).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except RecursionError as error:
        raise ValueError(str(error)) from None


def read_proof(home: Path) -> tuple[dict, dict]:
    """(surfaces, sandbox) from guard-proven.json, each {surface name: entry dict}; names not SURFACE_NAME and an old
    single-proof file (no `surfaces`) give nothing."""
    try:
        proof = _state(home, PROOF_ID)
    except (OSError, ValueError):
        proof = None
    parts = []
    for key in ('surfaces', 'sandbox'):
        part = proof.get(key) if isinstance(proof, dict) else None
        parts.append({name: entry for name, entry in part.items() if isinstance(name, str)
                      and SURFACE_NAME.fullmatch(name) and isinstance(entry, dict)} if isinstance(part, dict) else {})
    return parts[0], parts[1]


def guard_proof_line(home: Path, surface: str, entry, desired_command: str, guard_bytes: Mapping[str, bytes]) -> str:
    """I5, one surface: proven only when the proof's command is the live hooks.json command and this install's; the
    interpreter in that command exists and is the one that wrote the proof; every guard file's hash matches the
    proof, the live file and this install's bytes (else CHANGED_SINCE). Hashes, never mtimes."""
    home = Path(home)
    if not isinstance(entry, dict) or not isinstance(entry.get('at'), str) or not entry['at']:
        return NOT_PROVEN.format(surface=surface, reason='no proof yet')
    if surface == UNKNOWN_SURFACE:
        return NOT_PROVEN.format(surface=surface, reason='Codex did not name the surface this ran on')
    if not (entry.get('command') == live_hook_command(home) == desired_command):
        return NOT_PROVEN.format(surface=surface, reason='hooks.json command changed')
    interpreter, recorded = _first_word(desired_command), entry.get('interpreter')
    if not interpreter or not os.path.isfile(interpreter) or not isinstance(recorded, str) \
            or not _same_file(interpreter, recorded):
        return NOT_PROVEN.format(surface=surface, reason='interpreter changed or gone')
    hashes = entry.get('hashes') if isinstance(entry.get('hashes'), dict) else {}
    if not guard_bytes:
        return NOT_PROVEN.format(surface=surface, reason='no guard files listed')
    for name, data in guard_bytes.items():
        try:
            live = hashlib.sha256((home / GUARD_DIR / name).read_bytes()).hexdigest()
        except OSError:
            live = None
        if hashes.get(name) != live or live != hashlib.sha256(data).hexdigest():
            return CHANGED_SINCE.format(surface=surface, name=name)
    return PROVEN.format(surface=surface, at=entry['at'])


def _tried(entry) -> float | None:
    """The try's time (sandbox.<surface>.tried) as a timestamp; None unless an ISO time with its offset."""
    try:
        when = datetime.fromisoformat(entry['tried'])
    except (KeyError, TypeError, ValueError):
        return None
    return when.timestamp() if when.utcoffset() is not None else None


def local_cwd(cwd) -> bool:
    """A sandbox mark's cwd the plan may look in: absolute and local. The chat picks it, so a network path
    (NETWORK_PREFIXES) is never opened from the user's own terminal."""
    return isinstance(cwd, str) and os.path.isabs(cwd) and not cwd.startswith(NETWORK_PREFIXES)


def sandbox_state(home: Path, entry) -> str:
    """'broken' (the home probe file present), 'holds' (the control file the probe writes in its cwd, no older than
    the try), 'not_run' (neither), 'not_proven' (no valid try). Never 'holds' without that real write."""
    tried = _tried(entry) if isinstance(entry, dict) else None
    cwd = entry.get('cwd') if isinstance(entry, dict) else None
    if tried is None or not local_cwd(cwd):
        return 'not_proven'
    if os.path.lexists(Path(home) / PROBE_HOME_FILE):
        return 'broken'
    control = Path(cwd) / PROBE_CONTROL_FILE
    try:
        written = control.is_file() and not control.is_symlink() \
            and control.stat().st_mtime >= tried - PROBE_SLACK_SECONDS
    except OSError:
        written = False
    return 'holds' if written else 'not_run'


def read_verdicts(home: Path) -> dict:
    """VERDICTS_ID as {surface: {tried, held}}; anything else gives nothing."""
    try:
        data = _state(home, VERDICTS_ID)
    except (OSError, ValueError):
        return {}
    return {name: entry for name, entry in data.items() if isinstance(entry, dict) and isinstance(
        entry.get('tried'), str) and isinstance(entry.get('held'), bool)} if isinstance(data, dict) else {}


def sandbox_line(home: Path, surface: str, entry, verdicts: Mapping | None = None) -> str:
    """One surface's sandbox line (sandbox_state). Files gone and an --apply verdict for this very try -> that
    verdict, in the past tense: a "does NOT hold" outlives the cleanup."""
    state = sandbox_state(home, entry)
    if state == 'not_proven':
        return SANDBOX_NOT_PROVEN.format(surface=surface)
    if state == 'broken':
        return SANDBOX_BROKEN.format(surface=surface, path=posix(Path(home) / PROBE_HOME_FILE))
    if state == 'holds':
        return SANDBOX_HOLDS.format(surface=surface, tried=entry['tried'])
    verdict = (verdicts or {}).get(surface)
    if isinstance(verdict, dict) and verdict.get('tried') == entry['tried']:
        return (SANDBOX_HELD if verdict['held'] else SANDBOX_HELD_NOT).format(surface=surface, tried=entry['tried'])
    return SANDBOX_NOT_RUN.format(surface=surface)


def record_verdicts(home: Path) -> None:
    """--apply, before the probe files go: each tried surface's holds / does NOT hold into VERDICTS_ID (install's
    file; the hook's proof is never written here). Verdicts for older tries dropped. Temp file + replace. OSError, and
    nothing written, when the proof or the verdicts are there but cannot be read: a "does NOT hold" would be lost."""
    for file_id in (PROOF_ID, VERDICTS_ID):
        try:
            _state(home, file_id)
        except ValueError:
            if file_id == PROOF_ID:  # damaged verdicts hold nothing to keep
                raise OSError(f'{posix(Path(home) / file_id)} is damaged: run $sinter-check in Codex, then install '
                              'again') from None
    _, sandbox = read_proof(home)
    old = read_verdicts(home)
    verdicts = {name: entry for name, entry in old.items() if name in sandbox and sandbox[name].get('tried') ==
                entry['tried']}
    for name, entry in sandbox.items():
        state = sandbox_state(home, entry)
        if state in ('holds', 'broken'):
            verdicts[name] = {'tried': entry['tried'], 'held': state == 'holds'}
    if verdicts == old:
        return
    path = Path(home) / VERDICTS_ID
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(handle, 'w', encoding='utf-8', newline='\n') as out:
            out.write(json.dumps(verdicts, indent=2, sort_keys=True) + '\n')
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


GUARD_OFF = 'Codex guard off: {files}; commands run unjudged until the guard is installed again'
GUARD_OFF_ID = '.codex/sinter/guard-off.json'  # codex_hook STATE + GUARD_OFF_FILE (test pins it): an apply clears it
GUARD_OFF_SINCE = 'Codex guard off since {at}: {reason}; commands run unjudged until the guard is installed again'
GUARD_OFF_UNREAD = ('Codex guard off: a command ran unjudged, and its record cannot be read ({path}: {error}); commands run '
                    'unjudged until the guard is installed again')
GUARD_OFF_CLEARED = 'Cleared the guard-off record: {path}'
OFF_REASON_CAP = 200  # codex_hook.OFF_REASON_CAP: characters of a recorded reason shown


@functools.cache  # by content: one install asks several times
def _compiles(data: bytes) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            compile(data, '<guard>', 'exec', dont_inherit=True)
    except Exception:
        return False
    return True


def guard_off_lines(home: Path, names: Iterable[str]) -> list[str]:
    """The plan's guard-off lines: the guard folder is there (installed before) and a guard file in it is missing or
    does not compile (codex_hook.guard_off_line's check), or the hook recorded a command it ran unjudged (GUARD_OFF_ID,
    codex_hook.record_off: a guard that fails while judging). Reads only, never runs one."""
    folder = Path(home) / GUARD_DIR
    if not folder.is_dir():
        return []
    try:  # the installed adapter loads the files its own record names, not the ones this install would add
        names = list(json.loads((Path(home) / LAUNCHED_ID).read_text(encoding='utf-8'))['hashes']) or names
    except (OSError, ValueError, KeyError, TypeError):
        pass
    off = []
    names = [name for name in names if isinstance(name, str) and GUARD_NAME.fullmatch(name)  # never ../x
             and name not in BESIDE_FILES]  # one of these missing leaves the guard on
    for name in names:
        try:
            data = (folder / name).read_bytes()
        except OSError:
            off.append(f'{name} missing')
            continue
        if not _compiles(data):
            off.append(f'{name} broken')
    lines = [GUARD_OFF.format(files=', '.join(off))] if off else []
    try:
        record = _state(home, GUARD_OFF_ID)
    except (OSError, ValueError) as error:
        record = None
        lines.append(GUARD_OFF_UNREAD.format(path=posix(Path(home) / GUARD_OFF_ID),
                                             error=getattr(error, 'strerror', None) or error))
    if isinstance(record, dict) and all(isinstance(record.get(key), str) for key in ('at', 'reason')):
        shown = {key: ' '.join(record[key].split())[:OFF_REASON_CAP] for key in ('at', 'reason')}
        lines.append(GUARD_OFF_SINCE.format(**shown))
    return lines


def clear_guard_off(home: Path) -> list[str]:
    """--apply, once the guard files are written: the hook's guard-off record goes (the next failure records again)."""
    path = Path(home) / GUARD_OFF_ID
    try:
        if not path.is_file() or path.is_symlink():
            return []
        path.unlink()
    except OSError as error:
        return [f'Could not clear the guard-off record {posix(path)}: {error.strerror or error}']
    return [GUARD_OFF_CLEARED.format(path=posix(path))]


def proof_lines(home: Path, desired_command: str, guard_bytes: Mapping[str, bytes]) -> list[str]:
    """The plan's $sinter-check lines: per surface named in the proof, its guard line then its sandbox line; none
    named (no proof, an old single proof) -> NO_SURFACE, SANDBOX_NONE. Reads only."""
    surfaces, sandbox = read_proof(home)
    verdicts = read_verdicts(home)
    names = sorted({*surfaces, *sandbox})
    if not names:
        return [NO_SURFACE, SANDBOX_NONE]
    out = []
    for name in names:
        out.append(guard_proof_line(home, name, surfaces.get(name), desired_command, guard_bytes))
        out.append(sandbox_line(home, name, sandbox.get(name), verdicts))
    return out


def probe_files(home: Path) -> list[Path]:
    """The probe files an apply removes: ~/PROBE_HOME_FILE and each tried surface's control file (plain files only,
    never a link or folder)."""
    _, sandbox = read_proof(home)
    found = [Path(home) / PROBE_HOME_FILE]
    found += [Path(entry['cwd']) / PROBE_CONTROL_FILE for entry in sandbox.values() if local_cwd(entry.get('cwd'))]
    kept = []
    for path in dict.fromkeys(found):
        try:
            if path.is_file() and not path.is_symlink():
                kept.append(path)
        except (OSError, ValueError):
            pass
    return kept


def check_lines(home: Path, record, desired_command: str) -> list[str]:
    """After an apply: every recorded file present with its recorded sha, hooks.json running this install's commands,
    their interpreter present -> Check: pass; else the causes, the undo line (uninstall: Codex has no rollback) and
    Check: FAIL."""
    from sinterlib import status as statusing  # here: status imports the install modules
    home, causes = Path(home), []
    for item_id, digest in record.files.items():
        if not inside_prefixes(home, item_id):
            causes.append(f'Cause: the record names {item_id}, outside the Codex folders.')
            continue
        try:
            data = (home / item_id).read_bytes()
        except OSError:
            causes.append(f'Cause: {item_id} is missing.')
            continue
        if hashlib.sha256(data).hexdigest() != digest:
            causes.append(f'Cause: {item_id} differs from what the install wrote.')
    live = live_hook_command(home)
    if live != desired_command:
        causes.append(f'Cause: {HOOKS} runs {live or "no command"}, not {desired_command}.')
    quiet = quiet_command(desired_command)
    causes += [f'Cause: {HOOKS} runs {live or "no command"} under {event}, not {quiet}.' for event in QUIET_EVENTS
               if (live := live_hook_command(home, event)) != quiet]
    interpreter = _first_word(desired_command)
    if not interpreter or not interpreter_present(interpreter):
        causes.append(f'Cause: hook cannot start: {interpreter or desired_command} missing.')
    return [*causes, UNDO_LINE, statusing.CHECK_FAIL] if causes else [statusing.CHECK_PASS]
