"""Text Sinter hands Codex: Claude paths in Sinter's .md -> absolute paths (Codex shells may be PowerShell 5.1: `~`
never expands there, nor inside quotes). Shipped skills -> their copy under <home>/.agents/skills/; every other skill
and Sinter's state -> the Claude tree (Codex runs its sessions.py). Stdlib only: sinterlib loads it by path. The
leftover scan after it is sessions_ag_text.leftover_lines (one source). Script calls -> Codex's run.py."""

from __future__ import annotations

import re

# The four spellings of a skill folder under the Claude tree, in the order they are replaced.
SKILL_PREFIXES = ('~/.claude/skills/', '$HOME/.claude/skills/', '{claude}/skills/', '$CLAUDE_CONFIG_DIR/skills/')
STATE_PREFIXES = ('~/.claude/sinter/', '$HOME/.claude/sinter/', '{claude}/sinter/', '<claude>/sinter/',
                  '<home>/.claude/sinter/')
CONFIG_DIR_NOTE = '(`$CLAUDE_CONFIG_DIR/skills/...` when set; '  # moot once the path is absolute (AG drops it too)


def codex_rewrites(home: str, claude_config: str,
                   shipped: list[str] | tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """(old, new) pairs, applied in order, literal: the note first; each shipped skill's four prefixes -> its
    <home>/.agents/skills/<skill>/; the four prefixes for any other skill -> <claude_config>/skills/; Sinter's state
    -> <claude_config>/sinter/; `~/` -> `<home>/` last. `home`, `claude_config`: absolute, `/`, no trailing `/`."""
    pairs = [(CONFIG_DIR_NOTE, '(')]
    for skill in shipped:
        pairs += [(f'{prefix}{skill}/', f'{home}/.agents/skills/{skill}/') for prefix in SKILL_PREFIXES]
    pairs += [(prefix, f'{claude_config}/skills/') for prefix in SKILL_PREFIXES]
    pairs += [(prefix, f'{claude_config}/sinter/') for prefix in STATE_PREFIXES]
    pairs.append(('~/', f'{home}/'))
    return tuple(pairs)


def rewrite_for_codex(data: bytes, rewrites: tuple[tuple[str, str], ...]) -> bytes:
    """`rewrites` on bytes: no decode, so any encoding passes through."""
    for old, new in rewrites:
        data = data.replace(old.encode('utf-8'), new.encode('utf-8'))
    return data


SKILL_FOLDER = '${CLAUDE_SKILL_DIR}/'  # Claude's name for the folder of the skill a text belongs to


def with_run_commands(data: bytes, run_command: str, claude_config: str, skill: str) -> bytes:
    """Each Python call of a skill's script, quoted or bare -> `<run_command> <skill>/<file>.py`. `skill`: the one the
    text belongs to ('' for a rule)."""
    prefixes = '|'.join(re.escape(prefix) for prefix in (*SKILL_PREFIXES, f'{claude_config}/skills/'))
    own = rf'|{re.escape(SKILL_FOLDER)}(?P<own>[A-Za-z0-9_]+\.py)' if skill else '|(?P<own>(?!))'
    call = re.compile(rf'(?<![\w./-])python3?[ \t]+(?P<quote>["\']?)'
                      rf'(?:(?:{prefixes})(?P<script>[A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py){own})(?P=quote)'.encode())

    def through_run(match) -> bytes:
        named = match['script'] or f'{skill}/'.encode() + match['own']
        return run_command.encode('utf-8') + b' ' + named
    return call.sub(through_run, data)


def script_paths_left(data: bytes, home: str, claude_config: str) -> list[tuple[int, str]]:
    """(1-based line, text) for each skill script still named by its path after the rewrites: Codex runs none there."""
    prefixes = '|'.join(map(re.escape, (SKILL_FOLDER, f'{home}/.agents/skills/', f'{claude_config}/skills/')))
    path = re.compile(rf'(?:{prefixes})[^\s"\'`)]*\.py\b')
    return [(number, match.group(0)) for number, line in enumerate(data.decode('utf-8', 'replace').splitlines(), 1)
            for match in path.finditer(line)]
