"""Project templates, with one initial Coordinator and the existing new-project survey.

This is a planner and a fresh-folder operation only. Nothing here starts a session, changes
membership, installs a tool, chooses a provider, or processes the user's design material.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import Mapping

HERE = Path(__file__).resolve().parent
# Only the Sinter kit's own scripts. Never import from the destination, a stack, or an organisation folder.
STACKS = (HERE.parents[1] / 'stacks' / 'skill' if HERE.name == 'skill' else HERE.parent / 'stacks')
_before = sys.path[:]
sys.path[:0] = [str(HERE), str(STACKS)]
try:
    import project_folder
    import stacks
finally:
    sys.path[:] = _before

CORE = ('Coordinator', 'Security', 'Backup', 'Tests')
REVIEW = (
    {'role': 'Security', 'when': 'Before sensitive work or at the first milestone'},
    {'role': 'Backup', 'when': 'As soon as work needs protecting'},
    {'role': 'Tests', 'when': 'At the first checkable result'},
    {'role': 'Project manager', 'when': 'Only if the scope needs one'},
)
SKILLS = ('new-project', 'stacks', 'sessions', 'knowledge', 'backup')
HARNESS = {'choose': 'Choose at launch', 'codex': 'Codex', 'claude': 'Claude Code', 'pi': 'Pi', 'agy': 'Antigravity'}
FILE = 'SINTER-START.md'
PROMPT = ('Act as the project Coordinator. Use Sinter new-project. Verify SINTER-START.md with the installed '
          'project template checker before using it. Start with the folder survey and ask about any missing brief '
          'or privacy choices. Plan roles in stages. Do not start other sessions yet.')
WARNING = 'The stack catalog needs attention. Only starters without a stack are available.'


@dataclass(frozen=True)
class Starter:
    id: str
    label: str
    group: str
    stack: str
    focus: str
    first: str
    roles: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()
    status: str = 'open'
    organization: bool = False


# Templates add a first useful outcome to a stack. The approval and deployment decisions stay with the owner.
EMPTY = Starter('empty', 'Empty project', 'General', '', 'Start with the brief. Leave technologies and tools open.',
                'Agree on the smallest useful result and a way to test it.')
GAME = Starter('game', 'Game', 'Game', '', 'Explore the core loop, target device and controls before choosing an engine.',
               'Try one playable interaction and check its success and failure conditions.',
               ('Game design', 'Gameplay'), ('testing',))
PRESETS = (
    Starter('website', 'Website', 'Web', 'public-web-site',
            'Plan a site for a specific audience. Start locally with one complete page.',
            'Open the first page at phone and desktop widths and use its main action by keyboard.',
            ('Frontend', 'Brand'), ('website', 'design-systems', 'testing')),
    Starter('cloud-website', 'Cloud website', 'Web', 'public-web-site',
            'Include environments, access, data boundaries, costs, backups and a rollback plan.',
            'Exercise one request locally using stand-in data. Leave deployment and provider choice open.',
            ('Architect', 'Frontend', 'Backend'), ('website', 'design-systems', 'testing', 'production-change')),
    GAME,
    Starter('unreal', 'Unreal multiplayer', 'Game', 'unreal-multiplayer-game',
            'Plan a multiplayer game for Unreal. Establish ownership of gameplay, server state and visuals.',
            'Prove one shared interaction in two local clients before adding more systems.',
            ('Game design', 'Art', 'Gameplay systems', 'Server authority', 'UI'), ('testing', 'toolbox')),
    Starter('web-app', 'Local data app', 'Web', 'local-data-web-app',
            'Explore local data with a browser interface and keep sensitive inputs on the machine.',
            'Open one view with fictional records and check its totals against known answers.',
            ('Core', 'GUI', 'Data'), ('testing', 'redesign-page', 'private-data')),
    Starter('desktop', 'Desktop app', 'Apps', 'local-desktop-app',
            'Choose a native or browser interface after checking the target devices and packaging needs.',
            'Run one workflow locally and check the packaged build on a clean fixture.',
            ('Core', 'Hardware'), ('testing', 'toolbox')),
    Starter('tooling', 'Developer tools', 'Apps', 'claude-tooling',
            'Build a command, skill or extension. Decide which clients need it.',
            'Run one command in a disposable workspace and check errors and recovery.',
            ('Dev',), ('testing',)),
    Starter('dashboard', 'Dashboard', 'Documents', 'dashboard',
            'Show what changed in a small collection of figures. Identify the decisions they inform.',
            'Reconcile one chart and its empty state with an approved sample.',
            ('Dashboard author',), ('private-data', 'website')),
    Starter('presentation', 'Presentation', 'Documents', 'presentation',
            'Prepare a slide deck around one decision and the audience making it.',
            'Review a representative slide, its source and the exported result.',
            ('Presentation author',), ('private-data',)),
    Starter('report', 'Recurring report', 'Documents', 'recurring-report',
            'Define a repeatable report, including its reporting period and quality checks.',
            'Rebuild a sample period twice and compare the figures before scheduling anything.',
            ('Report owner',), ('routine', 'private-data')),
    Starter('media', 'Media production', 'Media', 'media-production',
            'Plan stills, a short edit or a sequence from approved material.',
            'Review one sample at delivery size with a record of its source rights.',
            ('Media',), ('website', 'toolbox')),
)


def catalog(env: Mapping[str, str]) -> tuple[list[Starter], str]:
    """Use the same merged visibility as stacks index. Do not relay warnings, paths or arbitrary instructions."""
    try:
        state = stacks.org_state(env)
        if state.note or state.warnings:
            return [EMPTY, GAME], WARNING
        visible = {e.name: e for e in state.visible if e.kind == 'stack' and e.name not in state.hidden}
        result = [EMPTY]
        for card in PRESETS:
            if not card.stack:
                result.append(card)
            elif (entry := visible.get(card.stack)) and not entry.org:
                result.append(replace(card, status=entry.status))
        for key, entry in visible.items():
            if not entry.org and any(card.stack == key for card in PRESETS):
                continue
            if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', key):
                continue
            result.append(Starter('stack-' + key, key.replace('-', ' ').capitalize(),
                                  'Organization' if entry.org else 'Other', key,
                                  'Review the visible stack with the coordinator. Its advice is optional.',
                                  'Confirm the first deliverable and its checks from the agreed design.',
                                  status=entry.status, organization=entry.org))
        return result, ''
    except (OSError, ValueError, RuntimeError, UnicodeError):
        return [EMPTY, GAME], WARNING


def _source(card: Starter, env: Mapping[str, str]) -> str:
    if not card.stack:
        return ''
    state = stacks.org_state(env)
    match = [item for item in state.visible if item.kind == 'stack' and item.name == card.stack
             and item.org == card.organization and item.status == card.status]
    if state.note or state.warnings or len(match) != 1 or card.stack in state.hidden:
        raise ValueError('Catalog changed.')
    code, body, warning = stacks.show(card.stack, env)
    if code or warning or not body:
        raise ValueError('Stack unavailable.')
    # The identifier is opaque. Never copy organization prose, paths or instructions into the handoff file.
    origin = str(match[0].path.resolve(strict=True)) if card.organization else 'shipped'
    return hashlib.sha256((origin + '\0' + card.stack + '\0' + body).encode('utf-8')).hexdigest()


def _key(card: Starter) -> str:
    if not card.organization:
        return card.id
    return 'org-' + hashlib.sha256(card.id.encode('ascii')).hexdigest()


def brief(card: Starter, coordinator: str, name: str, env: Mapping[str, str]) -> bytes:
    """Only values from our fixed catalog, an opaque stack revision and a user-chosen harness hint."""
    if not re.fullmatch('[a-z][a-z0-9]{0,254}', name) or coordinator not in HARNESS:
        raise ValueError('Invalid name or coordinator.')
    source = _source(card, env)
    identity = hashlib.sha256('\0'.join((name, _key(card), coordinator, source)).encode('ascii')).hexdigest()
    label = 'Organization stack' if card.organization else card.label
    stack = ('Review the current organization entry by name in the merged index.' if card.organization
             else card.stack or 'Choose from the approved brief.')
    skills = ', '.join((*SKILLS, *card.skills))
    roles = ', '.join(card.roles) or 'From the approved design and visible stack'
    timing = '\n'.join(f"- {row['role']} — {row['when']}" for row in REVIEW)
    message = f"""# Sinter project starter

