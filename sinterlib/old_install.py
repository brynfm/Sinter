"""An old install as the installer sees it (spec line 110, R4, M9; plan rev 4.1 I-6, rev 4.2 I-1): the one rule that
the sinter.py gate, status, uninstall, doctor and the notice line read (find), its lines, which commands refuse on it,
and where status and doctor read state the old install keeps. Imports old_names only at load: config, plan and
migrate_plan import this module (find imports config and migrate_plan when called)."""
from dataclasses import dataclass
from pathlib import Path

from sinterlib.old_names import (
    MIGRATED_MARK, NEW_BEFORE_FIELD, NEW_INSTALLER, NEW_RECORD_KEY, NEW_STATE, OLD_AG_PLUGIN, OLD_BEFORE_FIELD,
    OLD_RECORD_KEY, OLD_STATE)

INSTALLED_FILE = 'installed.json'  # the install record, as migrate_store names it
OLD_INSTALL_LINE = f'old install: run `{NEW_INSTALLER} migrate`'  # the setup skill and README point to this text
UNINSTALL_WAITS = (f"Uninstall reads the migrated state: run `{NEW_INSTALLER} migrate` first; uninstall's plan then "
                   f'names what is restored.')  # review T13a M1: the before-Sinter backup sits in the old folder
REFUSING = ('install', 'adopt', 'keep-local', 'rollback', 'packs', 'profile')  # write under the state folder;
# install and rollback refuse their plans too (spec R4); uninstall only with --apply (its plan prints lines(), then
# UNINSTALL_WAITS with a live old record only: T13a-N1); profile as adopt (j755)


def old_record_file(parent: Path) -> Path | None:
    """`<parent>/OLD_STATE/installed.json` when it is an unmigrated old install: no current record and no MIGRATED_MARK
    in `<parent>/NEW_STATE` (after migrate and uninstall the old record stays, the marker too: not an old install)."""
    record, new = parent / OLD_STATE / INSTALLED_FILE, parent / NEW_STATE
    if record.is_file() and not (new / INSTALLED_FILE).exists() and not (new / MIGRATED_MARK).exists():
        return record
    return None


@dataclass(frozen=True)
class OldInstall:
    """Why a harness's install is old: its unmigrated old record, and migrate's own line per half run (each names
    `migrate --rollback <stamp>`: a migrate or its rollback stopped half way, for both harnesses)."""
    record: Path | None
    half_runs: tuple[str, ...]

    def lines(self) -> list[str]:
        """What status, uninstall's plan, doctor and the notice show first."""
        return ([OLD_INSTALL_LINE] if self.record is not None else []) + list(self.half_runs)

    def refusal(self, command: str) -> str:
        why = [f'{OLD_INSTALL_LINE} first ({self.record.as_posix()}: an install under the old name, not migrated)'
               ] if self.record is not None else []
        return f'{"; ".join(why + list(self.half_runs))}; {command} works on the migrated state. Nothing was written.'


def find(env, harness: str) -> OldInstall | None:
    """The one rule (spec line 110): `harness`'s data parent holds an unmigrated old record (old_record_file), or a
    migrate stopped half way (migrate_plan.half_runs: past its state step the current record and the marker exist,
    and only the stamp folder tells). None = not old: never migrated-and-finished, never a finished rollback's stamp."""
    from sinterlib import config, migrate_plan  # here: both import this module
    record = old_record_file(config.harness_dirs(env, harness)[1])
    half = tuple(migrate_plan.half_run_line(stamp) for stamp in migrate_plan.half_runs(env))
    return OldInstall(record, half) if record is not None or half else None


def recorded(records) -> list[tuple[str, Path]]:
    """config.select_harness's (harness, current record file) pairs kept when an install is recorded there: the current
    record, else an unmigrated old one, shown by its path (I-6: an old install counts as recorded)."""
    present = []
    for name, path in records:
        found = path if path.is_file() else old_record_file(path.parents[1])
        if found is not None:
            present.append((name, found))
    return present


def reading(path: Path) -> Path:
    """`<parent>/NEW_STATE/<name>` read from `<parent>/OLD_STATE/<name>` while `parent` is an unmigrated old install
    (status and doctor read the old state as it is: list copy, own.md); else `path`. Writers there are refused first."""
    parent = path.parent.parent
    if path.parent.name == NEW_STATE and old_record_file(parent) is not None:
        return parent / OLD_STATE / path.name
    return path


def plugin_root(root: Path, data: Path) -> Path:
    """Antigravity's plugin folder: under its old name while `data` is an unmigrated old install (migrate moves it)."""
    return root.parent / OLD_AG_PLUGIN if old_record_file(data) is not None else root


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
