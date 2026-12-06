"""Installs / removes the Sinter probe (S0a) into an Antigravity home. Temporary: the probe plugin `sinter-probe`, its
sidecar and PROMPT.md, PROMPT-L1.md for the owner; never touches plugins/sinter.
  python install_probe.py --home <home>            plan only (what would be written)
  python install_probe.py --home <home> --apply    write; a rerun writes nothing
  python install_probe.py --home <home> --remove   delete every recorded file and the record (--keep-logs keeps logs)
Layout under <home>/.gemini: config/plugins/sinter-probe/{plugin.json,hooks.json,scripts/probe_hook.py},
config/sidecars/sinter-probe/{sidecar.json,probe_sidecar.py,probe_hook.py},
sinter/probe/{PROMPT.md,PROMPT-L1.md,installed.json} plus the logs and flag files the probe makes. A symlink or junction on any target path refuses with nothing written.
plugin.json follows agy-customizations/docs/plugins.md (name, displayName, description, version). The sessions.py
path in the prompts is <CLAUDE_CONFIG_DIR when set at install time, else <home>/.claude>/skills/sessions/sessions.py."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

SINTER_ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path('harness') / 'antigravity' / 'probe'
PLUGIN_ID = 'sinter-probe'
RECORD = 'installed.json'
PROBE_PRODUCED = ('hook.log', 'sidecar.log', 'inject-on', 'fail-timeout', 'fail-exit1', 'fail-junk', 'wake-target')


class ProbeRefusal(Exception):
    pass


def hook_command(interpreter, script):
    """Same quoting as sinterlib.antigravity.hook_command: a path is quoted only when it holds whitespace."""
    return ' '.join(f'"{path}"' if any(char.isspace() for char in path) else path for path in (interpreter, script))


def default_python():
    """The machine's Python as an absolute posix path: sinterlib's find_interpreter when importable, else this one."""
    try:
        if str(SINTER_ROOT) not in sys.path:
            sys.path.insert(0, str(SINTER_ROOT))
        from sinterlib.antigravity import find_interpreter
        found = find_interpreter('python')
        if found:
            return found
    except Exception:
        pass
    return Path(sys.executable).as_posix()


def _text(sinter, name):
    return (Path(sinter) / SOURCE / name).read_text(encoding='utf-8')


def _fill(node, values):
    if isinstance(node, str):
        for key, value in values.items():
            node = node.replace('{' + key + '}', value)
        return node
    if isinstance(node, list):
        return [_fill(item, values) for item in node]
    if isinstance(node, dict):
        return {key: _fill(item, values) for key, item in node.items() if key != '_comment'}
    return node


def _json_bytes(data):
    return (json.dumps(data, indent=2) + '\n').encode('utf-8')  # no BOM: Antigravity v2.33 fixed BOM only on read


def plan(home, sinter, python, claude_config=None):
    """{absolute path: bytes} for every file the probe installs, the record last. Pure: writes nothing."""
    home, sinter = Path(home), Path(sinter)
    gemini = home / '.gemini'
    plugin = gemini / 'config' / 'plugins' / PLUGIN_ID
    sidecar = gemini / 'config' / 'sidecars' / PLUGIN_ID
    probe = gemini / 'sinter' / 'probe'
    hook_script = (plugin / 'scripts' / 'probe_hook.py').as_posix()
    sidecar_script = (sidecar / 'probe_sidecar.py').as_posix()
    config = Path(claude_config or os.environ.get('CLAUDE_CONFIG_DIR') or home / '.claude')
    claude_sessions = (config / 'skills' / 'sessions' / 'sessions.py').as_posix()
    values = {'command': hook_command(python, hook_script), 'python': python, 'script': sidecar_script,
              'probe_dir': probe.as_posix()}
    plugin_json = {'name': PLUGIN_ID, 'displayName': 'Sinter probe',
                   'description': 'Temporary Sinter probe: logs hook behaviour by name. Remove after the check.',
                   'version': '0.0.0-probe'}
    allow_rule = f'command({python} {claude_sessions})'  # unverified: path form and quoting of a Windows command rule
    prompt_values = {'allow_rule': allow_rule, 'python': python, 'sessions': claude_sessions,
                     'probe_dir': probe.as_posix(), 'sinter': sinter.as_posix(),
                     'sessions_command': f'{python} {claude_sessions}'}

    def prompt_text(name):
        text = _text(sinter, name)
        for key, value in prompt_values.items():
            text = text.replace('{' + key + '}', value)
        return text

    files = {
        plugin / 'plugin.json': _json_bytes(plugin_json),
        plugin / 'hooks.json': _json_bytes(_fill(json.loads(_text(sinter, 'hooks.json')), values)),
        plugin / 'scripts' / 'probe_hook.py': _text(sinter, 'probe_hook.py').encode('utf-8'),
        sidecar / 'sidecar.json': _json_bytes(_fill(json.loads(_text(sinter, 'sidecar.json')), values)),
        sidecar / 'probe_sidecar.py': _text(sinter, 'probe_sidecar.py').encode('utf-8'),
        sidecar / 'probe_hook.py': _text(sinter, 'probe_hook.py').encode('utf-8'),
        probe / 'PROMPT.md': prompt_text('PROMPT.md').encode('utf-8'),
        probe / 'PROMPT-L1.md': prompt_text('PROMPT-L1.md').encode('utf-8'),
    }
    record = {'paths': sorted(path.as_posix() for path in files)}
    files[probe / RECORD] = _json_bytes(record)
    return files


def _is_link(path):
    """Symlink or junction. os.path.isjunction exists from Python 3.12; before that a path whose realpath differs from
    its abspath (a junction resolves to its target) counts. Only called on folders below home, so a short-name or
    case difference above it cannot trip it."""
    if path.is_symlink():
        return True
    if hasattr(os.path, 'isjunction'):
        return os.path.isjunction(path)
    return os.path.realpath(path) != os.path.abspath(path)


def check_links(home, paths):
    """Refuse when a target or any folder above it, up to home, is a symlink or junction."""
    home = Path(home)
    for path in paths:
        current = Path(path)
        while current != home and home in current.parents:
            if _is_link(current):
                raise ProbeRefusal(f'{current} is a symlink or junction: nothing written.')
            current = current.parent


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.probe-tmp')
    temp.write_bytes(data)
    os.replace(temp, path)


def _state(path, data):
    if not path.exists():
        return 'new'
    return 'same' if path.read_bytes() == data else 'changed'


def apply(home, files):
    """Writes what is new or changed; returns the paths written."""
    check_links(home, files)
    written = []
    for path, data in files.items():
        if _state(path, data) != 'same':
            _write(path, data)
            written.append(path)
    return written


def remove(home, keep_logs=False):
    """Deletes every recorded path under <home>/.gemini (`..` resolved first), the record, the probe's logs and flags,
    __pycache__ folders a run left, then the emptied probe folders. Returns the removed paths; None when no record."""
    home = Path(home)
    gemini = home / '.gemini'
    probe = gemini / 'sinter' / 'probe'
    record = probe / RECORD
    check_links(home, [record])
    if not record.exists():
        return None
    try:
        listed = json.loads(record.read_text(encoding='utf-8')).get('paths', [])
    except (OSError, ValueError):
        raise ProbeRefusal('the record is unreadable: nothing removed.')
    targets = []
    inside = Path(os.path.normpath(os.path.abspath(gemini)))
    for item in listed:
        path = Path(os.path.normpath(os.path.abspath(item)))  # `..` resolved before the check
        if inside not in path.parents:
            raise ProbeRefusal(f'the record names {item}, outside {gemini}: nothing removed.')
        targets.append(path)
    check_links(home, targets)
    removed = []
    extras = [] if keep_logs else [probe / name for name in PROBE_PRODUCED]
    for path in targets + extras + [record]:
        if path.exists() or path.is_symlink():
            path.unlink()
            removed.append(path)
    config = gemini / 'config'
    plugin, sidecar = config / 'plugins' / PLUGIN_ID, config / 'sidecars' / PLUGIN_ID
    for folder in (plugin / 'scripts', plugin, sidecar):  # bytecode a run wrote: not recorded, still ours
        cache = folder / '__pycache__'
        if cache.is_dir() and not _is_link(cache):
            shutil.rmtree(cache)
    for folder in (plugin / 'scripts', plugin, sidecar, config / 'sidecars', probe, gemini / 'sinter'):
        if folder.is_dir() and not _is_link(folder) and not any(folder.iterdir()):
            folder.rmdir()
    return removed


def visible_probe_files(home):
    """Probe files that exist under <home>/.gemini, recorded or not (for a remove with no record)."""
    gemini = Path(home) / '.gemini'
    found = []
    for folder in (gemini / 'config' / 'plugins' / PLUGIN_ID, gemini / 'config' / 'sidecars' / PLUGIN_ID,
                   gemini / 'sinter' / 'probe'):
        if folder.is_dir() and not _is_link(folder):
            found.extend(path for path in sorted(folder.rglob('*')) if path.is_file())
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description='Install or remove the Sinter probe in an Antigravity home.')
    parser.add_argument('--home', required=True, help='the home folder (its .gemini is used)')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--remove', action='store_true')
    parser.add_argument('--keep-logs', action='store_true')
    parser.add_argument('--python', help='absolute interpreter for the hook line (default: the machine Python)')
    parser.add_argument('--sinter', default=str(SINTER_ROOT), help='Sinter checkout holding the probe sources')
    args = parser.parse_args(argv)
    home = Path(args.home)
    try:
        if args.remove:
            removed = remove(home, args.keep_logs)
            if removed is None:
                seen = visible_probe_files(home)
                print('nothing is recorded (no installed.json): nothing removed.'
                      + (f' Probe files seen, left alone: {", ".join(p.as_posix() for p in seen)}' if seen else ''))
                return 0
            print(f'removed {len(removed)} file(s)')
            return 0
        files = plan(home, Path(args.sinter), args.python or default_python())
        check_links(home, files)
        if not args.apply:
            for path, data in files.items():
                print(f'{_state(path, data):8} {path.as_posix()}')
            print('plan only: add --apply to write')
            return 0
        written = apply(home, files)
        print(f'wrote {len(written)} file(s)' if written else 'nothing to write: already installed')
        for path in written:
            print(f'  {path.as_posix()}')
        return 0
    except ProbeRefusal as refusal:
        print(f'refused: {refusal}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
