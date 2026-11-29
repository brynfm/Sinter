"""Installs / removes the CIDE probe (S0a) into an Antigravity home. Temporary: the probe plugin `cide-probe`, its
sidecar and a PROMPT.md for the owner; never touches plugins/cide.
  python install_probe.py --home <home>            plan only (what would be written)
  python install_probe.py --home <home> --apply    write; a rerun writes nothing
  python install_probe.py --home <home> --remove   delete every recorded file and the record (--keep-logs keeps logs)
Layout under <home>/.gemini: config/plugins/cide-probe/{plugin.json,hooks.json,scripts/probe_hook.py},
config/sidecars/cide-probe/{sidecar.json,probe_sidecar.py,probe_hook.py}, cide/probe/{PROMPT.md,installed.json} plus
the logs and flag files the probe makes. A symlink on any target path refuses with nothing written."""
import argparse
import json
import os
import sys
from pathlib import Path

CIDE_ROOT = Path(__file__).resolve().parents[3]
SOURCE = Path('harness') / 'antigravity' / 'probe'
PLUGIN_ID = 'cide-probe'
RECORD = 'installed.json'
PROBE_PRODUCED = ('hook.log', 'sidecar.log', 'inject-on', 'fail-timeout', 'fail-exit1', 'fail-junk', 'wake-target')


class ProbeRefusal(Exception):
    pass


def hook_command(interpreter, script):
    """Same quoting as cidelib.antigravity.hook_command: a path is quoted only when it holds whitespace."""
    return ' '.join(f'"{path}"' if any(char.isspace() for char in path) else path for path in (interpreter, script))


def default_python():
    """The machine's Python as an absolute posix path: cidelib's find_interpreter when importable, else this one."""
    try:
        if str(CIDE_ROOT) not in sys.path:
            sys.path.insert(0, str(CIDE_ROOT))
        from cidelib.antigravity import find_interpreter
        found = find_interpreter('python')
        if found:
            return found
    except Exception:
        pass
    return Path(sys.executable).as_posix()


def _text(cide, name):
    return (Path(cide) / SOURCE / name).read_text(encoding='utf-8')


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


def plan(home, cide, python):
    """{absolute path: bytes} for every file the probe installs, the record last. Pure: writes nothing."""
    home, cide = Path(home), Path(cide)
    gemini = home / '.gemini'
    plugin = gemini / 'config' / 'plugins' / PLUGIN_ID
    sidecar = gemini / 'config' / 'sidecars' / PLUGIN_ID
    probe = gemini / 'cide' / 'probe'
    hook_script = (plugin / 'scripts' / 'probe_hook.py').as_posix()
    sidecar_script = (sidecar / 'probe_sidecar.py').as_posix()
    claude_sessions = (home / '.claude' / 'skills' / 'sessions' / 'sessions.py').as_posix()
    values = {'command': hook_command(python, hook_script), 'python': python, 'script': sidecar_script,
              'probe_dir': probe.as_posix()}
    plugin_json = {'name': PLUGIN_ID, 'displayName': 'CIDE probe',
                   'description': 'Temporary CIDE probe: logs hook behaviour by name. Remove after the check.',
                   'version': '0.0.0-probe'}
    prompt = _text(cide, 'PROMPT.md')
    allow_rule = f'command({python} {claude_sessions})'  # unverified: path form and quoting of a Windows command rule
    for key, value in {'allow_rule': allow_rule, 'python': python, 'sessions': claude_sessions,
                       'probe_dir': probe.as_posix()}.items():
        prompt = prompt.replace('{' + key + '}', value)
    files = {
        plugin / 'plugin.json': _json_bytes(plugin_json),
        plugin / 'hooks.json': _json_bytes(_fill(json.loads(_text(cide, 'hooks.json')), values)),
        plugin / 'scripts' / 'probe_hook.py': _text(cide, 'probe_hook.py').encode('utf-8'),
        sidecar / 'sidecar.json': _json_bytes(_fill(json.loads(_text(cide, 'sidecar.json')), values)),
        sidecar / 'probe_sidecar.py': _text(cide, 'probe_sidecar.py').encode('utf-8'),
        sidecar / 'probe_hook.py': _text(cide, 'probe_hook.py').encode('utf-8'),
        probe / 'PROMPT.md': prompt.encode('utf-8'),
    }
    record = {'paths': sorted(path.as_posix() for path in files)}
    files[probe / RECORD] = _json_bytes(record)
    return files


def _is_link(path):
    return path.is_symlink() or (hasattr(os.path, 'isjunction') and os.path.isjunction(path))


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
    """Deletes every recorded path under <home>/.gemini, the record, the probe's logs and flags, empty folders."""
    home = Path(home)
    gemini = home / '.gemini'
    probe = gemini / 'cide' / 'probe'
    record = probe / RECORD
    check_links(home, [record])
    if not record.exists():
        return []
    try:
        listed = json.loads(record.read_text(encoding='utf-8')).get('paths', [])
    except (OSError, ValueError):
        raise ProbeRefusal('the record is unreadable: nothing removed.')
    targets = []
    for item in listed:
        path = Path(item)
        if gemini not in path.parents:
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
    for folder in (config / 'plugins' / PLUGIN_ID / 'scripts', config / 'plugins' / PLUGIN_ID,
                   config / 'sidecars' / PLUGIN_ID, probe):
        if folder.is_dir() and not folder.is_symlink() and not any(folder.iterdir()):
            folder.rmdir()
    return removed


def main(argv=None):
    parser = argparse.ArgumentParser(description='Install or remove the CIDE probe in an Antigravity home.')
    parser.add_argument('--home', required=True, help='the home folder (its .gemini is used)')
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--remove', action='store_true')
    parser.add_argument('--keep-logs', action='store_true')
    parser.add_argument('--python', help='absolute interpreter for the hook line (default: the machine Python)')
    parser.add_argument('--cide', default=str(CIDE_ROOT), help='CIDE checkout holding the probe sources')
    args = parser.parse_args(argv)
    home = Path(args.home)
    try:
        if args.remove:
            removed = remove(home, args.keep_logs)
            print(f'removed {len(removed)} file(s)')
            return 0
        files = plan(home, Path(args.cide), args.python or default_python())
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
