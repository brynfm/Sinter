"""The texts Codex reads, from Sinter's own: script calls through run.py, `.md` paths to the shared skill folders; which
skills ship; which scripts those texts name."""
import functools
import re
from collections.abc import Iterable, Mapping
from dataclasses import replace
from pathlib import Path

from sinterlib import config
from sinterlib.antigravity import SKILL_DIR_VARIABLE
from sinterlib.config import Refusal, posix
from sinterlib.own_command import sinter_command

HARNESS_SOURCE = 'harness/codex'
HARNESS_SKILLS = ('sinter-roles', 'sinter-check')  # shared skills from harness/codex/skills/
SKILLS_DIR = '.agents/skills/'
RUN_ID = '.codex/sinter/run.py'
SHELL_HOME = '$HOME'  # every shell expands it in double quotes; `~` reaches python as text in Windows PowerShell
BARE_PYTHON = re.compile(r'python(?:3(?:\.\d+)?)?(?:\.exe)?')  # the guard refuses an interpreter by its path
SCRIPT_NAMED = re.compile(re.escape(RUN_ID).encode() + rb'"? ([A-Za-z0-9_-]+/[A-Za-z0-9_]+\.py)')
PREFIX_PLACEHOLDER = b'{sessions_command}'
RUN_PLACEHOLDER = b'{run_command}'
SESSIONS_SCRIPT = 'sessions/sessions.py'
BUILT_IN_CHECK = 'sinter-check/check.py'  # run.py answers it itself (CHECK there): no such file
TEMPLATES = 'templates/'


def run_command(interpreter: str, home: str) -> str:
    """The start of every Sinter command in a Codex text, in the one form the guard lets through: Python by its bare
    name (a list naming a path: this system's usual name), run.py quoted."""
    from sinterlib import codex  # here: it imports this module; its _platform is the tests' seam
    usual = 'python' if codex._platform() == 'win32' else 'python3'
    return f'{interpreter if BARE_PYTHON.fullmatch(interpreter) else usual} "{home}/{RUN_ID}"'


def command(ctx) -> str:
    return run_command(ctx.values['python'], SHELL_HOME)


def sinter_file(ctx, source: str) -> tuple[bytes, str]:
    try:
        return (ctx.sinter / source).read_bytes(), source
    except OSError:
        raise Refusal(f'{source} is missing in {posix(ctx.sinter)}: the Codex install needs it. Nothing was '
                      'written.') from None


def named_skills(ctx) -> list[str]:
    """The list's skills, then HARNESS_SKILLS."""
    return [*ctx.machine.get('skills', []), *HARNESS_SKILLS]


def rewritten(ctx, data: bytes, source: str, skill: str = '') -> bytes:
    """Codex's text of `data`; a Claude path or a script's path left in it refuses (`source`, line)."""
    data, left = _rewrite(data, command(ctx), ctx.values['home'], ctx.values['claude_config'],
                          tuple(named_skills(ctx)), skill)
    for line, found in left:
        raise Refusal(f'{source} line {line} still points at a Claude path or a script ({found}): add its form to '
                      'sessions_codex_text. Nothing was written.')
    return data


@functools.lru_cache(maxsize=1024)  # one install asks for the same texts several times
def _rewrite(data: bytes, run: str, home: str, root: str, skills: tuple[str, ...], skill: str) -> tuple:
    """(Codex's text, the (line, text) of each path left in it)."""
    from sinterlib import antigravity  # its leftover scan: one source with the Antigravity install
    from sinterlib.publish_checks import _skill_module
    text = _skill_module('sessions_codex_text')
    data = text.with_run_commands(data, run, root, skill)
    data = text.rewrite_for_codex(data, text.codex_rewrites(home, root, skills))
    return data, (*antigravity.leftover_lines(data), *text.script_paths_left(data, home, root))


def skill_text(ctx, data: bytes, source: str, skill: str) -> bytes:
    """A shipped skill's .md: rewritten and scanned, then `${CLAUDE_SKILL_DIR}` -> its absolute folder."""
    folder = f"{ctx.values['home']}/{SKILLS_DIR}{skill}".encode('utf-8')
    return rewritten(ctx, data, source, skill).replace(SKILL_DIR_VARIABLE, folder)


def _sent_to(texts: Mapping[str, bytes]) -> list[str]:
    """SKILL.md and each .md it sends a chat to, directly or through another; never a template."""
    found, waiting = [], ['SKILL.md']
    while waiting:
        name = waiting.pop()
        found.append(name)
        waiting += [other for other in texts if other not in (*found, *waiting) and not other.startswith(TEMPLATES)
                    and re.search(rb'(?<![\w.-])' + re.escape(other).encode() + rb'(?![\w-])', texts[name])]
    return sorted(found)


