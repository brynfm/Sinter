"""Sinter for Pi: what `install --harness pi` writes, all of it under Pi's agent folder (pi_session.agent_dir,
PI_CODING_AGENT_DIR honoured), its record <agent>/sinter/installed.json there too. Scripts stay one copy, in Claude
Code's folder; Pi's texts name them there. Never written: Pi's settings.json, auth.json, models, sessions, state."""
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterable

from sinterlib import config, pi_session
from sinterlib.config import Refusal, Want, posix

AGENTS = 'AGENTS.md'
# under the agent folder: plan.record_path(<agent>); = sessions_pi_session_install.PI_RECORD
RECORD_ID = 'sinter/installed.json'
PREFIXES = ('extensions/sinter-session/', 'sinter/', 'skills/')  # with AGENTS.md the only places install may touch
# Checked for links; the agent folder too: a linked one would send every write elsewhere
SEEDS = ('', 'sinter', 'sinter/backup', 'sinter/rules', 'extensions', 'extensions/sinter-session', 'skills')
NO_AGENT_DIR = ("Sinter cannot find Pi's agent folder here ({why}). Nothing was written.")
NO_SESSIONS_SKILL = 'this checkout has no skills/sessions/skill'
OVERLAP = ("Pi's agent folder is {path} (PI_CODING_AGENT_DIR, else ~/.pi/agent), which {what}: Sinter for Pi "
           "needs Pi's own folder. {nothing}")
OUTSIDE = ("{what} names a path outside Sinter's Pi folders ({agent}: AGENTS.md, extensions/sinter-session/, "
           'sinter/, skills/): {item_id}. Nothing was written.')
HEAD_SOURCE = 'harness/pi/AGENTS-head.md'  # under the checkout: AGENTS.md's opening
OWN_ID = 'sinter/own.md'  # under the agent folder: the user's own text, appended raw below Sinter's
OVERRIDE = 'AGENTS.override.md'  # Pi reads it in place of AGENTS.md, in any case (design section 2)
LIMIT_NAME = 'RULES_LIMIT_BYTES in skills/sessions/skill/sessions_ag_text.py'
MOVE_LINE = 'Move: {source} -> {own} (your text; the new AGENTS.md ends with it)'
OVERRIDE_LINE = ('Warning: {path} exists, and Pi reads it in place of {agents}, so the rules Sinter writes do not '
                 'load: move its text into {own} and the file aside, then install again.')

LOWER_NAMES = ('AGENTS.MD', 'CLAUDE.md', 'CLAUDE.MD')  # Pi takes the first file there, AGENTS.md before these
UNREAD_LINE = ('Warning: Pi stops reading {path} once {agents} is there. To keep its text, put it into {own}, then '
               'install again.')


def agent_root(env) -> Path:
    """Pi's agent folder, there or not; Refusal when none can be named (PI_CODING_AGENT_DIR unusable, no sessions
    skill beside this sinterlib)."""
    module = pi_session.installer()  # pi_session.agent_dir's source, read here for the error's own words
    if module is None:
        raise Refusal(NO_AGENT_DIR.format(why=NO_SESSIONS_SKILL))
    try:
        return module.core.pi_agent_dir(env)
    except ValueError as error:
        raise Refusal(NO_AGENT_DIR.format(why=f'PI_CODING_AGENT_DIR is unusable: {error}')) from None


def _overlaps(one: Path, other: Path) -> bool:
    return one == other or one in other.parents or other in one.parents


def refuse_overlap(env, agent: Path, nothing: str = 'Nothing was written.') -> None:
    """Pi's agent folder must be Pi's own: never home or a folder holding it, nor equal to, inside or holding ~/.agents
    (the shared skills and their record), Claude's config folder, Codex's folder or Pi's state folder. Else Pi's record
    and skills would land on another tool's files. Resolved paths (links followed); Refusal ends with `nothing`."""
    agent = Path(agent).resolve()
    home = config.home_dir(env).resolve()
    if agent == home or agent in home.parents:
        raise Refusal(OVERLAP.format(path=posix(agent), what='is your home folder or holds it', nothing=nothing))
    module = pi_session.installer()
    others = [('~/.agents (the shared skills)', home / '.agents'),
              ("Claude Code's config folder", config.config_dir(env)),
              ("Codex's folder", config.harness_dirs(env, config.CODEX)[1])]
    if module is not None:
        others.append(("Sinter's Pi state folder", module.core.pi_state_dir(env)))
    for name, folder in others:
        if _overlaps(agent, Path(folder).resolve()):
            raise Refusal(OVERLAP.format(path=posix(agent), what=f'overlaps {name} ({posix(folder)})', nothing=nothing))


