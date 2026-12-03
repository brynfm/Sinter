"""adopt and check: copy a system's build files into a project, record them, keep CLAUDE.md's one line.

Adopt computes every action and refusal before any write; a project file is never overwritten silently.
"""
import argparse
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path, PurePosixPath

import design_system_core as core

RECORD = Path('.claude/design-system.json')
BEGIN = '<!-- design-system:begin -->'
END = '<!-- design-system:end -->'
DEFAULT_DEST = {'web': 'assets/tokens.css', 'python': 'design_tokens.py'}
CLAUDE_MD = 'CLAUDE.md'


def claude_line(name: str) -> str:
    return (f'Design system: {name} (.claude/design-system.json). Before styling: '
            f'python "$HOME/.claude/skills/design-systems/design_system.py" show {name}; use its tokens; '
            'project additions in tokens.local.css / theme.py.')


def project_root(start: Path) -> Path:
    """Nearest of start and its ancestors holding .git (folder, or file in a worktree); else start."""
    start = start.absolute()
    return next((candidate for candidate in (start, *start.parents) if (candidate / '.git').exists()), start)


def parse_destinations(values: list[str], platforms: list[str]) -> dict[str, str]:
    """`--to` values -> {platform: DIR}; a bare DIR only when one platform is chosen."""
    destinations: dict[str, str] = {}
    for value in values:
        prefix, equals, folder = value.partition('=')
        if equals and prefix in core.PLATFORMS:
            if prefix not in platforms:
                raise core.Refused(f'--to {value}: {prefix} is not a chosen platform ({", ".join(platforms)})')
            destinations[prefix] = folder
        elif equals:
            raise core.Refused(f'--to {value}: {prefix!r} is not one of {", ".join(core.PLATFORMS)}')
        elif len(platforms) == 1:
            destinations[platforms[0]] = value
        else:
            forms = ' '.join(f'--to {platform}=DIR' for platform in platforms)
            raise core.Refused(f'--to {value}: {len(platforms)} platforms chosen; give each its own folder in the '
                               f'PLATFORM=DIR form ({forms})')
    return destinations


@dataclass
class AdoptPlan:
    actions: list[str] = field(default_factory=list)
    renames: list[tuple[Path, Path]] = field(default_factory=list)
    copies: list[tuple[Path, Path]] = field(default_factory=list)
    removals: list[Path] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    record: dict = field(default_factory=dict)
    claude_text: str = ''


def read_record(project: Path) -> dict | None:
    path = project / RECORD
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise core.Refused(f'{RECORD.as_posix()} is unreadable ({error}): fix or delete it by hand') from None
    if not (isinstance(data, dict) and isinstance(data.get('files'), list)
            and all(isinstance(entry, dict) and {'path', 'platform', 'sha256'} <= entry.keys()
                    for entry in data['files'])):
        raise core.Refused(f'{RECORD.as_posix()} is not a design-system record: fix or delete it by hand')
    return data


def chosen_platforms(manifest: dict, record: dict | None, requested: list[str] | None) -> list[str]:
    """Requested, else the record's (a re-adopt), else every platform the system has; in PLATFORMS order."""
    available = [platform for platform in core.PLATFORMS if platform in manifest['platforms']]
    if requested:
        missing = [platform for platform in requested if platform not in available]
        if missing:
            raise core.Refused(f'{manifest["name"]} has no {", ".join(missing)} platform '
                               f'(it has {", ".join(available)})')
        return [platform for platform in available if platform in requested]
    recorded = {entry['platform'] for entry in record['files']} if record else set()
    return [platform for platform in available if platform in recorded] or available


def _recorded_build_path(record: dict | None, platform: str, build_file: str) -> str | None:
    """The record's path for a platform's build file: its `from` matches, else the shallowest (fonts sit deeper)."""
    entries = [entry for entry in (record or {}).get('files', []) if entry['platform'] == platform]
    exact = [entry['path'] for entry in entries if entry.get('from') == build_file]
    if exact:
        return exact[0]
    return min((entry['path'] for entry in entries), key=lambda path: len(PurePosixPath(path).parts), default=None)


