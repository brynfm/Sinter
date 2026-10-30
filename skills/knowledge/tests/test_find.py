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
