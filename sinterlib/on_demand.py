"""Full rule texts a chat reads when it needs them: rules/on-demand/<name>.md, installed in a folder no tool loads by
itself. A rule of the machine's list names one as `{rules}/<name>.md`: only named ones ship, the path written out."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from sinterlib import levels

if TYPE_CHECKING:  # config imports this module through rule_assembly
    from sinterlib.config import Context

SOURCE = 'rules/on-demand'
PLACEHOLDER = b'{rules}'
NAMED = re.compile(rb'\{rules\}/([a-z][a-z-]*)\.md')
AGENTS = 'agents'  # its row sets and its tier line follow the machine's level
CLAUDE_FOLDER, ANTIGRAVITY_FOLDER = 'sinter/rules', 'on-demand'  # under the install's root; Antigravity loads rules/ only
CODEX_FOLDER = '.agents/sinter/rules'  # under the home folder


def folder(ctx: Context) -> str:
    """Install id of the folder that holds the texts, relative to the root the harness's ids are."""
    from sinterlib.config import ANTIGRAVITY, CODEX
    return {ANTIGRAVITY: ANTIGRAVITY_FOLDER, CODEX: CODEX_FOLDER}.get(ctx.harness, CLAUDE_FOLDER)


def written_out(ctx: Context, data: bytes) -> bytes:
    """`data` with the folder's absolute path for `{rules}`: chats looked under the home folder without it. Codex takes
    `~`, as in its other texts."""
    from sinterlib.config import CODEX
    if PLACEHOLDER not in data:
        return data
    base = '~' if ctx.harness == CODEX else ctx.values['claude']
    return data.replace(PLACEHOLDER, f'{base}/{folder(ctx)}'.encode('utf-8'))


def placed_back(ctx: Context, text: str) -> str:
    """written_out's inverse, for adopt."""
    folder_path = written_out(ctx, PLACEHOLDER).decode('utf-8')
    return text.replace(folder_path + '/', PLACEHOLDER.decode('ascii') + '/')


def tier_line(tier: str | None) -> str:
    return f'Plan tier: {tier or "standard"}: use that row set.'


def text(ctx: Context, name: str) -> bytes:
    """One full text as this machine's level reads it, LF."""
    from sinterlib import rule_assembly
    from sinterlib.config import Refusal, posix
    path = ctx.sinter / SOURCE / f'{name}.md'
    try:
        data = path.read_bytes().replace(b'\r\n', b'\n')
    except OSError:
        raise Refusal(f'A rule sends chats to "{name}", which is missing: {posix(path)}. Nothing was written.') from None
    tier = rule_assembly.machine_profile(ctx).get('tier')
    if name == AGENTS:
        data = rule_assembly.agents_for_tier(data, tier, path)
        title, _, rest = data.partition(b'\n')
        data = title + b'\n\n' + tier_line(tier).encode('utf-8') + b'\n' + rest
    try:
        data = levels.apply_pairs(name, data, tier)
    except ValueError:
        raise Refusal(f'{SOURCE}/{name}.md no longer holds the text level "{tier}" replaces. Nothing was '
                      'written.') from None
    return written_out(ctx, data)


def named(ctx: Context) -> list[str]:
    """The texts this machine's rules name, directly or through another text."""
    found: list[str] = []
    waiting = [ctx.sinter / 'rules' / f'{name}.md' for name in ctx.machine.get('rules', [])]
    while waiting:
        path = waiting.pop(0)
        if not path.is_file():  # the profile has no file; a missing rule is refused where the rules are assembled
            continue
        for match in NAMED.findall(path.read_bytes()):
            name = match.decode('ascii')
            if name not in found:
                found.append(name)
                waiting.append(ctx.sinter / SOURCE / f'{name}.md')
    return found


def files(ctx: Context) -> dict:
    """Install id -> Want for each named text; written before the rules that name them."""
    from sinterlib.config import Want
    return {f'{folder(ctx)}/{name}.md': Want(text(ctx, name), f'{SOURCE}/{name}.md') for name in named(ctx)}
