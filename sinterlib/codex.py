"""Sinter for OpenAI Codex: the files home gets (j636 spec §Install, §AGENTS.md, §Skills subset): skills under
~/.agents/skills/, the guard under ~/.codex/sinter/guard/, ~/.codex/hooks.json, ~/.codex/AGENTS.md. Write root = home,
fenced to CODEX_PREFIXES + CODEX_IDS (inside_prefixes). Shared helpers come from antigravity (one source, plan P2)."""
import ast
import hashlib
import json
import os
import re
import shlex
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable, Mapping

from sinterlib import config
from sinterlib.antigravity import (  # noqa: F401 (P2: one source; claude_installed, STORE_STUB_PARTS re-exported)
    STORE_STUB_PARTS, SINTER_SKILL_TEXT, SKILL_DIR_VARIABLE, claude_installed, find_interpreter, hook_command)
from sinterlib.config import CODEX, CODEX_PREFIXES, Refusal, Want, context_list_label, posix, traits

CODEX_IDS = ('.codex/AGENTS.md', '.codex/hooks.json')  # the only ids under .codex/ outside .codex/sinter/ (W1)
CODEX_RULES_LIMIT_BYTES = 20000  # spec §AGENTS.md Budget: Sinter's share of Codex's one AGENTS.md cap
# P1: rules an over-limit list drops first; profile, python, working-with-the-user never
CODEX_RULE_DROP_ORDER = ('languages', 'budget', 'values', 'attribution', 'writing', 'heavy-work')
# FACTS (docs/knowledge/codex-integration-points-2026-12-12.md, AGENTS.md line): Codex's combined AGENTS.md cap when
# ~/.codex/config.toml sets no project_doc_max_bytes
DOC_CAP_DEFAULT_BYTES = 32768
HARNESS_SOURCE = 'harness/codex'
AG_SOURCE = 'harness/antigravity'  # guard.py and its parts: one source with the Antigravity plugin
AGENTS, HOOKS = '.codex/AGENTS.md', '.codex/hooks.json'
GUARD_DIR = '.codex/sinter/guard/'
ADAPTER = GUARD_DIR + 'codex_guard.py'
SKILLS_DIR = '.agents/skills/'
ROLES_SKILL = SKILLS_DIR + 'sinter-roles/SKILL.md'
ROLES_SOURCE = 'skills/sinter-roles/SKILL.md'  # under HARNESS_SOURCE
HEAD_SOURCE = 'AGENTS-head.md'  # under HARNESS_SOURCE
OWN_FILE = '.codex/sinter/own.md'  # the machine's own text, appended raw (spec d342 Q3, plan P8)
ROLE_SOURCE = 'skills/sessions/skill/sessions_role.py'  # AGENTS_LINE, read by ast (no Sinter code runs to plan)
SESSIONS_SCRIPT = 'skills/sessions/sessions.py'  # under the Claude config: Codex runs that copy
PREFIX_PLACEHOLDER = b'{sessions_command}'
SESSIONS_COMMAND_UNSAFE = ('The sessions command for Codex ({command}) holds {character}: a Codex chat pastes it into '
                           'shell lines, so each of its two paths may hold only letters, digits, spaces and _ . / : - '
                           'past its first character. Set "python" in the machine list to such a path, and keep the '
                           'Claude config path to them too. Nothing was written.')
# Guard files from the Antigravity folder, in write order (guard.py loads its parts: they land first)
AG_GUARD_FILES = ('guard_windows.py', 'guard_claudefiles.py', 'guard_requests.py', 'guard_lexer.py', 'guard_reader.py',
                  'guard_shell.py', 'guard_git_tree.py', 'guard_git_refs.py', 'guard_git.py', 'guard.py')
LEFT_OUT_LINE = ("Left out for Codex: the testing skill and rule. Their run record lives outside the project, where "
                 "Codex's sandbox cannot write; the session landing the work runs the tests.")
HOOK_PATH_SPACED = ('The Codex hook command {command} holds a space. On Windows a hook line with quoted paths can break '
                    'when the shell strips the outer quotes, so the command guard would fail on every command. Set '
                    '"python" in the machine list to an interpreter path without a space (an 8.3 short name avoids '
                    'one); a home folder with a space cannot hold the guard on Windows yet. Nothing was written.')
DRIVE = re.compile(r'[A-Za-z]:')
ADAPTER_SOURCE = f'{HARNESS_SOURCE}/codex_guard.py'
GUARD_NAME = re.compile(r'[A-Za-z_][A-Za-z0-9_]*\.py')


