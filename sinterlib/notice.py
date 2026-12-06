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


def brief_line(sinter_dir: Path, env) -> str:
    """The line, or '' when the machine matches or anything fails: never in a session's way."""
    try:
        if old_install.old_record_file(config.config_dir(env)):  # I-6: status names migrate first
            return old_install.OLD_INSTALL_LINE
        record = planning.load_record(config.config_dir(env))
        if not record.machine:
            return ''
        context = config.load(sinter_dir, env, record.machine, record)
        return statusing.brief(statusing.lists(context, record, planning.build(context, record), None))
    except Exception:
        return ''


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    line = brief_line(Path(sys.argv[1]), os.environ)
    if line:
        print(line)
