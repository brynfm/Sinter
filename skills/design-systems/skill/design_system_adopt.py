"""adopt and check: copy a system's build files into a project, record them, keep the instruction file's one line
(AGENTS.md or CLAUDE.md: the file holding the block; none holds it -> AGENTS.md where Claude Code loads it, else
CLAUDE.md, there or new; both hold it -> refused, naming both).

Adopt computes every action and refusal before any write; a project file is never overwritten silently.
"""
import argparse
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from functools import partial
from pathlib import Path, PurePosixPath

import design_system_core as core
from instruction_files import _same_file, new_section_file

RECORD = Path('.claude/design-system.json')
BEGIN = '<!-- design-system:begin -->'
END = '<!-- design-system:end -->'
DEFAULT_DEST = {'web': 'assets/tokens.css', 'python': 'design_tokens.py'}
INSTRUCTION_NAMES = ('AGENTS.md', 'CLAUDE.md')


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
    instruction_file: str = 'CLAUDE.md'  # project-relative name the block is written to


def _canonical(relative: object) -> bool:
    """A record path as adopt writes it: posix, relative, no `.`/`..`/empty parts, no drive."""
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative:
        return False
    path = PurePosixPath(relative)
    return str(path) == relative and relative != '.' and not path.is_absolute() and '..' not in path.parts


def _record_problem(project: Path, data: object) -> str | None:
    """First reason a record cannot be trusted; every path checked, since removals and check act on them."""
    if not isinstance(data, dict):
        return 'not a design-system record'
    for key in ('name', 'version', 'source'):
        if not isinstance(data.get(key), str):
            return f'{key} is missing or not text'
    if not core.SEMVER.fullmatch(data['version']):
        return f'version {data["version"]!r} is not MAJOR.MINOR.PATCH'
    if not isinstance(data.get('files'), list):
        return 'files is not a list'
    for index, entry in enumerate(data['files']):
        if not (isinstance(entry, dict) and all(isinstance(entry.get(key), str)
                                                for key in ('path', 'platform', 'sha256'))):
            return f'files entry {index} lacks a text path, platform or sha256'
        if not _canonical(entry['path']):
            return f'files entry {entry["path"]}: not a plain project-relative path'
        if _inside(project, entry['path']) is None:
            return f'files entry {entry["path"]}: outside the project'
    return None


def read_record(project: Path) -> dict | None:
    path = project / RECORD
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise core.Refused(f'{RECORD.as_posix()} is unreadable ({error}): fix or delete it by hand') from None
    if problem := _record_problem(project, data):
        raise core.Refused(f'{RECORD.as_posix()}: {problem}: fix or delete it by hand')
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


def _write_path(project: Path, relative: str) -> Path | None:
    """Where a write to project/relative lands, links followed (a linked instruction file stays a link); None = outside."""
    resolved = (project / relative).resolve()
    try:
        resolved.relative_to(project.resolve())
    except ValueError:
        return None
    return resolved


def _blocked_by(project: Path, relative: str) -> str | None:
    """The first ancestor folder of project/relative that exists as a file, project-relative; None = clear."""
    for parent in reversed(PurePosixPath(relative).parents):
        if str(parent) != '.' and (project / parent).exists() and not (project / parent).is_dir():
            return parent.as_posix()
    return None


def _read_only(path: Path) -> bool:
    return path.exists() and not os.access(path, os.W_OK)


def _target_problem(project: Path, relative: str) -> str | None:
    """Why the record or the instruction file cannot be written where it is; None = writable."""
    if blocked := _blocked_by(project, relative):
        return f'{blocked}: a file is where a folder must be (for {relative})'
    path = project / relative
    if path.exists() and not path.is_file():
        return f'{relative}: not a file'
    if _write_path(project, relative) is None:
        return f'{relative}: a link to outside the project'
    if _read_only(path):
        return f'{relative}: read-only: make it writable, then adopt again'
    return None