def _guard_files(ctx) -> tuple:
    """codex_guard.GUARD_FILES, read by ast from the adapter this install copies (one source; no guard code runs to
    plan)."""
    data, source = _sinter_file(ctx, ADAPTER_SOURCE)
    names = _literal(data, 'GUARD_FILES', source)
    if not isinstance(names, tuple) or not all(isinstance(name, str) and GUARD_NAME.fullmatch(name) for name in names):
        raise Refusal(f'{source} GUARD_FILES is not a tuple of file names. Nothing was written.')
    return names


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
    """I4: may Sinter write or remove `item_id` (home-relative, `/`)? Only an id in CODEX_IDS or under a CODEX_PREFIXES
    folder, no `\\`, not absolute, no empty, `.` or `..` part, and resolving (links followed) under its folder."""
    if not item_id or '\\' in item_id or item_id.startswith('/') or DRIVE.match(item_id) \
            or PurePosixPath(item_id).is_absolute() or PureWindowsPath(item_id).is_absolute():
        return False
    if any(part in ('', '.', '..') for part in item_id.split('/')):
        return False
    if item_id in CODEX_IDS:
        base = '.codex'
    else:
        base = next((prefix.rstrip('/') for prefix in CODEX_PREFIXES if item_id.startswith(prefix)), None)
        if base is None:
            return False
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


def _codex_text():
    """sessions_codex_text from this checkout's sessions skill, loaded by path as antigravity loads sessions_ag_text."""
    folder = str(Path(__file__).resolve().parents[1] / 'skills' / 'sessions' / 'skill')
    if folder not in sys.path:
        sys.path.append(folder)  # last: nothing already importable is shadowed
    import sessions_codex_text
    return sessions_codex_text


def shipped_skills(ctx) -> list:
    """Skill names this install puts under ~/.agents/skills/: the list's, then sinter-roles."""
    return [*ctx.machine.get('skills', []), 'sinter-roles']


def _rewritten(ctx, data: bytes, source: str) -> bytes:
    """Codex rewrite, then refuse on any Claude path left (`source` named in the refusal)."""
    from sinterlib import antigravity  # its leftover scan: one source with the Antigravity install
    text = _codex_text()
    data = text.rewrite_for_codex(data, text.codex_rewrites(ctx.values['home'], ctx.values['claude_config'],
                                                            shipped_skills(ctx)))
    for line, found in antigravity.leftover_lines(data):
        raise Refusal(f'{source} line {line} still points at a Claude path ({found}): add its form to '
                      'sessions_codex_text.codex_rewrites. Nothing was written.')
    return data


def _sinter_file(ctx, source: str) -> tuple[bytes, str]:
    try:
        return (ctx.sinter / source).read_bytes(), source
    except OSError:
        raise Refusal(f'{source} is missing in {posix(ctx.sinter)}: the Codex install needs it. Nothing was '
                      'written.') from None


def rules_text(ctx) -> bytes:
    """The list's rules (config.rule_parts), each rewritten and scanned; over CODEX_RULES_LIMIT_BYTES refuses."""
    data = b''.join(_rewritten(ctx, part, f'rules/{name}.md') for name, part in config.rule_parts(ctx))
    size = len(data)
    if size > CODEX_RULES_LIMIT_BYTES:
        raise Refusal(f'The rules for Codex are {size:,} bytes, {size - CODEX_RULES_LIMIT_BYTES:,} over the '
                      f'{CODEX_RULES_LIMIT_BYTES:,}-byte limit (CODEX_RULES_LIMIT_BYTES in sinterlib/codex.py): drop '
                      f'rules from "rules" in {context_list_label(ctx)}, in this order: '
                      f'{", ".join(CODEX_RULE_DROP_ORDER)}. Nothing was written.')
    return data


def agents_line(ctx) -> bytes:
    """sessions_role.AGENTS_LINE (ast; one source) with `$HOME/.claude` -> the absolute Claude config, and its
    `$CLAUDE_CONFIG_DIR` note off (the path already honours it). Appended after the leftover scan."""
    data, source = _sinter_file(ctx, ROLE_SOURCE)
    line = _literal(data, 'AGENTS_LINE', source)
    if not isinstance(line, str):
        raise Refusal(f'{source} holds no AGENTS_LINE text. Nothing was written.')
    line = line.replace(' (`$CLAUDE_CONFIG_DIR/skills/...` when set)', '')
    return (line.replace('$HOME/.claude', ctx.values['claude_config']) + '\n').encode('utf-8')


def skill_text(ctx, data: bytes, source: str, skill: str) -> bytes:
    """A shipped skill's .md: rewritten and scanned, then `${CLAUDE_SKILL_DIR}` -> its absolute folder."""
    folder = f"{ctx.values['home']}/{SKILLS_DIR}{skill}".encode('utf-8')
    return _rewritten(ctx, data, source).replace(SKILL_DIR_VARIABLE, folder)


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
        raise Refusal(HOOK_PATH_SPACED.format(command=hook_command(interpreter, f'{home}/{ADAPTER}', isolated=True)))


