"""j310 install-from-link (spec T1-T3): an agent given only the repo link asks the user where before it clones, by the
README's first section or AGENTS.md; both carry the same clone-location rule. Phrases match casefold on the text with
its line wraps joined, so a wrapped phrase still counts."""
import json
import re
from pathlib import Path

from helpers import ROOT
from sinterlib.location import DEFAULT_FOLDER, LEVELS
from test_setup_skill import SKILL_LIMIT  # one source: never raised

README = ROOT / 'README.md'
INSTALL = ROOT / 'INSTALL.md'
AGENTS = ROOT / 'AGENTS.md'
WHY = ROOT / 'WHY.md'  # j488: the case for installing, moved out of README
SKILL = ROOT / '.claude' / 'skills' / 'setup-sinter' / 'SKILL.md'
ELSEWHERE = SKILL.with_name('elsewhere.md')  # the setup skill's side file: session started outside the Sinter folder
PUBLIC_TEXTS: list[Path] = [README, WHY, INSTALL, SKILL, ELSEWHERE]

AGENTS_HEADING = '## For an AI agent asked to install Sinter'
WORTH_HEADING = '## Is it worth installing?'  # j405 R2: reasons before procedure; the agents block follows it
WHY_TITLE = '# Is it worth installing?'  # j488: WHY.md's title; README's short section links to it
ASK_PHRASES = ('ask the user where', 'before cloning', 'never pick')
HEADLESS_PHRASE = 'stop before cloning'
CREDENTIALS_RE = re.compile(r'never reads?\b[^.\n]*\bcredential', re.I)
REMEDY_PHRASES = ('never move', 'clone again')
REFUSE_WORDS = ('inside another project or git repo', 'Claude config folder', '~/.gemini')
WARN_WORDS = ('OneDrive', 'iCloud', 'Dropbox', 'temp or scratch', 'Downloads', 'Desktop')
PLACES = ('projects folder', 'Documents')
DOCUMENTS_WARN = 'Documents is often synced'  # option 3: iCloud (macOS), OneDrive (Windows) may sync it
HOME_REPO_PHRASE = 'never offer the default again'  # home itself a git repo: default refused as inside_repo
DEFAULT_CLONE_RE = re.compile(r'clone\b[^.]*(\bdefault\b|~/sinter)')  # \b before ~ never matches after a space
AGENTS_LIMIT = 3500  # characters: every agent opening the clone loads it whole
WINDOWS_CLONES = (f'git clone <url> "$env:USERPROFILE\\{DEFAULT_FOLDER}"',  # PowerShell
                  f'git clone <url> "$USERPROFILE/{DEFAULT_FOLDER}"')  # Git Bash


def one_line(text: str) -> str:
    return ' '.join(text.split())


def agents_block() -> str:
    """README text after the agents heading line up to the next `## ` heading; the heading itself left out."""
    lines = README.read_text(encoding='utf-8').splitlines()
    start = lines.index(AGENTS_HEADING)
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith('## ')), len(lines))
    return '\n'.join(lines[start + 1:end])


def agents_body() -> str:
    return '\n'.join(line for line in AGENTS.read_text(encoding='utf-8').splitlines() if not line.startswith('#'))


def test_readme_opens_with_the_value_section_then_the_agents_block():
    sections = [line for line in README.read_text(encoding='utf-8').splitlines() if line.startswith('## ')]
    assert sections[:2] == [WORTH_HEADING, AGENTS_HEADING], sections[:2]
    for name in ('.claude/skills/setup-sinter/SKILL.md', 'AGENTS.md', 'INSTALL.md'):
        assert name in agents_block(), name
        assert (ROOT / name).is_file(), name


def test_agents_block_and_agents_md_hold_the_location_rule():
    for name, text in (('README block', agents_block()), ('AGENTS.md', agents_body())):
        joined = one_line(text).casefold()
        for phrase in ('~/' + DEFAULT_FOLDER, *ASK_PHRASES, *PLACES, *REFUSE_WORDS, *WARN_WORDS, HEADLESS_PHRASE,
                       *REMEDY_PHRASES, DOCUMENTS_WARN, HOME_REPO_PHRASE):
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
    """Each paragraph or list item with its wrapped lines joined, code spans dropped, split at sentence ends. Code
    spans are the clone commands themselves: the ask before them is pinned by the asks-before tests."""
    items = [item for paragraph in re.split(r'\n\s*\n', text)
             for item in re.split(r'\n(?=\s*(?:[-*]|\d+\.) )', paragraph)]
    return [sentence for item in items
            for sentence in re.split(r'(?<=[.!?])\s+', one_line(re.sub(r'`[^`]*`', '', item)))]