def _wanted_files(manifest: dict, platforms: list[str], destinations: dict[str, str],
                  record: dict | None) -> list[tuple[str, str, str]]:
    """(destination as given, platform, path in the system) for every file to copy."""
    wanted = []
    for platform in platforms:
        build_file = manifest['platforms'][platform]
        if platform in destinations:
            target = (Path(destinations[platform]) / PurePosixPath(build_file).name).as_posix()
        else:
            target = _recorded_build_path(record, platform, build_file) or DEFAULT_DEST[platform]
        wanted.append((target, platform, build_file))
        if platform == 'web':
            fonts_folder = Path(target).parent / 'fonts'
            wanted += [((fonts_folder / PurePosixPath(font).name).as_posix(), 'web', font)
                       for font in sorted(manifest.get('fonts', {}).get('files', {}))]
    return wanted


def _inside(project: Path, given: str) -> str | None:
    """Project-relative posix path of a destination, None when it resolves outside the project."""
    root = project.resolve()
    try:
        return (project / given).resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def _claude_text(project: Path, name: str) -> bytes | None:
    """CLAUDE.md's new bytes with the block in place; None when its markers are not one BEGIN then one END."""
    path = project / CLAUDE_MD
    if not path.exists():
        return f'{BEGIN}\n{claude_line(name)}\n{END}\n'.encode()
    data = path.read_bytes()
    newline = b'\r\n' if b'\r\n' in data else b'\n'
    begin, end = BEGIN.encode(), END.encode()
    line = claude_line(name).encode()
    if data.count(begin) == 0 and data.count(end) == 0:
        return data + newline + begin + newline + line + newline + end + newline
    if data.count(begin) == 1 and data.count(end) == 1 and data.index(begin) < data.index(end):
        start = data.index(begin) + len(begin)
        return data[:start] + newline + line + newline + data[data.index(end):]
    return None


def plan_adopt(project: Path, name: str, platforms: list[str] | None, destinations: dict[str, str],
               take_over: bool, env: Mapping[str, str], today: str) -> AdoptPlan:
    """Every action and every refusal, nothing written; Refused lists all refusals at once."""
    kind, folder = core.find_source(name, env)
    manifest = core.read_manifest(folder)
    if problems := core.verify(folder):
        raise core.Refused(f"{name}'s files differ from its manifest: its owner runs release ("
                           + '; '.join(problems) + ')')
    record = read_record(project)
    chosen = chosen_platforms(manifest, record, platforms)
    recorded = {entry['path']: entry for entry in (record or {}).get('files', [])}
    plan, refusals, files, seen = AdoptPlan(), [], [], set()
    for given, platform, origin in _wanted_files(manifest, chosen, destinations, record):
        relative = _inside(project, given)
        if relative is None:
            refusals.append(f'{given}: outside the project {project.as_posix()}')
            continue
        if relative in seen:
            refusals.append(f'{relative}: two files of {name} would land here')
            continue
        seen.add(relative)
        target, data = project / relative, (folder / origin).read_bytes()
        files.append({'path': relative, 'platform': platform, 'from': origin, 'sha256': core.content_hash(data)})
        if target.is_dir():
            refusals.append(f'{relative}: a folder is in the way')
            continue
        if target.exists() and not (relative in recorded
                                    and core.content_hash(target.read_bytes()) == recorded[relative]['sha256']):
            backup = target.with_name(target.name + '.pre-adopt')
            if backup.exists():
                refusals.append(f'{relative}: present, and {relative}.pre-adopt already holds an earlier copy: '
                                'move one of them away')
                continue
            if not take_over:
                refusals.append(f'{relative}: present and not an unedited copy from an earlier adopt '
                                '(--take-over keeps it as .pre-adopt)')
                continue
            plan.renames.append((target, backup))
            plan.actions.append(f'rename {relative} -> {relative}.pre-adopt')
        plan.copies.append((folder / origin, target))
        plan.actions.append(f'copy {origin} -> {relative}')
    for relative, entry in sorted(recorded.items()):
        target = project / relative
        if relative in seen or not target.is_file():
            continue
        if core.content_hash(target.read_bytes()) == entry['sha256']:
            plan.removals.append(target)
            plan.actions.append(f'remove {relative}')
        else:
            plan.left.append(f'left (edited here): {relative}')
    claude = _claude_text(project, name)
    if claude is None:
        refusals.append(f'{CLAUDE_MD}: its {BEGIN} / {END} markers are not one begin then one end: fix by hand')
    if refusals:
        raise core.Refused('\n'.join(refusals))
    plan.actions += [f'write {RECORD.as_posix()}', f'{CLAUDE_MD}: design system line']
    plan.record = {'name': manifest['name'], 'version': manifest['version'], 'source': kind, 'adopted': today,
                   'files': sorted(files, key=lambda entry: entry['path'])}
    plan.claude_text = claude.decode('utf-8', 'surrogateescape')  # bytes kept as found
    return plan


