"""Sinter: put this machine's chosen parts of the user's Claude Code setup into its config dir, and say how it differs.

    python sinter.py install --machine NAME     the plan; writes nothing
    python sinter.py install --machine-file [PATH]   your own machine list (default machine.local.json), recorded local
    python sinter.py install ... --root FOLDER  your projects folder ({root}), recorded on --apply
    python sinter.py install ... --contribute yes|no   contribute back to Sinter (asked until answered), recorded on --apply
    python sinter.py install --apply            write it (only on the user's yes); installs missing VS Code extensions
    python sinter.py install --skip-editor-extensions  leave VS Code extensions to a separate installation
    python sinter.py install --apply --remove-extension ID   also uninstall an extra one (only on the user's yes)
    python sinter.py install --apply --unproven   a commit the canary machine has not installed cleanly
                                                (only on the user's yes)
    python sinter.py install --harness antigravity ...   Sinter as a Google Antigravity plugin (~/.gemini)
    python sinter.py status [--brief]           how this machine differs from Sinter
    python sinter.py adopt ID                   keep this machine's edit: copy it into Sinter
    python sinter.py keep-local PATH            this machine's own: status stops listing it
    python sinter.py profile [--tier economy|standard|full|extended [--apply]]   the list's profile; --tier: plans the
                                              install at that usage level; with --apply sets it, then installs
    python sinter.py uninstall [--apply]        remove what Sinter installed, put back what it replaced; plan first
    python sinter.py rollback [--apply]         undo the last install (twice: redo it); plan first
                                              (--restore-stores: also put back session stores too new for it)
    python sinter.py restore-stores [--apply]   put back session stores newer than the installed code; plan first
    python sinter.py copy-plugins               refresh third-party/ from the installed marketplace plugins
                                              (--from PACK FOLDER VERSION COMMIT: only that pack, from that folder)
    python sinter.py packs                      is each third-party/ copy still its source's current text?
    python sinter.py packs --batch <folder> [--only <name>] [--large <name>]
                                                every outside source's change, sorted, in packets for a reader
    python sinter.py packs --settle <folder> [--only <name>] [--record]
                                                what the readers and security said of that batch, one verdict per source;
                                                --record writes the verdicts into the list of sources
    python sinter.py packs --moved <folder> --only <name>
                                                before a move's commit: the settled version, and no ban of ours lost?
    python sinter.py pack [--out DIR]           a zip of Sinter for a colleague (no docs, no tests), with VERSION
    python sinter.py chat-pack [--out DIR]      Sinter's skills for Claude chat: a plugin zip, skill zips, instructions
    python sinter.py new [TEMPLATE]            list project templates or see the proposed roles and checks
    python sinter.py hardware [--json]         read local capacity once, without testing or installing a model
    python sinter.py doctor --json              read-only survey of this machine before any install
    python sinter.py update [--apply | --check | --notice]  update this git clone from origin and reinstall; plan first
                                              (--check [--max-age-hours H]: background check, cache only;
                                              --notice: the waiting update as JSON or null, files only)
    python sinter.py migrate [--apply] [--rehearse DIR]   an old install's state and settings to the new names;
                                              plan first (--rollback, --end, --clean, --verify: its undo and close)
    python sinter.py clear-allow [--apply]      remove allow rules the machine list does not name; plan first
    python sinter.py admin-kit [--out DIR]      a zip an organization's admin reads to approve Sinter's mods
    python sinter.py account-window --name NAME the shortcut line for a second Claude account (INSTALL.md)
    python sinter.py install-doc [--check]      rewrite INSTALL.md's generated block (--check: report drift only)
    python sinter.py guide [--write | --check]  open guide/index.html in a browser (--write: regenerate it;
                                              --check: report drift only)
    python sinter.py publish [--apply] [--audit] [--allow-binary PATH]... [--new-top NAME]... [--good-now d<N>]
                                              Sinter's public repo (maintainer): one snapshot commit of the soaked
                                              good minus publish-ignore paths; plan first
    python sinter.py publish --repo PROJECT [--apply] [--config-changed]   a shared project's own shared repo
"""
import sys

# First: sinterlib fails at import on 3.9 (`str | None`), dataclasses is missing on 3.6. Old syntax only up to here.
if sys.version_info < (3, 10):
    print('Sinter needs Python 3.10 or later; this is Python %d.%d.%d (%s). Get 3.10+ from python.org (Windows: winget '
          'install Python.Python.3.12; Ubuntu: sudo apt install python3).'
          % (sys.version_info[0], sys.version_info[1], sys.version_info[2], sys.executable))
    sys.exit(1)

import argparse  # noqa: E402
import dataclasses  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from pathlib import Path  # noqa: E402

# Windows: an exe in the starting folder must not run in place of git, py, tasklist; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

HERE = Path(__file__).resolve().parent
# j462: commands that read or write the Claude config folder refuse a relative CLAUDE_CONFIG_DIR; packaging ones never
CONFIG_COMMANDS = ('install', 'status', 'adopt', 'clear-allow', 'keep-local', 'uninstall', 'rollback', 'copy-plugins',
                   'packs', 'restore-stores', 'profile')
sys.path.insert(0, str(HERE))

