"""j310 install-from-link (spec T1-T3): an agent given only the repo link asks the user where before it clones, by the
README's first section or AGENTS.md; both carry the same clone-location rule. Phrases match casefold on the text with
its line wraps joined, so a wrapped phrase still counts."""
import re
from pathlib import Path

from helpers import ROOT
from sinterlib.location import DEFAULT_FOLDER

README = ROOT / 'README.md'
INSTALL = ROOT / 'INSTALL.md'
AGENTS = ROOT / 'AGENTS.md'
SKILL = ROOT / '.claude' / 'skills' / 'setup-sinter' / 'SKILL.md'
PUBLIC_TEXTS: list[Path] = [README, INSTALL, SKILL]

AGENTS_HEADING = '## For an AI agent asked to install Sinter'
ASK_PHRASES = ('ask the user where', 'before cloning', 'never pick')
HEADLESS_PHRASE = 'stop before cloning'
CREDENTIALS_RE = re.compile(r'never reads?\b[^.\n]*\bcredential', re.I)
REMEDY_PHRASES = ('never move', 'clone again')
REFUSE_WORDS = ('another project', 'git repo', 'Claude config folder', '~/.gemini')
WARN_WORDS = ('OneDrive', 'iCloud', 'Dropbox', 'temp', 'Downloads', 'Desktop')
PLACES = ('projects folder', 'Documents')
AGENTS_LIMIT = 3500  # characters: every agent opening the clone loads it whole
WINDOWS_CLONES = (f'git clone <url> "$env:USERPROFILE\\{DEFAULT_FOLDER}"',  # PowerShell
                  f'git clone <url> "$USERPROFILE/{DEFAULT_FOLDER}"')  # Git Bash


def one_line(text: str) -> str:
    return ' '.join(text.split())


def agents_block() -> str:
    """README text after its first `## ` heading line up to the next `## ` heading; the heading itself left out."""
    lines = README.read_text(encoding='utf-8').splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('## '))
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith('## ')), len(lines))
    return '\n'.join(lines[start + 1:end])


def agents_body() -> str:
    return '\n'.join(line for line in AGENTS.read_text(encoding='utf-8').splitlines() if not line.startswith('#'))


def test_readme_first_section_is_the_agents_block():
    first = next(line for line in README.read_text(encoding='utf-8').splitlines() if line.startswith('## '))
    assert first == AGENTS_HEADING
    for name in ('.claude/skills/setup-sinter/SKILL.md', 'AGENTS.md', 'INSTALL.md'):
        assert name in agents_block(), name
        assert (ROOT / name).is_file(), name


def test_agents_block_and_agents_md_hold_the_location_rule():
    for name, text in (('README block', agents_block()), ('AGENTS.md', agents_body())):
        joined = one_line(text).casefold()
        for phrase in ('~/' + DEFAULT_FOLDER, *ASK_PHRASES, *PLACES, *REFUSE_WORDS, *WARN_WORDS, HEADLESS_PHRASE,
                       *REMEDY_PHRASES):
            assert phrase.casefold() in joined, (name, phrase)
        assert CREDENTIALS_RE.search(text), name


def asks_before_cloning(text: str) -> bool:
    joined = one_line(text).casefold()
    return 'git clone' in joined and joined.index('ask the user where') < joined.index('git clone')


def test_agents_block_asks_before_any_clone_command():
    assert asks_before_cloning(agents_block())


def test_agents_md_asks_before_any_clone_command():
    assert asks_before_cloning(agents_body())


def sentences(text: str) -> list[str]:
    """Each paragraph's lines joined, split at sentence ends: a wrapped sentence is one item."""
    return [sentence for paragraph in re.split(r'\n\s*\n', text)
            for sentence in re.split(r'(?<=[.!?])\s+', one_line(paragraph))]


def test_no_line_clones_to_the_default_without_the_ask():
    for path in (README, AGENTS):
        for sentence in sentences(path.read_text(encoding='utf-8')):
            if re.search(r'clone[^.\n]*to the default', sentence.casefold()):
                assert 'ask' in sentence.casefold(), (path.name, sentence)


def test_windows_form_is_userprofile():
    for name, text in (('README block', agents_block()), ('AGENTS.md', agents_body())):
        for command in WINDOWS_CLONES:
            assert command in text, (name, command)
        assert '$HOME\\' not in text and '~\\' not in text, name


def install_headings() -> set[str]:
    return {line[3:].strip() for line in INSTALL.read_text(encoding='utf-8').splitlines() if line.startswith('## ')}


def test_agents_md_short_first_line_names_both_agents():
    text = AGENTS.read_text(encoding='utf-8')
    assert len(text) < AGENTS_LIMIT, len(text)
    first = text.splitlines()[0]
    for word in ('CLAUDE.md', 'develop', 'if present'):
        assert word in first, word
    assert 'Claude Code' in text and 'Antigravity' in text
    linked = re.findall(r'INSTALL\.md,? "([^"]+)"', one_line(text))
    assert 'Google Antigravity' in linked
    assert set(linked) <= install_headings(), set(linked) - install_headings()


def test_agents_md_never_posts_issues():
    text = AGENTS.read_text(encoding='utf-8')
    assert 'gh issue create' not in text
    assert 'issues/' in text