Template `{_key(card)}`
Coordinator preference `{coordinator}`
Revision `{identity}`

## {label}

{card.focus}

Suggested first check — {card.first}

- Stack suggestion — {stack}
- Skills to consider — {skills}
- Further roles to consider — {roles}

## The Coordinator starts; a building session joins once the brief is agreed

Plan these responsibilities now. Leave their sessions closed.

{timing}

Review the roster at the first milestone. Activate a role only for work it can do.
Keep checks and protections in place from day one. An empty folder needs no audit.

## First conversation

1. Use the trusted Sinter new-project skill to verify this note. Confirm the folder and check for an existing
   workspace coordinator. Keep this note local and separate from source briefs. Start with the survey.
2. Confirm the product name, intended users, privacy and permission to use any source before reading it.
   Get approval for setup and design depth. Keep shared guides optional.
3. Start with one Coordinator session. Present the first useful result and its checks for design approval.
   Recheck the merged stack catalog. Review the chosen stack, its alternatives and any hidden pieces.
4. On approved setup use the staged roster. Prepare each role's brief, trigger and expected evidence.
   Reuse existing coverage. A helper agent reports to its parent. No automatic starts at a milestone.
5. Check the project's harness, model and effort choices for each role against available tools, permissions,
   privacy, cost and capacity. Leave unknowns open. Keep one active session per role.