def record_file(env) -> Path | None:
    """<agent>/sinter/installed.json, there or not; None when no agent folder can be named. Never refuses."""
    agent, _ = pi_session.agent_dir(env)
    return None if agent is None else agent / RECORD_ID


def _plain(item_id: str) -> bool:
    """A relative `/` id: no `\\`, no drive, not absolute, no empty, `.` or `..` part."""
    if not item_id or '\\' in item_id or item_id.startswith('/') or PurePosixPath(item_id).is_absolute() \
            or PureWindowsPath(item_id).drive or PureWindowsPath(item_id).is_absolute():
        return False
    return all(part not in ('', '.', '..') for part in item_id.split('/'))


def inside(agent: Path, item_id: str) -> bool:
    """May install write or remove `item_id`? Only AGENTS.md or a plain id under PREFIXES, resolving (links followed)
    under that folder."""
    if not _plain(item_id):
        return False
    base = '.' if item_id == AGENTS else next((prefix for prefix in PREFIXES if item_id.startswith(prefix)), None)
    return base is not None and (agent / item_id).resolve().is_relative_to((agent / base).resolve())


def refuse_links(agent: Path, items: Iterable[str] = ()) -> None:
    """No write or removal through a link: SEEDS and every folder below the agent folder down to each id's parent. Its
    own parents are the user's: not checked."""
    folders = dict.fromkeys(agent / seed if seed else agent for seed in SEEDS)
    for item_id in items:
        folder = agent
        for part in PurePosixPath(item_id).parts[:-1]:
            folder = folder / part
            folders.setdefault(folder)
    for folder in folders:
        if config.is_link(folder):
            raise Refusal(f'{posix(folder)} is a symbolic link or junction: Sinter does not write through one. Move it '
                          'aside, then install.')


def refuse_outside(ctx, item_id: str, what: str) -> None:
    """plan.inside for Pi."""
    if not inside(Path(ctx.claude), item_id):
        raise Refusal(OUTSIDE.format(what=what, agent=posix(ctx.claude), item_id=item_id))


def rules_limit() -> int:
    """No Pi cap on AGENTS.md is known (design §9): Antigravity's rule-file limit stands in, one source."""
    from sinterlib import antigravity  # here: antigravity imports plan
    return antigravity._shared('RULES_LIMIT_BYTES')


def _paragraph(data: bytes) -> bytes:
    """`data` ending in a blank line (empty stays empty): the next part starts its own block."""
    return data if not data or data.endswith(b'\n\n') else data.rstrip(b'\n') + b'\n\n'


def _head(ctx) -> bytes:
    try:
        return (ctx.sinter / HEAD_SOURCE).read_bytes()
    except OSError:
        raise Refusal(f'{HEAD_SOURCE} is missing in {posix(ctx.sinter)}: the Pi install needs it. Nothing was '
                      'written.') from None


def sinter_wrote(ctx, data: bytes) -> bool:
    """`data` opens as Pi's head does: Sinter wrote it."""
    from sinterlib import codex_checks  # here: codex imports plan through antigravity
    return codex_checks.sinter_head(ctx, data, HEAD_SOURCE)


def with_stopped(ctx, record):
    """The record as the install judges it: plus each fenced file a stopped apply wrote that still holds those bytes,
    and an unrecorded AGENTS.md opening with Pi's head, each at its live sha. Never written."""
    import dataclasses
    from sinterlib import codex_checks
    from sinterlib import plan as planning
    agent = Path(ctx.claude)
    found = {item_id: sha for item_id, sha in codex_checks.stopped_files(ctx.data).items()
             if item_id not in record.files and inside(agent, item_id)
             and codex_checks.live_sha(agent, item_id) == sha}
    agents = agent / AGENTS
    if AGENTS not in record.files and AGENTS not in found and agents.is_file() and not agents.is_symlink() \
            and sinter_wrote(ctx, agents.read_bytes()):
        found[AGENTS] = planning.sha(agents.read_bytes())
    return dataclasses.replace(record, files={**record.files, **found}) if found else record


