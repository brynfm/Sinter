"""CIDE as a Google Antigravity plugin: the files ~/.gemini/config/plugins/cide gets (spec D2, D3)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from cidelib import apply as applying
from cidelib import config, process
from cidelib.config import Refusal, Want, context_list_label, posix

RULES_LIMIT_BYTES = 23000  # Antigravity cuts an always-on file at 24,000 bytes: headroom
VALIDATE_TIMEOUT_S = 30
PLUGIN_DESCRIPTION = "CIDE's skills, rules and command guard for Antigravity."
HARNESS_SOURCE = 'harness/antigravity'
GUARD, HOOKS, RULES, PLUGIN = 'scripts/guard.py', 'hooks.json', 'rules/AGENTS.md', 'plugin.json'
INBOX_SKILL = 'skills/cide-inbox/SKILL.md'  # same path under HARNESS_SOURCE and in the plugin
CIDE_SKILL_TEXT = re.compile(r'skills/[^/]+/skill/.+\.md')  # CIDE's own skill text: rewritten; packs' copies are not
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


def hook_command(interpreter: str, guard: str) -> str:
    """The hook's command line: each path quoted only when it holds whitespace (a bare `cmd /c` strips the outer
    pair of a line with more than two quotes, so the common case carries none)."""
    return ' '.join(f'"{path}"' if any(char.isspace() for char in path) else path for path in (interpreter, guard))


def short_commit(version: str) -> str:
    """cide_version's first word: a commit -> its first 7 characters; anything else (`no git`) -> 'unknown'."""
    words = version.split()
    return words[0][:7] if words and COMMIT.fullmatch(words[0]) else 'unknown'


def plugin_version(version: str) -> str:
    """Semver pre-release carrying the commit, `g` first (git describe style): a numeric id with a leading zero is
    not semver."""
    commit = short_commit(version)
    return '0.0.0-unknown' if commit == 'unknown' else f'0.0.0-g{commit}'


def _rewritten(data: bytes, source: str) -> bytes:
    """Rewrite, then refuse on any Claude path left (`source`: CIDE-relative, named in the refusal)."""
    data = config.rewrite_for_antigravity(data)
    for line, text in config.leftover_lines(data):
        raise Refusal(f'{source} line {line} still points at a Claude path ({text}): add its form to '
                      'config.ANTIGRAVITY_REWRITES. Nothing was written.')
    return data


def _harness_file(ctx, name: str) -> tuple[bytes, str]:
    source = f'{HARNESS_SOURCE}/{name}'
    try:
        return (ctx.cide / source).read_bytes(), source
    except OSError:
        raise Refusal(f'{source} is missing in {posix(ctx.cide)}: the Antigravity install needs it. Nothing was '
                      'written.') from None


def _rules(ctx) -> bytes:
    data = b''.join(_rewritten(part, f'rules/{name}.md') for name, part in config.rule_parts(ctx))
    size = len(data)
    if size > RULES_LIMIT_BYTES:
        raise Refusal(f'The rules for Antigravity are {size:,} bytes, {size - RULES_LIMIT_BYTES:,} over the '
                      f'23,000-byte limit (Antigravity cuts an always-on file at 24,000): install from the list made '
                      f'for it (--machine-file harness/antigravity/machine-example.json, which leaves out the '
                      f'Claude-only rules), or drop rules from "rules" in {context_list_label(ctx)}. Nothing was '
                      f'written.')
    return data


def _hooks(ctx) -> Want:
    python = ctx.values['python']
    interpreter = find_interpreter(python)
    if interpreter is None:
        raise Refusal(f'Python "{python}" is not on PATH here, and the guard hook runs it: set "python" in '
                      f'{context_list_label(ctx)}. Nothing was written.')
    raw, source = _harness_file(ctx, 'hooks.json')
    try:
        template = json.loads(raw.decode('utf-8-sig'))
    except ValueError as error:
        raise Refusal(f'{source} is not valid JSON ({error}). Nothing was written.') from None
    # The guard by absolute path: a workspace cwd must never run a repo's own scripts/guard.py (plan deviation).
    command = hook_command(interpreter, f"{ctx.values['claude']}/{GUARD}")
    hooks = config.expand(template, {'command': command})
    return Want((json.dumps(hooks, indent=2) + '\n').encode('utf-8'), source)


def _plugin_json(ctx) -> bytes:
    manifest = {'name': 'cide', 'displayName': 'CIDE', 'description': PLUGIN_DESCRIPTION,
                'version': plugin_version(applying.cide_version(ctx.cide))}
    return (json.dumps(manifest, indent=2) + '\n').encode('utf-8')


def desired(ctx) -> dict:
    """Plugin path -> Want, in write order: skills (SKILL.md last per skill), the inbox skill, guard, hooks.json, rules, plugin.json
    last (the plugin is complete before its manifest changes)."""
    out = {}
    for rel, want in config.skills_wanted(ctx).items():
        if CIDE_SKILL_TEXT.fullmatch(want.source):
            want = Want(_rewritten(want.data, want.source), want.source)
        out[rel] = want
    out[INBOX_SKILL] = Want(*_harness_file(ctx, INBOX_SKILL))  # j58 T9: every install, whatever the list; not a rule
    out[GUARD] = Want(*_harness_file(ctx, 'guard.py'))
    out[HOOKS] = _hooks(ctx)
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
