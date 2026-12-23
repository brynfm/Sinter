"""Choose and assemble rule sections, including the machine's profile and its own instructions."""
from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from sinterlib import contribute as contributing
from sinterlib import levels
from sinterlib.old_install import reading

if TYPE_CHECKING:  # config re-exports the rule API, so import its runtime helpers only inside functions
    from sinterlib.config import Context

HEADING_LINE = re.compile(r'#{1,2} ')
OWN_RULES_FILE = 'own.md'  # <claude>/sinter/own.md: the machine's own part of CLAUDE.md (E-F2)
OWN_PART = 'own'  # its name among rule_parts
SANDBOX_RULE = 'sandbox'  # rules/sandbox.md: how to work when Bash is sandboxed (CIDE #21)
# Review A-F9: rule `profile` = no rules/ file; rendered from the list's "profile" (who the user is, plan tier,
# languages), so no per-person text is tracked. A missing field -> its generic line; a missing tier -> standard.
PROFILE_RULE, PROFILE_HEADING = 'profile', '# Profile'
PROFILE_READERS = ('agents', 'working-with-the-user', 'languages')  # rules pointing at it: a list naming one gets it
TIERS = levels.LEVELS  # the values of the profile's "tier"
AGENTS_RULE = 'agents'
# rules/agents.md's row sets, in its order; a machine with a tier gets only its own (levels.BLOCK). Block = marker line
# .. line before the next marker; standard, the last: .. first blank line after its table
TIER_MARKERS = {'extended': b'`extended` tier', 'full': b'`full` tier', 'standard': b'`standard` tier'}
TIER_CHOICES = ' or '.join(f'"{tier}"' for tier in TIERS)
PROFILE_SHAPE = f'{{"reviews_code": true or false, "tier": {TIER_CHOICES}, "languages": ["Python", ...]}}'
REVIEWS_CODE_LINES = {
    False: ('The user does not write or review code, nor long technical documents. Done = proven by checks Claude ran '
            'and read\n  (tests, build, gates); anything else is reported as unverified. Never ask the user to review '
            'code. A spec or plan:\n  after its independent review, ask the user to review it (plain-words summary, '
            'file linked); in a project\n  switched to autonomous mode its lead approves instead.'),
    True: ("The user reads code. Done = proven by checks Claude ran and read; anything else is reported as unverified. "
           "At a\n  job's close, point them at the diff and the review file. A spec or plan: after its independent "
           "review, ask them\n  to review it; in a project switched to autonomous mode its lead approves instead."),
    None: ('Unknown whether the user reviews code: treat them as not reviewing it (Done = proven by checks Claude ran '
           'and\n  read; anything else is reported as unverified; never ask them to review code; a spec or plan goes '
           'to them\n  after its independent review, except in autonomous mode) until they say they do.'),
}
GENERIC_LANGUAGES_LINE = 'Languages: those the project already uses; ask before a new one.'


def with_sandbox_rule(machine: dict, source: str | None) -> tuple[dict, str | None]:
    """The machine with rules/sandbox.md added when `source` found a sandbox its list does not name: last, but before
    the contribute rule; the source then, else None."""
    rules = list(machine.get('rules', []))
    if source is None or SANDBOX_RULE in rules:
        return machine, None
    at = rules.index(contributing.CONTRIBUTE_RULE) if contributing.CONTRIBUTE_RULE in rules else len(rules)
    return {**machine, 'rules': [*rules[:at], SANDBOX_RULE, *rules[at:]]}, source  # contribute stays last (j376)


def with_profile_rule(machine: dict) -> tuple[dict, bool]:
    """Review I1: a list from before A-F9 names rules that point at the profile, not the profile: it goes first, as
    the lists put it; (machine, whether added)."""
    rules = list(machine.get('rules', []))
    if PROFILE_RULE in rules or not set(PROFILE_READERS) & set(rules):
        return machine, False
    return {**machine, 'rules': [PROFILE_RULE, *rules]}, True


def split_parts(text: str) -> list[tuple[str, str]]:
    """(heading line, section text) at each `#`/`##` heading outside a code fence; text before the first heading
    is a part with heading ''. Joining the texts gives `text` back."""
    parts, current, heading, fenced = [], [], '', False
    for line in text.splitlines(keepends=True):
        if line.startswith('```'):
            fenced = not fenced
        elif not fenced and HEADING_LINE.match(line):
            if current:
                parts.append((heading, ''.join(current)))
            heading, current = line.rstrip('\r\n'), []
        current.append(line)
    if current:
        parts.append((heading, ''.join(current)))
    return parts


def rule_parts(ctx: Context) -> list[tuple[str, bytes]]:
    """(rule name, its bytes with CRLF -> LF), in the list's order."""
    from sinterlib.config import Refusal, posix
    parts, tier = [], machine_profile(ctx).get('tier')
    for name in ctx.machine.get('rules', []):
        if name == PROFILE_RULE:
            parts.append((name, render_profile(ctx)))
            continue
        path = ctx.sinter / 'rules' / f'{name}.md'
        try:
            data = path.read_bytes().replace(b'\r\n', b'\n')
        except OSError:
            raise Refusal(f'Rule part "{name}" is missing: {posix(path)}.') from None
        if name == AGENTS_RULE:
            data = agents_for_tier(data, tier, path)
        try:
            data = levels.apply_pairs(name, data, tier)
        except ValueError:
            raise Refusal(f'Rule "{name}" no longer holds the text level "{tier}" replaces. Nothing was '
                          'written.') from None
        parts.append((name, data))
    own = own_rules(ctx)
    if own is not None:
        if parts and not parts[-1][1].endswith(b'\n'):  # its first heading starts a line
            parts[-1] = (parts[-1][0], parts[-1][1] + b'\n')
        data = own.read_bytes().replace(b'\r\n', b'\n')
        check_own_rules(own, data.decode('utf-8'))
        parts.append((OWN_PART, data))
    return parts