def _holds_block(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        data = path.read_bytes()
    except OSError as error:
        raise core.Refused(f'{path.name} cannot be read ({error.strerror or error})') from None
    return BEGIN.encode() in data or END.encode() in data


def instruction_file(project: Path) -> str:
    """The instruction file the block goes to: the one holding it; none -> the one Claude Code loads
    (instruction_files). Refused naming both when both hold it."""
    holding = [project / name for name in INSTRUCTION_NAMES if _holds_block(project / name)]
    if len(holding) > 1 and not _same_file(*holding):
        raise core.Refused(f'{holding[0].name} and {holding[1].name} both hold the design system block ({BEGIN}): '
                           'keep it in one, then adopt again')
    return holding[0].name if len(holding) == 1 else new_section_file(project).name


def _claude_text(project: Path, name: str, file_name: str) -> bytes | None:
    """The instruction file's new bytes with the block in place; None when its markers are not one BEGIN then one
    END."""
    path = project / file_name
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
    if kind == 'registered' and core.inside_sinter_checkout(project):
        raise core.Refused(f'{project.as_posix()} is inside a Sinter checkout: a registered (private) design system '
                           'is never adopted into Sinter')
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
        digest = core.content_hash(data)
        entry = {'path': relative, 'platform': platform, 'from': origin, 'sha256': digest}
        files.append(entry)
        if blocked := _blocked_by(project, relative):
            refusals.append(f'{blocked}: a file is where a folder must be (for {relative})')
            continue
        if target.is_dir():
            refusals.append(f'{relative}: a folder is in the way')
            continue
        present = core.content_hash(target.read_bytes()) if target.exists() else None
        # Unedited: the record's copy, or already the new source's bytes (a half-applied adopt run again).
        unedited = present in (digest, recorded.get(relative, {}).get('sha256'))
        # Already the source's bytes but not adopt's: the project's own file, never removed by a later re-adopt.
        if recorded.get(relative, {}).get('preexisting') or (present == digest and relative not in recorded):
            entry['preexisting'] = True
        if present is not None and unedited and _read_only(target):
            refusals.append(f'{relative}: read-only: make it writable, then adopt again')
            continue
        if present is not None and not unedited:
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
        if entry.get('preexisting'):
            plan.left.append(f'kept (in the project before adopt): {relative}')
        elif core.content_hash(target.read_bytes()) != entry['sha256']:
            plan.left.append(f'left (edited here): {relative}')
        elif _read_only(target):
            refusals.append(f'{relative}: read-only: make it writable, then adopt again')
        else:
            plan.removals.append(target)
            plan.actions.append(f'remove {relative}')
    record_problem = _target_problem(project, RECORD.as_posix())
    try:
        file_name = instruction_file(project)
        claude_problem = _target_problem(project, file_name)
    except core.Refused as both:
        file_name, claude_problem = 'CLAUDE.md', str(both)
    refusals += [problem for problem in (record_problem, claude_problem) if problem]
    claude = None if claude_problem else _claude_text(project, name, file_name)
    if claude is None and not claude_problem:
        refusals.append(f'{file_name}: its {BEGIN} / {END} markers are not one begin then one end: fix by hand')
    if refusals:
        raise core.Refused('\n'.join(refusals))
    plan.actions += [f'write {RECORD.as_posix()}', f'{file_name}: design system line']
    plan.instruction_file = file_name
    plan.record = {'name': manifest['name'], 'version': manifest['version'], 'source': kind, 'adopted': today,
                   'files': sorted(files, key=lambda entry: entry['path'])}
    plan.claude_text = claude.decode('utf-8', 'surrogateescape')  # bytes kept as found
    return plan


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    core.write_bytes(target, source.read_bytes())


def _write_through_links(project: Path, relative: str, data: bytes) -> None:
    """A link inside the project is written through, so it stays a link (the plan refused one leading outside)."""
    path = _write_path(project, relative) or project / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_bytes(path, data)


def apply_adopt(project: Path, plan: AdoptPlan) -> None:
    """Order: renames, copies, removals, record, instruction file. An OSError midway -> Refused naming the steps done, the
    one that failed and its error; adopt run again takes copies already made as unedited."""
    def relative(path: Path) -> str:
        return path.relative_to(project).as_posix()
    copy_labels = {action.rsplit(' -> ', 1)[1]: action for action in plan.actions if action.startswith('copy ')}
    steps: list[tuple[str, Callable[[], object]]] = []
    steps += [(f'rename {relative(path)} -> {relative(backup)}', partial(path.rename, backup))
              for path, backup in plan.renames]
    steps += [(copy_labels.get(relative(target), f'copy -> {relative(target)}'), partial(_copy, source, target))
              for source, target in plan.copies]
    steps += [(f'remove {relative(path)}', path.unlink) for path in plan.removals]
    record = (json.dumps(plan.record, indent=2) + '\n').encode('utf-8')
    claude = plan.claude_text.encode('utf-8', 'surrogateescape')
    steps.append((f'write {RECORD.as_posix()}', partial(_write_through_links, project, RECORD.as_posix(), record)))
    steps.append((f'{plan.instruction_file}: design system line',
                  partial(_write_through_links, project, plan.instruction_file, claude)))
    done: list[str] = []
    for label, step in steps:
        try:
            step()
        except OSError as error:
            lines = [f'adopt stopped at: {label} ({error})', 'done before it:', *(f'  {line}' for line in done),
                     'fix the cause, then adopt again: copies already made are taken as they are']
            raise core.Refused('\n'.join(lines)) from None
        done.append(label)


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
    if not options.project:
        return project_root(Path.cwd())
    project = Path(options.project)
    if not project.is_dir():
        raise core.Refused(f'--project {project.as_posix()}: not an existing folder')
    return project


def run_adopt(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    project = _project(options)
    record = read_record(project)
    _, folder = core.find_source(options.name, env)
    platforms = chosen_platforms(core.read_manifest(folder), record, options.platform)
    destinations = parse_destinations(options.to or [], platforms)
    plan = plan_adopt(project, options.name, platforms, destinations, options.take_over, env,
                      date.today().isoformat())
    print('\n'.join([f'project: {project.resolve().as_posix()}', *plan.actions, *plan.left]))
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