6. Use the ordinary board, test, backup and readiness checks. No role grant, paid action, external service,
   model launch, publication or deployment is authorized by this note.
"""
    return message.encode('utf-8')


def _find(cards: list[Starter], key: str) -> Starter:
    found = [c for c in cards if _key(c) == key]
    if len(found) != 1:
        raise ValueError('Review the available templates.')
    return found[0]


def inspect_folder(folder: Path, env: Mapping[str, str]) -> tuple[Starter, str]:
    """Recognize only a byte-identical suggestion for this name and the currently visible stack revision.
    This does not authenticate the creator or replace the survey.
    """
    root = folder.absolute()
    marker = root / FILE
    if root.resolve(strict=True) != root or not root.is_dir():
        raise ValueError()
    item = marker.lstat()
    if (not stat.S_ISREG(item.st_mode) or item.st_nlink != 1 or item.st_size > 65536
            or getattr(item, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError()
    with marker.open('rb') as handle:
        if not os.path.samestat(item, os.fstat(handle.fileno())):
            raise ValueError()
        raw = handle.read(65537)
    match = re.match(rb'^# Sinter project starter\n\nTemplate `([a-z0-9-]{1,72})`\nCoordinator preference `([a-z]+)`\n', raw)
    if not match:
        raise ValueError()
    key, coordinator = (piece.decode('ascii') for piece in match.groups())
    card = _find(catalog(env)[0], key)
    if raw != brief(card, coordinator, root.name, env):
        raise ValueError()
    return card, coordinator


def options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('template', nargs='?', help='omit to list available project templates')
    parser.add_argument('--parent', type=Path, help='existing local projects folder outside Git')
    parser.add_argument('--name', help='new folder code name, lowercase letters and digits')
    parser.add_argument('--coordinator', choices=tuple(HARNESS), help='initial harness preference only')
    parser.add_argument('--apply', metavar='TOKEN', help='create exactly the folder and note reviewed in the plan')
    parser.add_argument('--inspect', action='store_true', help='verify the starter note in the current folder')
    parser.add_argument('--json', action='store_true', help='machine-readable output')


def request(args: argparse.Namespace, env: Mapping[str, str]) -> dict:
    base = {'core': CORE, 'review': REVIEW, 'skills': SKILLS, 'file': FILE}
    if args.inspect:
        if any(v is not None for v in (args.template, args.parent, args.name, args.apply, args.coordinator)):
            raise ValueError()
        found, choice = inspect_folder(Path.cwd(), env)
        return {**base, 'action': 'verified', 'template': asdict(found), 'coordinator': choice}
    cards, warning = catalog(env)
    if args.template is None:
        if any(v is not None for v in (args.parent, args.name, args.apply, args.coordinator)):
            raise ValueError()
        return {**base, 'action': 'list', 'templates': [asdict(c) for c in cards], 'warning': warning}
    card = next((c for c in cards if c.id == args.template), None)
    if card is None:
        raise ValueError()
    choice = args.coordinator or 'choose'
    value = {**base, 'template': asdict(card), 'coordinator': choice}
    if args.parent is None and args.name is None and args.apply is None:
        return {**value, 'action': 'show'}
    if not args.name or args.parent is None:
        raise ValueError()
    payload = brief(card, choice, args.name, env)
    destination = args.parent / args.name
    if args.apply is None:
        token = project_folder.preview(args.parent, args.name, payload)
        return {**value, 'action': 'plan', 'folder': str(destination), 'token': token, 'brief': payload.decode('utf-8')}
    if not re.fullmatch(r'[a-f0-9]{64}', args.apply):
        raise ValueError()
    created = project_folder.create(args.parent, args.name, payload, args.apply)
    try:
        if created != destination or inspect_folder(created, env) != (card, choice):
            raise ValueError()
    except (OSError, ValueError, RuntimeError) as error:
        raise project_folder.PartialCreation(created) from error
    return {**value, 'action': 'created', 'folder': str(created), 'prompt': PROMPT}


def describe(result: dict) -> str:
    if result['action'] == 'list':
        rows = ['Choose a project template', '']
        for card in result['templates']:
            status = 'No stack chosen' if card['status'] == 'open' else card['status'].capitalize()
            rows.append(f"{card['id']:<18} {card['label']}  /  {status}")
        if result['warning']:
            rows.append(result['warning'])
        return '\n'.join([*rows, '', 'Choose a template ID to see the roles and checks.',
                          'To plan a new folder, add --parent <absolute folder> --name <code name>.'])
    item = result['template']
    rows = [item['label'] + '  /  ' + item['status'], item['focus'], item['first'], '',
            'First session: Coordinator  /  ' + HARNESS[result['coordinator']],
            'Plan now. Leave these sessions closed until needed.',
            *(f"  {row['role']} — {row['when']}" for row in REVIEW),
            'Other roles to consider — ' + (', '.join(item['roles']) or 'decide from the brief'),
            'Skills: ' + ', '.join((*SKILLS, *item['skills']))]
    if item['stack']:
        rows.append('Review stack: ' + item['stack'])
    if result['action'] == 'plan':
        rows.extend(['', 'Plan only. One new folder with just ' + FILE, result['folder'], '',
                     result['brief'], 'To create it, repeat the command with --apply ' + result['token']])
    if result['action'] == 'created':
        rows.extend(['', 'Created ' + result['folder'], 'No session has started.'])
    if result['action'] == 'verified':
        rows.extend(['', 'Starter verified. Continue with the project survey.'])
    if result['action'] == 'created':
        rows.extend(['', 'In this folder, give one new chat this opening message.', result['prompt']])
    return '\n'.join(rows)


def run(args: argparse.Namespace, env: Mapping[str, str]) -> int:
    try:
        result = request(args, env)
        print(json.dumps(result, ensure_ascii=True, separators=(',', ':')) if args.json else describe(result))
        return 0
    except project_folder.PartialCreation:
        print('The folder was created but could not be verified. Inspect it before continuing.', file=sys.stderr)
        return 3
    except (OSError, ValueError, RuntimeError):
        if args.inspect:
            print('Starter missing, changed or unavailable. Use the ordinary project survey.', file=sys.stderr)
        else:
            print('Review the template and destination. Choose an existing local parent outside Git, '
                  'a new lowercase code name and a current plan.', file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    options(parser)
    return run(parser.parse_args(argv), os.environ)


if __name__ == '__main__':
    raise SystemExit(main())