def clones_to_the_default_without_the_ask(text: str) -> list[str]:
    return [sentence for sentence in sentences(text)
            if DEFAULT_CLONE_RE.search(sentence.casefold()) and 'ask' not in sentence.casefold()]


def test_the_default_clone_check_flags_a_bare_instruction():
    assert clones_to_the_default_without_the_ask('Clone to the default.') == ['Clone to the default.']
    assert clones_to_the_default_without_the_ask('Then clone it into ~/sinter.\nDone.') != []
    assert clones_to_the_default_without_the_ask('Ask the user where, then clone to the default.') == []


def test_no_line_clones_to_the_default_without_the_ask():
    for path in (README, AGENTS):
        assert clones_to_the_default_without_the_ask(path.read_text(encoding='utf-8')) == [], path.name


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


OWNER_HAND_OFF_RE = re.compile(r"the owner (builds|passes|gives|made)|repository's owner", re.I)


def test_no_owner_hand_off_in_public_texts():
    for path in (*PUBLIC_TEXTS, AGENTS):
        text = one_line(path.read_text(encoding='utf-8'))
        assert 'collaborator' not in text.casefold(), path.name
        assert 'owner gives you' not in text.casefold(), path.name
        assert OWNER_HAND_OFF_RE.search(text) is None, path.name


def problems_section() -> str:
    return one_line(README.read_text(encoding='utf-8').split('\n## Problems')[1].split('\n## ')[0])


def test_problems_route_is_the_users_post():
    section = problems_section()
    for phrase in ('issues/<YYYY-MM-DD>-<short name>.md', '--body-file', 'sessions.py raised --post'):
        assert phrase in section, phrase
    for phrase in ('This machine can post', 'send the folder'):
        assert phrase not in section, phrase
    assert 'never posts' in section
    assert 'runs that command' in section  # the printed `sessions.py raise` command is the user's to run
    assert 'gh issue create' not in SKILL.read_text(encoding='utf-8')


def test_zip_routes_stay():
    readme = one_line(README.read_text(encoding='utf-8'))
    assert 'Download ZIP' in readme and 'sinter.py pack' in readme


def test_new_installs_use_a_clone_and_archive_advice_is_for_existing_copies():
    readme = README.read_text(encoding='utf-8')
    guide = (ROOT / 'guide' / 'source.md').read_text(encoding='utf-8')
    install = INSTALL.read_text(encoding='utf-8').split('\n## Steps\n')[1]
    for steps in (readme.split('\n## Install\n')[1].split('\n## ')[0],
                  guide.split('\n## Installing\n')[1].split('\n## ')[0],
                  install.split('\n2. ', 1)[1].split('\n3. ', 1)[0]):
        assert 'clone' in steps.casefold()
        assert not re.search(r'\bzip\b|sinter\.py pack\b', steps, re.I)
    updates = readme.split('\n## Updates\n')[1].split('\n## ')[0]
    assert 'git -C' in updates and 'pull' in updates
    assert 'UPDATING.md#update-from-a-zip' in updates


REHEARSAL_PATH_RE = re.compile(r'(?<![\w-])rehearsal[/\\]')  # the dev-only kit folder; `sinter-rehearsal/` is the seam's


def install_sources() -> list[Path]:
    return [ROOT / 'sinter.py', *sorted((ROOT / 'sinterlib').rglob('*.py')), *sorted((ROOT / 'machines').glob('*.json')),
            *sorted(path for path in (ROOT / 'settings').rglob('*') if path.is_file())]


def test_rehearsal_path_pattern():
    assert REHEARSAL_PATH_RE.search('python rehearsal/guard.py') and REHEARSAL_PATH_RE.search(r'"rehearsal\guard.py"')
    assert not REHEARSAL_PATH_RE.search('<parent>/sinter-rehearsal/x') and not REHEARSAL_PATH_RE.search('rehearsal: x')
    assert not REHEARSAL_PATH_RE.search('pre_rehearsal/x')


def test_no_install_source_names_rehearsal():
    """The kit never ships (export-ignore): nothing an install runs may reach into `rehearsal/` (T7)."""
    sources = install_sources()
    assert ROOT / 'sinterlib' / 'rehearsal_seam.py' in sources  # the shipped seam is scanned, and passes
    hits = [f'{path.relative_to(ROOT).as_posix()}:{number}' for path in sources
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
            if REHEARSAL_PATH_RE.search(line)]
    assert hits == []


def test_pack_is_built_from_a_clone_not_handed_over():
    for path in (README, INSTALL):
        text = one_line(path.read_text(encoding='utf-8'))
        assert 'python sinter.py chat-pack' in text and 'in a clone' in text, path.name
        assert 'gives you the folder' not in text and 'passes that folder on' not in text, path.name


