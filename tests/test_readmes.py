"""j90: the READMEs a person follows send them to headings and steps that exist, under Sinter's names."""
import re

from helpers import ROOT


def headings(path) -> set:
    return {line[3:].strip() for line in path.read_text(encoding='utf-8').splitlines() if line.startswith('## ')}


def numbered_steps(path) -> set:
    return {int(found) for found in re.findall(r'^(\d+)\. ', path.read_text(encoding='utf-8'), flags=re.MULTILINE)}


def test_mods_and_sessions_readmes_carry_sinters_names():
    # Review A-F15: titles from before the merge into Sinter (ClaudeMods, ClaudeSessions)
    assert (ROOT / 'mods' / 'README.md').read_text(encoding='utf-8').splitlines()[0] == '# Sinter mods'
    assert (ROOT / 'skills' / 'sessions' / 'README.md').read_text(encoding='utf-8').splitlines()[0] == \
        '# Sinter sessions skill'


def test_every_heading_and_step_the_mods_readme_names_exists():
    # Review A-F15: "A new machine" and "README step 5" pointed at a heading and a step that were gone.
    page = ROOT / 'mods' / 'README.md'
    text = ' '.join(page.read_text(encoding='utf-8').split())
    named = re.findall(r'"([^"]+)" in `(\.\./[\w.-]+\.md)`', text)
    steps = re.findall(r'`(\.\./[\w.-]+\.md)` step (\d+)', text)
    assert named and steps, (named, steps)
    for heading, target in named:
        assert heading in headings(page.parent / target), (heading, target)
    for target, number in steps:
        assert int(number) in numbered_steps(page.parent / target), (target, number)


SURFACES = ('Claude Code', 'Claude Code on the web', 'Claude chat', 'Coder', 'Antigravity')


def section(text: str, heading: str) -> str:
    return text.split(f'\n## {heading}\n', 1)[1].split('\n## ', 1)[0]


def test_the_readme_names_every_surface_and_how_each_installs():
    # Review A-F3: the front door said "for Claude Code" only; a colleague with the zip never learned of the chat pack.
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    opening = ' '.join(readme.split('\n## Where it runs\n', 1)[0].split())  # j271: named before the table
    for surface in SURFACES:
        assert surface in opening, surface
    table = section(readme, 'Where it runs')
    rows = [line for line in table.splitlines() if line.startswith('| ') and not line.startswith('| --')]
    for surface in SURFACES:
        assert any(surface in row.split('|')[1] for row in rows), surface
    assert '`python sinter.py chat-pack`' in table and 'chat/HOW-TO.md' in table
    assert table.count('Build the pack with `python sinter.py chat-pack` in a clone, then chat/HOW-TO.md') == 2
    assert '"Coder workspaces"' in table and '"Google Antigravity"' in table
    for heading in ('Coder workspaces', 'Google Antigravity', 'Claude chat'):
        assert f'\n## {heading}\n' in (ROOT / 'INSTALL.md').read_text(encoding='utf-8'), heading


def test_the_benchmarks_line_says_the_zip_leaves_them_out():
    # Review A-F3: .gitattributes export-ignores /benchmark, so a zip has none of what the line promised.
    assert '/benchmark export-ignore' in (ROOT / '.gitattributes').read_text(encoding='utf-8')
    items = ' '.join(section((ROOT / 'README.md').read_text(encoding='utf-8'), 'What is in it').split()).split('- ')
    [line] = [item for item in items if item.startswith('Benchmarks')]
    assert '`benchmark/`' in line and 'zip' in line, line


def test_install_md_has_a_claude_chat_section_pointing_at_the_pack():
    text = (ROOT / 'INSTALL.md').read_text(encoding='utf-8')
    chat = section(text, 'Claude chat')
    assert 'sinter.py chat-pack`' in chat, chat
    # j310 T6: the reader builds the pack from a clone; no owner hands it over.
    assert 'Build the pack:' in chat and 'in a clone' in ' '.join(chat.split()), chat
    assert 'owner' not in chat, chat
    assert 'chat/HOW-TO.md' in chat
    assert text.index('## Claude chat') < text.index('## Google Antigravity')


