"""CIDE as a Google Antigravity plugin: the files ~/.gemini/config/plugins/cide gets (spec D2, D3)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

from cidelib import apply as applying
from cidelib import config
from cidelib.config import Refusal, Want, context_list_label, posix

RULES_LIMIT_BYTES = 23000  # Antigravity cuts an always-on file at 24,000 bytes: headroom
VALIDATE_TIMEOUT_S = 30
PLUGIN_DESCRIPTION = "CIDE's skills, rules and command guard for Antigravity."
HARNESS_SOURCE = 'harness/antigravity'
GUARD, HOOKS, RULES, PLUGIN = 'scripts/guard.py', 'hooks.json', 'rules/AGENTS.md', 'plugin.json'
CIDE_SKILL_TEXT = re.compile(r'skills/[^/]+/skill/.+\.md')  # CIDE's own skill text: rewritten; packs' copies are not
COMMIT = re.compile(r'[0-9a-f]{7,64}')


def find_interpreter(command: str) -> str | None:
    """The machine's Python as an absolute path, for the hook's command line; None when not on PATH."""
    found = shutil.which(command)
    return posix(Path(found).absolute()) if found else None


def short_commit(version: str) -> str:
    """cide_version's first word: a commit -> its first 7 characters; anything else (`no git`) -> 'unknown'."""
    words = version.split()
    return words[0][:7] if words and COMMIT.fullmatch(words[0]) else 'unknown'


def plugin_version(version: str) -> str:
    """Semver pre-release carrying the commit (validate may want semver)."""
    return f'0.0.0-{short_commit(version)}'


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
        raise Refusal(f'{source} is missing in {posix(ctx.cide)}: the Antigravity install needs it.') from None


def _rules(ctx) -> bytes:
    data = b''.join(_rewritten(part, f'rules/{name}.md') for name, part in config.rule_parts(ctx))
    size = len(data)
    if size > RULES_LIMIT_BYTES:
        raise Refusal(f'The rules for Antigravity are {size:,} bytes, {size - RULES_LIMIT_BYTES:,} over the '
                      f'23,000-byte limit (Antigravity cuts an always-on file at 24,000): drop rules from "rules" in '
                      f'{context_list_label(ctx)}. Nothing was written.')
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
        raise Refusal(f'{source} is not valid JSON ({error}).') from None
    hooks = config.expand(template, {'python': interpreter})
    return Want((json.dumps(hooks, indent=2) + '\n').encode('utf-8'), source)


def _plugin_json(ctx) -> bytes:
    manifest = {'name': 'cide', 'displayName': 'CIDE', 'description': PLUGIN_DESCRIPTION,
                'version': plugin_version(applying.cide_version(ctx.cide))}
    return (json.dumps(manifest, indent=2) + '\n').encode('utf-8')


def desired(ctx) -> dict:
    """Plugin path -> Want, in write order: skills (SKILL.md last per skill), guard, hooks.json, rules, plugin.json
    last (the plugin is complete before its manifest changes)."""
    out = {}
    for rel, want in config.skills_wanted(ctx).items():
        if CIDE_SKILL_TEXT.fullmatch(want.source):
            want = Want(_rewritten(want.data, want.source), want.source)
        out[rel] = want
    out[GUARD] = Want(*_harness_file(ctx, 'guard.py'))
    out[HOOKS] = _hooks(ctx)
    out[RULES] = Want(_rules(ctx), 'rules')
    out[PLUGIN] = Want(_plugin_json(ctx), 'plugin.json')
    return out


def validate(root: Path, which=shutil.which, run=subprocess.run) -> list[str]:
    """`agy plugin validate --strict <root>` when agy is on PATH: its result as lines, read-only; never refuses,
    never raises."""
    agy = which('agy')
    if agy is None:
        return ['agy is not on PATH: plugin validate skipped.']
    try:
        done = run([agy, 'plugin', 'validate', '--strict', str(root)], stdin=subprocess.DEVNULL, capture_output=True,
                   timeout=VALIDATE_TIMEOUT_S, creationflags=applying.NO_WINDOW)
    except (subprocess.SubprocessError, OSError) as error:
        return [f'agy plugin validate did not finish: {error}']
    lines = [f'agy plugin validate --strict: exit {done.returncode}']
    for stream in (done.stdout, done.stderr):
        text = stream.decode('utf-8', 'replace') if isinstance(stream, bytes) else (stream or '')
        lines += [f'  {line.rstrip()}' for line in text.splitlines() if line.strip()]
    return lines
