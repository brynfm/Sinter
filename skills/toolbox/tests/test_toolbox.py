"""The toolbox skill: outside tools Sinter knows but installs only per project, on the user's yes. Every entry is in
the skill's table, carries the sections a session needs to propose and set it up, and is set up per project, never
user-wide; every machine installs the skill (the user, 2026-10-27: not every project or PC needs each tool)."""
import json
import re
from pathlib import Path

SINTER = Path(__file__).resolve().parents[3]
SKILL = SINTER / 'skills' / 'toolbox' / 'skill'
SECTIONS = ['## Use when', '## Not for', '## Needs', '## Cost and trust', '## Setup', '## Check', '## Update',
            '## Remove']
ROW = re.compile(r'^\| [^|]+ \| [^|]+ \| \[tools/([a-z0-9-]+)\.md\]\(tools/\1\.md\) \|$', re.MULTILINE)
MACHINE_PATH = re.compile(r'(?<![A-Za-z])[A-Za-z]:[\\/]|/home/|Users/')  # a drive letter, not a URL's scheme


def split_front(path: Path) -> tuple[dict[str, str], str]:
    _, head, body = path.read_text(encoding='utf-8').split('---\n', 2)
    fields = {}
    for line in head.strip().splitlines():
        key, _, value = line.partition(':')
        value = value.strip()
        fields[key.strip()] = json.loads(value) if value.startswith('"') else value  # quoted for strict YAML
    return fields, body


def entries() -> list[Path]:
    found = sorted((SKILL / 'tools').glob('*.md'))
    assert found  # else every per-entry test passes on nothing
    return found


def title(path: Path) -> str:
    """An entry's tool name: its first line, `# <name>: <what it is>`."""
    return path.read_text(encoding='utf-8').splitlines()[0].removeprefix('# ').split(':', 1)[0]


def test_skill_frontmatter_names_each_tool_use_case():
    fields, _ = split_front(SKILL / 'SKILL.md')
    assert fields['name'] == 'toolbox' and 0 < len(fields['description']) <= 600
    names = [title(path) for path in entries()]
    # the user, 2026-10-29: Playwright and claude-code-setup off by default; archify needs Node, not on every machine
    assert {'REA', 'Playwright CLI', 'claude-code-setup', 'archify'} <= set(names)
    missing = [name for name in names if name not in fields['description']]
    assert not missing  # a tool the description never names is never proposed


def test_the_rows_keep_the_routing_cues_the_description_cut():
    # j90B M4: the 300-char description dropped these; the body rows still route by them once the skill loads
    _, body = split_front(SKILL / 'SKILL.md')
    rows = {line.split(' | ')[0].removeprefix('| '): line for line in body.splitlines() if line.startswith('| ')}
    for tool, cues in {'REA (Reverse Engineer Anything)': ['installer', 'Electron app', 'game build', 'capture'],
                       'Playwright CLI': ['network', 'record a test'],
                       'archify': ['one-page explainer'],
                       'anatomy': ['printed sheet', 'hours of work'],
                       'diagram-design': ['brand', 'Excalidraw', 'PlantUML', 'slide', 'no Node'],
                       'Hallmark': ['with Node'],
                       'OpenMontage': ['trailer', 'explainer', 'footage', 'own folder', "user's yes"]}.items():
        assert [cue for cue in cues if cue not in rows[tool]] == [], tool


def test_every_entry_has_a_row_and_every_row_an_entry():
    _, body = split_front(SKILL / 'SKILL.md')
    assert sorted(ROW.findall(body)) == [path.stem for path in entries()]


def test_every_entry_has_its_sections_in_order():
    for path in entries():
        text = path.read_text(encoding='utf-8')
        places = [text.find('\n' + heading + '\n') for heading in SECTIONS]
        assert -1 not in places, (path.name, [h for h, at in zip(SECTIONS, places) if at == -1])
        assert places == sorted(places), path.name


def setup(path: Path) -> str:
    return path.read_text(encoding='utf-8').split('\n## Setup\n', 1)[1].split('\n## ', 1)[0]


