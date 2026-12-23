"""Usage levels: their names and order, the agents rule's row set each one keeps, and the rule text each one replaces.
Imports nothing from sinterlib: the startup notice's copy loads it before every module that needs it."""
from __future__ import annotations

from dataclasses import dataclass

LEVELS = ('economy', 'standard', 'full', 'extended')  # in order: position + 1 = the board marker's number
BLOCK = {'economy': 'standard', 'standard': 'standard', 'full': 'full', 'extended': 'extended'}  # its row set


@dataclass(frozen=True)
class Pair:
    """Text one shipped rule holds once (`old`, LF line breaks) and what these levels' machines read instead."""
    rule: str
    levels: tuple[str, ...]
    old: str
    new: str


ONE_REVIEW = ('economy', 'standard')  # one review per job, at its end

PAIRS: tuple[Pair, ...] = (
    # Keeps `Sessions run ... at <word> effort`: profile_tier.SESSIONS_EFFORT reads it.
    Pair('agents', ('economy',),
         '`standard` tier (Pro, Max 5x, Team standard): Sessions run the newest Opus (`opus`) at medium effort.',
         '`economy` tier (Pro): Sessions run Sonnet (`sonnet`) at high effort.'),
    # Pro is economy's; no tier keeps the shipped line.
    Pair('agents', ('standard',),
         '`standard` tier (Pro, Max 5x, Team standard)', '`standard` tier (Max 5x, Team standard)'),
    Pair('agents', ONE_REVIEW,
         """\
- Feature review and final review stay. Feature = the tasks that deliver one
  usable step: a plan's `Feature: <name>: T1, T2, ...` lines (every task in one; plan review checks them); unmarked ->
  the whole plan is one, its final review the feature review. Jobs built from one spec or handover outside a plan = one
  feature: the session landing the last reviews their combined diff. A feature review runs once its last task is done,
  on their whole diff less risky tasks already reviewed; the last feature's review folds into the final review (its
  findings fixed in the final review's one pass). Task
  review only for a risky task (history, data, deployments, security, concurrency and timing), right after it.
  Overrides subagent-driven-development's review after every task. A review reads the record lines (`testing.py status
  --json`), never re-runs; code-shape findings: only FAIL/WARN the job caused.
""",
         """\
- One review per job, at its end, on its whole diff less risky tasks already reviewed: the "Review of one feature" row.
  Below, "feature review" and "final review" both mean it; a landing before the job's end starts none. Feature = the
  tasks that deliver one usable step: a plan's `Feature: <name>: T1, T2, ...` lines (every task in one; plan review
  checks them); unmarked -> the whole plan is one, its final review the feature review. Jobs built from one spec or
  handover count as one job here: one review of their combined diff, by the session landing the last. Task
  review only for a risky task (history, data, deployments, security, concurrency and timing), right after it.
  Overrides subagent-driven-development's review after every task. A review reads the record lines (`testing.py status
  --json`), never re-runs; code-shape findings: only FAIL/WARN the job caused.
"""),
    # Else two rows claim the one review.
    Pair('agents', ONE_REVIEW, ', or final whole-branch review, the most demanding work included', ''),
    Pair('agents', ONE_REVIEW,
         '`xhigh` only: final review of risky work; the riskiest work', '`xhigh` only: the riskiest work'),
    Pair('agents', ('economy',), '`modelSettings.opus.effortLevel`', '`modelSettings.sonnet.effortLevel`'),
    *(Pair('compacting', (level,), '`settings/shared.json`', f'`settings/levels/{level}.json`')
      for level in ('economy', 'standard', 'extended')),
)


def number(level: str) -> int:
    return LEVELS.index(level) + 1


def apply_pairs(rule: str, data: bytes, level: str | None) -> bytes:
    """`data` (rule `rule`, LF) with `level`'s text in place; ValueError when an old text is not there exactly once."""
    for pair in PAIRS:
        if pair.rule != rule or level not in pair.levels:
            continue
        old = pair.old.encode('utf-8')
        if data.count(old) != 1:
            raise ValueError(f'{data.count(old)} times in rule {rule}, not once: {pair.old[:60]!r}')
        data = data.replace(old, pair.new.encode('utf-8'))
    return data


def settings_file(level: str | None) -> str | None:
    """The level's settings laid over settings/shared.json, from Sinter's folder; None: shared.json alone."""
    return None if level in (None, 'full') else f'settings/levels/{level}.json'
