"""`mode` (j68, spec 2026-11-10 D1, D2): autonomous project mode, switched from the user's own terminal only. The switch
lives in the project's database (`settings` keys `mode`, `dayStart`, `share`; sessions_mode); absent = attended, which
changes nothing. An autonomous project's share is also registered in {claude}/sinter/shares.json, one per account (D10).
Switching on writes the root CLAUDE.md's decision section from autonomous.md and installs the pre-push secret scan
hook and the commit-msg scan hook (j261; both sessions_claude_md); off removes the section when unedited and the hooks
when ours.
The mode's other parts: sessions_digest (decided, digest), sessions_restore (restore), sessions_day (day roll).
Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import contextlib
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
from sessions_base import Refusal
from sessions_files import _reading, _writing
from sessions_directory import find_caller, _terminal_caller
from sessions_mode import _CLOCK, ATTENDED, AUTONOMOUS, read_day_start, read_mode, set_share_entry, _valid_share
from sessions_claude_md import (
    chain_line, CLAUDE_MD, EDITED_KEPT, EDITED_REFUSED, HOOK_NAME, HOOK_NAMES, hook_file, hook_state, hooks_dir,
    install_hook, SCAN_OF,
    mode_label,
    NO_GIT, _put_back, _read_or_none, remove_hook, remove_section, section_hash, template_text, write_section,
    WRITTEN_KEY, _written_hash)
# Read as auto.<name> by test_autonomous_mode; run_mode's names above stay patchable here (it looks them up here).
from sessions_claude_md import SCANNER_PATH, section_state  # noqa: F401


def _week_line(project: Path) -> str:
    """N6: the start hour and the share, or that no share gates the week (it counts 0 toward the 100% sum)."""
    with _reading(project) as conn:
        share = store.get_setting(conn, 'share') if conn is not None else None
    gate = f'share {share}%' if isinstance(share, int) and _valid_share(share) else 'no share: the week is not gated'
    return f'start {read_day_start(project)}, {gate}'


def run_mode(root: Path, env: Mapping[str, str], now: datetime, action: str | None, share: int | None,
             start: str | None, rewrite: bool) -> int:
    """Show the mode with the CLAUDE.md section's integrity (any caller), or switch it (the terminal only): on writes
    the section (`rewrite`: over an edited one), off removes it unless edited by hand. Autonomous shows its start
    hour and share too (N6). A switch never stops half done (N1): on undoes what it wrote when a later step fails;
    off writes the mode first, then cleans up (a cleanup failure shows as `attended (section left)`)."""
    if action is None:
        if share is not None or start is not None or rewrite:
            raise Refusal('--share, --start and --rewrite go with mode autonomous.')
        shown = find_caller(root, env, need_records=False).root
        print(f'mode: {mode_label(shown)}')
        if read_mode(shown) == AUTONOMOUS:
            print(_week_line(shown))
        return 0
    project = _terminal_caller(root, env)
    path = project / CLAUDE_MD
    if action == ATTENDED:
        if share is not None or start is not None or rewrite:
            raise Refusal('mode attended takes no --share, --start or --rewrite.')
        written = _written_hash(project, WRITTEN_KEY)
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', ATTENDED)
        if remove_section(path, template_text(), written=written) == 'edited-kept':
            print(EDITED_KEPT)
        if remove_hook(project) == 'unknown':
            print(f'the pre-push scan hook was not removed (git cannot say where this project\'s hooks are, a hook '
                  f'changed while removing, or a hook still runs it): it (usually '
                  f'{(project / ".git" / "hooks" / HOOK_NAME).as_posix()}, and commit-msg beside it) may remain and '
                  f'keep scanning pushes and commit messages; take it out by hand to stop it.')
        try:
            set_share_entry(env, project, None)
        except Refusal as refusal:  # the switch is made; its share stays registered until the file is fixed
            print(refusal)
        print(f'mode: {mode_label(project)}')
        return 0
    if start is not None and not _CLOCK.fullmatch(start):
        raise Refusal(f'--start is a time of day, HH:MM from 00:00 to 23:59 (got {start}).')
    if share is not None and not 1 <= share <= 100:
        raise Refusal(f'--share is a percent of the account\'s week, 1 to 100 (got {share}).')
    hooks = hooks_dir(project)
    if hooks is None:  # checked before anything changes
        raise Refusal(NO_GIT)
    if share is None:  # without --share the stored one counts again
        with _reading(project) as conn:
            kept = store.get_setting(conn, 'share') if conn is not None else None
        share = kept if isinstance(kept, int) and _valid_share(kept) else None
    replaced = set_share_entry(env, project, share) if share is not None else None  # may refuse: nothing changed yet
    template = template_text()
    original, wrote = _read_or_none(path), None
    had_ours = {name for name in HOOK_NAMES if hook_state(project, name) == 'ours'}
    try:
        section = write_section(path, template, rewrite=rewrite, written=_written_hash(project, WRITTEN_KEY))
        if section == 'refused-edited':
            raise Refusal(EDITED_REFUSED)
        if section != 'same':
            wrote = _read_or_none(path)
        for name in HOOK_NAMES:
            installed, scan = install_hook(project, name=name), SCAN_OF[name]
            if installed == 'foreign':
                print(f'{hook_file(project, name).as_posix()} is not ours: kept, and no {scan} installed. To chain '
                      f'the scan, put these lines in it right after its shebang line (#!/bin/sh), as they are, then '
                      f'switch mode autonomous again:\n{chain_line(project, name)}')
            elif installed == 'shared':
                print(f'{hooks.as_posix()} is shared by other repos: nothing written there, and no {scan} installed. '
                      f'To run the scan here, put these lines in {hook_file(project, name).as_posix()} right after its '
                      f'shebang line (a new file: #!/bin/sh first), then switch mode autonomous again:\n'
                      f'{chain_line(project, name)}')
        with _writing(project) as conn:
            store.set_setting(conn, 'mode', AUTONOMOUS)
            store.set_setting(conn, WRITTEN_KEY, section_hash(template))
            if start is not None:
                store.set_setting(conn, 'dayStart', start)
            if share is not None:
                store.set_setting(conn, 'share', share)
    except BaseException:
        if wrote is not None:  # the section this run wrote goes; the bytes before it come back
            _put_back(path, wrote, original)
        added = tuple(name for name in HOOK_NAMES if name not in had_ours)
        if added:  # the hooks this run installed go (remove_hook takes only ours)
            with contextlib.suppress(OSError):
                remove_hook(project, hooks=added)
        if share is not None:  # the switch failed: its share goes back to what it was
            with contextlib.suppress(Refusal, OSError):
                set_share_entry(env, project, replaced)
        raise
    print(f'mode: {mode_label(project)}')
    print(_week_line(project))
    return 0
