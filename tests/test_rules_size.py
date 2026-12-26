"""Word ceiling on the shipped rules: every session and agent loads them, so a rule that adds words cuts as many elsewhere
(docs/knowledge/decisions/2026-12-16-rules-cleanup-approved-word-ceiling-on-the-shipped-rules.md). Counted: the most
words one machine gets at every start, every rule file rendered for its level or for none; the full texts under
rules/on-demand/ are read when needed and not counted
(docs/knowledge/decisions/2026-12-19-usage-levels-economy-standard-full-extended-window-per-level.md)."""
from dataclasses import replace

from helpers import ROOT
from sinterlib import config, levels

CEILING_WORDS = 1450  # raised only on the owner's yes
SLACK_WORDS = 100  # a cut larger than this lowers the ceiling, so it cannot be spent again unseen


def test_the_shipped_rules_stay_under_the_word_ceiling():
    context = config.load(ROOT, {'USERPROFILE': 'C:/Users/X'}, 'windows')
    names = [path.stem for path in sorted((ROOT / 'rules').glob('*.md'))]
    words = {}
    for level in (None, *levels.LEVELS):
        machine = {**context.machine, 'rules': names, 'profile': {'tier': level} if level else {}}
        words[level] = {name: len(data.split()) for name, data in config.rule_parts(replace(context, machine=machine))}
    level = max(words, key=lambda each: sum(words[each].values()))
    total = sum(words[level].values())
    assert total <= CEILING_WORDS, (f'a machine at level {level} gets {total} words, ceiling {CEILING_WORDS}: cut '
                                    f'{total - CEILING_WORDS} elsewhere in the rules; only the owner raises it. '
                                    f'Per file: {words[level]}')
    assert total >= CEILING_WORDS - SLACK_WORDS, f'one machine gets {total} words at most: lower CEILING_WORDS to that'