def test_install_step_2_names_the_rule():
    line = next(line for line in INSTALL.read_text(encoding='utf-8').splitlines() if line.startswith('2. '))
    for word in ('README', 'rule', 'default'):
        assert word in line, word


def test_coder_default_is_default_folder():
    install = INSTALL.read_text(encoding='utf-8')
    coder = one_line(install.split('\n## Coder workspaces')[1].split('\n## ')[0])
    assert '(default `~/' + DEFAULT_FOLDER + '`)' in coder
    script = (ROOT / 'scripts' / 'coder-start.sh').read_text(encoding='utf-8')
    assert 'dir=$HOME/' + DEFAULT_FOLDER in script


def elsewhere() -> str:
    return one_line(ELSEWHERE.read_text(encoding='utf-8')).casefold()


def test_skill_points_to_elsewhere():
    text = SKILL.read_text(encoding='utf-8')
    assert 'elsewhere.md' in text and len(text) < SKILL_LIMIT
    assert 'Sinter-main/Sinter-main' in ELSEWHERE.read_text(encoding='utf-8')  # zip nesting moved out of SKILL.md
    assert 'Sinter-main/Sinter-main' not in text


def test_skill_stop_step_leaves_posting_to_the_user():
    stop = one_line(SKILL.read_text(encoding='utf-8').split('\n## Stop')[1].split('\n## ')[0]).casefold()
    assert 'the user reads' in stop and 'never post' in stop


def test_elsewhere_holds_the_location_rule():
    joined = elsewhere()
    for phrase in ('~/' + DEFAULT_FOLDER, *ASK_PHRASES, *PLACES, *REFUSE_WORDS, *WARN_WORDS):
        assert phrase.casefold() in joined, phrase


def test_elsewhere_holds_refuse_remedy():
    joined = elsewhere()
    for phrase in (*REMEDY_PHRASES, 'keep it or use the default', HOME_REPO_PHRASE, DOCUMENTS_WARN):
        assert phrase.casefold() in joined, phrase
    for code in LEVELS:
        assert code in joined, code


def test_elsewhere_names_the_resolution_and_the_sandbox_stop():
    joined = elsewhere()
    for phrase in ('"<sinter>/sinter.py"', 'open claude code in `<sinter>`', 'never route around', 'stop after the plan',
                   '.sinter.location', '.sinter.default_folder'):
        assert phrase.casefold() in joined, phrase


# j387: install-facing texts recommend the full set, state its value once, name the Desktop Code tab and the board.
VALUE_HEADING = 'What the session team costs and buys'  # matched by text: a `##` in WHY.md (j405 R1, j488)
WORTH_SUBHEADINGS = ('What code enforces', 'What is advice', 'What install changes', 'What it costs', VALUE_HEADING,
                     'What works in a single chat', 'Limits')
BOARD_PAGE = '.claude/session-roles/dashboard/index.html'
MODS_README = ROOT / 'mods' / 'README.md'
UPDATING = ROOT / 'UPDATING.md'
PRIVACY = ROOT / 'PRIVACY.md'
HOW_TO = ROOT / 'chat' / 'HOW-TO.md'
OFF_RAMPS = ('To work with several sessions', 'when they will run several sessions', 'unless it clashes',
             'colleague new to AI', 'one session with agents', 'pays off after')
CORE_PIECES = ('`sessions`', '`new-project`', '`knowledge`', '`testing`', '`backup`', '`guard`', '`coordinator`',
               '`sinter.sinter`')


def readme_section(heading: str) -> str:
    return README.read_text(encoding='utf-8').split('\n' + heading + '\n')[1].split('\n## ')[0].strip()


def titled(title: str, path: Path = README) -> str:
    """The section of `path` whose heading, at any level, reads `title`, up to the next heading of any level."""
    lines = path.read_text(encoding='utf-8').splitlines()
    start = next(index for index, line in enumerate(lines) if line.startswith('#') and line.lstrip('#').strip() == title)
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith('#')), len(lines))
    return '\n'.join(lines[start + 1:end]).strip()


def test_why_md_holds_the_seven_worth_subheadings_in_order():
    lines = WHY.read_text(encoding='utf-8').splitlines()
    assert lines[0] == WHY_TITLE, lines[0]
    found = [line[3:].strip() for line in lines if line.startswith('## ')]
    assert found == list(WORTH_SUBHEADINGS), found


def test_readme_worth_section_links_why_md():
    assert '[WHY.md](WHY.md)' in readme_section(WORTH_HEADING)


