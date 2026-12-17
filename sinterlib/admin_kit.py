"""sinter.py admin-kit (j38): a zip an organization's admin reads to approve Sinter's mods. Design:
docs/2026-11-02-admin-kit-design.md. Never works around policy: the mods count as the organization's only through
the admin's own managed settings and an admin-only folder.

Same guards as pack: the zip is HEAD. Text lives in admin_kit_text/."""
import hashlib
import io
import json
import os
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from sinterlib import doctor, pack, placeholders, process
from sinterlib.config import Refusal, home_dir, posix

TEXT = Path(__file__).parent / 'admin_kit_text'
TEMPLATE = 'org-stacks-template'  # folder under admin_kit_text/, copied into the zip whole (j460)
TEXT_FILES = ('README.md', 'REQUESTER.md', 'MODS.md', 'POLICY-EFFECTS.md')
MARKETPLACE_FILE = 'mods/.claude-plugin/marketplace.json'
# Listed in the marketplace only so a machine moving from the old marketplace finds them; never offered to an admin.
PARKED = ('screen-share',)
DENY_SOURCE = 'machines/linux-sandbox.json'  # the machine list that holds Sinter's deny rules
ENGINE_CALL = re.compile(r'\$\.[a-z]+\.[A-Za-z]+')
VALIDATE_TIMEOUT_S = 120
# Beside each system's managed settings file, whose folder is already writable only by an administrator.
FOLDERS = {
    'windows': 'C:\\Program Files\\ClaudeCode\\sinter-mods',
    'macos': '/Library/Application Support/ClaudeCode/sinter-mods',
    'linux': '/etc/claude-code/sinter-mods',
}
# {pi_state_rule} at each system's default Pi state (migrate_plan.pi_state, no SINTER_PI_STATE; a test pins this
# system's one): managed rules have one value for every user, so a moved Pi state is not covered (POLICY-EFFECTS.md).
PI_STATE_DEFAULTS = {'windows': '~/AppData/Local/sinter/pi', 'macos': '~/.local/state/sinter/pi',
                     'linux': '~/.local/state/sinter/pi'}
PLACEHOLDER = re.compile(r'\{([A-Za-z_][A-Za-z0-9_]*)\}')  # {name}; a brace glob ({pem,key}) has a comma


def _marketplace(sinter: Path) -> dict:
    done = pack._git(sinter, 'show', f'HEAD:{MARKETPLACE_FILE}')
    if done.returncode != 0:
        raise Refusal(f'HEAD holds no {MARKETPLACE_FILE}: {done.stderr.strip()}')
    market = json.loads(done.stdout)
    market['plugins'] = [plugin for plugin in market.get('plugins', []) if plugin.get('name') not in PARKED]
    for plugin in market['plugins']:  # a copied-to-cache source would count as the user's, whatever policy says
        source = plugin.get('source')
        if not (plugin.get('name') and isinstance(source, str) and source.startswith('./')):
            raise Refusal(f"Plugin {plugin.get('name')} is not listed by a relative path, so it could not count as "
                          "the organization's.")
    return market


def _kit_deny(deny: list, system: str) -> list:
    """The machine list's deny rules for managed settings: rule roots -> system defaults, a rule with a
    path placeholder dropped (one value per machine), any other {name} refused (no silent drop)."""
    values = {placeholders.PI_STATE_RULE: PI_STATE_DEFAULTS[system], placeholders.HANDOFF_RULE: '~/.claude/sinter/pi-handoffs',
              placeholders.CLAUDE_RULE: '~/.claude',
              placeholders.HIGH_WATER_RULE: ('~/AppData/Local' if system == 'windows' else '~/.local/state')
              + '/sinter/high-water'}
    if system == 'windows' and placeholders.HIGH_WATER_EDIT in deny:
        deny = [*deny, *[rule for rule in placeholders.WINDOWS_DENIES if rule not in deny]]
    out = []
    for rule in deny:
        names = set(PLACEHOLDER.findall(rule)) if isinstance(rule, str) else set()
        unknown = names - {*values, *placeholders.PATH_PLACEHOLDERS}
        if unknown:
            named = ', '.join(f'{{{name}}}' for name in sorted(unknown))
            raise Refusal(f'{DENY_SOURCE} deny rule {rule} holds {named}: the admin kit knows no value for it. Expand '
                          'it or teach admin_kit.')
        if names & set(placeholders.PATH_PLACEHOLDERS):
            continue
        out.append(placeholders.expand(rule, values))
    return out


