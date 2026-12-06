"""Tests for `find` (j227 T2): ranked lines over notes, glossary entries and area-file headings."""
import knowledge
import knowledge_search as search


def find(capsys, *words, limit=None):
    argv = ['find', *words] + ([] if limit is None else ['--limit', str(limit)])
    code = knowledge.main(argv)
    return code, capsys.readouterr().out.splitlines()


def test_find_ranks_title_over_body(note, capsys):
    note('other', 'Other note.', '# Other\nvault is mentioned once here.\n')
    note('vault-ha', 'Run Vault HA.', '# Vault HA\nThree voters.\n')
    code, lines = find(capsys, 'vault')
    assert code == 0
    assert lines == ['docs/knowledge/vault-ha.md -- Run Vault HA. -- -', 'docs/knowledge/other.md -- Other note. -- -']


def test_find_glossary_entry_hit(write, capsys):
    write('docs/knowledge/glossary.md',
          '# Glossary\n\n- **held ground** -- a point a faction owns; defined in docs/a.md\n- **quorum** -- voters\n')
    code, lines = find(capsys, 'held')
    assert code == 0
    assert lines == ['docs/knowledge/glossary.md#held ground -- a point a faction owns; defined in docs/a.md']


def test_find_area_heading_hit(write, capsys):
    write('.claude/rules/areas/net.md',
          '---\npaths: "src/net/**"\n---\n# Net\nintro\n## Never trust client time\nuse the server clock\n')
    code, lines = find(capsys, 'client', 'time')
    assert code == 0
    assert lines[0] == '.claude/rules/areas/net.md#Never trust client time'


def test_find_indexes_doctrine_files_that_have_paths(write, capsys):
    write('.claude/rules/doctrine/perf.md', '---\npaths:\n  - "Scripts/perf*.ps1"\n---\n## Quiesce the machine\ntext\n')
    assert find(capsys, 'quiesce')[1] == ['.claude/rules/doctrine/perf.md#Quiesce the machine']


def test_find_plural_and_camel(note, capsys):
    note('etcd-quorum', 'Raft majority.', '# etcd quorum\nvoters\n')
    note('health', 'Health pool.', '# FHealthPool\nthe struct\n')
    assert find(capsys, 'quorums')[1] == ['docs/knowledge/etcd-quorum.md -- Raft majority. -- -']
    assert find(capsys, 'health pool')[1][0].startswith('docs/knowledge/health.md')
    assert find(capsys, 'pools', 'FBS')[1][0].startswith('docs/knowledge/health.md')


def test_find_never_prints_body(note, capsys):
    note('x', 'Quorum rules.', '# Quorum\nSECRETBODYSENTENCE appears only in the body.\n', checked='2026-10-17')
    code = knowledge.main(['find', 'secretbodysentence'])
    out = capsys.readouterr().out
    assert code == 0
    assert out == 'docs/knowledge/x.md -- Quorum rules. -- 2026-10-17\n'
    assert 'SECRETBODYSENTENCE' not in out


def test_find_nothing_exit_1(note, capsys):
    note('x', 'Something.', '# X\n')
    code = knowledge.main(['find', 'zzz'])
    assert (code, capsys.readouterr().out) == (1, 'nothing found: zzz\n')


def test_find_with_no_library_or_only_punctuation_finds_nothing(project, capsys):
    assert knowledge.main(['find', 'quorum']) == 1
    assert capsys.readouterr().out == 'nothing found: quorum\n'
    assert knowledge.main(['find', '!!!']) == 1
    assert capsys.readouterr().out == 'nothing found: !!!\n'


def test_find_joins_several_words_like_one_quoted_phrase(note, capsys):
    note('vault-ha', 'Run Vault HA.', '# Vault HA\n')
    assert find(capsys, 'vault', 'ha') == find(capsys, 'vault ha') == (
        0, ['docs/knowledge/vault-ha.md -- Run Vault HA. -- -'])


def test_find_limit_default_eight_and_override(note, capsys):
    for number in range(10):
        note(f'n{number:02d}', 'Same words.', '# Same\n')
    assert len(find(capsys, 'same')[1]) == 8
    assert len(find(capsys, 'same', limit=3)[1]) == 3
    assert len(find(capsys, 'same', limit=20)[1]) == 10


def test_equal_scores_sort_by_line(note, capsys):
    for name in ('c', 'a', 'b'):
        note(name, 'Same words.', '# Same\n')
    assert [line.split(' -- ')[0] for line in find(capsys, 'same')[1]] == [
        'docs/knowledge/a.md', 'docs/knowledge/b.md', 'docs/knowledge/c.md']