from sinterlib import account_window  # noqa: E402
from sinterlib import admin_kit  # noqa: E402
from sinterlib import antigravity  # noqa: E402
from sinterlib import chat_pack  # noqa: E402
from sinterlib import codex_install  # noqa: E402
from sinterlib import codex_uninstall  # noqa: E402
from sinterlib import apply as applying  # noqa: E402
from sinterlib import clear_allow  # noqa: E402
from sinterlib import config  # noqa: E402
from sinterlib import contribute  # noqa: E402
from sinterlib import core_pieces  # noqa: E402
from sinterlib import devmachine  # noqa: E402
from sinterlib import doctor  # noqa: E402
from sinterlib import extensions  # noqa: E402
from sinterlib import full_pass  # noqa: E402
from sinterlib import guide  # noqa: E402
from sinterlib import install_doc  # noqa: E402
from sinterlib import level_note  # noqa: E402
from sinterlib import machine_tokens  # noqa: E402
from sinterlib import migrate_install  # noqa: E402
from sinterlib import migrate_plan  # noqa: E402
from sinterlib import notice  # noqa: E402
from sinterlib import old_install  # noqa: E402
from sinterlib import outside_batch  # noqa: E402
from sinterlib import outside_moved  # noqa: E402
from sinterlib import outside_settle  # noqa: E402
from sinterlib import pack as packing  # noqa: E402
from sinterlib import packs  # noqa: E402
from sinterlib import pi_session  # noqa: E402
from sinterlib import plan as planning  # noqa: E402
from sinterlib import plugin_copies  # noqa: E402
from sinterlib import profile_tier  # noqa: E402
from sinterlib import proven  # noqa: E402
from sinterlib import publish as publishing  # noqa: E402
from sinterlib import publish_repo  # noqa: E402
from sinterlib import rollback as rolling  # noqa: E402
from sinterlib import store_restore  # noqa: E402
from sinterlib import status as statusing  # noqa: E402
from sinterlib import uninstall as uninstalling  # noqa: E402
from sinterlib import update as updating  # noqa: E402
from sinterlib import update_check  # noqa: E402
from sinterlib import update_notice  # noqa: E402
from sinterlib import update_move  # noqa: E402
from sinterlib.process import keep_printing  # noqa: E402


def run_python(command: str) -> bool:
    """Whether `command -c "print(1)"` prints 1: Windows' WindowsApps python.exe stub prints nothing."""
    try:
        done = subprocess.run(command.split() + ['-c', 'print(1)'], capture_output=True, timeout=10,
                              creationflags=applying.NO_WINDOW)
        return done.stdout.strip() == b'1'
    except (OSError, subprocess.SubprocessError):
        return False


def _context(sinter_dir: Path, env, record, machine, machine_file=None, root=None, harness=None, harness_given=False,
             contribute_flag=None):
    """The machine's context through the one list seam (config.machine_source); a list other than the recorded one,
    --machine-file included, is refused before anything is read or written (review I2). `harness_given`: --harness
    was passed; without it, a refusal from an Antigravity record names --harness claude."""
    if machine and machine_file is not None:
        raise config.Refusal('--machine and --machine-file each name a machine list: pass one.')
    named = config.LOCAL if machine_file is not None else machine
    recorded = config.list_name(sinter_dir, record.machine) if record.machine else ''  # an old name: its kind (j104)
    if named and recorded and config.list_name(sinter_dir, named) != recorded:
        other = (' That is the Antigravity install; for Claude Code, add --harness claude.'
                 if record.harness == config.ANTIGRAVITY and not harness_given else '')
        raise config.Refusal(f'This machine is recorded as "{recorded}"; pass that name, or none.{other}')
    name = named or record.machine
    if not name:
        flag = f' --harness {harness.name}' if harness is not None and harness.name != config.CLAUDE else ''
        names = ', '.join(sorted(path.stem for path in (sinter_dir / 'machines').glob('*.json')))
        hint = (f' Or your own list: install --machine-file{flag} (reads {config.LOCAL_LIST_DEFAULT}).'
                if (sinter_dir / config.LOCAL_LIST_DEFAULT).is_file() else '')
        raise config.Refusal(f'Name this machine the first time: install --machine NAME{flag} (one of: {names}).{hint}')
    return config.load(sinter_dir, env, name, record, machine_file, root, harness, contribute_flag)


def _canary(sinter_dir: Path, env, choice) -> bool:
    """Final M8: rollback's advice names --unproven only where the install gate applies (never on a canary). A record
    or list that cannot be read counts as no canary: rollback still runs (final M5), the advice may name the flag."""
    try:
        record = planning.load_record(config.harness_dirs(env, choice.name)[1])
        return bool(record.machine) and config.is_canary(_context(sinter_dir, env, record, None, harness=choice))
    except (config.Refusal, OSError, ValueError):
        return False


def _install_flags(args, context) -> str:
    """The flags `Write it:` repeats: the list (a local one already recorded needs none), a new --root, a new
    --contribute, the harness."""
    if args.machine_file is not None:
        flags = [f'--machine-file "{config.posix(Path(args.machine_file).absolute())}"']
    else:
        flags = [] if context.machine_name == config.LOCAL else [f'--machine {context.machine_name}']
    if args.root is not None:
        flags.append(f'--root "{context.values["root"]}"')
    if args.contribute is not None:
        flags.append(f'--contribute {args.contribute}')
    if args.sandbox:
        flags.append('--sandbox')
    if args.skip_editor_extensions:
        flags.append('--skip-editor-extensions')
    if args.harness:
        flags.append(f'--harness {args.harness}')
    elif context.harness == config.ANTIGRAVITY:  # a record or the list chose it: bare, it would pick Claude beside one
        flags.append(f'--harness {config.ANTIGRAVITY}')
    return ' '.join(flags)