def desired_command(ctx) -> str:
    """hooks.json's one command: the interpreter, -I, the adapter's absolute path (spaced paths refused on Windows)."""
    interpreter, home = _interpreter(ctx), ctx.values['home']
    refuse_spaced_hook_paths(interpreter, home, _platform())
    return hook_command(interpreter, f'{home}/{ADAPTER}', isolated=True)


def sessions_command(interpreter: str, claude_config: str) -> str:
    """sinter-roles' `{sessions_command}`: the interpreter and the Claude tree's sessions.py, a path with whitespace
    quoted (hook_command); any other character a shell line breaks on (antigravity.unsafe_character) refuses."""
    from sinterlib.antigravity import _shown, unsafe_character  # one source with the Antigravity prefix check
    script = f'{claude_config}/{SESSIONS_SCRIPT}'
    command = hook_command(interpreter, script)
    for path in (interpreter, script):
        character = unsafe_character(re.sub(r'\s', '', path))
        if character is not None:
            raise Refusal(SESSIONS_COMMAND_UNSAFE.format(command=command, character=_shown(character)))
    return command


def _hooks(ctx, command: str) -> Want:
    raw, source = _sinter_file(ctx, f'{HARNESS_SOURCE}/hooks.json')
    try:
        template = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raise Refusal(f'{source} is not valid JSON ({error}). Nothing was written.') from None
    return Want((json.dumps(config.expand(template, {'command': command}), indent=2) + '\n').encode('utf-8'), source)


def _paragraph(data: bytes) -> bytes:
    """`data` ending in a blank line (empty stays empty): the next part starts its own block."""
    return data if not data or data.endswith(b'\n\n') else data.rstrip(b'\n') + b'\n\n'


def _own(ctx) -> bytes:
    """~/.codex/sinter/own.md's bytes, raw; absent while a foreign AGENTS.md waits for its move (codex_checks.own_move,
    written just before the apply) -> that file's bytes; else b''."""
    try:
        return (Path(ctx.values['home']) / OWN_FILE).read_bytes()
    except OSError:
        pass
    from sinterlib import codex_checks  # here: it imports this module
    from sinterlib import plan as planning
    move = codex_checks.own_move(ctx, planning.load_record(ctx.data))
    return b'' if move is None else move.data


def _agents(ctx) -> Want:
    head, _ = _sinter_file(ctx, f'{HARNESS_SOURCE}/{HEAD_SOURCE}')
    data = _paragraph(head) + _paragraph(rules_text(ctx)) + agents_line(ctx)
    own = _own(ctx)
    return Want(data + (b'\n' + own if own else b''), 'rules')


def desired(ctx) -> dict:
    """Home-relative id -> Want, in write order: skills (SKILL.md last per skill; sinter-roles from the harness
    folder), the guard (its parts before guard.py, guard.py before what loads it, the adapter last), hooks.json (it
    names the adapter), AGENTS.md last. Whatever the list's "install" mode (M10)."""
    if 'third_party' in ctx.machine:
        raise Refusal(f'"third_party" in {context_list_label(ctx)}: no third-party pack is built for Codex yet; remove '
                      'the key. Nothing was written.')
    out = {}
    for rel, want in config.skills_wanted(ctx).items():
        skill = rel.split('/')[1]
        if SINTER_SKILL_TEXT.fullmatch(want.source):  # Sinter's .md; scripts keep theirs
            want = Want(skill_text(ctx, want.data, want.source, skill), want.source)
        out[f'.agents/{rel}'] = want
    interpreter = _interpreter(ctx)
    command = desired_command(ctx)
    raw, source = _sinter_file(ctx, f'{HARNESS_SOURCE}/{ROLES_SOURCE}')
    prefix = sessions_command(interpreter, ctx.values['claude_config']).encode('utf-8')
    out[ROLES_SKILL] = Want(skill_text(ctx, raw, source, 'sinter-roles').replace(PREFIX_PLACEHOLDER, prefix), source)
    names = _guard_files(ctx)
    if names[-1:] != ('codex_guard.py',) or not set(AG_GUARD_FILES) <= set(names):
        raise Refusal(f'{ADAPTER_SOURCE} GUARD_FILES must hold {", ".join(AG_GUARD_FILES)} and end with codex_guard.py. '
                      'Nothing was written.')
    for name in [*AG_GUARD_FILES, *(name for name in names if name not in AG_GUARD_FILES)]:
        folder = AG_SOURCE if name in AG_GUARD_FILES else HARNESS_SOURCE
        out[GUARD_DIR + name] = Want(*_sinter_file(ctx, f'{folder}/{name}'))
    out[HOOKS] = _hooks(ctx, command)
    out[AGENTS] = _agents(ctx)
    return out