def test_a_rule_file_without_paths_is_not_indexed(write, capsys):
    write('.claude/rules/knowledge.md', '# Knowledge\n## Zyxwv rule\nloaded in every session anyway\n')
    assert find(capsys, 'zyxwv') == (1, ['nothing found: zyxwv'])


def test_generated_index_and_glossary_file_are_not_note_hits(write, note, capsys):
    note('real', 'Quorum facts.', '# Quorum\n')
    write('docs/knowledge/INDEX.md', '# Knowledge index\n\n- docs/knowledge/real.md -- Quorum facts. -- -\n')
    write('docs/knowledge/glossary.md', '# Glossary\n\n- **vote** -- a quorum member\n')
    lines = find(capsys, 'quorum')[1]
    assert [line.split(' -- ')[0] for line in lines] == ['docs/knowledge/real.md', 'docs/knowledge/glossary.md#vote']


def test_a_note_outside_the_frontmatter_subset_is_still_found(write, capsys):
    write('docs/knowledge/odd.md', '---\ndescription: ok\ntags:\n  - a\n---\n# Odd quorum\n')
    write('docs/knowledge/none.md', '# Bare quorum\nno frontmatter\n')
    lines = find(capsys, 'quorum')[1]
    assert sorted(line.split(' -- ')[0] for line in lines) == ['docs/knowledge/none.md', 'docs/knowledge/odd.md']
    assert 'docs/knowledge/none.md -- - -- -' in lines


def test_a_rarer_word_counts_for_more(note, capsys):
    note('rare-hit', 'x', '# Doc\nrareword\n')
    note('common-hit', 'x', '# Doc\ncommonword\n')
    note('common-too', 'x', '# Doc\ncommonword\n')
    lines = find(capsys, 'commonword', 'rareword')[1]
    assert lines[0].startswith('docs/knowledge/rare-hit.md')


def test_repeating_a_word_in_the_body_does_not_outrank_a_title_hit(note, capsys):
    note('stuffed', 'x', '# Doc\n' + 'vault ' * 40 + '\n')
    note('titled', 'x', '# Vault\nshort\n')
    assert find(capsys, 'vault')[1][0].startswith('docs/knowledge/titled.md')


def test_tokens_split_camel_case_and_separators_and_strip_plurals():
    tokens = search.tokens
    assert tokens('FHealthPool') == ['f', 'health', 'pool']
    assert tokens('held_ground-HQ.v2') == ['held', 'ground', 'hq', 'v2']
    assert tokens('quorums queries ties class status gas') == ['quorum', 'query', 'tie', 'class', 'statu', 'gas']
    assert tokens('Queries') == ['query'] and tokens('') == [] and tokens('  --  ') == []
    assert tokens('Café déjà') == ['café', 'déjà']


def test_search_returns_hits_with_scores_best_first(note, project):
    note('a', 'x', '# Vault\n')
    note('b', 'x', '# Other\nvault\n')
    hits = search.search(project, 'vault')
    assert [hit.line.split(' -- ')[0] for hit in hits] == ['docs/knowledge/a.md', 'docs/knowledge/b.md']
    assert hits[0].score > hits[1].score > 0
    assert search.search(project, 'vault', limit=1) == hits[:1]


# --- find --decisions (j194) ----------------------------------------------------------------------------------------

def decision(note, name, title, description=None, tags=(), body='', **fields):
    """docs/knowledge/decisions/<name>.md: a decision note titled `title`, its description the title unless given."""
    values = {'kind': 'decision', 'decided': '2026-11-20', 'decided_by': 'owner', 'status': 'current',
              'tags': list(tags), **fields}
    return note(f'decisions/{name}', description or title, f'# {title}\n## Decision\nx\n## Why\ny\n{body}',
                **values)


def paths(hits):
    return [hit.line.split(' -- ')[0].rsplit('/', 1)[-1] for hit in hits]


CORPUS = {
    '2026-11-01-logo-fox': ('logo uses the blue fox mark', ['branding', 'logo']),
    '2026-11-02-defer-mobile-app': ('defer the mobile app', ['mobile', 'app']),
    '2026-11-03-one-vps': ('hosting on a single vps not kubernetes', ['hosting', 'infrastructure']),
    '2026-11-04-opus-reviews': ('plan reviews run on opus', ['model', 'review']),
    '2026-11-05-pace-only': ('board shows usage pace only', ['usage', 'pace']),
    '2026-11-06-artist-brief': ('artist brief for the mascot', ['mascot', 'art']),
}


