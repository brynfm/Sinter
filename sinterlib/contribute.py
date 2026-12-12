"""j376: contributing back to Sinter is opt-in. Install asks once; the answer lives in the install record
(`contribute`: "yes" | "no"; absent or any other value = unanswered = off). Yes -> rules/contribute.md joins CLAUDE.md
last; never named by a machine list (a list ships to strangers; the plain --machine path has no local list)."""
from pathlib import Path

CONTRIBUTE_RULE = 'contribute'  # rules/contribute.md
HEADING = '# Contributing back to Sinter'  # its first heading: adopt never takes the section
ANSWERS = ('yes', 'no')
NOT_ADOPTED = 'Not adopted: the contributing section follows install --contribute yes|no'
# People read it (install's plan and apply); an installing AI asks it as written (setup-sinter step 5)
QUESTION = ('Contribute back to Sinter? Off until you answer. Yes: when Claude notices a problem with Sinter, or a '
            'lesson for its stacks catalog, it writes a short note on this computer or offers to write one, using '
            'some of your Claude usage. Nothing is posted unless you say yes to that one note. No: Claude does none '
            'of this unless you ask. Answer once: add --contribute yes or --contribute no to this command; change it '
            'later the same way. An AI installing for you asks you; it never answers for you.')


def answer(flag, record) -> str:
    """'yes' or 'no': install --contribute, else the record's; '' = unanswered (off)."""
    for given in (flag, getattr(record, 'contribute', None)):
        if isinstance(given, str) and given in ANSWERS:
            return given
    return ''


def with_rule(machine: dict, given: str, label: str) -> dict:
    """The machine with rules/contribute.md last on a yes; a list naming it is refused (`label`: the list that does)."""
    rules = list(machine.get('rules', []))
    if CONTRIBUTE_RULE in rules:
        from sinterlib.config import Refusal  # here: config imports this module (a cycle at the top)
        raise Refusal(f'{label} names rule "{CONTRIBUTE_RULE}": it is set by install --contribute yes|no, never by a '
                      'machine list; remove it. Nothing was written.')
    return {**machine, 'rules': [*rules, CONTRIBUTE_RULE]} if given == 'yes' else machine


def without_rule(rules: list) -> tuple[bool, list]:
    """(whether `rules` holds the contributing rule, the rest): adopt never saves it in a list's order."""
    return CONTRIBUTE_RULE in rules, [name for name in rules if name != CONTRIBUTE_RULE]


def adopt_lines(on: bool, chunks: list, rule: Path) -> list:
    """Adopt's word on a live CLAUDE.md's contributing sections (`chunks`); it never writes them anywhere. None when one
    section, unchanged, on a yes machine; else NOT_ADOPTED (changed, deleted on a yes machine, hand-added on a no one)."""
    if on and chunks == [rule.read_text(encoding='utf-8')]:
        return []
    return [NOT_ADOPTED] if on or chunks else []