def test_readme_names_no_owner_or_home_pc():
    for path in (README, WHY, UPDATING, PRIVACY, INSTALL, MODS_README):  # j488 review M10: every people doc
        text = one_line(path.read_text(encoding='utf-8')).casefold()
        for phrase in ('the owner', 'home pc'):
            assert phrase not in text, (path.name, phrase)


def test_why_md_value_section_has_dated_preliminary_numbers():
    section = titled(VALUE_HEADING, WHY)
    joined = one_line(section)
    for phrase in ('does not promise lower token use', 'Preliminary measurements suggest', '2026-12-07',
                   'You can decline any session'):
        assert phrase in joined, phrase
    assert 'author' not in joined.casefold()  # never one person's method


def test_install_texts_offer_no_off_ramp():
    for path in (*PUBLIC_TEXTS, AGENTS, MODS_README, HOW_TO):
        text = one_line(path.read_text(encoding='utf-8')).casefold()
        for phrase in OFF_RAMPS:
            assert phrase.casefold() not in text, (path.name, phrase)


def test_readme_starts_a_project_as_a_team_from_its_first_day():
    using = one_line(readme_section('## Using it'))
    assert 'first day' in using and '"new project"' in using and 'sessions.py ready' in using, using
    assert 'A template starts with one Coordinator' in using and 'planned roles from missing ones' in using
    assert 'Security and Backup' in using and 'Tests joins for the first checkable result' in using
    assert 'Add a Project Manager if the scope calls for one' in using
    install = one_line(README.read_text(encoding='utf-8').split('\n## Install\n')[1].split('\n## ')[0])
    assert 'keeping all is recommended' in install, install


def test_desktop_code_tab_is_claude_code_and_its_chat_takes_the_pack():
    rows = [line for line in README.read_text(encoding='utf-8').splitlines()
            if line.startswith('| Claude desktop app, Code tab')]
    assert len(rows) == 1, rows
    for phrase in ('sessions.py board --publish --loop', 'browser', 'not yet checked'):
        assert phrase in rows[0], phrase
    for path in (README, INSTALL, HOW_TO):
        text = one_line(path.read_text(encoding='utf-8'))
        assert 'Code tab' in text and 'desktop app)' not in text, path.name


def test_board_sentence_where_agents_look():
    for path in (AGENTS, SKILL):
        text = one_line(path.read_text(encoding='utf-8'))
        assert BOARD_PAGE in text and 'never build another' in text, path.name
    people = one_line(MODS_README.read_text(encoding='utf-8'))  # j488 review M9: a people doc states it, gives no order
    assert BOARD_PAGE in people and 'Sinter has no other board page' in people


PYTHON_FLOOR_RE = re.compile(r'sys\.version_info < \((\d+), (\d+)\)')
PYTHON_VERSION_RE = re.compile(r'Python 3\.\d+')


def test_python_floor_is_named_once_and_matches_sinter_py():
    """j488 review M7: README's requirement line carries the floor sinter.py checks; the other docs name that check."""
    major, minor = PYTHON_FLOOR_RE.search((ROOT / 'sinter.py').read_text(encoding='utf-8')).groups()
    assert f'Python {major}.{minor} or later' in one_line(readme_section('## Install'))
    for path in (WHY, INSTALL, UPDATING, PRIVACY, MODS_README):
        assert PYTHON_VERSION_RE.search(path.read_text(encoding='utf-8')) is None, path.name
    assert 'version check' in one_line(INSTALL.read_text(encoding='utf-8'))


def test_install_example_leaves_the_deny_list_to_its_kind():
    """j493 (d201) replaces j488 review I1's verbatim copy: a list with `base` lies over its kind under --machine and
    --machine-file alike, and its deny adds to the kind's; the example carries none, the text names the one removal."""
    text = one_line(INSTALL.read_text(encoding='utf-8'))
    example = titled('Machine lists', INSTALL).split('```json\n')[1].split('```')[0]
    kind = re.search(r'"base": "([a-z-]+)"', example).group(1)
    assert (ROOT / 'machines' / f'{kind}.json').is_file() and '"deny"' not in example
    assert '`base` is not read' not in text and 'only deny list' not in text
    assert 'adds to the kind' in text and '`settings.permissions.deny_remove`' in text


def test_agents_md_points_to_the_value_section():
    assert f'WHY.md, "{VALUE_HEADING}"' in one_line(AGENTS.read_text(encoding='utf-8'))


def test_install_names_the_core_pieces_to_keep():
    text = one_line(INSTALL.read_text(encoding='utf-8'))
    paragraph = text[text.index('Core pieces'):][:500]
    for piece in CORE_PIECES:
        assert piece in paragraph, piece
    assert 'keep them' in paragraph, paragraph