def agents_for_tier(data: bytes, tier: str | None, path: Path | None = None) -> bytes:
    """The agents rule with only the tier's row set; `tier` None -> without the extended one, no other machine's. A rule
    with no extended block (an older or own copy) serves every other tier. Refusal when a cut would not be sure."""
    from sinterlib.config import Refusal, posix
    starts = {name: data.find(b'\n' + marker) + 1 for name, marker in TIER_MARKERS.items()}  # 0: no such line
    if tier is None and not starts['extended']:
        return data
    kept = levels.BLOCK[tier] if tier else None
    aim = f'keep only the "{tier}" row set' if tier else 'leave out the `extended` row set'
    needed = [name for name in TIER_MARKERS if name == 'full' or starts[name] or
              (tier is not None and name in ('standard', kept))]
    for name in needed:
        if not starts[name]:
            where = f' in {posix(path)}' if path else ''
            raise Refusal(f'The agents rule has no line starting "{TIER_MARKERS[name].decode()}"{where}: cannot {aim}. '
                          'Nothing was written.')
    for name, following in zip(needed, needed[1:]):
        if starts[following] < starts[name]:
            raise Refusal(f'The agents rule holds its `{following}` row set before its `{name}` one: cannot {aim}. '
                          'Nothing was written.')
    ends = {name: starts[following] for name, following in zip(needed, needed[1:])}
    if tier is not None and kept != 'standard':
        ends['standard'] = _table_end(data, starts['standard'], aim)
    for name in reversed(needed):  # from the end: the earlier starts stay true
        if name != kept and (tier is not None or name == 'extended'):
            data = data[:starts[name]] + data[ends[name]:]
    return data


def _table_end(data: bytes, start: int, aim: str) -> int:
    """Past the blank line after the table right below the `standard` marker line at `start`."""
    from sinterlib.config import Refusal
    header_end = data.find(b'\n\n', start)
    if header_end < 0 or not data.startswith(b'|', header_end + 2):  # else the cut would run on into the shared text
        raise Refusal(f'The agents rule has no table right after its `standard` tier line: cannot {aim}. Nothing was '
                      'written.')
    blank = data.find(b'\n\n', header_end + 2)  # the newline ending the table's last row
    return len(data) if blank < 0 else blank + 2


def machine_profile(ctx: Context) -> dict:
    """The list's "profile", checked field by field; {} when it has none (every line generic)."""
    from sinterlib.config import context_list_label
    return check_profile(ctx.machine.get('profile', {}), context_list_label(ctx))


def check_profile(profile, label: str) -> dict:
    from sinterlib.config import Refusal
    problem = None
    unknown = sorted(set(profile) - {'reviews_code', 'tier', 'languages'}) if isinstance(profile, dict) else []
    if not isinstance(profile, dict):
        problem = 'it must be an object'
    elif unknown:
        problem = f'"{unknown[0]}" is no profile field'
    elif 'reviews_code' in profile and not isinstance(profile['reviews_code'], bool):
        problem = '"reviews_code" must be true or false'
    elif 'tier' in profile and profile['tier'] not in TIERS:
        problem = f'"tier" must be {TIER_CHOICES}'
    elif 'languages' in profile and not (isinstance(profile['languages'], list) and profile['languages'] and all(
            isinstance(each, str) and each.strip() for each in profile['languages'])):
        problem = '"languages" must be a list of language names'
    if problem:
        raise Refusal(f'"profile" in {label}: {problem} ({PROFILE_SHAPE}). Nothing was written.')
    return profile


def render_profile(ctx: Context) -> bytes:
    """The profile rule's text; its tier line only where the list has the agents rule it points at."""
    profile = machine_profile(ctx)
    lines = [PROFILE_HEADING, '', f'- {REVIEWS_CODE_LINES[profile.get("reviews_code")]}']
    if 'agents' in ctx.machine.get('rules', []):
        lines.append(f'- Plan tier: {profile.get("tier", "standard")}: use that row set in the agents rule.')
    languages = profile.get('languages')
    lines.append(f'- Languages the user knows: {", ".join(languages)}. No other language from thin air.' if languages
                 else f'- {GENERIC_LANGUAGES_LINE}')
    return ('\n'.join(lines) + '\n\n').encode('utf-8')


def check_own_rules(own: Path, text: str) -> None:
    """Review I2: text above own.md's first heading would join the last rule's section in CLAUDE.md, so adopt would
    send it into Sinter's shared rules/ and drop it from own.md: refused where own.md is read."""
    from sinterlib.config import Refusal, posix
    if text.strip() and split_parts(text)[0][0] == '':
        raise Refusal(f'{posix(own)} has text before its first heading: start it with a "# " heading.')


def own_rules(ctx: Context) -> Path | None:
    """E-F2: <claude>/sinter/own.md, the machine's own global instructions, ending its CLAUDE.md; Claude Code only. Never
    in the record, never written or removed by install; None when absent (CLAUDE.md then as before, byte for byte)."""
    from sinterlib.config import CLAUDE
    if ctx.harness != CLAUDE or ctx.data is None:
        return None
    path = reading(ctx.data / 'sinter' / OWN_RULES_FILE)
    return path if path.is_file() else None


def assemble_rules(ctx: Context) -> bytes:
    return b''.join(data for _, data in rule_parts(ctx))
