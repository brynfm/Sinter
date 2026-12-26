"""Pi's skills: each one's SKILL.md under <agent>/skills/, pointing at the skill's folder in Claude Code's folder.
Scripts, further texts and data stay one copy there.
~/.agents/skills holds what Codex's install wrote; Pi reads that folder too, so a skill there is not written twice (Pi
would warn of the double name at each start)."""
from pathlib import Path

from sinterlib import shared_skills
from sinterlib.config import PI, Refusal, Want, context_list_label, posix
from sinterlib.shared_skills import SKILL_FILE, SKILLS_DIR

AGENT_SKILLS = 'skills/'  # under the agent folder
SKILL_DIR = b'${CLAUDE_SKILL_DIR}'  # Claude Code fills it in; Pi does not
FILES_LINE = "This skill's other files are in `{folder}/`: a relative path below starts there.\n"
# toolbox writes Claude Code's project settings; catch-up reads every job, which a Pi chat may not
NEEDS_CLAUDE = frozenset({'toolbox', 'catch-up'})
NEEDS_CLAUDE_TEXT = ('"{name}" in "skills" in {where} needs Claude Code, so Pi cannot use it: drop it. Nothing was '
                     'written.')
THIRD_PARTY = ('"third_party" in {where}: no third-party pack is built for Pi yet; remove the key. Nothing was '
               'written.')
LEFT_OUT = ("Left out: {names}. Pi's skills run from Claude Code's folder, and Sinter's install for Claude Code does "
            'not have them.')
FROM_CODEX = "Already there for Pi, from Codex's install: {names}."


def refuse_list(ctx) -> None:
    """A list naming a pack or a skill that needs Claude Code."""
    if 'third_party' in ctx.machine:
        raise Refusal(THIRD_PARTY.format(where=context_list_label(ctx)))
    for name in ctx.machine.get('skills', []):
        if name in NEEDS_CLAUDE:
            raise Refusal(NEEDS_CLAUDE_TEXT.format(name=name, where=context_list_label(ctx)))


def _folder(ctx, name: str) -> str:
    return f"{ctx.values['claude_config']}/skills/{name}"


def _sorted_out(ctx) -> tuple[list[str], list[str], list[str]]:
    """The list's skills: (Pi's own, there from Codex's install, missing from Claude Code's), each in list order."""
    refuse_list(ctx)
    home = Path(ctx.values['home'])
    listed = {name for names in shared_skills.load(home).tools.values() for name in names
              if (home / SKILLS_DIR / name / SKILL_FILE).is_file()}
    own, shared, missing = [], [], []
    for name in ctx.machine.get('skills', []):
        (shared if name in listed else own if Path(_folder(ctx, name), SKILL_FILE).is_file() else missing).append(name)
    return own, shared, missing


def rewritten(ctx, data: bytes, source: str) -> bytes:
    """`data` with Sinter's Claude paths as absolute ones into Claude Code's folder; one left over refuses."""
    from sinterlib import antigravity  # here: it imports plan, which loads this module
    from sinterlib.publish_checks import _skill_module
    text = _skill_module('sessions_codex_text')
    data = text.rewrite_for_codex(data, text.codex_rewrites(ctx.values['home'], ctx.values['claude_config'], ()))
    for line, found in antigravity.leftover_lines(data):
        raise Refusal(f'{source} line {line} still points at a Claude path ({found}): add its form to '
                      'sessions_codex_text.codex_rewrites. Nothing was written.')
    return data


def _skill_text(ctx, name: str) -> Want:
    source = f'skills/{name}/skill/{SKILL_FILE}'
    try:
        data = (ctx.sinter / source).read_bytes().replace(b'\r\n', b'\n')
    except OSError:
        raise Refusal(f'Skill "{name}" is missing: {posix(ctx.sinter / source)}. Nothing was written.') from None
    shared_skills.frontmatter(data, source, PI)  # Pi reads it as strict YAML too, and skips a skill it cannot parse
    folder = _folder(ctx, name)
    data = rewritten(ctx, data, source).replace(SKILL_DIR, folder.encode('utf-8'))
    end = data.index(b'\n---\n', 3) + len(b'\n---\n')
    return Want(data[:end] + b'\n' + FILES_LINE.format(folder=folder).encode('utf-8') + data[end:], source)


def wants(ctx) -> dict[str, Want]:
    """Agent-folder id -> Want for each skill of Pi's own."""
    return {f'{AGENT_SKILLS}{name}/{SKILL_FILE}': _skill_text(ctx, name) for name in _sorted_out(ctx)[0]}


def lines(ctx) -> list[str]:
    """The plan's lines on the skills it does not write."""
    _, shared, missing = _sorted_out(ctx)
    return [text.format(names=', '.join(names)) for text, names in ((FROM_CODEX, shared), (LEFT_OUT, missing)) if names]
