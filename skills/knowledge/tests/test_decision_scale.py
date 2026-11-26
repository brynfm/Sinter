"""Scale (full tier, target knowledge-scale): `find_decisions` over a library of 500 generated decision notes stays
well under the 5 s a session's start-of-task lookup may cost."""
import random
import time

import knowledge_search as search

WORDS = ('logo board hosting vps mascot artist pace usage review model mobile app kubernetes server cloud brand '
         'colour font layout sidebar install backup routine budget test plan agent skill hook mod chat').split()


def test_find_decisions_at_500_generated_notes(note, project):
    chooser = random.Random(194)
    for number in range(500):
        title = ' '.join(chooser.sample(WORDS, 5))
        note(f'decisions/2026-11-01-n{number:03d}', f'{title} decided.', f'# {title}\n## Decision\nx\n## Why\ny\n',
             kind='decision', decided='2026-11-01', decided_by='owner', status='current',
             tags=chooser.sample(WORDS, 3))
    started = time.perf_counter()
    hits = search.find_decisions(project, 'mascot artist hosting')
    seconds = time.perf_counter() - started
    print(f'find_decisions over 500 notes: {seconds:.3f} s')
    assert len(hits) == search.DECISION_LIMIT
    assert seconds < 5