def own_move(ctx, record):
    """A foreign <agent>/AGENTS.md (present, not in the record, not Sinter's: with_stopped) -> its move to
    sinter/own.md (codex_checks.OwnMove); else None."""
    from sinterlib import codex_checks
    agent = Path(ctx.claude)
    source = agent / AGENTS
    if AGENTS in with_stopped(ctx, record).files or not source.is_file() or source.is_symlink():
        return None
    return codex_checks.OwnMove(source, agent / OWN_ID, source.read_bytes())


def refuse_own(ctx, record) -> None:
    """A foreign AGENTS.md while own.md holds other text: the move would lose one of them -> refuse."""
    from sinterlib import codex_checks
    move = own_move(ctx, record)
    if move is not None and (move.own.exists() or move.own.is_symlink()) \
            and not (move.own.is_file() and move.own.read_bytes() == move.data):
        raise Refusal(codex_checks.OWN_TAKEN.format(source=posix(move.source), own=posix(move.own)))


def _own(ctx) -> bytes:
    """<agent>/sinter/own.md's bytes, raw; absent while a foreign AGENTS.md waits for its move (written just before
    the apply) -> that file's bytes; else b''. There but unreadable: refused, as Codex's."""
    from sinterlib import plan as planning
    own = config.read_if_there(Path(ctx.claude) / OWN_ID)
    if own is not None:
        return own
    move = own_move(ctx, planning.load_record(ctx.data))
    return b'' if move is None else move.data


def _rules(ctx) -> bytes:
    """The list's rules as every tool gets them, naming Claude Code's folder where this machine has it."""
    from sinterlib import pi_skills  # here: it imports this module
    data = b''.join(pi_skills.rewritten(ctx, part, f'rules/{name}.md') for name, part in config.rule_parts(ctx))
    limit = rules_limit()
    if len(data) > limit:
        raise Refusal(f'The rules for Pi are {len(data):,} bytes, {len(data) - limit:,} over the {limit:,}-byte limit '
                      f'({LIMIT_NAME}): drop rules from "rules" in {config.context_list_label(ctx)}. Nothing was '
                      'written.')
    return data


def _agents(ctx) -> Want:
    own = _own(ctx)
    return Want(_paragraph(_head(ctx)) + _rules(ctx) + (b'\n' + own if own else b''), 'rules')


def override_file(agent: Path) -> Path | None:
    """An AGENTS.override.md in the agent folder, any case (Pi reads it in place of AGENTS.md); else None."""
    try:
        return next((path for path in sorted(agent.iterdir()) if path.name.lower() == OVERRIDE.lower()), None)
    except OSError:
        return None


def unread_files(agent: Path) -> list[Path]:
    """The user's rules under another name Pi reads only while no AGENTS.md is there."""
    agents = agent / AGENTS
    found = [agent / name for name in LOWER_NAMES if (agent / name).is_file()]
    return [path for path in found if not (agents.is_file() and path.samefile(agents))][:1]


def lines(ctx, move) -> list[str]:
    """The plan's and apply's own lines: the own.md move, the files Pi reads instead of AGENTS.md or no longer."""
    agent = Path(ctx.claude)
    out = []
    if move is not None:
        out.append(MOVE_LINE.format(source=posix(move.source), own=posix(move.own)))
    out += [UNREAD_LINE.format(path=posix(path), agents=posix(agent / AGENTS), own=posix(agent / OWN_ID))
            for path in unread_files(agent)]
    override = override_file(agent)
    if override is not None:
        out.append(OVERRIDE_LINE.format(path=posix(override), agents=posix(agent / AGENTS),
                                        own=posix(agent / OWN_ID)))
    return out


def desired(ctx) -> dict[str, Want]:
    """Agent-folder id -> Want, in write order: skills, the session extension, the full rule texts, AGENTS.md last."""
    from sinterlib import on_demand, pi_extension, pi_skills  # here: pi_skills imports this module
    full = {item_id: Want(pi_skills.rewritten(ctx, want.data, want.source), want.source)
            for item_id, want in on_demand.files(ctx).items()}
    return {**pi_skills.wants(ctx), **pi_extension.wants(ctx), **full, AGENTS: _agents(ctx)}