def _permissions(sinter: Path, system: str) -> dict:
    """The smallest rules for a managed-rules-only policy; POLICY-EFFECTS.md gives each one's reason."""
    done = pack._git(sinter, 'show', f'HEAD:{DENY_SOURCE}')
    if done.returncode != 0:
        raise Refusal(f'HEAD holds no {DENY_SOURCE}: {done.stderr.strip()}')
    try:
        deny = json.loads(done.stdout)['settings']['permissions']['deny']
        if not isinstance(deny, list):  # review M7: a string would pass into the kit
            raise TypeError(f'deny is {type(deny).__name__}')
    except (ValueError, KeyError, TypeError) as error:
        raise Refusal(f'HEAD:{DENY_SOURCE} holds no settings.permissions.deny list ({error!r}).') from error
    deny = _kit_deny(deny, system)
    python = 'python' if system == 'windows' else 'python3'
    return {'permissions': {'allow': ['mcp__coordinator__sessions',
                                      f'Bash({python} ~/.claude/skills/testing/testing.py *)',
                                      f'Bash({python} ~/.claude/skills/stacks/stacks.py *)'], 'deny': deny}}


def _settings(market: dict, folder: str) -> tuple[dict, dict]:
    """The managed keys, and apart from them the allowlist entry: an allowlist where none exists locks out every
    other marketplace, so it is never in the main file."""
    source = {'source': 'directory', 'path': folder}
    return ({'extraKnownMarketplaces': {market['name']: {'source': source}},
             'enabledPlugins': {f"{plugin['name']}@{market['name']}": True for plugin in market['plugins']}},
            {'strictKnownMarketplaces': [source]})


def _archive(sinter: Path, market: dict) -> dict[str, bytes]:
    """HEAD's marketplace as {path inside marketplace/: bytes}; export-ignore leaves the tests out."""
    with tempfile.TemporaryDirectory() as folder:
        part = Path(folder) / 'mods.zip'
        sources = [f"mods/{plugin['source'][2:]}" for plugin in market['plugins']]
        done = pack._git(sinter, 'archive', '--format=zip', '-o', str(part), 'HEAD', 'mods/.claude-plugin', *sources)
        if done.returncode != 0:
            raise Refusal(f'git archive failed: {done.stderr.strip()}')
        with zipfile.ZipFile(part) as archive:
            files = {name.removeprefix('mods/'): archive.read(name) for name in archive.namelist()
                     if not name.endswith('/')}
    listing = MARKETPLACE_FILE.removeprefix('mods/')
    return {**files, listing: (json.dumps(market, indent=2) + '\n').encode('utf-8')}  # without the parked ones


def find_claude() -> str | None:
    found = doctor._claude(doctor.Probes(env=os.environ, home=home_dir(os.environ)))
    return found['path'] if found.get('present') else None


def _run_validate(claude: str, target: Path, cwd: str) -> process.Ran | None:
    return process.run_bounded([claude, 'plugin', 'validate', str(target)], timeout=VALIDATE_TIMEOUT_S, cwd=Path(cwd))


def _not_run(why: str) -> str:
    return f'Not run: {why}. To run it, from this folder:\n\n    claude plugin validate marketplace\n'


def _validate(claude: str | None, files: dict[str, bytes], market: dict) -> str:
    """Claude Code's own reader over what the zip holds, from a temporary folder; its path is scrubbed. A failed
    validation refuses the kit: an admin must never receive one that does not load. A claude that could not judge
    (hung, or too old for the command) is no verdict: the kit says it was not run."""
    if claude is None:
        return _not_run('no claude on the machine that built this kit')
    report = []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / 'marketplace'
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for target in [root, *(root / plugin['source'][2:] for plugin in market['plugins'])]:
            ran = _run_validate(claude, target, folder)
            said = '' if ran is None else (ran.out + ran.err).strip()
            if ran is not None and ran.code == 1 and 'Validation failed' in said:
                raise Refusal(f'claude plugin validate failed on {target.name}: {said}')
            if ran is None or ran.code != 0:
                return _not_run('claude plugin validate gave no verdict on the machine that built this kit')
            text = ran.out.strip()
            for spelling in {str(root), root.as_posix(), str(root.resolve()), root.resolve().as_posix()}:
                text = re.sub(re.escape(spelling), 'marketplace', text, flags=re.IGNORECASE)
            report.append(f'$ claude plugin validate {posix(target.relative_to(folder))}\n\n{text}\n')
    return '\n'.join(report)


