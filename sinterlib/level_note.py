"""Install's one-time line for a machine that ran `standard` before usage levels changed what it means."""
from sinterlib.config import CLAUDE, CLAUDE_MD, TIER_MARKERS, files_only

UPGRADE = ('Level standard changed: one review per job, a smaller compact window, no Fable. On a Pro-sized plan, economy '
           'fits better: python sinter.py profile --tier economy --apply.')


def upgrade_lines(ctx, record) -> list[str]:
    """Called before the apply, which records the level and rewrites CLAUDE.md. The row sets in the live CLAUDE.md say
    whether the last install already ran `standard`: a machine with no tier has both, a `full` one the other."""
    if ctx.harness != CLAUDE or files_only(ctx) or not record.machine or record.level:
        return []
    if ctx.machine.get('profile', {}).get('tier') != 'standard':
        return []
    try:
        live = b'\n' + (ctx.claude / CLAUDE_MD).read_bytes()
    except OSError:
        return []
    ran = b'\n' + TIER_MARKERS['standard'] in live and b'\n' + TIER_MARKERS['full'] not in live
    return [UPGRADE] if ran else []
