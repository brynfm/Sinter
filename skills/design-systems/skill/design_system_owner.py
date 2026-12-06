"""Design systems owner commands: `new` starts a private system from a shipped one, `release` records its edits.

Stdlib only. A private system is never copied into Sinter and never a template: `new` starts only from shipped ones.
"""
import argparse
import json
import shutil
from collections.abc import Mapping
from pathlib import Path

import design_system_core as core

STARTING_VERSION = '0.1.0'


def own_header(name: str, platform: str) -> str:
    """Line 1 of a private system's platform file: edit the file, then release."""
    text = f'Design system {name}: edit here, then run design_system.py release {name}.'
    return f'/* {text} */' if platform == 'web' else f'"""{text}"""'


def _replace_first_line(data: bytes, line: str) -> bytes:
    """New first line, the old line ending kept, the rest byte for byte."""
    head, separator, rest = data.partition(b'\n')
    ending = b'\r\n' if head.endswith(b'\r') else b'\n'
    return line.encode('utf-8') + ending + rest if separator else line.encode('utf-8') + ending


def _hash_files(folder: Path, relatives) -> dict[str, str]:
    return {relative: core.content_hash((folder / relative).read_bytes()) for relative in sorted(relatives)}


def _font_files(folder: Path, manifest: dict) -> list[str]:
    """Every file under fonts/ (the licence included), as the manifest names them; system litter skipped."""
    fonts = folder / 'fonts'
    return [path.relative_to(folder).as_posix() for path in fonts.rglob('*')
            if path.is_file() and not core.is_litter(path.name)] if 'fonts' in manifest and fonts.is_dir() else []


def _check_new(name: str, to: Path, from_name: str, env: Mapping[str, str]) -> Path:
    """Every refusal, before anything is made; returns the shipped folder to copy."""
    registered = core.read_machine_list(env)
    shipped = core.shipped_names(env)
    if from_name == core.OLD_DESIGN_SYSTEM and from_name not in shipped and core.SHIPPED_DESIGN_SYSTEM in shipped:
        from_name = core.SHIPPED_DESIGN_SYSTEM  # the shipped system's earlier name
    if not core.SLUG.fullmatch(name):
        raise core.Refused(f'{name!r} is not a slug (a-z first, then a-z, 0-9, -)')
    if name in shipped:
        raise core.Refused(f'{name} is a shipped design system: give a private one its own name')
    if name in registered:
        raise core.Refused(f'{name} is already registered at {Path(registered[name]).as_posix()}: '
                           f'forget {name} first, or pick another name')
    if from_name not in shipped:
        raise core.Refused(f'{from_name} is not shipped: new starts only from a shipped design system '
                           f'({", ".join(shipped) or "none here"})')
    if core.inside_sinter_checkout(to):
        raise core.Refused(f'{to.as_posix()} is inside a Sinter checkout: a private design system lives '
                           'outside Sinter, in its own folder')
    if to.exists() and not (to.is_dir() and not any(to.iterdir())):
        raise core.Refused(f'{to.as_posix()} exists and is not empty: give a new or empty folder')
    return core.shipped_root(env) / from_name


def new_system(name: str, to: Path, from_name: str, env: Mapping[str, str]) -> Path:
    to = Path(to).resolve()
    source = _check_new(name, to, from_name, env)
    existed = to.exists()
    try:
        shutil.copytree(source, to, dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
        manifest = core.read_manifest(to)
        for platform, relative in manifest['platforms'].items():
            path = to / relative
            core.write_bytes(path, _replace_first_line(path.read_bytes(), own_header(name, platform)))
        source_version = manifest['version']
        manifest.update(name=name, version=STARTING_VERSION, released=STARTING_VERSION, shipped=False,
                        description=f'{name}: started from {from_name} {source_version}')
        manifest['files'] = _hash_files(to, manifest['platforms'].values())
        if 'fonts' in manifest:
            manifest['fonts']['files'] = _hash_files(to, _font_files(to, manifest))
        core.write_text(to / core.MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
        problems = core.verify(to)
        if problems:
            raise core.Refused(f'{to.as_posix()}: the copy does not verify: ' + '; '.join(problems))
        entries = core.read_machine_list(env)
        entries[name] = str(to)
        core.write_machine_list(env, entries)
    except BaseException:
        shutil.rmtree(to, ignore_errors=True)
        if existed:
            to.mkdir(exist_ok=True)
        raise
    return to


def release(name: str, env: Mapping[str, str]) -> str:
    kind, folder = core.find_source(name, env)
    if kind == 'shipped':
        raise core.Refused("Sinter's own is released by mods/build/make_themes.py")
    manifest = core.read_manifest(folder)
    version, released = manifest['version'], manifest['released']
    if core.version_key(version) < core.version_key(released):
        raise core.Refused(f'{name} version {version} is lower than its released {released}: raise version')
    files = manifest['files']
    fonts = manifest.get('fonts', {}).get('files', {})
    missing = [relative for relative in (*files, *fonts) if not (folder / relative).is_file()]
    if missing:
        raise core.Refused(f'{name}: missing file(s) {", ".join(missing)}: restore them before release')
    new_files = _hash_files(folder, manifest['platforms'].values())
    new_fonts = _hash_files(folder, _font_files(folder, manifest)) if 'fonts' in manifest else {}
    changed = sorted({path for path in (*new_files, *files) if new_files.get(path) != files.get(path)}
                     | {path for path in (*new_fonts, *fonts) if new_fonts.get(path) != fonts.get(path)})
    if changed and version == released:
        raise core.Refused(f'{name}: {", ".join(changed)} changed since release {released} but version is still '
                           f'{version}: raise version in {core.MANIFEST}, then release')
    problems = [problem for platform, relative in manifest['platforms'].items()
                if (problem := core.token_problem(platform, relative,
                                                  (folder / relative).read_text(encoding='utf-8', errors='replace')))]
    if problems:
        raise core.Refused(f'{name}: ' + '; '.join(problems) + ': a design system keeps every required token')
    if not changed and version == released:
        return f'nothing changed: {name} {version}'
    manifest['files'] = new_files
    if 'fonts' in manifest:
        manifest['fonts']['files'] = new_fonts
    manifest['released'] = version
    core.write_text(folder / core.MANIFEST, json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    return f'released {name} {version}'


def run_new(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    folder = new_system(options.name, Path(options.to), options.source, env)
    print(f'created {options.name} {STARTING_VERSION} at {folder.as_posix()}, registered on this machine; '
          f'edit its build files, raise version, then run release {options.name}')
    return 0


def run_release(options: argparse.Namespace, env: Mapping[str, str]) -> int:
    print(release(options.name, env))
    return 0


def register_commands(subparsers: argparse._SubParsersAction) -> None:
    new = subparsers.add_parser('new', help='start a private system from a shipped one')
    new.add_argument('name')
    new.add_argument('--to', required=True, help='a new or empty folder, outside any Sinter checkout')
    new.add_argument('--from', dest='source', default=core.SHIPPED_DESIGN_SYSTEM, help='a shipped system (default sinter)')
    new.set_defaults(run=run_new)
    release_parser = subparsers.add_parser('release', help="record a private system's edits as its version")
    release_parser.add_argument('name')
    release_parser.set_defaults(run=run_release)