def test_find_decisions_lists_only_decision_notes(note, project):
    note('plain-logo', 'Logo file formats.', '# Logo formats\n')
    decision(note, 'logo', 'Logo uses the blue fox')
    assert paths(search.find_decisions(project, 'logo')) == ['logo.md']
    assert search.find_decisions(project, 'formats') == []


def test_a_topic_decided_three_times_lists_the_current_note_first(note, project):
    base = 'docs/knowledge/decisions/'
    decision(note, '2026-01-01-a', 'hosting on a single vps', status='superseded',
             superseded_by=f'{base}2026-02-01-b.md')
    decision(note, '2026-02-01-b', 'hosting on a single vps', status='superseded',
             superseded_by=f'{base}2026-03-01-c.md', supersedes=f'{base}2026-01-01-a.md')
    decision(note, '2026-03-01-c', 'hosting on a single vps', supersedes=f'{base}2026-02-01-b.md')
    hits = search.find_decisions(project, 'single vps hosting')
    assert paths(hits) == ['2026-03-01-c.md', '2026-01-01-a.md', '2026-02-01-b.md']
    assert hits[0].score == hits[1].score / search.SUPERSEDED_FACTOR
    assert search.DECISION_LIMIT == 3 and 0 < search.SUPERSEDED_FACTOR < 1


def test_a_title_of_common_and_template_words_finds_no_decision(note, project):
    for name, (title, tags) in CORPUS.items():
        decision(note, name, title, tags=tags)
    assert 'thi' in search.STOPWORDS and 'option' in search.STOPWORDS  # tokenised as the query is
    assert search.find_decisions(project, 'fix the plan and update the job for the next task') == []
    zeppelin = 'fix the zeppelin for the next task'  # review T1-m1: one real word, in no title or tag
    assert set(search.tokens(zeppelin)) - search.STOPWORDS == {'zeppelin'}
    assert search.find_decisions(project, zeppelin) == []
    assert paths(search.find_decisions(project, 'board shows'))[0] == '2026-11-05-pace-only.md'
    assert search.find_decisions(project, 'why the decision options where') == []
    assert paths(search.find_decisions(project, 'redo the logo marks'))[0] == '2026-11-01-logo-fox.md'
    assert paths(search.find_decisions(project, 'mascot artwork')) == ['2026-11-06-artist-brief.md']


def test_one_description_word_is_not_enough_but_two_are(note, project):
    decision(note, 'a', 'Hosting choice', description='One small server in the cloud, no cluster.')
    assert search.find_decisions(project, 'cloud') == []
    assert paths(search.find_decisions(project, 'cloud server')) == ['a.md']
    assert paths(search.find_decisions(project, 'hosting')) == ['a.md']


def test_decision_scoring_ignores_headings_and_body(note, project):
    decision(note, 'a', 'Logo uses the blue fox', body='## Zebra heading\nquokka in the body\n')
    assert search.find_decisions(project, 'quokka') == []
    assert search.find_decisions(project, 'zebra') == []
    assert search.search(project, 'quokka') != []  # plain find still reads the body


def test_find_decisions_cli_prints_the_miss_line(note, capsys):
    for number in range(5):
        decision(note, f'n{number}', f'Logo rule {number}')
    note('plain', 'Logo formats.', '# Logo\n')
    code, lines = find(capsys, '--decisions', 'logo')
    assert code == 0 and len(lines) == 3 and all('/decisions/' in line for line in lines)
    assert len(find(capsys, '--decisions', 'logo', limit=4)[1]) == 4
    assert len(find(capsys, 'logo')[1]) == 6
    assert find(capsys, '--decisions', 'zzz', 'words') == (1, ['no decision found: zzz words'])


# --- archive (j343) -------------------------------------------------------------------------------------------------

def test_an_archived_note_is_in_no_find_no_find_decisions_and_no_index(note, project, capsys):
    note('archive/old-vault', 'Archived vault note.', '# Old vault\n')
    decision(note, 'current-vault', 'Vault runs three voters', tags=['vault'])
    note('archive/decisions/2026-11-01-vault-approval', 'Vault plan approved.',
         '# Vault plan approved\n## Decision\nx\n## Why\ny\n', kind='decision', decided='2026-11-01',
         decided_by='owner', status='current', tags=['vault'])
    code, lines = find(capsys, 'vault')
    decided = paths(search.find_decisions(project, 'vault voters approved'))
    knowledge.main(['index'])
    index = (project / 'docs/knowledge/INDEX.md').read_text(encoding='utf-8')
    assert (code, [line.split(' -- ')[0] for line in lines], decided, 'archive/' in index, 'current-vault' in index) \
        == (0, ['docs/knowledge/decisions/current-vault.md'], ['current-vault.md'], False, True)
