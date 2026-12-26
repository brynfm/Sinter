"""The session-start line. Run by hooks/sinter-notice.py from the installed copy, <claude>/sinter/notice/sinterlib/, under
python -I; takes the Sinter folder as data. Starts no process and imports nothing from that folder."""
import os
import sys
from pathlib import Path

if __name__ == '__main__':  # -I leaves the script's folder off the path: only this copy's own folder goes on
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sinterlib import config  # noqa: E402
from sinterlib import old_install  # noqa: E402
from sinterlib import plan as planning  # noqa: E402
from sinterlib import status as statusing  # noqa: E402

# D3 (j759): the no-extension path. Names asking Claude only: no command, no side bar (a machine without the
# extension has neither). The cache comes from an earlier check; this line never starts one.
UPDATE_FORWARD = 'Sinter update available: {count} new. Say "update Sinter" to get it.'
OWN_LIST_WRONG = f'Sinter: {config.LOCAL_LIST_DEFAULT} has a mistake. Run: sinter.py status --harness {config.CLAUDE}'
UPDATE_REPLACED = 'Sinter update available: a new history. Say "update Sinter" to get it.'


def brief_line(sinter_dir: Path, env) -> str:
    """The line, or '' when the machine matches or anything else fails: never in a session's way."""
    try:
        old = old_install.find(env, config.CLAUDE)  # I-6, rev 4.2 I-1: status names the way out first
        if old is not None:
            return old.lines()[0]
        record = planning.load_record(config.config_dir(env))
        if not record.machine:
            return ''
        try:
            context = config.load(sinter_dir, env, record.machine, record)
        except config.OwnListRefusal:
            return OWN_LIST_WRONG
        return statusing.brief(statusing.lists(context, record, planning.build(context, record), None))
    except Exception:
        return ''


def update_line(env) -> str:
    """The waiting update from the check's cache (files only), or ''. Imported here: an install stopped before it
    copied update_notice.py (sorted after notice.py) costs this line only, never the brief line."""
    try:
        from sinterlib import update_notice
        notice = update_notice.update_notice(env)
        if notice is None:
            return ''
        return UPDATE_REPLACED if notice['class'] == 'replaced' else UPDATE_FORWARD.format(count=notice['incoming'])
    except Exception:
        return ''


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    for line in (brief_line(Path(sys.argv[1]), os.environ), update_line(os.environ)):
        if line:
            print(line)
