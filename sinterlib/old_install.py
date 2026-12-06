"""An unmigrated old install as the installer sees it (spec R4, M9; plan rev 4.1 I-6, rev 4.2 I-1): the one rule that
migrate's plan (migrate_plan.old_install), status, doctor, uninstall, install, adopt and rollback all read, its line,
and which commands refuse on it. Imports old_names only: config, plan and migrate_plan import this module."""
from pathlib import Path

from sinterlib.old_names import (
    MIGRATED_MARK, NEW_BEFORE_FIELD, NEW_INSTALLER, NEW_RECORD_KEY, NEW_STATE, OLD_BEFORE_FIELD, OLD_RECORD_KEY, OLD_STATE)

RECORD_FILE = 'installed.json'
OLD_INSTALL_LINE = f'old install: run `{NEW_INSTALLER} migrate`'  # the setup skill and README point to this text
REFUSING = ('install', 'adopt', 'keep-local', 'rollback', 'packs')  # write under the state folder; install and
# rollback refuse their plans too (spec R4); uninstall only with --apply (its plan reads the record)


def old_record_file(parent: Path) -> Path | None:
    """`<parent>/OLD_STATE/installed.json` when it is an unmigrated old install: no current record and no MIGRATED_MARK
    in `<parent>/NEW_STATE` (after migrate and uninstall the old record stays, the marker too: not an old install)."""
    record, new = parent / OLD_STATE / RECORD_FILE, parent / NEW_STATE
    if record.is_file() and not (new / RECORD_FILE).exists() and not (new / MIGRATED_MARK).exists():
        return record
    return None


def translated_record(data: dict) -> dict:
    """An old record's checkout key and backup field under the new names, in memory (migrate writes the same, M4.3);
    file ids stay: the files have not moved. A new name already present wins."""
    out = dict(data)
    for old, new in ((OLD_RECORD_KEY, NEW_RECORD_KEY), (OLD_BEFORE_FIELD, NEW_BEFORE_FIELD)):
        if old in out:
            out.setdefault(new, out.pop(old))
    return out


def refuses(command: str, apply: bool) -> bool:
    return command in REFUSING or (command == 'uninstall' and apply)


def refusal(command: str, record: Path) -> str:
    return (f'{OLD_INSTALL_LINE} first ({record.as_posix()}: an install under the old name, not migrated); {command} '
            f'works on the migrated state. Nothing was written.')
