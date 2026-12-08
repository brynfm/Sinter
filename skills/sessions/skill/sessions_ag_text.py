"""Text Sinter hands Antigravity: Claude paths to Sinter files -> the plugin's and its data dir's (spec D3), the leftover
check, the always-on size cap. One source: the plugin install (sinterlib/antigravity.py, from the Sinter checkout) and
`sessions.py bridge` (a project's rules) both read these objects. Imports nothing: sinterlib loads it by path."""

from __future__ import annotations

import re

RULES_LIMIT_BYTES = 23000  # Antigravity cuts a rule file at 24,000 bytes: headroom
# Sinter's own .md copied for Antigravity (spec D3): Claude paths to Sinter files -> the plugin's and its data dir's. In
# order, literal. `$HOME/...` keeps `$HOME`: `~` does not expand inside quotes. Claude's own files (settings.json,
# hooks, CLAUDE.md) stay: the text describes Claude there.
ANTIGRAVITY_REWRITES: tuple[tuple[str, str], ...] = (
    ('(`$CLAUDE_CONFIG_DIR/skills/...` when set; ', '('),
    ('~/.claude/skills/', '~/.gemini/config/plugins/sinter/skills/'),
    ('{claude}/skills/', '~/.gemini/config/plugins/sinter/skills/'),
    ('$CLAUDE_CONFIG_DIR/skills/', '~/.gemini/config/plugins/sinter/skills/'),
    ('$HOME/.claude/skills/', '$HOME/.gemini/config/plugins/sinter/skills/'),
    ('~/.claude/sinter/', '~/.gemini/sinter/'),
    ('{claude}/sinter/', '~/.gemini/sinter/'),
    ('<claude>/sinter/', '~/.gemini/sinter/'),  # skills/stacks/skill/contribute.md
    ('$HOME/.claude/sinter/', '$HOME/.gemini/sinter/'),
    ('<home>/.claude/sinter/', '<home>/.gemini/sinter/'),
)
# After the rewrite: a pointer at a Sinter file under a Claude path left -> refused (a form the table lacks).
CLAUDE_PATH_LEFTOVER = re.compile(r'~/\.claude/skills/|~/\.claude/sinter/|\$HOME/\.claude/|<home>/\.claude/|\{claude\}/|'
                                  r'<claude>/|\$CLAUDE_CONFIG_DIR/skills')


BULLET = re.compile(r'^(\s*)(?:[-*+]|\d+[.)])\s')
HEADING = re.compile(r'^ {0,3}#')


def text_blocks(numbered: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    """Markdown blocks (the bridge's drop and the plugin install's, one splitter). A bullet: it, its lazy continuation lines and the lines indented under it (sub-bullets too), up to a blank
    line, a heading or a bullet at its indent or less. A paragraph: consecutive lines up to a blank line, a heading or
    a bullet. A blank line or a heading: its own block."""
    blocks, index = [], 0
    while index < len(numbered):
        first = numbered[index][1]
        block = [numbered[index]]
        index += 1
        bullet = BULLET.match(first)
        if first.strip() and not HEADING.match(first):
            while index < len(numbered):
                line = numbered[index][1]
                starts = BULLET.match(line)
                if not line.strip() or HEADING.match(line) or (starts is not None and (
                        bullet is None or len(starts.group(1)) <= len(bullet.group(1)))):
                    break
                block.append(numbered[index])
                index += 1
        blocks.append(block)
    return blocks


def rewrite_for_antigravity(data: bytes) -> bytes:
    """ANTIGRAVITY_REWRITES on bytes: no decode, so any encoding passes through."""
    for old, new in ANTIGRAVITY_REWRITES:
        data = data.replace(old.encode('utf-8'), new.encode('utf-8'))
    return data


def leftover_lines(data: bytes) -> list[tuple[int, str]]:
    """(1-based line, matched text) for each CLAUDE_PATH_LEFTOVER hit."""
    return [(number, match.group(0))
            for number, line in enumerate(data.decode('utf-8', 'replace').splitlines(), start=1)
            for match in CLAUDE_PATH_LEFTOVER.finditer(line)]