def build_parser(sinter_dir=HERE) -> argparse.ArgumentParser:
    """Every subcommand and its flags; main parses with it."""
    parser = argparse.ArgumentParser(prog='sinter.py', description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    install = sub.add_parser('install', help='show the plan; with --apply, write it')
    install.add_argument('--machine')
    install.add_argument('--machine-file', nargs='?', const=str(Path(sinter_dir) / config.LOCAL_LIST_DEFAULT),
                         metavar='PATH', help='your own machine list (default: machine.local.json here); with --apply, '
                                              'copied to <claude>/sinter/machine.json and recorded as machine "local"')
    install.add_argument('--root', metavar='FOLDER', help='your projects folder ({root}); with --apply, recorded')
    install.add_argument('--contribute', choices=contribute.ANSWERS,
                         help='contribute back to Sinter (off until answered); with --apply, recorded')
    install.add_argument('--apply', action='store_true')
    install.add_argument('--discard', action='append', default=[], metavar='ID')
    install.add_argument('--skip-editor-extensions', action='store_true',
                         help='leave editor extensions unchanged for this install only. The Pi integration still updates.')
    install.add_argument('--remove-extension', action='append', default=[], metavar='ID',
                         help='with --apply: uninstall this extra VS Code extension (only on the user\'s yes)')
    install.add_argument('--unproven', action='store_true',
                         help='with --apply: install a commit the canary machine has not installed cleanly (only on '
                              'the user\'s yes)')
    install.add_argument('--uncommitted', action='store_true',
                         help='with --apply: send shipped files with uncommitted changes anyway; else refused')
    install.add_argument('--sandbox', action='store_true',
                         help="this machine's Bash is sandboxed by a policy with no file here (a Team plan's): its "
                              'CLAUDE.md takes rules/sandbox.md; with --apply, its machine list names it from now on')
    status = sub.add_parser('status', help='how this machine differs from Sinter')
    status.add_argument('--brief', action='store_true', help='one line, or nothing')
    adopt = sub.add_parser('adopt', help="keep this machine's edit")
    adopt.add_argument('id')
    sub.add_parser('clear-allow', help='remove allow rules the machine list does not name; plan first').add_argument(
        '--apply', action='store_true', help='remove them, after a backup')
    keep = sub.add_parser('keep-local', help="this machine's own")
    keep.add_argument('path')
    uninstall = sub.add_parser('uninstall', help='remove what Sinter installed here and put back what it replaced; '
                               'plan first')
    uninstall.add_argument('--apply', action='store_true', help='do it, after a backup')
    profile = sub.add_parser('profile', help="the list's profile; --tier changes the usage level, then installs")
    profile.add_argument('--tier', choices=config.TIERS,
                         help='the usage level: plans the install at it; with --apply, sets it in the list this '
                              'install reads, then installs')
    profile.add_argument('--apply', action='store_true', help='with --tier: the install that follows writes')
    for harnessed in (install, status, adopt, keep, uninstall, profile):
        harnessed.add_argument('--harness', choices=config.HARNESSES,
                               help="claude (default), antigravity or codex (only when named); else the install "
                                    "recorded here, else the list's")
    rollback = sub.add_parser('rollback', help='undo the last install from its backup (a second rollback redoes it); '
                              'plan first')
    rollback.add_argument('--apply', action='store_true', help='do it, after a backup of what it changes')
    rollback.add_argument('--discard', action='append', default=[], metavar='ID',
                          help='with --apply: roll back this item although it was edited since (the edit is kept)')
    rollback.add_argument('--restore-stores', action='store_true',
                          help='after the files: put each session store newer than the code rolled back to back to '
                               'its pre-upgrade backup (its newer copy kept aside)')
    restore = sub.add_parser('restore-stores', help='put back session stores newer than the installed code to their '
                             'pre-upgrade backups (after a files-only rollback); plan first')
    restore.add_argument('--apply', action='store_true', help='do it; each store copied aside first')
    for storing in (rollback, restore):
        storing.add_argument('--include-elsewhere', action='store_true',
                             help='also restore a store with no upgrade record here (another machine may have '
                                  'upgraded it; its writes since are lost from the store)')
    sub.add_parser('copy-plugins', help='refresh third-party/ from the installed marketplace plugins').add_argument(
        '--from', dest='sources', nargs=4, action='append', metavar=('PACK', 'FOLDER', 'VERSION', 'COMMIT'),
        help='rebuild only this pack, from this plugin folder (repeatable)')
    asking = sub.add_parser('packs', help="is each third-party/ copy still its source's current text?")
    asking.add_argument('--batch', metavar='FOLDER', help='collect every outside source\'s change into this new folder, '
                        'sorted, for a reader (development repository only)')
    asking.add_argument('--only', metavar='NAME', help='with --batch, --settle or --moved: this source alone')
    asking.add_argument('--moved', metavar='FOLDER', help='before a move\'s commit: is it the version this batch settled, with every ban of ours?')
    asking.add_argument('--settle', metavar='FOLDER', help='read the replies and rulings put into this batch folder: one verdict '
                        'per source, 0 only when nothing is open')
    asking.add_argument('--record', action='store_true', help='with --settle: write the verdicts, only when no source is held')
    asking.add_argument('--large', metavar='NAME', help='with --batch: the large source whose turn it is')
    sub.add_parser('admin-kit', help="a zip an organization's admin reads to approve Sinter's mods").add_argument(
        '--out', help='the folder for the zip; default: the folder holding this clone')
    sub.add_parser('pack', help='a zip of Sinter for a colleague').add_argument(
        '--out', help="the zip's folder (default: the Sinter folder's parent)")
    sub.add_parser('chat-pack', help="Sinter's skills for Claude chat (claude.ai web and desktop)").add_argument(
        '--out', help="where its folder goes (default: the Sinter folder's parent)")
    starter = sub.add_parser('new', allow_abbrev=False, help='choose a project template and plan a new folder')
    starter.add_argument('template', nargs='?', help='omit to list available project templates')
    starter.add_argument('--parent', type=Path, help='existing local projects folder outside Git')
    starter.add_argument('--name', help='new folder code name, lowercase letters and digits')
    starter.add_argument('--coordinator', choices=('choose', 'codex', 'claude', 'pi', 'agy'), help='initial harness preference only')
    starter.add_argument('--apply', metavar='TOKEN', help='create exactly the folder and note reviewed in the plan')
    starter.add_argument('--inspect', action='store_true', help='verify the starter note in the current folder')
    starter.add_argument('--json', action='store_true', help='machine-readable output')
    sub.add_parser('hardware', help='read local hardware capacity once').add_argument(
        '--json', action='store_true', help='print the readings as one JSON object')
    sub.add_parser('doctor', help='read-only survey of this machine before any install').add_argument(
        '--json', action='store_true', help='the only output: one JSON object')
    update_parser = sub.add_parser('update', help='update this git clone from origin and reinstall; plan first')
    update_mode = update_parser.add_mutually_exclusive_group()
    update_mode.add_argument('--apply', action='store_true', help='move this clone onto origin, then install from it')
    update_mode.add_argument('--check', action='store_true',
                             help='background check: fetch privately, write the update cache the board reads; '
                                  'never moves a branch')
    update_mode.add_argument('--notice', action='store_true',
                             help="print the update the last check found as JSON, else null; reads files only")
    update_parser.add_argument('--max-age-hours', type=float, metavar='H',
                               help=f'with --check: skip when the cache is younger (default '
                                    f'{update_check.DAILY_MAX_AGE_HOURS:g})')
    window = sub.add_parser('account-window', help='the shortcut line for a second Claude account (INSTALL.md)')
    window.add_argument('--name', required=True, help='the account folder suffix: .claude-<name>, Code-<name>')
    window.add_argument('--print', action='store_true', required=True, help='print the line (the only action)')
    sub.add_parser('install-doc', help="rewrite INSTALL.md's generated block from the settings and machine lists"
                   ).add_argument('--check', action='store_true', help='report drift and change nothing')
    guide_mode = sub.add_parser('guide', help='open the guide page in a browser; --write regenerates it'
                                ).add_mutually_exclusive_group()
    guide_mode.add_argument('--write', action='store_true', help='regenerate guide/index.html from its sources')
    guide_mode.add_argument('--check', action='store_true', help='report drift and change nothing')
    publish = sub.add_parser('publish',
                             help="Sinter's public repo (maintainer): one snapshot commit of good; plan first")
    publish.add_argument('--apply', action='store_true', help='push it, only when every check passed')
    publish.add_argument('--audit', action='store_true', help='check what the public repo holds; pushes nothing')
    publish.add_argument('--allow-binary', action='append', default=[], metavar='PATH',
                         help='a binary file new or changed since the published tip that may publish')
    publish.add_argument('--new-top', action='append', default=[], metavar='NAME',
                         help='a top-level entry the published tip lacks that may publish')
    publish.add_argument('--good-now', metavar='d<N>',
                         help='local good unsoaked, on the owner\'s yes: the decided id of '
                              '"push-ok <full sha of good> good-now"')
    publish.add_argument('--repo', metavar='PROJECT',
                         help="a shared project (privacy share): its source branch to its own shared repo")
    publish.add_argument('--config-changed', action='store_true',
                         help="with --repo, from your own terminal: publish after the project's privacy config "
                              'changed since the last publish')
    migrate = sub.add_parser('migrate', help="an old install's state and settings to the new names; plan first")
    migrate.add_argument('--apply', action='store_true', help='do it: saved copies first, then each step in order')
    migrate.add_argument('--stamp', metavar='ID', help='the migration folder name (default: the time now)')
    migrate.add_argument('--moved-from', metavar='PATH', help='with --apply: the old checkout folder (store keys follow)')
    migrate.add_argument('--rollback', nargs='?', const='', metavar='ID', help='undo a migration (default: the last)')
    migrate.add_argument('--check', action='store_true', help='with --rollback or --end: list what would be lost only')
    migrate.add_argument('--accept-loss', action='store_true', help='with --rollback or --end: no typed yes')
    migrate.add_argument('--end', action='store_true', help='take the files as they are now as the end state again')
    migrate.add_argument('--clean', action='store_true', help='remove the old folders once the window has passed')
    migrate.add_argument('--verify', action='store_true', help='check the migrated state; changes nothing')
    migrate.add_argument('--rehearse', metavar='DIR', help='every root must sit under DIR (a rehearsal on a copy)')
    return parser


def _codex_command(argv) -> str | None:
    """F-8: the command `--harness codex` names when that command is not built for Codex (its parser may have no
    --harness, so argparse would answer with usage); else None. The command = the first word not an option."""
    words = list(sys.argv[1:] if argv is None else argv)
    named = '--harness=codex' in words or any(word == '--harness' and following == config.CODEX
                                               for word, following in zip(words, words[1:]))
    command = next((word for word in words if not word.startswith('-')), None)
    return command if named and command is not None and command not in config.traits(config.CODEX).commands else None


def main(argv=None, env=None, sinter_dir=None, now=None, python_ok=None, opener=None, planned_level='') -> int:
    env = os.environ if env is None else env
    sinter_dir = HERE if sinter_dir is None else sinter_dir
    python_ok = run_python if python_ok is None else python_ok
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if (command := _codex_command(argv)) is not None:  # before parsing, any record or state is read (review I1)
        print(config.NOT_FOR_CODEX.format(what=command))
        return 1
    parser = build_parser(sinter_dir=sinter_dir)
    args = parser.parse_args(argv)
    if args.command == 'update' and args.max_age_hours is not None and not args.check:
        parser.error('--max-age-hours needs --check')
    now = now or datetime.now()

    if args.command == 'new':  # no installer context, session registration or account access
        skill = HERE / 'skills' / 'new-project' / 'skill'
        sys.path.insert(0, str(skill))
        try:
            import project_templates
            return project_templates.run(args, env)
        finally:
            sys.path.pop(0)

    if args.command == 'hardware':  # local readings only, no machine configuration or project database
        workspace = HERE / 'mods' / 'sinter-extension' / 'workspace'
        sys.path.insert(0, str(workspace))
        try:
            import sinter_capacity_report
            print(sinter_capacity_report.render(as_json=args.json))
        except (ImportError, ValueError, OSError, RuntimeError):
            print('Hardware check unavailable.', file=sys.stderr)
            return 1
        finally:
            sys.path.pop(0)
        return 0

    if args.command == 'doctor':  # before any install: never _context, never the record's refusals
        try:
            found = doctor.survey(sinter_dir, doctor.default_probes(env))
        except Exception as error:  # the setup skill reads one plain line, never a traceback
            print(f'doctor could not finish: {type(error).__name__}: {error}')
            return 1
        print(json.dumps(found, indent=2, ensure_ascii=False))
        return 0

    if args.command == 'update':  # before _context: its own record check; the plan fetches only privately
        if args.notice:  # files only: no process, git or network (the extension's status item and confirm)
            print(json.dumps(update_notice.update_notice(env)))
            return 0
        if args.check:  # no record check: a background runner learns of an update before any refusal
            hours = update_check.DAILY_MAX_AGE_HOURS if args.max_age_hours is None else args.max_age_hours
            return update_check.check(sinter_dir, env, now, hours)
        return update_move.apply(sinter_dir, env) if args.apply else updating.main_plan(sinter_dir, env)

    if args.command == 'migrate':  # before _context: an old install's record makes install's context refuse
        if not (args.rollback is not None or args.end or args.clean or args.verify):  # undo stays open (j462)
            try:
                config.require_absolute_config(env)
            except config.Refusal as error:
                print(error)
                return 1
        return migrate_plan.run_cli(args, env, Path(sinter_dir), now)

    if args.command == 'account-window':  # prints only: no install context needed
        try:
            print(account_window.shortcut_line(args.name, env))
        except config.Refusal as error:
            print(error)
            return 1
        return 0

    if args.command == 'install-doc':  # a doc of the repo: no install context needed
        try:
            code, message = install_doc.run(Path(sinter_dir), args.check)
        except config.Refusal as error:
            print(error)
            return 1
        print(message)
        return code

    if args.command == 'guide':  # a page of the repo: no install context needed; opening writes nothing
        try:
            if args.write or args.check:
                code, message = guide.run(Path(sinter_dir), 'write' if args.write else 'check')
            else:
                code, message = guide.open_guide(Path(sinter_dir), env, sys.platform, opener, say=print)
        except config.Refusal as error:
            print(error)
            return 1
        if message:
            print(message)
        return code

    if args.command == 'status' and args.brief:
        line = notice.brief_line(sinter_dir, env)
        if line:
            print(line)
        return 0

    failed = False  # install --apply whose self-check says Check: FAIL (D1): its lines print, exit 1
    made, more = None, []  # install --apply: its backup folder; cause lines of its steps past the files (M2, M3)
    old_line = False  # status, uninstall's plan on an old install: its lines first (OLD_INSTALL_LINE, half runs)
    try:
        choice = config.select_harness(getattr(args, 'harness', None), env)
        if args.command in CONFIG_COMMANDS and getattr(args, 'harness', None) != config.ANTIGRAVITY:
            # j462: Claude Code uses it as written; a relative one also hides Claude's record from select_harness
            config.require_absolute_config(env)
        old = old_install.find(env, choice.name)  # I-6, rev 4.2 I-1: not migrated, or a migrate stopped half way
        if old is not None and old_install.refuses(args.command, getattr(args, 'apply', False)):
            raise config.Refusal(old.refusal(args.command))
        old_line = old is not None and args.command in ('status', 'uninstall')  # status reads translated (load_record)
        if args.command == 'install' and not args.harness and choice.name == config.ANTIGRAVITY:
            # j264 item 2: a record alone never sends a bare install to ~/.gemini: a plan says so, an apply refuses
            if args.apply:
                raise config.Refusal(config.ONLY_ANTIGRAVITY_APPLY)
            choice = dataclasses.replace(choice, note='\n'.join(filter(None, (config.ONLY_ANTIGRAVITY, choice.note))))
        if args.command in ('clear-allow', 'copy-plugins', 'packs', 'uninstall', 'rollback', 'restore-stores') and \
                choice.name == config.ANTIGRAVITY:
            raise config.Refusal(config.CLAUDE_ONLY.format(what=args.command))
        # final M5: rollback reads the record as bytes alone: a damaged one is what it may put back
        record = None if args.command in ('rollback', 'restore-stores') else planning.load_record(
            config.harness_dirs(env, choice.name)[1])
        if args.command == 'install':
            if args.discard and not args.apply:
                raise config.Refusal('--discard goes with --apply.')
            if args.skip_editor_extensions and args.remove_extension:
                raise config.Refusal('--skip-editor-extensions cannot be combined with --remove-extension.')
            if args.remove_extension and not args.apply:
                raise config.Refusal('--remove-extension goes with --apply.')
            if args.uncommitted and not args.apply:
                raise config.Refusal('--uncommitted goes with --apply.')
            if args.unproven and not args.apply:
                raise config.Refusal('--unproven goes with --apply.')
            dirty = packing.install_dirty(sinter_dir)
            if dirty and args.apply and not args.uncommitted:
                raise config.Refusal(f'Shipped files have uncommitted changes, and install copies the folder as it is: '
                                     f'commit them first, or pass --uncommitted to send them anyway '
                                     f'({packing.shown_paths(dirty)}). Nothing was written.')
            context = _context(sinter_dir, env, record, args.machine, args.machine_file, args.root, choice,
                               bool(args.harness), args.contribute)
            context = dataclasses.replace(context, version=applying.sinter_version(sinter_dir))
            if planned_level:
                context = config.with_level(context, planned_level)
            if context.harness == config.CODEX:  # I3: the whole Codex branch; no Claude or Antigravity step below runs
                return codex_install.run(context, record, args, env, now, cwd=Path.cwd())
            renamed = config.renamed_refusal(context, record)
            if renamed:  # before any plan or write: a projects folder or profile never changes quietly
                raise config.Refusal(renamed)
            stopped = applying.stopped_rollback(context.data)  # final M1: else half-reverted files plan as edited
            if stopped:
                raise config.Refusal(f'A rollback stopped part way ({stopped}): finish it first with sinter.py rollback '
                                     f'--apply. Nothing was written.')
            canary = config.is_canary(context)
            gated, proved = proven.gate(sinter_dir, canary)  # D4: other machines install what the canary proved
            if args.apply and not proved and not args.unproven:
                raise config.Refusal(proven.refusal(gated))
            claude = context.harness == config.CLAUDE
            full = claude and not config.files_only(context)  # files-only (j131): no extensions, packs, marketplace
            if args.skip_editor_extensions and not full:
                raise config.Refusal('--skip-editor-extensions requires a full Claude Code installation.')
            for flag, given in (('--sandbox', args.sandbox), ('--remove-extension', args.remove_extension)):
                if given and not claude:
                    raise config.Refusal(config.CLAUDE_ONLY.format(what=flag))
            if args.sandbox:
                machine, added = config.with_sandbox_rule(context.machine, 'install --sandbox')
                context = dataclasses.replace(context, machine=machine, sandbox=context.sandbox or added)
            items = planning.build(context, record)
            declined = core_pieces.declined(context)  # R14: warned once, recorded by the apply; never refuses
            warned = core_pieces.warning(declined or [], record.declined_pieces)
            if args.apply and declined is not None:
                record.declined_pieces = declined
            vscode = extensions.plan(context) if full and not args.skip_editor_extensions else None
            asked = [] if context.contribute else [contribute.QUESTION]  # j376: asked until answered
            asked = level_note.upgrade_lines(context, record) + asked
            if args.apply:
                extensions.check_removals(vscode, args.remove_extension)
                lines, made = applying.run(context, record, items, args.discard, now, args.sandbox)
                lines += warned + asked  # before the extensions' closing lines (remote look line, then Check last)
                if args.sandbox:  # a repo-side list, after the apply (a refused one writes nothing); a local one: run()
                    try:
                        applying.record_sandbox_rule(context, record)
                    except (config.Refusal, OSError) as error:  # final M4: files written: a cause, Check line last
                        reason = str(error).replace(' Nothing was written.', '').rstrip('.')
                        more.append(f'The machine list does not name rules/sandbox.md: {reason}. CLAUDE.md has it now; '
                                    f'run install --sandbox --apply again to record it.')
                if not claude:  # read-only check of the written plugin; never refuses; non-zero exit: a cause (M2)
                    validated = antigravity.validate(context.claude)
                    lines += validated
                    more += statusing.validate_causes(validated)
                if full:
                    lines += packs.reminder(sinter_dir, now)  # before the extensions' closing lines
                if not args.skip_editor_extensions:
                    added, installed = extensions.apply(context, vscode, args.remove_extension)
                    lines += added
                    if not installed:
                        more.append(statusing.EXTENSIONS_FAILED)
            else:
                lines = planning.format_plan(context, items, vscode, _install_flags(args, context))
                if full:
                    lines += packs.reminder(sinter_dir, now)
                lines += devmachine.plan_lines(context, sinter_dir)  # an offer only; Windows only
            if args.skip_editor_extensions:
                lines.append('Editor extensions left unchanged for this install. This run cannot advance good.')
            if not claude:  # review I1: the Claude tree's prefix copy, read only; before an apply's Check lines
                lines += antigravity.approval_lines(context, items) + antigravity.claude_copy_lines(context, items)
            else:  # final review I1: the plugin's hook pins the database schema; read only
                lines += antigravity.plugin_hook_lines(context, items)
            if claude:  # Pi plan R2: the session extension; a plan writes nothing; T9-e: files-only removes it
                pi_lines, pi_failed = pi_session.install_lines(context, items, args.apply)
                lines += pi_lines
                if pi_failed and statusing.EXTENSIONS_FAILED not in more:  # T9-M2: a cause, as a VS Code step's
                    more.append(statusing.EXTENSIONS_FAILED)
            policy = config.marketplace_policy(context) if full else None
            if policy:
                lines.insert(0, policy)
            if context.sandbox:
                lines.insert(0, f'Sandboxed Bash ({context.sandbox}): CLAUDE.md takes rules/sandbox.md.')
            if context.profile_added:
                lines.insert(0, 'The machine list names no profile rule: CLAUDE.md takes the rendered # Profile first.')
            if dirty and not args.apply:
                lines.insert(0, f'Uncommitted shipped files: {packing.shown_paths(dirty)}. --apply refuses until they are committed.')
            if gated and not args.apply:
                lines[:0] = gated
            worktree = config.worktree_text(sinter_dir, applying=False)
            if worktree:  # an apply refused before this point
                lines.insert(0, worktree)
            note = machine_tokens.tokens_note(context)
            if note:  # after RENAMED, as status shows them
                lines.insert(0, note)
            if context.renamed_from:
                lines.insert(0, config.RENAMED.format(old=context.renamed_from, new=context.machine_name))
            if not args.apply:
                lines += warned + asked  # after the plan's own lines: its first line stays the machine's
            if args.apply:  # D1: the record from disk, plan and lists anew; LAST line Check: pass / Check: FAIL
                checked = migrate_install.check_lines(env, applying.for_check(context),
                                                      python_ok(context.values['python']), made, more, now)
                failed = checked[-1] == statusing.CHECK_FAIL
                if not failed and not args.skip_editor_extensions:  # a partial canary update never proves a full kit
                    checked[:0] = proven.prove(sinter_dir, canary, context.harness, dirty,
                                               statusing.EXTENSIONS_FAILED in more, context.version) + full_pass.lines(
                        sinter_dir, env, canary, context.harness, dirty,
                        statusing.EXTENSIONS_FAILED in more)  # a warning only: never refuses
                lines += checked
        elif args.command == 'status':
            if not record.machine:
                lines = [f'Sinter is not installed here: sinter.py install '
                         f'{"--harness antigravity " if choice.name == config.ANTIGRAVITY else ""}--machine NAME.']
            else:
                context = config.load(sinter_dir, env, record.machine, record, harness=choice)
                if old_line and context.harness == config.ANTIGRAVITY:  # an old install's plugin: its old name
                    context = dataclasses.replace(context, claude=old_install.plugin_root(context.claude, context.data))
                if context.harness == config.ANTIGRAVITY:  # plugin.json holds the commit
                    context = applying.for_status(context, record)
                lines = statusing.header(context, record) + statusing.format_status(statusing.lists(
                    context, record, planning.build(context, record), python_ok(context.values['python'])),
                    statusing.hints(context))
                if context.harness == config.CLAUDE and core_pieces.EXTENSION not in record.declined_pieces:
                    own = extensions.missing_own_line(Path(context.values['home']))  # j387 5b
                    lines += [own] if own else []
                    lines += extensions.other_files_lines(context.sinter, Path(context.values['home']))
        elif args.command == 'uninstall':  # the record alone: the list may be gone
            claude_dir, data = config.harness_dirs(env, choice.name)
            if choice.name == config.CODEX:  # its own path: no Pi side, no settings.json (Claude only)
                lines = codex_uninstall.main(claude_dir, data, record, args.apply, now)
                failed = args.apply and lines[-1].startswith(codex_uninstall.STOPPED)
            elif old_line:  # M1: a live old record's before-Sinter backup sits in its old folder: migrate first;
                lines = [old_install.UNINSTALL_WAITS] if old.record is not None else []  # a half run: its line only
            elif args.apply:  # j380 I1: record checked, then the Pi side first (the piece Pi loads); index.ts stays
                uninstalling.check(data, record)  # -> stop, Claude side and record kept: the rerun its line names works
                pi_lines, failed = pi_session.uninstall_lines(env, True)
                lines = pi_lines + [uninstalling.PI_STOPPED] if failed else (
                    uninstalling.main(claude_dir, data, record, True, now) + pi_lines)
            else:  # Pi plan R2: the session extension too; a plan's line before its closing `Remove it:` line
                lines = uninstalling.main(claude_dir, data, record, False, now)
                pi_lines, failed = pi_session.uninstall_lines(env, False)
                lines = lines[:-1] + pi_lines + lines[-1:]
        elif args.command == 'rollback':  # D5: the newest backup's manifest alone; the list may be gone
            if args.discard and not args.apply:
                raise config.Refusal('--discard goes with --apply.')
            if args.include_elsewhere and not args.restore_stores:
                raise config.Refusal('--include-elsewhere goes with --restore-stores.')
            claude_dir, data = config.harness_dirs(env, choice.name)
            lines = rolling.main(claude_dir, data, sinter_dir, args.apply, args.discard, now,
                                 _canary(sinter_dir, env, choice), migration=config.config_dir(env), harness=choice.name,
                                 restore_stores=args.restore_stores, include_elsewhere=args.include_elsewhere)
            failed = args.apply and lines[-1] == statusing.CHECK_FAIL
        elif args.command == 'restore-stores':  # j727 D5: stores only, against the installed code
            claude_dir, data = config.harness_dirs(env, choice.name)
            lines, failed = store_restore.main(claude_dir, data, args.apply, args.include_elsewhere, now)
        elif args.command == 'copy-plugins':
            lines = plugin_copies.copy_all(config.config_dir(env), sinter_dir / 'third-party', now.date().isoformat(),
                                           args.sources)
        elif args.command == 'pack':
            lines = packing.pack(sinter_dir, Path(args.out) if args.out else sinter_dir.parent, now)
        elif args.command == 'admin-kit':
            lines = admin_kit.build(sinter_dir, Path(args.out) if args.out else sinter_dir.parent, now,
                                    admin_kit.find_claude())
        elif args.command == 'chat-pack':
            lines = chat_pack.build(sinter_dir, Path(args.out) if args.out else sinter_dir.parent, now,
                                    admin_kit.find_claude())
        elif args.command == 'packs' and args.moved:
            if args.settle or args.record or args.batch or args.large:
                raise config.Refusal('--moved FOLDER takes --only alone.')
            return outside_moved.run(sinter_dir, args.moved, args.only)
        elif args.command == 'packs' and (args.settle or args.record):
            if not args.settle or args.batch or args.large:
                raise config.Refusal('--settle FOLDER takes --only and --record alone.')
            return outside_settle.run(sinter_dir, args.settle, args.only, args.record)
        elif args.command == 'packs' and (args.batch or args.only or args.large):
            return outside_batch.run(sinter_dir, args.batch, args.only, args.large)
        elif args.command == 'packs':
            lines, current = packs.check_all(config.config_dir(env), sinter_dir / 'third-party', now)
            print('\n'.join(lines))
            return 0 if current else 1
        elif args.command == 'clear-allow':
            lines = clear_allow.clear(_context(sinter_dir, env, record, None), args.apply, now)
        elif args.command == 'publish':  # its own aware UTC time, never the naive `now` above
            code, lines = publishing.run(sinter_dir, env, apply=args.apply, audit=args.audit,
                                         canary=_canary(sinter_dir, env, choice), allow_binary=args.allow_binary,
                                         new_top=args.new_top, now=datetime.now(timezone.utc),
                                         repo=publish_repo.repo_path(args.repo, env) if args.repo else None,
                                         config_changed=args.config_changed, good_now=args.good_now)
            failed = code != 0
        elif args.command == 'profile':  # writes only with --tier and --apply: one list file, then install runs again
            if args.apply and args.tier is None:
                raise config.Refusal(profile_tier.APPLY_ALONE)
            if not record.machine:
                raise config.Refusal(profile_tier.NOT_INSTALLED)
            if args.tier is not None:  # install's gates, plan, Check line and exit code, by construction
                return profile_tier.run(
                    args.tier, env, choice.name, args.apply,
                    lambda current: _context(sinter_dir, env, current, None, harness=choice),
                    lambda again, planned='': main(again, env=env, sinter_dir=sinter_dir, now=now, python_ok=python_ok,
                                                   opener=opener, planned_level=planned))
            lines = profile_tier.show(_context(sinter_dir, env, record, None, harness=choice), record)
        elif args.command == 'adopt':
            context = _context(sinter_dir, env, record, None, harness=choice)
            lines = applying.adopt(context, record, args.id)
        else:
            context = _context(sinter_dir, env, record, None, harness=choice)
            lines = applying.keep_local(context, record, args.path)
        if choice.note and args.command in ('install', 'status', 'adopt', 'keep-local'):
            lines.insert(0, choice.note)
        if old_line:
            lines[:0] = old.lines()
    except (config.Refusal, OSError) as error:
        if old_line:
            print('\n'.join(old.lines()))
        print(error)
        return 1
    print('\n'.join(lines))
    return 1 if failed else 0


if __name__ == '__main__':
    keep_printing(sys.stdout, sys.stderr)
    sys.exit(main())