def skill_texts(ctx) -> tuple[dict, dict]:
    """({skill: {file: text}}, {skill: its SKILL.md's source}) for named_skills: texts only, no script."""
    names = named_skills(ctx)
    listed = [name for name in names if name not in HARNESS_SKILLS]
    raw, sources = {}, {}
    for item_id, want in config.skills_wanted(
            replace(ctx, machine={**ctx.machine, 'skills': listed, 'third_party': []})).items():
        skill, file = item_id.split('/', 2)[1:]
        if file.endswith('.md'):
            raw.setdefault(skill, {})[file] = want
    for skill in names[len(listed):]:
        source = f'{HARNESS_SOURCE}/skills/{skill}/SKILL.md'
        raw[skill] = {'SKILL.md': config.Want(*sinter_file(ctx, source))}
    out = {}
    sessions = f'{command(ctx)} {SESSIONS_SCRIPT}'.encode('utf-8')
    for skill, wants in raw.items():
        kept = _sent_to({file: want.data for file, want in wants.items()}) if 'SKILL.md' in wants else []
        out[skill] = {file: skill_text(ctx, wants[file].data, wants[file].source, skill).replace(
            PREFIX_PLACEHOLDER, sessions).replace(RUN_PLACEHOLDER, command(ctx).encode('utf-8')) for file in kept}
        sources[skill] = wants['SKILL.md'].source if kept else skill
    return out, sources


def missing_scripts(ctx, texts: Mapping[str, bytes]) -> list[str]:
    """`<skill>/<file>.py` a shipped text names and the root does not hold (an own root: will not, once installed)."""
    own_skills = (*named_skills(ctx), SESSIONS_SCRIPT.split('/')[0])

    def there(name: str) -> bool:
        skill, file = name.split('/')
        if ctx.kind == 'own':
            return skill in own_skills and (ctx.sinter / 'skills' / skill / 'skill' / file).is_file()
        return (Path(ctx.values['claude_config']) / 'skills' / skill / file).is_file()

    named = dict.fromkeys(match.decode() for data in texts.values() for match in SCRIPT_NAMED.findall(data))
    return [name for name in named if name != BUILT_IN_CHECK and not there(name)]


def left_out(ctx, texts: Mapping[str, Mapping[str, bytes]] | None = None) -> dict[str, list[str]]:
    """{skill: the scripts it needs that the root lacks}: these skills do not ship."""
    texts = skill_texts(ctx)[0] if texts is None else texts
    found = {skill: missing_scripts(ctx, files) for skill, files in texts.items()}
    return {skill: scripts for skill, scripts in found.items() if scripts}


SKILL_LINE = 'Left out: {skills}. Sinter for {tool} here does not have {scripts}. {fix}'


def left_out_lines(ctx) -> list[str]:
    """The plan's lines on what this install leaves out, with the command that brings it."""
    out = []
    from sinterlib import codex_rules  # here: it imports this module
    missing = {**left_out(ctx), **{f'the {rule} rule': scripts for rule, scripts in codex_rules.missing(ctx).items()}}
    if missing:
        scripts = list(dict.fromkeys(script for each in missing.values() for script in each))
        out.append(SKILL_LINE.format(skills=', '.join(missing), scripts=', '.join(scripts), fix=_fix(ctx, scripts),
                                     tool='Codex' if ctx.kind == 'own' else 'Claude Code'))
    return out


def _fix(ctx, scripts: Iterable[str]) -> str:
    skills = list(dict.fromkeys(script.split('/')[0] for script in scripts))
    if ctx.kind == 'own':
        return f'Add {", ".join(skills)} to "skills" in {config.context_list_label(ctx)}, then install again.'
    from sinterlib import plan as planning  # here: plan loads the harness modules
    root = Path(ctx.values['claude_config'])
    lacking = [skill for skill in skills if not (root / 'skills' / skill).is_dir()]
    where = (f'"skills" in {posix(config.local_list(root))}' if planning.load_record(root).machine == config.LOCAL
             else f'"skills_add" in {posix(ctx.sinter / config.LOCAL_LIST_DEFAULT)}')
    first = f'Add {", ".join(lacking)} to {where}, then run' if lacking else 'Run'
    return f'{first}: {sinter_command("install --harness claude --apply")}. Then install for Codex again.'