def privacy_section() -> str:
    """PRIVACY.md (j488: moved from README's privacy section), title left out, whitespace collapsed."""
    text = (ROOT / 'PRIVACY.md').read_text(encoding='utf-8')
    return ' '.join(text.split('# Keeping a project private\n', 1)[1].split())


def test_readme_privacy_section_links_privacy_md():
    readme = (ROOT / 'README.md').read_text(encoding='utf-8')
    short = section(readme, 'Keeping a project private')
    assert '[PRIVACY.md](PRIVACY.md)' in short and 'sessions.py privacy on' in short
    assert not sandbox_promises(' '.join(short.split()))


def sandbox_promises(section: str) -> list:
    """Sentences naming the sandbox (any case) without T17's disclaimer ('not tested', 'do not count on it'); one
    exception: a sentence opening 'Without a sandbox,' and naming it once (what happens with none, no promise)."""
    def fine(sentence: str) -> bool:
        lowered = sentence.lower()
        return ('not tested' in lowered and 'do not count on it' in lowered) or (
            lowered.startswith('without a sandbox,') and lowered.count('sandbox') == 1)
    return [sentence for sentence in re.split(r'(?<=\.) ', section)
            if 'sandbox' in sentence.lower() and not fine(sentence)]


def test_the_privacy_section_names_real_verbs_keeps_the_private_repo_closed_and_promises_no_sandbox():
    # j277 T17 fix round 1 (M3, I1): the README's privacy section, held to what is built
    section = privacy_section()
    skill = ROOT / 'skills' / 'sessions' / 'skill'
    parsers = ''.join((skill / name).read_text(encoding='utf-8') for name in ('sessions_privacy.py', 'sessions_privacy_mark.py'))
    verbs = set(re.findall(r"add_parser\('([a-z]+)'", parsers))
    named = set(re.findall(r'`sessions\.py privacy ([a-z]+)', section))
    assert named and named <= verbs, named - verbs
    assert {'on', 'off', 'scan', 'history', 'share', 'mark'} <= named
    assert '`python sinter.py publish --repo <project>`' in section
    assert "'--repo'" in (ROOT / 'sinter.py').read_text(encoding='utf-8')
    assert 'Invite colleagues to the shared repo. Never make the private repo public or invite anyone to it.' in section
    # a mark: file tools refused, shell reads pass without a sandbox; the sandbox's reach is untested, never promised
    mark = section[section.index('`sessions.py privacy mark'):]
    assert "Claude's file tools are refused it" in mark and 'a shell command Claude runs can still read it' in mark
    assert not sandbox_promises(section)


def test_sandbox_promises_flags_any_sandbox_sentence_without_the_disclaimer():
    # j277 T19 fix M4: any verb, any case; only the T17 disclaimer or the no-sandbox sentence passes
    for bad in ('Then the sandbox keeps Claude from reading it.', 'The Sandbox prevents that.',
                'With SANDBOX on, Claude cannot read marked files.'):
        assert sandbox_promises(bad) == [bad], bad
    for fine in ('On Linux the sandbox refuses shell reads too, but Sinter has not tested that, so do not count on it.',
                 'Without a sandbox, which is the default, a shell command Claude runs can still read it.',
                 'Claude cannot read marked files.'):
        assert sandbox_promises(fine) == [], fine


def test_privacy_texts_claim_no_sandbox_protection():
    # j277 T19 (decision d178): the privacy blocks never name the sandbox; the README never promises its protection
    skill = ROOT / 'skills' / 'sessions' / 'skill'
    for name in ('privacy-block.md', 'private-block.md'):
        assert 'sandbox' not in (skill / name).read_text(encoding='utf-8').lower(), name
    assert not sandbox_promises(privacy_section())
