"""What of Sinter's state folder belongs to the user and moves with the root: names under `<root>/sinter/`. A module of
its own: it loads the privacy scanner, which the notice's copy of sinterlib does not have."""
from sinterlib.main_tool import MAIN_FILE
from sinterlib.publish_checks import _scanner

_PRIVACY = _scanner()
PRIVATE_LISTS = (_PRIVACY.USER_LIST, _PRIVACY.PROJECT_LISTS)
MOVED_STATE = (MAIN_FILE, 'tests', 'knowledge', 'machine-label.txt', 'backup-machine.md', 'store-upgrades.jsonl',
               *PRIVATE_LISTS)
