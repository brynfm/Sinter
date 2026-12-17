"""Word ceiling on the shipped rules: every session and agent loads them, so a rule that adds words cuts as many elsewhere
(docs/knowledge/decisions/2026-12-16-rules-cleanup-approved-word-ceiling-on-the-shipped-rules.md)."""
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / 'rules'
CEILING_WORDS = 5518  # raised only on the owner's yes (2026-12-17: disk paragraph in heavy-work.md)
SLACK_WORDS = 100  # a cut larger than this lowers the ceiling, so it cannot be spent again unseen


def test_the_shipped_rules_stay_under_the_word_ceiling():
    words = {path.name: len(path.read_text(encoding='utf-8').split()) for path in sorted(RULES.rglob('*.md'))}
    total = sum(words.values())
    assert total <= CEILING_WORDS, (f'rules/ holds {total} words, ceiling {CEILING_WORDS}: cut {total - CEILING_WORDS} '
                                    f'elsewhere in the rules; only the owner raises the ceiling. Per file: {words}')
    assert total >= CEILING_WORDS - SLACK_WORDS, f'rules/ holds {total} words: lower CEILING_WORDS to that'