BESIDE_THE_PROJECT = re.compile(r'\.\./<project>-[a-z-]+')  # a workspace cloned next to the project (j459)
USER_WIDE_SKILL = re.compile(r'~/\.claude/skills|skills add [^`\n]*(?:\s-g\b|--global)')
GRAPH_WRAPPER = '~/.claude/skills/toolbox/graph/graph.py'  # ships inside this skill: the one user-wide path allowed


def test_setup_is_per_project_never_user_wide():
    for path in entries():
        text = setup(path)
        installs = re.findall(r'claude plugin (?:install|enable|marketplace add) [^`\n]*', text)
        # a plugin at local scope, a skill in the project, or a workspace of its own beside the project
        if path.stem == 'graphify':  # one install per machine, turned on per project by the wrapper's setup
            assert f'{GRAPH_WRAPPER} setup' in text and not installs
            text = text.replace(GRAPH_WRAPPER, '')
        else:
            assert installs or '.claude/skills/' in text or BESIDE_THE_PROJECT.search(text), path.name
        assert all('--scope local' in command for command in installs), (path.name, installs)
        assert not USER_WIDE_SKILL.search(text), path.name


MCP_ROUTE = 'not pinned: the plugin starts `@playwright/mcp@latest`; Sinter does not check it'


def test_every_page_pins_what_it_fetches():
    for path in entries():
        text = path.read_text(encoding='utf-8')
        if path.stem == 'playwright-cli':  # the plugin names its own version: said, since Sinter cannot pin it
            assert MCP_ROUTE in text
            text = text.replace(MCP_ROUTE, '')
        assert '@latest' not in text, path.name
        targets = re.findall(r'git (?:-C \S+ )?checkout ([^\s`]+)', text)
        assert all(re.fullmatch(r'[0-9a-f]{40}|<new', target) for target in targets), (path.name, targets)


def test_no_machine_path():
    for path in [SKILL / 'SKILL.md', *entries()]:
        assert not MACHINE_PATH.search(path.read_text(encoding='utf-8')), path.name


def test_every_machine_installs_the_toolbox_and_no_tool_is_on_by_default():
    shared = json.loads((SINTER / 'settings' / 'shared.json').read_text(encoding='utf-8'))
    tools = {plugin for path in entries()
             for plugin in re.findall(r'claude plugin (?:install|enable) (\S+)', setup(path))}
    assert tools
    for machine in sorted((SINTER / 'machines').glob('*.json')):
        listed = json.loads(machine.read_text(encoding='utf-8'))
        assert 'toolbox' in listed['skills'], machine.stem
        plugins = {**shared.get('enabledPlugins', {}), **listed.get('settings', {}).get('enabledPlugins', {})}
        assert not [plugin for plugin in tools if plugins.get(plugin)], machine.stem


def test_blender_skills_copies_sinters_checked_folders_and_never_runs_upstreams_installer():
    # j247: upstream's installers write ~/.claude/skills and delete same-named folders there first
    text = setup(SKILL / 'tools' / 'blender-skills.md')
    assert 'third-party/blender/' in text and '.git/info/exclude' in text
    assert 'install.ps1' not in text and 'install.sh' not in text and 'npx' not in text
    for skill in ('blender-core', 'blender-asset-qa', 'blender-export-pipelines'):
        assert skill in text, skill
    trust = (SKILL / 'tools' / 'blender-skills.md').read_text(encoding='utf-8').split('\n## Cost and trust\n')[1]
    assert 'run_in_blender.py' in trust and 'allow' in trust


def test_openmontage_setup_keeps_its_must_says():
    # j459 security read section 5: AGPL workspace beside the project, pinned, never a skill copy in the project
    text = setup(SKILL / 'tools' / 'openmontage.md')
    musts = ['d56b9ab8d55af571f53b13f74257dd8e2929bc74', 'npm ci', '.git/info/exclude', 'allow_unsafe_code',
             '.claude/rules/sinter-openmontage.md', 'API key', '../<project>-openmontage', 'Never `make hyperframes-warm`',
             '.venv\\Scripts\\python.exe']
    assert [must for must in musts if must not in text] == []
    assert BESIDE_THE_PROJECT.search(text) and '.claude/skills/' not in text  # the workspace branch, not a skill copy
    assert not re.search(r'Scripts.Activate', text)  # default policy refuses it; pip then hits global Python
