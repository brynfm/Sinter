"""Old names (before the CIDE -> Sinter rename) and the new names migrate writes, as fixed literals.

Excluded from the rename script (MAP `exclude_paths`): these values never change. Code reading state an old install
left imports OLD_*; migrate writes NEW_*. Every other file names the product through its current token, which the
rename rewrites. Canary: tests/test_old_names.py::test_every_old_new_pair_differs.
"""
import re

OLD_STATE = 'cide'  # <claude>/cide/, ~/.gemini/cide/, %LOCALAPPDATA%/cide/, ~/.local/state/cide/
NEW_STATE = 'sinter'
OLD_MARKETPLACE = 'cide-mods'
NEW_MARKETPLACE = 'sinter-mods'
OLD_EXTENSION = 'cide.cide'
NEW_EXTENSION = 'sinter.sinter'
OLD_RETIRED_EXTENSIONS = ('cide.claude-board', 'cide.cide-look')  # retired before the rename; ids never rewritten
OLD_ENV_PREFIX = 'CIDE_'
NEW_ENV_PREFIX = 'SINTER_'
OLD_RECORD_KEY = 'cide'  # installed.json: the checkout path
NEW_RECORD_KEY = 'sinter'
OLD_BEFORE_FIELD = 'before_cide'  # installed.json: the first apply's backup folder
NEW_BEFORE_FIELD = 'before_sinter'
OLD_FIRST_BACKUP_MARK = 'BEFORE-CIDE.txt'
OLD_RECORD_ID = 'cide/installed.json'
OLD_MACHINE_ID = 'cide/machine.json'
OLD_PLACEHOLDER = 'cide'  # machine lists and shared settings: {cide}
OLD_RETIRE_KEY = 'cide:retire'
OLD_AG_PLUGIN = 'cide'  # Antigravity plugin folder, manifest name, plugin_data/<this>
NEW_AG_PLUGIN = 'sinter'
OLD_SESSION_PREFIX = 'cide '  # session names `cide <role>`
NEW_SESSION_PREFIX = 'sntr '  # owner decision 2026-12-06: session code sntr, not the product word
OLD_PROJECT_MARKER = '.cide'
OLD_EXPORT = 'cide-export.json'
OLD_BRIDGE_MARK = 'cide bridge'
OLD_SHARED_URL_KEY = 'cide.sharedUrl'
OLD_SHARED_REF = 'refs/cide/shared/main'
OLD_LAND_DIR = 'cide'  # <git common dir>/cide/
OLD_DESIGN_SYSTEM = 'cide'
OLD_TASK_PREFIX = 'CIDE restore '  # logon task `CIDE restore <project>`
OLD_PROVEN_REFLOG = 'cide install: proven on the canary'
OLD_PUBLISH_PERSON = re.compile(rb'CIDE <cide@example\.invalid> [0-9]+ \+0000')  # publish_checks.PUBLISH_PERSON today
OLD_THEMES = ('CIDE', 'CIDE Light', 'CIDE Dark')
OLD_PUBLIC_TERMS = frozenset({'cide', 'cide@example.invalid'})  # publish_checks.PUBLIC_TERMS today
OLD_MACHINE_TOKENS: dict[str, str] = {  # old token in a machine list -> its new form
    '{cide}': '{sinter}',
    '@cide-mods': '@sinter-mods',
    'cide.cide': 'sinter.sinter',
    'cide.claude-board': 'sinter.sinter',  # retired: its successor
    'cide.cide-look': 'sinter.sinter',  # retired: its successor
}
OLD_HANDOFF_ALLOW = 'Edit(~/.claude/cide/handoffs/**)'
NEW_HANDOFF_ALLOW = 'Edit(~/.claude/sinter/handoffs/**)'
OLD_NOTICE_HOOK = 'cide-notice.py'
NEW_NOTICE_HOOK = 'sinter-notice.py'
OLD_INSTALLER = 'cide.py'
NEW_INSTALLER = 'sinter.py'
OLD_PRODUCT = 'CIDE'
NEW_PRODUCT = 'Sinter'
MIGRATED_MARK = '.migrated'
MIGRATION_DIR = 'sinter-migration'