def _calls(mods: dict[str, bytes], market: dict) -> str:
    """Every engine call in each mod's source: the validator cuts its own list short."""
    lines = []
    for plugin in market['plugins']:
        folder = plugin['source'][2:] + '/'
        calls = set()
        for name, data in mods.items():
            if name.startswith(folder) and name.endswith(('.ts', '.tsx')):
                calls |= set(ENGINE_CALL.findall(data.decode('utf-8', 'replace')))
        lines.append(f"{plugin['name']}:\n" + ''.join(f'  {call}\n' for call in sorted(calls)))
    return '\n'.join(lines)


def _sums(files: dict[str, bytes]) -> str:
    return ''.join(f'{hashlib.sha256(files[name]).hexdigest()}  {name}\n' for name in sorted(files))


def _template_names() -> list[str]:
    """TEMPLATE's files git tracks, relative to TEXT: an ignored or untracked file there (Thumbs.db, an editor's
    swap file) passes build's change check, so listing the folder from disk would zip it."""
    done = pack._git(TEXT, 'ls-files', '-z', '--', TEMPLATE)
    names = sorted(name for name in done.stdout.split('\0') if name)
    if done.returncode != 0 or not names:
        raise Refusal(f'git lists no tracked files in {posix(TEXT / TEMPLATE)}: {done.stderr.strip()}')
    return names


def _contents(sinter: Path, stamp: str, claude: str | None) -> dict[str, bytes]:
    market = _marketplace(sinter)
    mods = _archive(sinter, market)
    files = {f'marketplace/{name}': data for name, data in mods.items()}
    for name in TEXT_FILES:
        files[name] = (TEXT / name).read_text(encoding='utf-8').replace('{{release}}', stamp).encode('utf-8')
    for name in _template_names():  # the organisation's starter folder, as written, no {{release}}
        files[name] = (TEXT / name).read_bytes()
    for system, folder in FOLDERS.items():
        main, allowlist = _settings(market, folder)
        files[f'settings/{system}/10-sinter-mods.json'] = (json.dumps(main, indent=2) + '\n').encode('utf-8')
        files[f'settings/{system}/allowlist-entry.json'] = (json.dumps(allowlist, indent=2) + '\n').encode('utf-8')
        files[f'settings/{system}/permissions.json'] = (
            json.dumps(_permissions(sinter, system), indent=2) + '\n').encode('utf-8')
    files['CALLS.txt'] = _calls(mods, market).encode('utf-8')
    files['VALIDATE.txt'] = _validate(claude, mods, market).encode('utf-8')
    files['VERSION'] = f'{stamp}\n'.encode('utf-8')
    files['SHA256SUMS'] = _sums(files).encode('utf-8')
    return files


def build(sinter: Path, out_dir: Path, now: datetime, claude: str | None) -> list[str]:
    out_dir = Path(os.path.abspath(out_dir))
    head = pack._git(sinter, 'rev-parse', '--verify', 'HEAD')
    if head.returncode != 0 or not (sinter / '.git').exists():
        raise Refusal(f'admin-kit runs on a clone of Sinter with a commit; {posix(sinter)} is none.')
    dirty = pack._dirty(sinter)
    if dirty:
        raise Refusal(f'Shipped paths have uncommitted changes, and the kit is HEAD: commit them first '
                      f'({pack.shown_paths(dirty)}).')
    private = pack.private_hits(sinter)
    if private:
        raise Refusal(f'Tracked files hold a private name ({pack.PRIVATE_NAMES}): reword them first '
                      f'({pack.shown_paths(private)}).')
    if pack._inside(out_dir, sinter):
        raise Refusal(f'The kit cannot go inside the Sinter folder ({posix(out_dir)}): pass --out a folder outside it.')
    stamp = f'{now.date().isoformat()}-{head.stdout.strip()[:7]}'
    files = _contents(sinter, stamp, claude)
    buffer = io.BytesIO()
    prefix = f'sinter-admin-kit-{stamp}'
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(f'{prefix}/{name}', files[name])
    path = out_dir / f'{prefix}.zip'
    part = out_dir / f'{path.name}.part'
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
        part.write_bytes(buffer.getvalue())
        os.replace(part, path)
    except OSError as error:
        raise Refusal(f'The kit could not be written to {posix(out_dir)}: {error}') from error
    finally:
        if out_dir.is_dir():
            part.unlink(missing_ok=True)
    digest = hashlib.sha256(buffer.getvalue()).hexdigest()
    checked = ('NOT validated: the kit says how' if files['VALIDATE.txt'].startswith(b'Not run')
               else 'validated by Claude Code')
    return [f'Admin kit {posix(path)}: {len(files)} files, {checked}.', f'SHA-256 {digest}',
            *pack.unchecked_note(sinter)]