def apply_adopt(project: Path, plan: AdoptPlan) -> None:
    """Order: renames, copies, removals, record, CLAUDE.md."""
    for path, backup in plan.renames:
        path.rename(backup)
    for source, target in plan.copies:
        target.parent.mkdir(parents=True, exist_ok=True)
        core.write_bytes(target, source.read_bytes())
    for path in plan.removals:
        path.unlink()
    (project / RECORD).parent.mkdir(parents=True, exist_ok=True)
    core.write_text(project / RECORD, json.dumps(plan.record, indent=2) + '\n')
    core.write_bytes(project / CLAUDE_MD, plan.claude_text.encode('utf-8', 'surrogateescape'))


def _source_line(record: dict, env: Mapping[str, str]) -> str:
    try:
        _, folder = core.find_source(record['name'], env)
        version = core.read_manifest(folder)['version']
    except core.Refused:
        return 'source: source missing on this machine'
    if core.version_key(version) > core.version_key(record['version']):
        return f'source: newer: v{version}'
    if core.version_key(version) < core.version_key(record['version']):
        return f'source: older: v{version}'
    return 'source: current'


def check_project(project: Path, env: Mapping[str, str]) -> tuple[int, list[str]]:
    """(exit code, lines): 1 when any adopted file is edited here or missing; the source's version only warns."""
    record = read_record(project)
    if record is None:
        return 0, ['no design system adopted']
    lines, drift = [f'{record.get("name")} {record.get("version")} ({record.get("source")})'], False
    for entry in record['files']:
        path = project / entry['path']
        if not path.is_file():
            state = 'missing'
        elif core.content_hash(path.read_bytes()) == entry['sha256']:
            state = 'same'
        else:
            state = 'edited here'
        drift = drift or state != 'same'
        lines.append(f'{state}: {entry["path"]}')
    lines.append(_source_line(record, env))
    return (1 if drift else 0), lines


def _project(options: argparse.Namespace) -> Path:
    return Path(options.project) if options.project else project_root(Path.cwd())


def run_adopt(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    project = _project(options)
    record = read_record(project)
    _, folder = core.find_source(options.name, env)
    platforms = chosen_platforms(core.read_manifest(folder), record, options.platform)
    destinations = parse_destinations(options.to or [], platforms)
    plan = plan_adopt(project, options.name, platforms, destinations, options.take_over, env,
                      date.today().isoformat())
    print('\n'.join(plan.actions + plan.left))
    if not options.apply:
        print('plan only: add --apply to write')
        return 0
    apply_adopt(project, plan)
    print(f'adopted {plan.record["name"]} {plan.record["version"]} into {project.as_posix()}')
    return 0


def run_check(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    code, lines = check_project(_project(options), env)
    print('\n'.join(lines))
    return code


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    adopt = subparsers.add_parser('adopt', help="copy a system's build files into a project (plan; --apply writes)")
    adopt.add_argument('name')
    adopt.add_argument('--platform', action='append', choices=core.PLATFORMS,
                       help='repeat for several; default: the earlier adopt\'s, else every one the system has')
    adopt.add_argument('--to', action='append', metavar='DIR|PLATFORM=DIR',
                       help="folder for a platform's build file (bare DIR with one platform only)")
    adopt.add_argument('--take-over', action='store_true',
                       help='a present project file is kept as <file>.pre-adopt, then replaced')
    adopt.add_argument('--project', help='project root (default: nearest folder holding .git)')
    adopt.add_argument('--apply', action='store_true', help='write; without it, print the plan only')
    adopt.set_defaults(run=run_adopt)
    check = subparsers.add_parser('check', help='adopted files vs their record; the source version as a warning')
    check.add_argument('--project', help='project root (default: nearest folder holding .git)')
    check.set_defaults(run=run_check)
