"""Design systems CLI: list, show, register, forget here; other modules add theirs (COMMAND_MODULES).

Usage: python "$HOME/.claude/skills/design-systems/design_system.py" <command>
Exit: 0 ok, 1 check found drift, 2 refused or usage (message on stderr, no traceback).
"""
import argparse
import importlib
import os
import sys
from collections.abc import Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # siblings import from an installed copy run anywhere
import design_system_core as core  # noqa: E402

# Sibling modules with register_commands(subparsers): each subparser sets run=fn(options, env) -> int.
COMMAND_MODULES: tuple[str, ...] = ('design_system_adopt', 'design_system_owner')


def platform_list(manifest: dict) -> list[str]:
    return [platform for platform in core.PLATFORMS if platform in manifest['platforms']]


def status_line(name: str, kind: str, folder: Path) -> str:
    """`<name> <version> <kind> <platforms> <ok|missing: path|changed: first problem>`."""
    if not folder.is_dir():
        return f'{name} - {kind} - missing: {folder.as_posix()}'
    try:
        manifest = core.read_manifest(folder)
    except core.Refused as error:
        return f'{name} - {kind} - changed: {error}'
    problems = core.verify(folder)
    state = f'changed: {problems[0]}' if problems else 'ok'
    return f'{name} {manifest["version"]} {kind} {",".join(platform_list(manifest))} {state}'


def run_list(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    registered = core.read_machine_list(env)
    lines = [status_line(name, 'shipped', core.shipped_root(env) / name) for name in core.shipped_names(env)]
    lines += [status_line(name, 'registered', Path(folder)) for name, folder in sorted(registered.items())]
    print('\n'.join(lines) if lines else 'no design systems on this machine')
    return 0


def run_show(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    kind, folder = core.find_source(options.name, env)
    manifest = core.read_manifest(folder)
    folder = folder.resolve()
    platforms = ', '.join(f'{platform} {manifest["platforms"][platform]}' for platform in platform_list(manifest))
    lines = [f'{manifest["name"]} {manifest["version"]} ({kind})', manifest['description'],
             f'platforms: {platforms}', 'Read first:']
    lines += [str(folder / relative) for relative in manifest['guidance']]
    if 'fonts' in manifest:
        licences = manifest['fonts']['licence']
        lines += [f'fonts: {folder / licence}' for licence in (licences if isinstance(licences, list) else [licences])]
    print('\n'.join(lines))
    return 0


def run_register(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    name, folder = options.name, Path(options.folder).resolve()
    entries = core.read_machine_list(env)  # a bad list refuses before anything else
    if not core.SLUG.fullmatch(name):
        raise core.Refused(f'{name!r} is not a slug (a-z first, then a-z, 0-9, -)')
    if name in core.shipped_names(env):
        raise core.Refused(f'{name} is a shipped design system: give a private one its own name')
    if name in entries:
        raise core.Refused(f'{name} is already registered at {Path(entries[name]).as_posix()}: '
                           f'forget {name} first to move it')
    if core.inside_sinter_checkout(folder):
        raise core.Refused(f'{folder.as_posix()} is inside a Sinter checkout: a private design system lives '
                           'outside Sinter, in its own folder')
    if not folder.is_dir():
        raise core.Refused(f'{folder.as_posix()} is not a folder')
    manifest = core.read_manifest(folder)
    manifest_path = (folder / core.MANIFEST).as_posix()
    if manifest['name'] != name:
        raise core.Refused(f'{manifest_path} names {manifest["name"]!r}, not {name!r}: register it under its own name')
    if manifest['shipped']:
        raise core.Refused(f'{manifest_path} says shipped: true; a registered system is private (shipped: false)')
    problems = core.verify(folder)
    if problems:
        raise core.Refused(f'{folder.as_posix()} does not match its release: ' + '; '.join(problems)
                           + ' (release records edits)')
    entries[name] = str(folder)
    core.write_machine_list(env, entries)
    print(f'registered {name} {manifest["version"]} at {folder.as_posix()}')
    return 0


def run_forget(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    entries = core.read_machine_list(env)
    if options.name not in entries:
        raise core.Refused(f'{options.name} is not registered on this machine: list shows what is')
    folder = entries.pop(options.name)
    core.write_machine_list(env, entries)
    print(f'forgot {options.name}; its folder {Path(folder).as_posix()} is left as it is')
    return 0


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    subparsers.add_parser('list', help='every design system on this machine and its state').set_defaults(run=run_list)
    show = subparsers.add_parser('show', help="one system's version, platforms and the guidance to read first")
    show.add_argument('name')
    show.set_defaults(run=run_show)
    register = subparsers.add_parser('register', help='add a private system (its folder stays where it is)')
    register.add_argument('name')
    register.add_argument('folder')
    register.set_defaults(run=run_register)
    forget = subparsers.add_parser('forget', help='drop a registered system from this machine (folder kept)')
    forget.add_argument('name')
    forget.set_defaults(run=run_forget)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='design_system.py', description='Shared design systems for projects.')
    subparsers = parser.add_subparsers(dest='command', required=True)
    register_commands(subparsers)
    for module_name in COMMAND_MODULES:
        importlib.import_module(module_name).register_commands(subparsers)
    return parser


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    env = os.environ if env is None else env
    try:
        options = build_parser().parse_args(argv)
    except SystemExit as stop:  # argparse: usage error (2) or --help (0); none leaks to a caller
        return 0 if stop.code == 0 else 2
    try:
        return options.run(options, env)
    except core.Refused as error:
        print(error, file=sys.stderr)
        return 2
    except OSError as error:  # a locked or unreadable file outside adopt's own step report
        print(f'stopped: {error}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