# Plan and apply lines (spec §Install "Plan/apply", §AGENTS.md Budget, §Guard proof, §Guard Trust; plan L4, I5)
TRUST_LINE = ('Codex will ask you to trust 1 hook: {command} (if Codex binds that trust to the guard scripts too, each '
              'guard update may ask again).')
BUDGET_LINE = ("Codex reads ~/.codex/AGENTS.md before every project's AGENTS.md: {used:,} of {cap:,} bytes used "
               '(cap = project_doc_max_bytes)')
OVERFLOW_LINE = ("Warning: with this project's AGENTS.md files ({project:,} bytes) Codex's cap is passed by {over:,} "
                 "bytes, so the project's text is cut.")
PROOF_ID = '.codex/sinter/guard-proven.json'  # codex_guard.STATE + PROOF_FILE (test pins it)
PROVEN = 'Guard: proven {at}'  # L4: a time, never a present state
NOT_PROVEN = 'Guard: not proven (run owner step 4): {reason}'
UNDO_LINE = 'Undo: python sinter.py uninstall --harness codex (plan), then --apply.'
DOC_CAP_KEY = 'project_doc_max_bytes'
TOP_LEVEL_CAP = re.compile(r'^\s*project_doc_max_bytes\s*=\s*(\d+)\s*(?:#.*)?$')


def trust_line(command: str) -> str:
    return TRUST_LINE.format(command=command)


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


def _hook_commands(node, under: bool = False):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == 'command' and under and isinstance(value, str):
                yield value
            else:
                yield from _hook_commands(value, under or key == 'PreToolUse')
    elif isinstance(node, list):
        for value in node:
            yield from _hook_commands(value, under)


def live_hook_command(home: Path) -> str | None:
    """~/.codex/hooks.json's PreToolUse command naming codex_guard, else its first; None when unread (as the
    adapter reads it)."""
    try:
        commands = list(_hook_commands(json.loads((Path(home) / HOOKS).read_text(encoding='utf-8'))))
    except (OSError, ValueError, RecursionError):
        return None
    return next((command for command in commands if 'codex_guard' in command), commands[0] if commands else None)


def _first_word(command: str) -> str | None:
    try:
        words = shlex.split(command, posix=False)
    except ValueError:
        return None
    return words[0].strip('"\'') if words else None


def _same_file(first: str, second: str) -> bool:
    return os.path.normcase(os.path.realpath(first)) == os.path.normcase(os.path.realpath(second))


def guard_proof_line(home: Path, desired_command: str, guard_bytes: Mapping[str, bytes]) -> str:
    """I5: proven only when the proof's command is the live hooks.json command and this install's; the interpreter in
    that command exists and is the one that wrote the proof; every guard file's hash matches the proof, the live file
    and this install's bytes. Hashes, never mtimes."""
    home = Path(home)
    try:
        proof = json.loads((home / PROOF_ID).read_text(encoding='utf-8'))
    except (OSError, ValueError, RecursionError):
        proof = None
    if not isinstance(proof, dict) or not isinstance(proof.get('at'), str) or not proof['at']:
        return NOT_PROVEN.format(reason='no proof yet')
    if not (proof.get('command') == live_hook_command(home) == desired_command):
        return NOT_PROVEN.format(reason='hooks.json command changed')
    interpreter, recorded = _first_word(desired_command), proof.get('interpreter')
    if not interpreter or not os.path.isfile(interpreter) or not isinstance(recorded, str) \
            or not _same_file(interpreter, recorded):
        return NOT_PROVEN.format(reason='interpreter changed or gone')
    hashes = proof.get('hashes') if isinstance(proof.get('hashes'), dict) else {}
    if not guard_bytes:
        return NOT_PROVEN.format(reason='guard file changed: none listed')
    for name, data in guard_bytes.items():
        try:
            live = hashlib.sha256((home / GUARD_DIR / name).read_bytes()).hexdigest()
        except OSError:
            live = None
        if hashes.get(name) != live or live != hashlib.sha256(data).hexdigest():
            return NOT_PROVEN.format(reason=f'guard file changed: {name}')
    return PROVEN.format(at=proof['at'])


def check_lines(home: Path, record, desired_command: str) -> list[str]:
    """After an apply: every recorded file present with its recorded sha, hooks.json running this install's command
    -> Check: pass; else the causes, the undo line (uninstall: Codex has no rollback) and Check: FAIL."""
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
    return [*causes, UNDO_LINE, statusing.CHECK_FAIL] if causes else [statusing.CHECK_PASS]
