"""The Claude Code sessions on this machine: who each one is, what it handles, and how to reach it today.

The user runs one Claude session per part of a project (guns, UI, sound and so on), and the sessions hand
each other work. A session's message address changes every time its editor restarts; its conversation and
its name do not. This joins Claude Code's own record of each running session with its conversation's name
and with the file the session keeps in its project: a note on what it handles, the requests it holds, and
whom it waits on.

It reads Claude Code's files. Of them it changes only two, on a command: setup and tidy set the conversation
retention (cleanupPeriodDays) in ~/.claude/settings.json; tidy deletes old subagent transcripts. Else it writes only
in a project that has been set up:
<project>/.claude/rules/sessions.md, the agreement every session there loads, and
<project>/.claude/session-roles/: sessions.db, every session's record and the coordinator's (sessions_store.py),
and the coordinator's notes (.md).
Design: docs/ in the source folder.

    sessions.py                                       this project's sessions
    sessions.py all                                   every project's sessions on this machine
    sessions.py closed                                conversations closed in this folder, title only (adopting a project)
    sessions.py setup --user NAME [--project-part FILE] [--style workspace|per-project] [--own-board] [--dry-run]
                                                      a first setup writes the coordinator section unless --no-coordinator
    sessions.py setup --project-part FILE [--dry-run]   first fill of an agreement whose project part is empty
    sessions.py setup --refresh [--style workspace|per-project] [--dry-run]
    sessions.py setup --coordinator | --no-coordinator [--dry-run]   a set-up project: add or remove the section
    sessions.py setup --state-dir PATH [--user NAME] [--dry-run]   from your own terminal: Linux Bash sandbox
    sessions.py register --note TEXT [--coordinator] [--role coordinator|pm|tests|security|backup]
    sessions.py ready [--json]                        is the full setup in place: coordinator, core roles, board page
    sessions.py decline [--undo] ROLE                 record a declined session role in the agreement (ready counts it)
    sessions.py backlog                               this session's open requests, in full
    sessions.py backlog add --from SESSION --job LINE (--text TEXT | --text-file FILE)
    sessions.py backlog done j<id> [--note-file FILE]
    sessions.py wait --on SESSION --job LINE --then LINE
    sessions.py wait --done
    sessions.py status [--doing LINE] [--next LINE ...] [--stuck LINE [--job j<id>]]
    sessions.py open --name N --brief-file F [--model M] [--dry-run]   a new session, named and briefed, under this one
    sessions.py launch UUID                           an opened session's terminal runs it; never run it yourself
    sessions.py board                                 what every session here is doing, for the coordinator
    sessions.py board --brief                         the same without the Jobs block: counts for stuck work and projects
    sessions.py board --publish [--loop]              the board page, where the coordinator mod cannot load (-h: where)
    sessions.py seen <session | all>                  mark it seen now: the board's `finished, not seen` ends (j209)
    sessions.py batch <plan.md>                       prove a plan's `Batch:` mark (tasks run at once), print the steps (j207)
    sessions.py land --open <plan.md> <n> | land --agents <plan.md> <n> <task id>=<agent id> ...  a batch's lanes (j208)
    sessions.py land <plan.md> <task id>              land one lane on main: rebase, test, merge (j208)
    sessions.py merge --suggest                       merge candidates for the coordinator: busy pairs, idle sessions
    sessions.py land (--accept | --snapshot | --close [--given-up <task id>]...) <plan.md> <n> | land --status
    sessions.py roadmap                               the project's roadmap page, a static file; prints its path
    sessions.py bridge [--apply]                      this project's Claude rules as Antigravity's .agents/rules: a plan
    sessions.py day open (--total N | --unlimited) [--at-once N]
    sessions.py day open --auto [--total N] [--at-once N]  autonomous; no --total = unlimited (j385)
    sessions.py day set [--at-once N] [--total N | --unlimited] [--auto | --normal]
    sessions.py day close
    sessions.py grant SESSION --count N --tasks LINE  the coordinator clears a session for its next N tasks
    sessions.py plan [add SESSION --count N --tasks LINE | drop p<n>]  the coordinator's plan for the day
    sessions.py job j<id> drop --why LINE             drop a job, the reason kept in its history
    sessions.py triage done                           end of a triage turn: stamps today's count (board: triage: lines)
    sessions.py park [SESSION] [--reason LINE [--until WHEN] | --off]  park a session (never ready, nudged, granted)
    sessions.py grants                                the standing grants, the parks and the recent take-backs
    sessions.py advance [--json]                      the coordinator: finished grants back, the plan's next out
    sessions.py go --task LINE | --entry j<id>        before other work: exit 0 to go, 3 to stop
    sessions.py mode                                  autonomous or attended; switching it is the user's terminal only
    sessions.py decided ["WHAT" --where FILE|COMMIT [--taste] [--job j<id>]]  log a decision taken for the user
    sessions.py digest [--since DATE|last]            what was done and decided for the user, printed and saved
    sessions.py account [list]                        the Claude accounts the board tracks
    sessions.py account track|set|moved|not-now|never|reset|retire WHICH [--plan P] [--size N] [--name TEXT] [--into WHICH]
    sessions.py check                                 does it work on this machine?
    sessions.py worktrees [--clean] [NAME ...] [--brief] [--into BRANCH]   agent worktrees; --clean removes merged,
                                                      clean ones: NAME (its agent done), else those idle a day
    sessions.py updates                               Anthropic's changes that touch Sinter, new since the last look (j18)
    sessions.py strays [--json] [--stop PID ...]      Tool calls running long, anything holding many handles; --stop ends one (CIDE #23)
    sessions.py rename-names --from-prefix P --to-prefix Q [--apply] [--json] [--projects-folder DIR | --project DIR]   session names, see -h
    sessions.py raise --title "<line>" --text-file F  Sinter work noticed here: a report in <sinter>/issues/
    sessions.py raised [--post FILE] [--refresh]      what was raised; --post makes a file a GitHub issue (the user runs it)
    sessions.py busy [--json]                         free for costly work? exit 75 while a heavy program runs or load
    sessions.py fable [--unattended] [--json] [--refresh]   Fable or opus now (SINTER_FABLE_SHARE); --hook: PreModelSwitch
    sessions.py permission --hook                     PermissionRequest hook: autonomous project, a prompt is refused (j123)
    sessions.py key [<session> on|off]                the key sessions and why; on|off flags one (j108)
    sessions.py tokens [--json] [--weeks N] [--project NAME] [--no-update]   where input tokens go, weekly ratio
    sessions.py tokens --jobs [--weeks N] [--json]   tokens per finished job of this project, by kind and week
    sessions.py tokens --update [--detach] [--if-older MINUTES] [--quiet]   token store: read what transcripts gained

Run it from the Bash tool, as `python` on Windows and `python3` elsewhere.

Code: one module per area beside this file (j207); lower parts never import higher ones, in _PARTS order. This file
keeps check, the parser and dispatch. Find a part by this map (tests/test_types.py keeps it whole), then grep in it:

    sessions_base               constants, errors, time stamps; Claude Code's records: processes, transcripts, warmth
    sessions_files              project root, each session's own file, the database scope a command writes in
    sessions_store              the database, sessions.db
    sessions_opened_store       opened sessions' rows: parent, opening -> running, merge, forget, stale (j404)
    sessions_agreement          the agreement's parts and rendering
    sessions_coordination       the coordinator's file: day, grants, usage budget, queue
    sessions_accounts           Claude accounts by weekly reset: the machine-wide registry, in use, prompts, requests
    sessions_pace               the places at once the week's pace allows (day --pace on)
    sessions_spend              which tracked account to be on: spend order, switch advice
    sessions_outside_rows       outside rows (Antigravity, Pi) on the listing: state, busy or quiet, the rows; by harness
                                the Claude-verb refusal and grant line; Pi sessions' month cost; per-harness constants
    sessions_wake_file          a Pi row's wake file: made after the commit (grant, message, clear), its cap; grant line
    sessions_ag_rows            sessions_outside_rows' old name: its Antigravity names, re-exported
    sessions_pi_caller          pi session: a Pi caller, a refused Pi shell or none; a Pi caller's project (j353)
    sessions_directory          who is calling; the listing (no command, all)
    sessions_background         background --hook: a session idle on its own background run is working (j291)
    sessions_resolve            name -> session: the resolver, a merged session's retired names (j219)
    sessions_park               parks: the data a parked session is read from (j55)
    sessions_workload           each session's work and ready counts; open me (j161)
    sessions_reopen             reopen files read: an ask's held place, failed reopens, why one did not start (j427)
    sessions_mode               autonomous mode's store: the switch, day start, shares of the week (j68)
    sessions_state_dir          setup --state-dir: the state outside .claude, linked
    sessions_state              state_dir, env_value: the state folder and settings read by old or new name (j285)
    sessions_setup              register, setup, tidy, migrate, backup
    sessions_projects           projects' rules: progress, date check, holds
    sessions_project_commands   project, projects, gates
    sessions_handover           backlog, wait, status, asked, ask
    sessions_remote             remote: the switch, its check and PreToolUse hook (j631)
    sessions_claude_md          autonomous mode's files: the CLAUDE.md decision section, the pre-push hook (j68)
    sessions_autonomous         mode: autonomous project mode, its terminal-only switch and settings (j68)
    sessions_digest             decided, digest: decisions taken for the user, the digest (j68)
    sessions_routes             routes: Claude Code's undocumented open command and link, checked per version (j347)
    sessions_restore            restore: an autonomous project's sessions reopened, the logon task (j68)
    sessions_open               open: a named, briefed session under its opener; its row first, then its route (j404)
    sessions_launch             launch: an opened session's terminal starts or resumes it; model and env rules (j404)
    sessions_jobs               job stages a skill, plan script or gate moves
    sessions_next               a session's next lines as jobs
    sessions_work               queue, job, jobs, triage; job events
    sessions_adopt              adopt, forget, recover-prompt; the handoff note (j203)
    sessions_stale              jobs --stale: open jobs that look finished (j203)
    sessions_day                day, grant, grants, park; day roll (j68); week-used readings
    sessions_usage              budget, usage, usage fable, agents, requests, account (j203)
    sessions_seen               seen: when the user last looked at each session, seen.json (j209)
    sessions_merge_proof        merge's proof: counts add up, no orphans; the board's orphan count (j219)
    sessions_merge_suggest      merge --suggest: candidates, pairs trading handovers and idle sessions; reads only (j235)
    sessions_board_outside      the board's Pi sessions block and piSessions[] items
    sessions_board              board, here, state, close-ask (j169)
    sessions_nesting            board: opened sessions under their parent; parent, opened, did not start (j404)
    sessions_reach              reach: may a model's message go now; a merged source answers with its target (j219)
    sessions_publish            board --publish
    sessions_decline            decline: the agreement's Declined roles line (j387)
    sessions_ready              ready: the full setup's items and their fixes (j387)
    sessions_roadmap            roadmap: the page's data and files
    sessions_go                 go
    sessions_decisions          the owner's decisions go, grant and queue print: knowledge.py's lookup (j194)
    sessions_advance            plan, advance
    sessions_spaces             space, survey
    sessions_merge_files        merge's file planner: Spaces with former names, routing lines, mentions, prompts (j219)
    sessions_style              check: the work-style lines, split-board warnings (j226)
    sessions_raised             raise, raised: Sinter work noticed in any project (j1)
    sessions_gh_closed          ask --check-closed; the board's clearing of asks for closed GitHub issues (j189)
    sessions_busy               busy
    sessions_updates            updates: Anthropic's changelog and model table against what Sinter relies on (j18)
    sessions_strays             strays: tool calls running long, anything holding many handles (CIDE #23)
    sessions_worktrees          worktrees: agent worktrees, cleaned once merged (CIDE #22)
    sessions_worktrees_pi       worktrees: left Pi role trees, cleaned once clean and landed (T4b-M8)
    sessions_rename             rename-project: Sinter's stores follow a project folder rename (j187)
    sessions_rename_names       rename-names: session names in each project's sessions.db take a new prefix (j285)
    sessions_tokens_read        tokens: transcript lines -> input token sums per category (j743)
    sessions_tokens             tokens: the store, sinter/tokens.db, its update, the weekly summary, the view (j743)
    sessions_tokens_jobs        tokens --jobs: tokens per finished job, its kind, look: flags (j71)
    sessions_usage_probe        usage --fable: the Fable weekly window, asked of a headless claude (j74)
    sessions_key                key: the key sessions of an autonomous project, their flag (j108)
    sessions_fable              fable: the Fable spend guard's verdict, its hook, the board's fableGuard (j116)
    sessions_external           external, send, inbox: outside work in, replies out; text made safe to print (j58)
    sessions_outside            an outside harness's verbs, harness-neutral (Harness record, AG): caller check, row id,
                                join, leave, status, inbox, go, done (Pi plan I10)
    sessions_ag                 ag: an Antigravity chat's row on the board: caller check, row id, join, leave,
                                status, inbox, go (Claude go's go_decision), done
    sessions_ag_text            Antigravity text: the rewrite table, the leftover check, the size cap (install and bridge)
    sessions_bridge             bridge: a project's Claude rules -> .agents/rules files, unsafe lines dropped; join's
                                missing or stale check
    sessions_export             export --json: projects and jobs as one versioned object for outside readers (j199)
    sessions_lanes              batch: parses a plan's batch marks, task Files and Produces for `sessions.py batch` (j207)
    sessions_batch              batch: the command; its pass lines, run-and-land steps, --lane-paths (j207)
    sessions_land_state         land: git runner, main tree, batch record, landing lock, lane trees (j208)
    sessions_land_run           land: one lane landed: recovery, main, rebase, owned, names, tests, merge (j208)
    sessions_land               land: the command; --open, --agents, --accept, --close, --status, --snapshot (j208)
    sessions_merge              merge: the planner: refusals, reference lines, counts, retired names, plan id (j219)
    sessions_closed             a folder's closed Claude Code conversations: title, id, date, size; no transcript text (j257)
    sessions_merge_fold         merge: the database fold, one source's rows into the target by SQL (j219)
    sessions_merge_check        merge --check: every record's orphans, counts, rename, mentions, stored state (j219)
    sessions_merge_text         merge: the dry-run text, the first prompt, the command (j219)
    sessions_merge_apply        merge --apply: snapshot, one transaction, commit, then the files (j219)
    sessions_pi_state           pi: Pi workers' machine state: {pi_state}, models.json, ledger, start lock, run
                                claims and liveness, provider spend, reconcile (j240)
    sessions_pi_spend           pi: paid spend per provider: month total (workers + Pi sessions), levels, the level file (j402)
    sessions_pi_local           pi local: local-model provider records, URL and key rules, checksum, drift check (j272)
    sessions_pi_local_cli       pi local: setup, start, stop, status: records, key, Pi's provider, measure (j272)
    sessions_pi_local_fetch     pi local fetch: one file over https, size + yes, disk floor, resume, sha256, unzip (j272)
    sessions_pi_local_fit       pi local setup --fit: local-limits.json reader, the start's -c, the fit rule, trial
                                loads through acquire / stop_server (j374)
    sessions_pi_local_template  pi local setup: the model's GGUF chat template, later system turns allowed; its
                                file under <localRoot>/templates (j359)
    sessions_pi_identity        pi: a worker's env allowlist; the kernel-state worker mark (runner mutex, ancestors,
                                own Job Object; POSIX session leader) every verb but busy refuses (j240)
    sessions_pi_models          pi models: the list, month spend, track record, TIER_UP; add, set, remove, budget,
                                apply from the user's terminal; the PI_PROBE seam (j240)
    sessions_pi_job             pi: the runner's kill-on-close Job Object, its end, kill_tree, breakaway check (j240)
    sessions_pi_runner          pi: the detached runner: Pi rounds, live cost and caps, tests, commit; launch (j240)
    sessions_pi_clone           pi run: the clone outside the project, room and workspace checks (j240)
    sessions_room               tree room: checkout estimate vs cap, disk floor; the worktree hook loads it (j353 R7)
    sessions_outside_takeover   pi session join: a successor's takeover of an ended Pi row's role (j353 D3)
    sessions_pi_session         `pi session <verb>`: PI harness verbs, a joined row's own worktree (j353 D3)
    sessions_pi_join_intent     `pi session join --add`: the one-shot intent the extension writes after the confirm (j403)
    sessions_pi_session_install `pi install-session`: Sinter's Pi extension into the Pi agent dir, its uninstall (j353)
    sessions_pi_land            pi verdict, land, clean: the track record line, the merge under the landing lock (j240)
    sessions_land_branch        land --branch: a Pi session's commit landed on main from a temp tree, per-role record (j353)
    sessions_pi_tree            a Pi session branch beyond the target: tree holds landed commits, branch tip, rebase line
    sessions_pi_board           Pi runs on the board and in agent counts: the pi line, the board key, live runs per dispatcher (j240)
    sessions_pi                 pi: the parser; run, status, stop, report, the wait (j240)
    sessions_gpu                gpu: the machine-wide GPU record gpu.json: holds, waiters, freed, needs; take, release,
                                free, the go check; the gpu command (j272)
    sessions_pi_server          pi local: the on-demand local model server: server.lock, server.json, leases, start,
                                verify, stop, orphans, live servers and probes for the GPU record (j272)
    sessions_pi_server_os       pi local: the server's OS side: detached launcher, HTTP probe, tree kill, argv (j272)
    sessions_pi_run_local       pi run on a local provider: local refusals, always-on endpoint check, the lease from
                                acquire to the runner to every end, the key in Pi's env only, wake lines (j272)
    sessions_pi_server_stop     pi local: the server's record files, ownership check, the stop and the clear that frees
                                its GPU hold and waiters; a failed start or stop carries the waiters it woke (j272)
    sessions_pi_lease           pi session lease: a live Pi process's lease keeps its local model server up (j350)
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import io
import json
import os
import sys
from collections import Counter
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

# Windows: an exe in the starting folder must not run in place of git, py, tasklist; Claude Code sets this, a plain terminal does not.
os.environ.setdefault('NoDefaultCurrentDirectoryInExePath', '1')

if __name__ == '__main__' and sys.argv[1:] == ['background', '--hook']:  # review m8: the Stop hook, every turn end
    try:  # re-review R-m2: a kit missing its part (half updated) still ends the turn silently
        from sessions_background import hook_main  # its own part alone: the rest costs ~0.2 s a call
    except BaseException:  # noqa: B036
        sys.exit(0)
    sys.exit(hook_main())

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import outside_hook_process
import sessions_base
import sessions_decisions
import sessions_files
import sessions_agreement
import sessions_coordination
import sessions_outside_rows
import sessions_wake_file
import sessions_ag_rows
import sessions_pi_caller
import sessions_directory
import sessions_resolve
import sessions_park
import sessions_workload
import sessions_reopen
import sessions_mode
import sessions_claude_md
import sessions_state_dir
import sessions_setup
import sessions_project_commands
import sessions_handover
import sessions_work
import sessions_adopt
import sessions_stale
import sessions_day
import sessions_usage
import sessions_key
import sessions_fable
import sessions_external
import sessions_outside
import sessions_ag
import sessions_bridge
import sessions_seen
import sessions_merge_proof
import sessions_merge_suggest
import sessions_board_outside
import sessions_board
import sessions_reach
import sessions_publish
import sessions_decline
import sessions_ready
import sessions_roadmap
import sessions_go
import sessions_autonomous
import sessions_digest
import sessions_routes
import sessions_restore
import sessions_advance
import sessions_spaces
import sessions_merge_files
import sessions_style
import sessions_busy
import sessions_closed
import sessions_worktrees
import sessions_tokens_read
import sessions_raised
import sessions_gh_closed
import sessions_tokens
import sessions_tokens_jobs
import sessions_rename
import sessions_rename_names
import sessions_export
import sessions_lanes
import sessions_batch
import sessions_land_state
import sessions_land_run
import sessions_land
import sessions_merge
import sessions_merge_fold
import sessions_merge_check
import sessions_merge_text
import sessions_merge_apply
import sessions_pi_state
import sessions_pi_identity
import sessions_pi_models
import sessions_pi_job
import sessions_pi_runner
import sessions_pi_clone
import sessions_room
import sessions_outside_takeover
import sessions_pi_session
import sessions_pi_land
import sessions_land_branch
import sessions_pi_tree
import sessions_pi_board
import sessions_pi
import sessions_gpu
import sessions_pi_server_stop
import sessions_pi_lease
from sessions_busy import run_busy
from sessions_closed import run_closed
from sessions_raised import post as post_raised, refresh as refresh_raised, run_raise, run_raised
from sessions_strays import run_strays
from sessions_updates import run_updates
from sessions_tokens import run_tokens
from sessions_worktrees import run_worktrees
import sessions_worktrees_pi  # noqa: F401  (a part: its tuple below)
from sessions_rename import run_rename_project
from sessions_rename_names import run_rename_names
from sessions_base import (
    AGREEMENT, BUSY, CLAUDE_DEFAULT_CLEANUP_DAYS, config_root, COORDINATOR_PART, CORE_ROLES, DEFAULT_AT_ONCE, FALLBACK,
    FILES_DIR, find_transcript, GRANT_MAX, _int_or_none, load_records, NEWER, NO_SANDBOX_RULE, process_state,
    PROJECT_PART, READ_ONLY, read_title, _record_data, _record_kind, record_state, RecordsForeign, RecordsUnavailable,
    Refusal, RUN_MAX, SANDBOX_RULE_HEADING, SPACES_PART, State,
    STOP, SUBAGENT_DAYS, SURVEY_DAYS, TERMINAL_ONLY, this_machine_stamp, unwritable_line, WriteFailed)
from sessions_files import _in_scope, project_root
from sessions_agreement import (
    _agreement_user, _coordinator_part, _heading_at, _in_order, parse_spaces, _project_at, render_agreement,
    render_coordinator_part, _script_path, _spaces_part, _standard_part, _template, _without_style)
from sessions_coordination import holder_running, project_coordinator
from sessions_directory import build_directory, format_directory, _holder_name, _terminal_only, _utf8_output
from sessions_directory import antigravity_caller, OUTSIDE_VERBS, outside_allowed, pi_allowed, pi_context
from sessions_setup import (
    effective_kept_days, read_settings, run_backup, run_migrate, run_register, run_setup, run_tidy, STYLE_FLAGS)
from sessions_project_commands import run_gates, run_project, run_projects
from sessions_handover import run_after_clear, run_ask, run_asked, run_backlog, run_spoke, run_status, run_wait
from sessions_background import hook_main, run_background_hook
from sessions_remote import run_remote
from sessions_autonomous import run_mode
from sessions_digest import ASKED_MOST_DAYS, run_asked_most, run_decided, run_digest
from sessions_restore import run_restore
from sessions_launch import DEFAULT_MODEL, run_launch
from sessions_open import HARNESSES, run_open
from sessions_routes import run_routes
from sessions_work import run_job, run_jobs, run_queue, run_triage
from sessions_adopt import run_adopt, run_forget, run_recover_prompt
from sessions_stale import run_stale_jobs
from sessions_day import run_day, run_day_roll, run_grant, run_grants, run_park
from sessions_usage import run_account, run_agents, run_budget, run_requests, run_usage, run_usage_fable
from sessions_fable import run_fable
from sessions_external import run_external, run_inbox, run_send
from sessions_key import run_key
from sessions_mode import permission_denial
from sessions_seen import run_seen
from sessions_batch import run_batch_command
from sessions_land import run_land
from sessions_board import run_board, run_close_ask, run_here, run_state
from sessions_reach import run_reach
from sessions_merge_text import merge_usage, run_merge
from sessions_merge_apply import apply_merge
from sessions_merge_suggest import run_merge_suggest
from sessions_publish import run_publish
from sessions_decline import run_decline
from sessions_ready import run_ready
from sessions_roadmap import run_roadmap
from sessions_go import run_go
from sessions_advance import run_advance, run_plan
from sessions_spaces import run_space, run_survey


def _spaces_checks(project: Path, text: str) -> list[tuple[bool, str]]:
    """check's lines on the agreement's spaces and the order of its sections."""
    results: list[tuple[bool, str]] = []
    if _spaces_part(text):
        parsed = parse_spaces(_spaces_part(text))
        results.append((not parsed.lost, f'its spaces: {", ".join(space.name for space in parsed.spaces)}'
                        if not parsed.lost else 'its spaces section has lines a space command would drop: '
                        + '; '.join(parsed.lost) + ' (fix them by hand)'))
        if parsed.doubled:
            results.append((False, 'sessions in more than one space (the first wins): ' + ', '.join(parsed.doubled)))
        missing = [f'{folder} ({space.name})' for space in parsed.spaces for folder in space.folders
                   if not (project / folder).is_dir()]
        if missing:
            results.append((False, 'space folders that no longer exist: ' + ', '.join(missing)))
    project_at = _project_at(text)
    for heading in (SPACES_PART, COORDINATOR_PART) if project_at >= 0 else ():
        # Final review I2: appended after `## This project`, a section is that part's text, so nothing reads it.
        if _heading_at(text[project_at:], heading) >= 0:
            results.append((False, f"a {heading} heading sits inside {PROJECT_PART}, which makes it the project's "
                                   'own text: move it above that heading'))
    if not _in_order(text):
        results.append((False, 'its sections are out of order: the next setup --refresh or space write puts them '
                               'back'))
    return results


def _sandbox_checks(root: Path, env: Mapping[str, str], project: Path, set_up: bool) -> list[tuple[bool, str]]:
    """CIDE #9: inside Claude Code's Bash sandbox (SANDBOX_RUNTIME=1), which .claude folders it mounts read-only, the
    commands that then need the user's own terminal, whether the global CLAUDE.md holds Sinter's sandbox rules (#21:
    seen only from inside, installed from outside), and, in a set-up project, whether the sessions state can be
    written (a link out of .claude: setup --state-dir). Nothing outside a sandbox."""
    if env.get('SANDBOX_RUNTIME') != '1':
        return []
    writable = sessions_state_dir._writable
    folders = ', '.join(f'{folder.as_posix()} {"writable" if writable(folder) else "read-only"}'
                        for folder in (root, project / '.claude'))
    results = [(True, f'Bash sandboxed (SANDBOX_RUNTIME=1): {folders}; {len(TERMINAL_ONLY)} commands need the '
                      f'user\'s own terminal: {"; ".join(TERMINAL_ONLY)} (Sinter docs/linux-team-sandbox.md)')]
    rules = root / 'CLAUDE.md'
    try:
        has_rules = SANDBOX_RULE_HEADING in rules.read_text(encoding='utf-8').splitlines()
    except (OSError, UnicodeDecodeError):
        has_rules = False
    results.append((True, f'sandbox rules in {rules.as_posix()} (Sinter rules/sandbox.md)') if has_rules
                   else (False, NO_SANDBOX_RULE.format(path=rules.as_posix())))
    if set_up:
        state = project / FILES_DIR
        if writable(state if state.exists() or state.is_symlink() else state.parent):
            link = f' -> {os.readlink(state)}' if state.is_symlink() else ''
            results.append((True, f'sessions state writable: {state.as_posix()}{link}'))
        else:
            results.append((False, READ_ONLY.format(path=state.as_posix())))
    return results


def _retention_check(root: Path, path: Path, settings: dict | None, problem: str | None) -> tuple[bool, str]:
    """The check line for how long Claude Code keeps an unused conversation: the effective value, managed policy first
    (GitHub #42), and the risk and fix when it is the default or less."""
    found = effective_kept_days(root, settings or {})
    if settings is None and not found.managed:
        return False, f'could not read {path.as_posix()} ({problem})'
    days = found.days
    where = f' (managed: {found.source})' if found.managed else ''
    ignored = ''
    if found.managed and settings and 'cleanupPeriodDays' in settings:
        ignored = f"; the user's cleanupPeriodDays {settings['cleanupPeriodDays']} in settings.json does not apply"
    if days > CLAUDE_DEFAULT_CLEANUP_DAYS:
        return True, f'Claude Code keeps conversations {days} days{where}{ignored}'
    if not found.managed:
        return False, (f'Claude Code deletes a conversation left unused {days} days: keep them longer with the '
                       "user's OK (/sessions setup --refresh)")
    return False, (f'Claude Code deletes a conversation left unused {days} days{where}{ignored}: idle sessions lose '
                   f'their transcript after {days} days unused. The policy owner raises it, or keep each session in '
                   f'use: touch it within {days} days')


LOST_LINES_MAX = 3  # check: lost transcripts named one line each up to this many, else one summary line


def _transcripts_gone(root: Path, env: Mapping[str, str]) -> list[tuple[bool, str]]:
    """A failing line per closed session here whose transcript is gone (GitHub #43): its role survives in its file,
    its context does not. Over LOST_LINES_MAX of them: one summary line (a mass loss is not N near-identical lines)."""
    try:
        directory = build_directory(root, env, datetime.now(timezone.utc))
    except (RecordsUnavailable, store.StoreError):
        return []  # the records line above says why; the database's own trouble shows in every other command
    lost = [entry for entry in (*directory.dormant, *directory.old) if entry.transcript_gone]
    way_out = "or, closed by choice, sessions.py forget \"{}\" on the user's word"
    if len(lost) > LOST_LINES_MAX:
        names = ', '.join(entry.name or entry.short_id for entry in lost[:LOST_LINES_MAX])
        return [(False, f'{len(lost)} closed sessions lost their transcript: {names} '
                        f'(+{len(lost) - LOST_LINES_MAX} more; the listing names them); '
                        f'recover one in a new session: sessions.py recover-prompt "<name>"; '
                        + way_out.format('<name>'))]
    return [(False, f'closed session {entry.name or entry.short_id} ({entry.short_id}): its transcript is gone. '
                    f'Recover it in a new session: sessions.py recover-prompt "{entry.name or entry.short_id}"; '
                    + way_out.format(entry.name or entry.short_id))
            for entry in lost]


def run_check(root: Path, env: Mapping[str, str]) -> int:
    """`check`: does this work on this machine, for this session?"""
    results: list[tuple[bool, str]] = []
    results.append((True, f'platform {sys.platform}, Python {sys.version.split()[0]}'))
    stamp, stamp_from = this_machine_stamp(root, env)
    records = None
    try:
        records, _ = load_records(root, stamp)
        census = Counter('unreadable' if data is None else _record_kind(data, stamp)
                         for data in map(_record_data, sorted((root / 'sessions').glob('*.json'))))
        out_of_view = census['out of view']
        results.append((True, f'{sum(census.values())} session record(s): {census["listed"]} this machine\'s '
                              + (f'sessions, {out_of_view} this machine\'s from another PID namespace (the Bash '
                                 'sandbox), ' if out_of_view else 'sessions, ')
                              + f'{census["hidden"]} spare or background, {census["foreign"]} another '
                              f'machine\'s, {census["unreadable"]} unreadable (stamp {stamp}, {stamp_from})'))
    except RecordsForeign as error:
        results.append((False, f'{error.foreign} session record(s), none carrying this machine\'s stamp ({stamp})'))
    except RecordsUnavailable:
        results.append((False, f'no readable session records in {(root / "sessions").as_posix()}'))
    own = None
    if records is not None:
        own_pid = _int_or_none(env.get('CLAUDE_PID'))
        own = next((record for record in records if record.pid == own_pid), None)
        if own is None:
            results.append((False, 'this session\'s own record was not found (run check from inside a session)'))
        else:
            if own.out_of_view:  # CIDE #5: no process outside the sandbox can be checked from inside it
                results.append((True, f'this session (pid {own.pid}) runs outside this command\'s PID namespace '
                                      '(the Bash sandbox): its record is trusted, its process not checked'))
            else:
                state = record_state(own)
                timed = own.proc_start is not None
                results.append((state is State.RUNNING and timed,
                                f'this session (pid {own.pid}) is judged {state.value}'
                                + ('' if timed else ', with no start time to check it by')))
            transcript = find_transcript(root, own.session_id)
            title = read_title(transcript, own.session_id) if transcript else None
            results.append((transcript is not None,
                            'its transcript ' + ('was found' if transcript else 'was not found')
                            + (f', name "{title}"' if title else ', no name yet' if transcript else '')))
    folder = Path(own.cwd) if own is not None and own.cwd else Path(os.getcwd())
    project = project_root(folder)
    agreement = project / AGREEMENT
    if agreement.is_file():
        text = agreement.read_text(encoding='utf-8')
        changed = datetime.fromtimestamp(agreement.stat().st_mtime).strftime('%Y-%m-%d %H:%M')
        owner = _agreement_user(text)
        results.append((True, f'project {project.as_posix()} is set up: agreement {len(text.split())} words, '
                              f'last changed {changed}'))
        try:
            current = owner is not None and _without_style(_standard_part(text)) == render_agreement(
                _template(), owner, _script_path(root), '').strip()
            results.append((current, 'its standard part matches the installed agreement.md' if current else
                            'its standard part differs from the installed agreement.md: refresh it with the user\'s '
                            'OK (/sessions setup --refresh)'))
            section = _coordinator_part(text)
            if section:
                same = owner is not None and section == render_coordinator_part(owner, _script_path(root))
                results.append((same, 'its coordinator section matches the installed coordinator-rules.md' if same
                                else 'its coordinator section differs from the installed coordinator-rules.md: '
                                     'refresh it with the user\'s OK (/sessions setup --refresh)'))
        except Refusal as missing:  # a skill folder copied in part
            results.append((False, str(missing)))
        results += sessions_style.style_checks(project, text) + sessions_style.split_board_checks(project, text)
        results += _spaces_checks(project, text)
        path, settings, problem = read_settings(root)
        results.append(_retention_check(root, path, settings, problem))
        role = project_coordinator(project)
        if role is None:
            results.append((True, 'no coordinator: sessions.py ready says what the full setup lacks'))
        else:
            running = records is not None and holder_running(role, records)
            results.append((True, f'coordinator: {_holder_name(root, role, records or [])}, '
                                  + ('running' if running else 'not running')))
        if records is not None:
            results += _transcripts_gone(root, env)
    else:
        results += sessions_style.unset_checks(project)  # inside a workspace: the folder to open, not setup
    results += _sandbox_checks(root, env, project, agreement.is_file())
    for ok, line in results:
        print(('ok    ' if ok else 'FAIL  ') + line)
    failed = sum(1 for ok, _ in results if not ok)
    print('All checks passed.' if not failed else f'{failed} check(s) failed.')
    return 0 if not failed else 1


def _dispatch(args: argparse.Namespace, root: Path, env: Mapping[str, str], now: datetime) -> int:
    """One command, as the command line named it."""
    if args.command != 'busy' and (worker := sessions_pi_identity.worker_refusal(env)):  # j240 D4: Pi worker code
        raise Refusal(worker)
    markers = functools.cache(sessions_directory._markers_above)  # one ancestor walk for the Pi and AG gates
    pi = pi_context(env, markers)  # j353 D2: agy above, then Pi, then ANTIGRAVITY_, then Claude Code
    if not pi_allowed(args, pi):
        raise Refusal(pi.reason)
    if pi.kind == 'caller' and args.command == 'external':  # Pi spec D5: a bound row's list needs the mark too
        sessions_pi_caller.require_extension_listing(env, pi.session_id or '', now)
    if pi.kind == 'none' and not outside_allowed(args) and antigravity_caller(env, markers):  # j215 D3
        raise Refusal(OUTSIDE_VERBS)
    if args.command in (None, 'all'):
        directory = build_directory(root, env, now, everything=args.command == 'all')
        for path in directory.stale:
            with contextlib.suppress(OSError):
                path.unlink()
        print(format_directory(directory))
        return 0
    if args.command == 'setup':
        return run_setup(root, env, args.user, args.project_part, args.refresh, args.dry_run, args.coordinator,
                         args.state_dir, args.style, args.own_board)
    if args.command == 'register':
        return run_register(root, env, now, args.note, args.coordinator, role=args.role)
    if args.command == 'ready':
        return run_ready(root, env, args.json)
    if args.command == 'decline':
        return run_decline(root, env, now, args.role, args.undo)
    if args.command == 'backlog':
        return run_backlog(root, env, now, args.action, getattr(args, 'sender', None),
                           getattr(args, 'job', None), getattr(args, 'text_file', None),
                           getattr(args, 'number', None), project=getattr(args, 'project', None),
                           phase=getattr(args, 'phase', None), text=getattr(args, 'text', None),
                           note_file=getattr(args, 'note_file', None))
    if args.command == 'wait':
        return run_wait(root, env, now, args.on, args.job, args.then, args.done)
    if args.command == 'status':
        return run_status(root, env, now, args.doing, args.upcoming, args.stuck, args.on, args.job_done, job=args.job)
    if args.command == 'state':
        return run_state(root, env, args.session)
    if args.command == 'open':
        return run_open(root, env, now, args.name, args.brief_file, args.model, args.harness, args.dry_run)
    if args.command == 'launch':
        return run_launch(root, env, args.session)
    if args.command == 'reach':
        return run_reach(root, env, now, args.to, as_json=args.json)
    if args.command == 'merge' and args.suggest:
        return run_merge_suggest(root, env, now)
    if args.command == 'merge':
        return apply_merge(root, env, now, args, args.plan) if args.apply else run_merge(root, env, now, args)
    if args.command == 'here':
        return run_here(root, env, now, as_json=args.json)
    if args.command == 'asked':
        return run_asked(root, env, now, args.question, args.answered, args.dialog)
    if args.command == 'spoke':
        return run_spoke(root, env, now, typed=args.typed)
    if args.command == 'remote':
        return run_remote(root, env, now, args.action, check=args.check, agent=args.agent,
                          hook=sys.stdin.buffer.read().decode('utf-8-sig', 'replace') if args.hook else None,
                          buzz=args.buzz)
    if args.command == 'after-clear':
        return run_after_clear(root, env, sys.stdin.buffer.read().decode('utf-8-sig', 'replace'))
    if args.command == 'background':
        return run_background_hook(root, env, _hook_input(), now)
    if args.command == 'adopt':
        return run_adopt(root, env, now, args.session)
    if args.command == 'forget':
        return run_forget(root, env, now, args.session)
    if args.command == 'recover-prompt':
        return run_recover_prompt(root, env, now, args.session)
    if args.command == 'ask' and args.check_closed:
        if any(value is not None for value in (args.why, args.for_session, args.detail, args.answer, args.text, args.job)):
            raise Refusal('ask --check-closed takes no other option: it clears the asks for closed GitHub issues.')
        return sessions_gh_closed.run_check_closed(root, env, now)
    if args.command == 'ask':
        return run_ask(root, env, now, args.run, args.why, args.done, ran=args.ran, for_session=args.for_session,
                       also=args.also, detail=args.detail, at_pc=args.at_pc, answer=args.answer, text=args.text,
                       job=args.job, later=args.later)
    if args.command == 'board' and args.brief and (args.json or args.publish or args.loop):
        raise Refusal('--brief is the text page alone: it takes no --json, --publish or --loop.')
    if args.command == 'board' and (args.publish or args.loop):
        if not args.publish:
            raise Refusal('--loop goes with --publish.')
        return run_publish(root, env, now, loop=args.loop)
    if args.command == 'board':
        return run_board(root, env, now, as_json=getattr(args, 'json', False), brief=args.brief)
    if args.command == 'grants':
        return run_grants(root, env, now)
    if args.command == 'roadmap':
        return run_roadmap(root, env, now)
    if args.command == 'go':
        return run_go(root, env, now, args.task, args.entry, needs=args.needs and args.needs.removeprefix('gpu:'))
    if args.command == 'mode':
        return run_mode(root, env, now, args.action, args.share, args.start, args.rewrite)
    if args.command == 'decided':
        return run_decided(root, env, now, args.text, args.where, args.taste, args.job)
    if args.command == 'asked-most':
        return run_asked_most(root, env, now, args.days)
    if args.command == 'digest':
        return run_digest(root, env, now, args.since)
    if args.command == 'plan':
        return run_plan(root, env, now, args.action or 'list', session=getattr(args, 'session', None),
                        count=getattr(args, 'count', None), tasks=getattr(args, 'tasks', None),
                        item=getattr(args, 'item', None), before=getattr(args, 'before', None))
    if args.command == 'advance':
        return run_advance(root, env, now, as_json=args.json)
    if args.command == 'grant':
        return run_grant(root, env, now, args.session, args.count, args.tasks)
    if args.command == 'park':
        return run_park(root, env, now, args.session, args.reason, args.until, args.off)
    if args.command == 'restore':
        return run_restore(root, env, now, args.dry_run, args.task, at_logon=args.at_logon)
    if args.command == 'day' and args.action == 'roll':
        return run_day_roll(root, env, now, as_json=args.json)
    if args.command == 'day':
        return run_day(root, env, now, args.action, getattr(args, 'at_once', None), getattr(args, 'total', None),
                       getattr(args, 'unlimited', False), getattr(args, 'auto', None),
                       getattr(args, 'until', None), getattr(args, 'reason', None),
                       pace={'on': True, 'off': False}.get(getattr(args, 'pace', None) or ''))
    if args.command == 'budget':
        return run_budget(root, env, now, args.percent, args.resets_at, args.at)
    if args.command == 'usage' and args.fable:
        return run_usage_fable(root, env, now)
    if args.command == 'permission':
        denial = permission_denial(_hook_input())
        if denial:
            print(denial)
        return 0
    if args.command == 'key':
        return run_key(root, env, now, args.session, args.action)
    if args.command == 'fable':
        return run_fable(root, env, now, args.unattended, args.json, args.refresh,
                         hook=_hook_input() if args.hook else None)
    if args.command == 'usage':
        return run_usage(root, env, now, args.seven_day, args.seven_day_resets, args.five_hour, args.five_hour_resets)
    if args.command == 'agents':
        return run_agents(root, env, now, args.running)
    if args.command == 'requests':
        return run_requests(root, env, now)
    if args.command == 'account':
        return run_account(root, env, now, args.words, args.plan, args.size, args.name, args.into)
    if args.command == 'external':
        return run_external(root, env, now, args.action, args.name, force=args.force)
    if args.command == 'send':
        return run_send(root, env, now, args.external, args.to, args.text, args.text_file)
    if args.command == 'inbox':
        return run_inbox(root, env, now, args.external, args.peek)
    if args.command == 'ag':
        return sessions_ag.run_ag(root, env, now, args)
    if args.command == 'bridge':
        return sessions_bridge.run_bridge(Path.cwd(), args.apply)
    if args.command == 'pi':
        return sessions_pi.run_pi(root, env, now, args)
    if args.command == 'gpu':
        return sessions_gpu.run_gpu(root, env, now, args)
    if args.command == 'queue':
        return run_queue(root, env, now, args.session, args.job, args.text_file, args.drop, project=args.project,
                         phase=args.phase, text=args.text)
    if args.command == 'job':
        return run_job(root, env, now, args.words, args.stage, args.title, args.merge, args.event_file, args.project,
                       args.phase, args.after, agent_seen=args.agent_seen, why=args.why)
    if args.command == 'triage':
        return run_triage(root, env, now, args.words)
    if args.command == 'close-ask':
        return run_close_ask(root, env, now, args.session)
    if args.command == 'seen':
        return run_seen(root, env, now, args.session)
    if args.command == 'batch':
        return run_batch_command(Path.cwd(), Path(args.plan), args.lane_paths, args.task, args.range, args.repo)
    if args.command == 'land':
        return run_land(Path.cwd(), args, env, now)
    if args.command == 'project':
        return run_project(root, env, now, args.words, args.name, args.due, args.why, args.start, args.lead,
                           args.anyway, docs=args.docs, note=args.note, as_json=args.json, rank=args.rank)
    if args.command == 'projects':
        return run_projects(root, env, now, args.everything, as_json=args.json)
    if args.command == 'jobs':
        if args.stale:
            if args.everyone or args.closed or args.since is not None:
                raise Refusal('--stale goes alone: it lists every running session of the project.')
            return run_stale_jobs(root, env, now)
        return run_jobs(root, env, now, args.everyone, args.closed, args.since)
    if args.command == 'gates':
        return run_gates(root, env, now, args.patterns, args.clear)
    if args.command == 'space':
        action = getattr(args, 'space_action', None)
        return run_space(root, env, now, action, args.session if action == 'move' else getattr(args, 'name', None),
                         purpose=getattr(args, 'purpose', None), rename=getattr(args, 'rename', None),
                         sessions=getattr(args, 'members', None), folders=getattr(args, 'folders', None),
                         to=getattr(args, 'target', None), dry_run=getattr(args, 'dry_run', False))
    if args.command == 'survey':
        return run_survey(root, env, args.days)
    if args.command == 'tidy':
        return run_tidy(root, now, args.subagent_days, args.conversation_days, args.dry_run)
    if args.command == 'migrate':
        return run_migrate(root, env, now, args.dry_run)
    if args.command == 'backup':
        return run_backup(root, env, now)
    if args.command == 'busy':
        return run_busy(env, args.json)
    if args.command == 'routes':
        return run_routes(env, Path.home(), now, args.fresh, args.json)
    if args.command == 'closed':
        return run_closed(root, env, now)
    if args.command == 'strays':
        return run_strays(args.json, args.stop)
    if args.command == 'raise':
        return run_raise(root, now, args.title, args.text_file)
    if args.command == 'raised':
        if args.post:  # a public GitHub write: the user's terminal only (F1)
            _terminal_only(env)
            return post_raised(root, Path(args.post))
        if args.refresh:
            refresh_raised(root, now)  # detached, nothing reads its output: the cache holds why it failed
            return 0
        return run_raised(root, now)
    if args.command == 'worktrees':
        return run_worktrees(Path.cwd(), now, args.clean, args.brief, args.into, args.names)
    if args.command == 'rename-project':
        return run_rename_project(root, env, now, args.old, args.new, args.apply, args.history)
    if args.command == 'rename-names':
        return run_rename_names(project_root(Path.cwd()), args.projects_folder, args.from_prefix, args.to_prefix,
                                args.apply, args.json, only=args.project)
    if args.command == 'updates':
        return run_updates(root, now)
    if args.command == 'tokens':
        code = run_tokens(root, env, now, args)
        if args.weekly_checks:  # the detached scan only: a failure there is the next day's retry
            run_updates(root, now, weekly=True)
        return code
    if args.command == 'export':
        return sessions_export.run_export(root, env, now, args.json, args.project, args.since, args.with_text)
    if args.command == 'snapshot':
        return sessions_export.run_snapshot(root, env, now, args.folder, args.where)
    return run_check(root, env)


def _hook_input() -> str:
    """A hook's JSON on stdin; '' when there is none to read (the hook then says nothing)."""
    try:
        return sys.stdin.buffer.read().decode('utf-8-sig', 'replace')
    except (AttributeError, OSError, ValueError):
        return ''


def build_parser() -> argparse.ArgumentParser:
    """sessions.py's commands and flags; `main` parses with it, tests check skill text against it."""
    parser = argparse.ArgumentParser(
        prog='sessions.py',
        description='The Claude sessions on this project, by name, with the address to message each at today.')
    commands = parser.add_subparsers(dest='command')
    commands.add_parser('all', help="every project's sessions on this machine")
    commands.add_parser('closed', help='conversations closed in this folder, title only (adopting a project)')
    setup = commands.add_parser('setup', help='set this project up, refresh its agreement, or add or remove its '
                                              'coordinator section')
    setup.add_argument('--user', help="the user's name, as the sessions should call them")
    setup.add_argument('--project-part', help='a file holding the "## This project" lines')
    change = setup.add_mutually_exclusive_group()
    change.add_argument('--refresh', action='store_true', help='rewrite the agreement from the installed templates')
    change.add_argument('--coordinator', dest='coordinator', action='store_const', const='add',
                        help="add the agreement's coordinator section")
    change.add_argument('--no-coordinator', dest='coordinator', action='store_const', const='remove',
                        help="remove the agreement's coordinator section")
    setup.add_argument('--dry-run', action='store_true', help='print the agreement and write nothing')
    setup.add_argument('--style', choices=sorted(STYLE_FLAGS),
                       help='workspace: one board for every repository under this folder; per-project: one board '
                            'per project. A first setup without it is per project, whatever the folder holds; '
                            'with --refresh it adds or removes the agreement\'s Style line')
    setup.add_argument('--own-board', action='store_true', help='set up a repository under a board as its own board')
    setup.add_argument('--state-dir', metavar='PATH',
                       help="move this project's sessions state to PATH (inside the project, outside .claude) and "
                            'link .claude/session-roles there, for a Bash sandbox that mounts .claude read-only; run '
                            "it from your own terminal with this project's sessions closed")
    register = commands.add_parser('register', help="set this session's note")
    register.add_argument('--note', required=True, help='a line or two on what this session handles')
    register.add_argument('--coordinator', action='store_true',
                          help="take this project's coordinator role (when the user asks)")
    register.add_argument('--role', choices=CORE_ROLES,
                          help='its core role, kept until another --role; coordinator also takes the role')
    ready = commands.add_parser('ready', help='is the full setup in place: coordinator, core roles, board page; '
                                              'exit 1 with the fixes when not')
    ready.add_argument('--json', action='store_true', help='coordinator, page, roles, fixes as JSON')
    decline = commands.add_parser('decline', help="record that the person declined a session role, on the agreement's "
                                                  '"Declined roles:" line; ready counts it')
    decline.add_argument('role', help='a core role (' + ', '.join(CORE_ROLES) + ") or a role the agreement names")
    decline.add_argument('--undo', action='store_true', help='take the decline back')
    backlog = commands.add_parser('backlog', help="this session's open requests")
    actions = backlog.add_subparsers(dest='action')
    add = actions.add_parser('add', help='record a request')
    add.add_argument('--from', dest='sender', required=True, help='the session it came from: name, or id start')
    add.add_argument('--job', required=True,
                     help='the job, in one line; or j<id>: a part of the sender\'s job j<id>, recorded as your own '
                          'job (theirs stays theirs)')
    message = add.add_mutually_exclusive_group(required=True)
    message.add_argument('--text', help='the whole message, as an argument; or --text-file')
    message.add_argument('--text-file', help='a scratch file holding the whole message (temp folder or '
                         '.claude/session-roles: deleted after reading; any other file is kept)')
    add.add_argument('--project', help="the handover's project (p<id>), from its Project: line")
    add.add_argument('--phase', help='its phase in that project: analysis, design, build, rollout')
    done = actions.add_parser('done', help='remove a finished request, after handing it back')
    done.add_argument('number', help='the finished job, by its handle (j7)')
    done.add_argument('--note-file', help='what you did, for a job from a Pi session (needed then): it reaches its '
                      'outbox')
    wait = commands.add_parser('wait', help='record that this session waits on another, or no longer does')
    which = wait.add_mutually_exclusive_group(required=True)
    which.add_argument('--on', help='the session waited on: name, or id start')
    which.add_argument('--done', action='store_true', help='the answer came')
    wait.add_argument('--job', help='the job you asked for, in one line')
    wait.add_argument('--then', help='what you will do with the answer, in one line')
    status = commands.add_parser('status', help="what this session is doing, for the coordinator's board")
    status.add_argument('--doing', help='what you are doing now, one line')
    status.add_argument('--next', dest='upcoming', action='append',
                        help='a next task, one line, in order (at most five); end one that lands something with '
                             '[delivers]')
    status.add_argument('--stuck', help='what you are stuck on, one line; an empty value when nothing')
    status.add_argument('--on', help='with --stuck, who can unstick it: user, blocked, or the session you wait on')
    status.add_argument('--job', metavar='J<ID>', help='with --stuck: the job it holds; in autonomous mode only that '
                        "job's plan items wait")
    status.add_argument('--job-done', nargs='?', const=True, default=False, metavar='J<ID>',
                        help='close your current job (at its end), or the one named')
    board = commands.add_parser('board', help="what every session here is doing, on one page, for the coordinator")
    outputs = board.add_mutually_exclusive_group()
    outputs.add_argument('--json', action='store_true', help='the same as data, for the coordinator mod')
    outputs.add_argument('--publish', action='store_true',
                         help="write the board page and its data, as the coordinator mod does, where it cannot load. "
                              'Board = <project>/.claude/session-roles/dashboard/index.html (workspace style: the '
                              "folder's), written by the coordinator; VS Code shows it in Sinter's side bar, elsewhere "
                              'open it in a browser; never build another.')
    board.add_argument('--brief', action='store_true',
                       help='the text page without its Jobs block; stuck work and projects at risk as counts')
    board.add_argument('--loop', action='store_true', help='with --publish: again every two minutes until stopped')
    commands.add_parser('roadmap', help="write the project's roadmap page, a static file; prints its path")
    day = commands.add_parser('day', help="the coordinator's working day: open it, change it, or close it")
    steps = day.add_subparsers(dest='action', required=True)
    opening = steps.add_parser('open', help='a new day: grants cleared, counts from zero')
    opening.add_argument('--at-once', type=int, help=f'the most sessions working at once (default {DEFAULT_AT_ONCE})')
    setting = steps.add_parser('set', help="change the open day's numbers or mode")
    setting.add_argument('--at-once', type=int, help='the most sessions working at once')
    for subcommand in (opening, setting):  # j364: open takes one of the two, set either or neither
        subcommand.add_argument('--pace', choices=('on', 'off'),
                                help="the places at once follow the week's even pace (open: kept from the last day)")
        totals = subcommand.add_mutually_exclusive_group()
        totals.add_argument('--total', type=int, help='the most tasks the day may start')
        totals.add_argument('--unlimited', '--no-total', dest='unlimited', action='store_true',
                            help='no total: the day may start any number of tasks')
    opening.add_argument('--auto', action='store_true', help='auto day; --total optional (none = unlimited)')
    modes = setting.add_mutually_exclusive_group()
    modes.add_argument('--auto', dest='auto', action='store_const', const=True, help='auto day')
    modes.add_argument('--normal', dest='auto', action='store_const', const=False, help='normal day')
    pausing = steps.add_parser('pause', help='go and grant start nothing new until a time; grants kept')
    pausing.add_argument('--until', required=True, help='tomorrow (the next local midnight), or a UTC stamp')
    pausing.add_argument('--reason', required=True, help='why, one line')
    steps.add_parser('resume', help='lift a pause')
    steps.add_parser('close', help='no more go; grants cleared')
    rolling = steps.add_parser('roll', help="the coordinator mod's tick, autonomous project: at the start hour, "
                                           "today's day opens from the last one")
    rolling.add_argument('--json', action='store_true', help='one JSON line: rolled, day, dropped')
    reading = commands.add_parser('budget', help="the coordinator mod reports a seven-day usage reading: today's "
                                                 'share, once spent, is a warning (the day runs on)')
    reading.add_argument('--percent', type=float, required=True, help='how much of the seven-day window is used')
    reading.add_argument('--resets-at', help='when that window resets (ISO 8601)')
    reading.add_argument('--at', required=True, help='when the reading was taken (ISO 8601)')
    saving = commands.add_parser('usage', help="a session's mod saves its rate-limit reading (the coordinator's "
                                               'budget reads the newest, from the board)')
    saving.add_argument('--seven-day', type=float, help='percent of the seven-day window used')
    saving.add_argument('--seven-day-resets', help='when that window resets (ISO 8601)')
    saving.add_argument('--five-hour', type=float, help='percent of the five-hour window used')
    saving.add_argument('--five-hour-resets', help='when that window resets (ISO 8601)')
    saving.add_argument('--fable', action='store_true', help='read the Fable weekly window from a headless claude (no '
                                                             'model call) and record it on its account')
    guarding = commands.add_parser('fable', help='Fable or opus for a Fable request now: the Fable week against '
                                                 'SINTER_FABLE_SHARE (j116); exit 0 on any verdict')
    guarding.add_argument('--unattended', action='store_true',
                          help='no person to answer the credit prompt: an unknown reading reads opus')
    guarding.add_argument('--json', action='store_true', help='one JSON object: verdict, state, percentUsed, share, '
                                                              'shareSource, readAt, resetsAt, unattended, reason')
    guarding.add_argument('--refresh', action='store_true',
                          help='a stale reading starts `usage --fable` detached, at most once in 5 minutes')
    guarding.add_argument('--hook', action='store_true',
                          help="Claude Code's PreModelSwitch hook: denies a switch to Fable past the share")
    asking = commands.add_parser('permission', help='the PermissionRequest hook: in an autonomous project, refuse a step '
                                                    'that would wait on a permission prompt')
    asking.add_argument('--hook', action='store_true', required=True,
                        help="Claude Code's PermissionRequest hook (stdin: its JSON): prints the deny decision or nothing")
    keying = commands.add_parser('key', help='the key sessions of an autonomous project and why (j108); on|off '
                                             'flags one: your terminal, or the coordinator, or a lead for the '
                                             'coordinator')
    keying.add_argument('session', nargs='?', help='the session: its name, or the start of its id')
    keying.add_argument('action', nargs='?', choices=('on', 'off'), help='on adds it to the key sessions, off '
                                                                         'removes it')
    counting = commands.add_parser('agents', help="a session's mod saves how many of its agents run now (the board "
                                                  'draws one box per agent under its bar)')
    counting.add_argument('--running', type=int, required=True, help='agents running in this session now')
    commands.add_parser('requests', help="the coordinator mod applies the side bar's requests (the day's limit and "
                                         "total, the budget's week)")
    tracking = commands.add_parser('account', help="the Claude accounts the board knows by their weekly reset: "
                                                   "list them, or ask the coordinator mod to track one, change it, "
                                                   "or answer a prompt (it applies the request within a minute)")
    tracking.add_argument('words', nargs='*', help='nothing or list; or track | set | moved | not-now | never | '
                                                    'reset | retire, then the account: its key (thu-1000), name '
                                                    'or anchor number')
    tracking.add_argument('--plan', help='pro, max, ultra, teams-standard or teams-premium (old max5x, max20x read '
                          'as max, ultra)')
    tracking.add_argument('--size', type=float, help="the account's weekly allowance, relative (default: its plan's)")
    tracking.add_argument('--name', help='what to call it')
    tracking.add_argument('--into', help='moved: the tracked account whose weekly reset moved to this one')
    grant = commands.add_parser('grant', help='the coordinator clears a session for its next tasks')
    grant.add_argument('session', help='the session: its name, or the start of its id')
    grant.add_argument('--count', type=int, required=True,
                       help=f'how many of its next tasks, 0 to {GRANT_MAX}; 0 takes its grant back: it then '
                            'holds a place only while busy or while the user talks to it')
    grant.add_argument('--tasks', help='those tasks, in order, one line')
    commands.add_parser('grants', help='the standing grants, the parks and the recent take-backs')
    parking = commands.add_parser('park', help='park a session: never ready, nudged, placed or granted until lifted; '
                                               'bare: the parks')
    parking.add_argument('session', nargs='?', help="the session: its name, or the start of its id; none: this one "
                                                    "(another: the coordinator's)")
    parking.add_argument('--reason', help='why, one line')
    parking.add_argument('--until', help='tomorrow (the next local midnight), or a UTC stamp; none: until lifted')
    parking.add_argument('--off', action='store_true', help='lift the park (a self-park: that session or the coordinator; '
                             'a coordinator park: only the coordinator)')
    planning = commands.add_parser('plan', help="the coordinator's approved items for the day, in order")
    plan_steps = planning.add_subparsers(dest='action')
    adding_item = plan_steps.add_parser('add', help='an item at the end: a session, its count and its jobs')
    adding_item.add_argument('session', help='the session: its name, or the start of its id')
    adding_item.add_argument('--count', type=int, required=True, help=f'its tasks, 1 to {GRANT_MAX}')
    adding_item.add_argument('--tasks', required=True, help='its jobs by handle, in order: "j7, j9"')
    adding_item.add_argument('--before', help='an item it goes ahead of (p3), not at the end')
    dropping_item = plan_steps.add_parser('drop', help='an item, removed; a granted one takes its grant back')
    dropping_item.add_argument('item', help='its id: p3')
    advancing = commands.add_parser('advance', help='the coordinator, after a Done: finished grants back, the next '
                                                    'pending items granted; what to send and what needs you')
    advancing.add_argument('--json', action='store_true', help='the same as data, for the coordinator mod')
    go = commands.add_parser('go', help=f'may this session start this task now? exit 0 and "Go" when it may, '
                                        f'{STOP} when it may not')
    work = go.add_mutually_exclusive_group(required=True)
    work.add_argument('--task', help='the task, one line, as your status line names it')
    work.add_argument('--entry', help='one of your jobs by its handle, j7 (sessions.py jobs)')
    go.add_argument('--needs', choices=('gpu:engine', 'gpu:local'),
                    help="the task's GPU need (a job's own: gpu need); stops while the other kind holds it")
    moding = commands.add_parser('mode', help="show the project mode; switching it is the user's own terminal only "
                                              '(a session: sessions.py ask --run "<command>")')
    moding.add_argument('action', nargs='?', choices=('autonomous', 'attended'), help='switch to it (terminal only)')
    moding.add_argument('--share', type=int, metavar='PERCENT',
                        help="with autonomous: this project's share of the account's week, 1 to 100")
    moding.add_argument('--start', metavar='HH:MM', help='with autonomous: when the day starts (default 08:00)')
    moding.add_argument('--rewrite', action='store_true', help='with autonomous: replace an edited CLAUDE.md section')
    deciding = commands.add_parser('decided', help='log a decision you took for the user, before acting on it; '
                                                  "with no text: the last 7 days' decisions")
    deciding.add_argument('text', nargs='?', help='what was decided, one line')
    deciding.add_argument('--where', metavar='FILE|COMMIT', help='the file or commit that holds it')
    deciding.add_argument('--taste', action='store_true', help='a taste call the user would want to see')
    deciding.add_argument('--job', metavar='J<ID>', help='the open job it was taken in')
    restoring = commands.add_parser('restore', help="the user's terminal or logon task only: after a restart, reopen "
                                                   "an autonomous project's sessions from the coordinator's live list, "
                                                   'coordinator last (attended: the list only)')
    restoring.add_argument('--dry-run', action='store_true', help='print each command, open nothing')
    restoring.add_argument('--task', choices=('on', 'off'),
                           help='print the Windows logon task that runs restore (on) or its delete (off); runs neither')
    restoring.add_argument('--at-logon', action='store_true',
                           help="the logon task's own run: open VS Code on the project, wait for its "
                                'extension, then restore')
    digesting = commands.add_parser('digest', help='what was done and decided for the user and what waits on them; '
                                                   'printed and saved under .claude/session-roles/digest')
    digesting.add_argument('--since', metavar='DATE|last',
                           help='a local date (2026-11-03), or last: since the newest digest (the default)')
    asking_most = commands.add_parser('asked-most', help='the questions put to the user most in the last days, from '
                                                         'the ask log; reads only')
    asking_most.add_argument('--days', type=int, default=ASKED_MOST_DAYS, metavar='N',
                             help=f'how many days back (default {ASKED_MOST_DAYS})')
    queue = commands.add_parser('queue', help='record work for a session without a message, so nothing wakes it: any '
                                              'session files it with --job; listing and --drop are the coordinator\'s')
    queue.add_argument('session', help='the session: its name, or the start of its id; running or closed')
    queue.add_argument('--job', help='the work, in one line; without --job or --drop, the coordinator lists what '
                                     'the session holds')
    rest = queue.add_mutually_exclusive_group()
    rest.add_argument('--text', help='the rest (the handover text), as an argument; or --text-file')
    rest.add_argument('--text-file', help='a scratch file holding the rest (the handover text), or - for '
                                          'standard input; deleted after reading (any file outside the temp '
                                          'folder and .claude/session-roles is kept)')
    queue.add_argument('--drop', help="the coordinator withdraws a queued job, by its handle (j7)")
    queue.add_argument('--project', help='with --job: link the queued job to a project (p<id>)')
    queue.add_argument('--phase', help='its phase in that project: analysis, design, build, rollout')
    outside = commands.add_parser('external', help='the outside harnesses (harness:role) that may file work here; '
                                                   "add and remove: the coordinator's, on the user's word")
    outside.add_argument('action', nargs='?', choices=('add', 'remove', 'show', 'clear', 'drop', 'release'),
                         help="alone: list the names; show, clear, drop: an outside job, the coordinator's; release: "
                              "an Antigravity chat's name freed, its jobs to the coordinator")
    outside.add_argument('name', nargs='?', help='harness:role, lowercase letters, digits and hyphens; or j<id>')
    outside.add_argument('--force', action='store_true', help='release: move a started job too')
    sending = commands.add_parser('send', help='from a harness outside Claude Code: file work for a session here; '
                                              "it waits for the coordinator's clear. From a session: --to "
                                              'external:NAME replies to an outside agent')
    sending.add_argument('--external', metavar='NAME', help='the sending harness, a name `external` lists')
    sending.add_argument('--to', required=True, help='the session: its name, or the start of its id; running '
                                                     'or parked; from a session: external:NAME')
    sent = sending.add_mutually_exclusive_group()
    sent.add_argument('--text', help='the work, as an argument; its first line is its title')
    sent.add_argument('--text-file', help='a file holding the work, or - for standard input')
    reading = commands.add_parser('inbox', help='from a harness outside Claude Code: read the replies sessions sent '
                                               'it, oldest first')
    reading.add_argument('--external', metavar='NAME', required=True, help='the reading harness, a name `external` '
                                                                         'lists')
    reading.add_argument('--peek', action='store_true', help='leave them unread')
    sessions_ag.add_ag_parser(commands)
    sessions_bridge.add_bridge_parser(commands)
    sessions_pi.add_pi_parser(commands)
    sessions_gpu.add_gpu_parser(commands)
    working = commands.add_parser('job', help="this session's current job, or one by handle; correct its stage, "
                                              'close, start, switch or merge jobs')
    working.add_argument('words', nargs='*', help='[j<id>] [done | drop | current], or new "<title>"')
    working.add_argument('--stage', help='set the stage, any direction: intake, spec, plan, build, review, gates')
    working.add_argument('--title', help='rename it, one line')
    working.add_argument('--merge', help='close it as merged into this job (j<id>), which becomes current')
    working.add_argument('--why', help='with drop: the reason, one line, kept in its history')
    working.add_argument('--event-file', help="the coordinator mod's report of a call; deleted after reading")
    working.add_argument('--agent-seen', help="the coordinator mod's report of an agent: <model> [effort]; the "
                                              'current job keeps the strongest')
    working.add_argument('--project', help='link it to a project (p<id>), or none')
    working.add_argument('--phase', help='its phase in the project: analysis, design, build, rollout, or none')
    working.add_argument('--after', action='append',
                         help='it comes after this job (j<id>; repeat, or a comma list); the list replaces the old '
                              'one; none clears it')
    triaging = commands.add_parser('triage', help='done: end of a triage turn, stamps today so the board stops asking')
    triaging.add_argument('words', nargs='*', help='done')
    closing = commands.add_parser('close-ask', help="ask the board extension to close a session's tab the board marks "
                                                    "auto close (reopened by the coordinator, idle, not used lately)")
    closing.add_argument('session', help='the session: its name, or the start of its id')
    seeing = commands.add_parser('seen', help="mark a session seen now: the board stops saying `finished, not seen`")
    seeing.add_argument('session', help='the session: its name or the start of its id; all = every running '
                                         'session (one named all: give its id)')
    batching = commands.add_parser('batch', help=f"prove a plan's `Batch:` mark (2-{sessions_lanes.BATCH_MOST} tasks "
                                                 'at once, disjoint Files), print the run-and-land steps; read-only')
    batching.add_argument('plan', help='the plan file (markdown)')
    batching.add_argument('--lane-paths', action='store_true',
                          help="list a lane's changed paths, refuse any outside the task's Files: "
                               '<plan> <task id> <base>..<head>')
    batching.add_argument('task', nargs='?', help='with --lane-paths: the task id')
    batching.add_argument('range', nargs='?', help='with --lane-paths: <base>..<head>')
    batching.add_argument('--repo', help='with --lane-paths: the repo (default: the current one)')
    sessions_land.add_land_parser(commands)
    projecting = commands.add_parser('project', help='a delivery date and its tasks: new "<name>", or p<id> to show, '
                                                     'change, close or reopen it')
    projecting.add_argument('words', nargs='*', help='new "<name>" | p<id> [done | drop | reopen]')
    projecting.add_argument('--name', help='rename it, 1-80 characters on one line')
    projecting.add_argument('--due', help='its delivery date, YYYY-MM-DD, or none; needs --why')
    projecting.add_argument('--why', help='why that date (an audit, a delivery), one line')
    projecting.add_argument('--start', help='its start date, YYYY-MM-DD (default today)')
    projecting.add_argument('--lead', help='the session that leads it: its name, or the start of its id (the '
                                           'coordinator must name one)')
    projecting.add_argument('--anyway', action='store_true', help='with done: close it with tasks still open')
    projecting.add_argument('--docs', help='its documents folder, absolute or relative to the workspace root, or none')
    projecting.add_argument('--note', help='one line for its history: a decision, a close')
    projecting.add_argument('--rank', help='its place on the roadmap, a whole number, or none; alone, any session')
    projecting.add_argument('--json', action='store_true', help='with p<id> alone: its facts as data (reports, '
                                                                'tracker pushes); read-only')
    listing_projects = commands.add_parser('projects', help='open projects, one line each; --all adds closed ones')
    listing_projects.add_argument('--all', dest='everything', action='store_true', help='closed ones too')
    listing_projects.add_argument('--json', action='store_true', help="the board's project objects, as data")
    listing_jobs = commands.add_parser('jobs', help='open jobs: yours, or every session\'s with --all; --closed for '
                                                    'finished ones')
    listing_jobs.add_argument('--all', dest='everyone', action='store_true', help="every session's")
    listing_jobs.add_argument('--closed', action='store_true', help='the last 50 closed, newest first')
    listing_jobs.add_argument('--since', help='with --closed: closed on or after this local date (2026-10-15)')
    listing_jobs.add_argument('--stale', action='store_true', help='open jobs that look finished: their '
                              'session idle, its last (jN) commit after review or gates, or its doing line empty')
    gating = commands.add_parser('gates', help="this project's gate patterns: a command matching one moves its "
                                               "session's job to gates")
    gating.add_argument('--set', dest='patterns', action='append',
                        help="a Python regular expression, tested against a command's words; repeat for more; "
                             'replaces the list')
    gating.add_argument('--clear', action='store_true', help='no gate patterns')
    asking = commands.add_parser('ask', help="what the user must run or answer, in the board's Needs you until "
                                             'marked done: a command the side bar types unrun into your terminal, '
                                             'or a question or decision')
    which = asking.add_mutually_exclusive_group()
    which.add_argument('--run', help=f'the command, 1-{RUN_MAX} printable ASCII characters on one line')
    which.add_argument('--done', help='the user ran or answered it: its id (a3, or 3), or all')
    which.add_argument('--ran', help='the user ran this command: every ask for it in the project clears')
    which.add_argument('--check-closed', action='store_true', help='clear the asks `gh issue close N` whose GitHub '
                       'issue is closed (the board does it on its own; this is the one-off)')
    asking.add_argument('--why', help='one line: why the user must run it; alone, the question or decision')
    asking.add_argument('--for', dest='for_session', metavar='SESSION', help="the coordinator: a question that is "
                        "this session's, on its card (--why); its asks (alone); one answered (--done)")
    asking.add_argument('--also', action='store_true', help="with --for: a second question on the session's card")
    asking.add_argument('--detail', help="with --why: the question's options in full, one per line, for the "
                                         'phone list (remote mode)')
    asking.add_argument('--at-pc', nargs='?', const='', metavar='ID', help='with --why: it needs the PC (an image, a '
                        'mockup, a hands-on test), never the phone list; with --for and an ask id: the coordinator marks it')
    asking.add_argument('--answer', metavar='ID', help="alone: the answer to your ask the coordinator relayed, read "
                        "once (the ask is then done); with --for and --text: the coordinator records the user's words")
    asking.add_argument('--job', metavar='J<ID>', help='with --why or --run: the job it holds; in autonomous mode '
                        "only that job's plan items wait")
    asking.add_argument('--text', help="with --for and --answer: the user's answer, word for word")
    asking.add_argument('--later', action='store_true', help='with --why or --run: when you can; the work carries on '
                        'without the answer, so the phone is never buzzed for it (default: it blocks)')
    here = commands.add_parser('here', help="this session's own line (job, clearance, next; the coordinator's day): "
                                            "the coordinator mod's status line above the chat box; writes nothing")
    here.add_argument('--json', action='store_true', help="with this session's part of the board, for the mod's "
                                                           'pane beside the chat')
    asked = commands.add_parser('asked', help="the coordinator mod: a turn's closing question to the user becomes "
                                              'the stuck line (--on user) unless one is set; never run it yourself')
    asked.add_argument('question', help='the question, as the turn put it')
    asked.add_argument('--answered', action='store_true', help='the user wrote again: clear it if still the stuck line')
    asked.add_argument('--dialog', action='store_true', help="a question tool's dialog is open: marked, only the PC "
                       'answers it')
    speaking = commands.add_parser('spoke', help='the coordinator mod: the user just prompted this session, which '
                                                 'then holds a place at once for ten minutes; never run it yourself')
    speaking.add_argument('--typed', action='store_true', help='the user typed the prompt (not an automatic one): '
                          'remote goes off unless this is the coordinator')
    remoting = commands.add_parser('remote', help="while the user is away with Remote Control on the coordinator: "
                                                  'questions go to the board, never a dialog (remote.md)')
    remoting.add_argument('action', nargs='?', choices=('on', 'off'), help='the coordinator switches remote mode')
    how = remoting.add_mutually_exclusive_group()
    how.add_argument('--check', action='store_true', help='before a question dialog: exit 0 and what to do instead '
                     'while remote is in force, else exit 1')
    how.add_argument('--hook', action='store_true', help="Claude Code's PreToolUse hook on AskUserQuestion (hook "
                     'input on stdin): denies the dialog while remote is in force; never run it yourself')
    how.add_argument('--buzz', action='store_true', help='the coordinator mod: push new asks to the phone')
    remoting.add_argument('--agent', action='store_true', help="with --check: an agent's text (report to the caller)")
    commands.add_parser('after-clear', help="Claude Code's SessionEnd hook on /clear (hook input on stdin): the "
                                            'conversation after it keeps the session file; never run it yourself')
    commands.add_parser('background', help="Claude Code's Stop hook (hook input on stdin): saves the background tasks "
                        'the turn left running (j291); never run it yourself').add_argument(
        '--hook', action='store_true', required=True, help='read the hook input from stdin')
    checking = commands.add_parser('state', help='is a session running? running, not running (exit 0) or unknown; '
                                                 'writes nothing (the side bar asks before it reopens one)')
    checking.add_argument('session', help='its id, or eight or more characters of it')
    open_command = commands.add_parser('open', help='open a new Claude Code session, named and briefed, listed under '
                                                    'this one: a VS Code terminal tab, else a console window '
                                                    '(Windows), else manual steps (j404)')
    open_command.add_argument('--name', required=True, help='its name, as the listing shows it: one or two words')
    open_command.add_argument('--brief-file', required=True, help='its brief: copied; its first prompt reads the copy')
    open_command.add_argument('--model', default=DEFAULT_MODEL, help='opus (default), sonnet, haiku, opusplan or a '
                                                                     'claude-opus|sonnet|haiku id; never Fable')
    open_command.add_argument('--harness', choices=HARNESSES, default=HARNESSES[0], help='claude, the only one')
    open_command.add_argument('--dry-run', action='store_true', help='print route, argv and row; write and start nothing')
    launch_command = commands.add_parser('launch', help="an opened session's terminal runs this: starts or resumes "
                                                        'it; never run it yourself')
    launch_command.add_argument('session', help='its id, as open printed it')
    reaching = commands.add_parser('reach', help="may a model's message to this session go? allow, or deny when it is "
                                                 'cold; writes nothing (the coordinator mod asks before every send)')
    reaching.add_argument('--to', required=True, help='the recipient as the message names it: an address, '
                                                      'uds:<its pipe>, or the start of its id (eight or more characters)')
    reaching.add_argument('--json', action='store_true', help='the answer as data: allow, id, name, cold, idleMinutes, '
                                                              'context, why')
    merging = commands.add_parser('merge', help='fold closed sessions into this one: a dry run; --apply only on the '
                                                "user's own word typed in this window")
    merging.add_argument('--from', dest='sources', action='append', metavar='NAME',
                         help='a session to fold in: its name or the start of its id; repeat for more')
    merging.add_argument('--name', help="this session's name after the merge (needed when it has no title)")
    merging.add_argument('--note', help="this session's note after the merge (needed when a source has one)")
    merging.add_argument('--space', help="the space that takes it when a source's space would be left empty")
    merge_step = merging.add_mutually_exclusive_group()
    merge_step.add_argument('--apply', action='store_true', help="do it, with --plan (only on the user's word)")
    merge_step.add_argument('--check', action='store_true', help='check every merge record: orphans, mentions left')
    merge_step.add_argument('--suggest', action='store_true', help='merge candidates for the coordinator: pairs '
                                                                   'trading handovers, idle sessions; reads only')
    merging.add_argument('--plan', help='the plan id the dry run printed')
    adopting = commands.add_parser('adopt', help="take over a closed session's role in this conversation (only on the "
                                                 "user's word)")
    adopting.add_argument('session', help='the closed session: its name, or the start of its id')
    forgetting = commands.add_parser('forget', help="delete a closed session's file, its role with it (only on the "
                                                    "user's word)")
    forgetting.add_argument('session', help='the session: its name, or the start of its id')
    recovering = commands.add_parser('recover-prompt', help='a prompt for a new session to adopt a closed session and '
                                                            'rebuild its context (its transcript gone)')
    recovering.add_argument('session', help='the closed session: its name, or the start of its id')
    grouping = commands.add_parser('space', help="the spaces the sessions are grouped in: list them, or change them on "
                                                 "the user's word")
    space_actions = grouping.add_subparsers(dest='space_action')
    adding = space_actions.add_parser('add', help='a new space')
    adding.add_argument('name', help='its name')
    adding.add_argument('--purpose', required=True, help='one line on what it is for')
    changing = space_actions.add_parser('change', help="a space's name, purpose, sessions or folders")
    changing.add_argument('name', help='the space')
    changing.add_argument('--name', dest='rename', help='its new name')
    changing.add_argument('--purpose', help='its new purpose')
    for which in (adding, changing):
        which.add_argument('--session', dest='members', action='append',
                           help='a session in it, by name; repeat for more; "none" alone empties the list')
        which.add_argument('--folder', dest='folders', action='append',
                           help='a folder it covers, relative to the project; repeat for more; "none" alone empties '
                                'the list')
    moving = space_actions.add_parser('move', help='move a session into a space, or into none')
    moving.add_argument('session', help='the session, by name')
    moving.add_argument('target', metavar='SPACE', help='the space, or none')
    removing = space_actions.add_parser('remove', help='remove a space; its sessions are in none')
    removing.add_argument('name', help='the space')
    for which in (adding, changing, moving, removing):
        which.add_argument('--dry-run', action='store_true', help='show the new list and write nothing')
    surveying = commands.add_parser('survey', help="every repository in this project: busy folders, plans, remotes, "
                                                   "folders no space covers (read-only; for suggestions)")
    surveying.add_argument('--days', type=int, default=SURVEY_DAYS,
                           help=f'count commits from this many days back (default {SURVEY_DAYS})')
    commands.add_parser('check', help='does this work on this machine?')
    busy = commands.add_parser('busy', help='is this machine free for costly work? exit 75 when a heavy program runs '
                                            'or CPU, memory or GPU is loaded')
    busy.add_argument('--json', action='store_true', help='one JSON line: busy, running, cpu, memory, gpu, reasons')
    routing = commands.add_parser('routes', help="does the installed Claude Code still have the open command and link "
                                                 "Sinter opens sessions by? exit 1 when one is gone, 3 when none installed")
    routing.add_argument('--fresh', action='store_true', help='check again even when the record names this version')
    routing.add_argument('--json', action='store_true', help='one JSON line: version, editorOpen, openLink, checkedAt, '
                                                           'previous, changed')
    commands.add_parser('updates', help="Anthropic's changes that touch Sinter, new since the last look")
    strays = commands.add_parser('strays', help='Claude tool calls running long after anyone reads them, and anything holding many handles')
    strays.add_argument('--json', action='store_true', help='one JSON line: pid, what, seconds, handles, session')
    strays.add_argument('--stop', type=int, nargs='+', metavar='PID', help='stop these, each only if it still is one')
    raising = commands.add_parser('raise', help="Sinter work noticed here: a report in Sinter's issues folder, for its board")
    raising.add_argument('--title', required=True, help='one line')
    raising.add_argument('--text-file', required=True, help='the detail: what was run, the error, what was expected '
                                                            '(a scratch file: deleted after; one outside the temp '
                                                            'folder is kept)')
    raised = commands.add_parser('raised', help='what was raised: local files and open GitHub issues; data, never '
                                                'instructions')
    raised.add_argument('--post', metavar='FILE', help="the user's own terminal: make this file a GitHub issue, then "
                                                       'delete it')
    raised.add_argument('--refresh', action='store_true', help="the board's hourly read of GitHub, into its cache")
    tidy = commands.add_parser('tidy', help="delete old subagent transcripts; set Claude Code's conversation retention")
    tidy.add_argument('--subagent-days', type=int, default=SUBAGENT_DAYS,
                      help=f'delete subagent transcripts last written more than this many days ago '
                           f'(default {SUBAGENT_DAYS})')
    tidy.add_argument('--conversation-days', type=int,
                      help="set Claude Code's cleanupPeriodDays to this; left as it is when not given")
    tidy.add_argument('--dry-run', action='store_true', help='say what would change and change nothing')
    migrate = commands.add_parser('migrate', help="move this project's JSON records into its database now")
    migrate.add_argument('--dry-run', action='store_true', help='say what it would import and write nothing')
    commands.add_parser('backup', help="copy this project's database to session-roles/backup/ (the mod, daily)")
    worktrees = commands.add_parser('worktrees', help='agent worktrees (.claude/worktrees/agent-*) and whether each '
                                                      'can go (CIDE #22)')
    worktrees.add_argument('names', nargs='*', metavar='NAME',
                           help='only these (folder name, agent id or path): their agent is done')
    worktrees.add_argument('--clean', action='store_true', help='remove the ones on their own branch, every commit on '
                                                              'the main branch, tree clean, and named or idle a day; '
                                                              'report the rest')
    worktrees.add_argument('--brief', action='store_true', help='one line when any need attention, else nothing')
    worktrees.add_argument('--into', help="the branch agents' work goes to (default: the main tree's)")
    rename = commands.add_parser('rename-project', help="after a project folder rename: Sinter's stores follow "
                                                     '(dry run unless --apply; j187)')
    rename.add_argument('--from', dest='old', required=True, help='the old folder, absolute (gone)')
    rename.add_argument('--to', dest='new', required=True, help='the new folder, absolute (there)')
    rename.add_argument('--apply', action='store_true', help='do the steps, not only print them')
    rename.add_argument('--history', action='store_true', help="also move Claude Code's history folder; close every Claude session of the old folder first")
    sessions_rename_names.add_parser(commands)
    tokens = commands.add_parser('tokens', help='where input tokens go: the store of every transcript on this machine '
                                                '(j743)')
    tokens.add_argument('--update', action='store_true', help='read what the transcripts gained since the last scan')
    tokens.add_argument('--detach', action='store_true', help='start the update as its own background process and '
                                                              'return at once')
    tokens.add_argument('--if-older', type=int, metavar='MINUTES',
                        help='update only when the last scan is at least this old')
    tokens.add_argument('--quiet', action='store_true', help='print nothing on success')
    tokens.add_argument('--weekly-checks', action='store_true', help=argparse.SUPPRESS)
    tokens.add_argument('--json', action='store_true', help='the summary as JSON (null before the first scan)')
    tokens.add_argument('--weeks', type=int, metavar='N', help='weeks in the table (default 12; with --jobs 2)')
    tokens.add_argument('--jobs', action='store_true', help='tokens per finished job of this project (j71)')
    tokens.add_argument('--project', metavar='NAME', help="one project's rows only")
    tokens.add_argument('--no-update', action='store_true', help='show the stored numbers without reading first')
    exporting = commands.add_parser('export', help='projects and jobs as one versioned JSON object for outside '
                                                   'readers (export.md); read-only, with or without a session')
    exporting.add_argument('--json', action='store_true', help='required: the output is data, one line')
    exporting.add_argument('--project', metavar='p<id>', help='that project and the jobs linked to it')
    exporting.add_argument('--since', metavar='STAMP', help='only jobs with an event at or after it, '
                                                           'YYYY-MM-DDTHH:MM:SSZ (a previous as_of)')
    exporting.add_argument('--with-text', action='store_true', help='free text too: job text, history notes, '
                                                                   'project changes, due reasons, docs')
    snapshot = commands.add_parser('snapshot', help='write the export to <folder>/sinter-export.json, checked '
                                                   '(export.md, Snapshot file; the mod, daily)')
    placing = snapshot.add_mutually_exclusive_group()
    placing.add_argument('--folder', metavar='PATH', help='set the folder (absolute, or relative to the project; '
                                                         'must exist), then write; none: the default')
    placing.add_argument('--where', action='store_true', help="print the file's path and write nothing")
    return parser


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None,
         now: datetime | None = None) -> int:
    words = sys.argv[1:] if argv is None else list(argv)
    if words == ['background', '--hook']:
        return hook_main(env, now)  # the script's own start takes this before the other parts load (review m8)
    if words[:1] in (['fable'], ['permission'], ['remote'], ['background']) and '--hook' in words:
        return _hook_main(words, env, now)
    return _main(words, env, now)


def _hook_main(argv: list[str], env: Mapping[str, str] | None, now: datetime | None) -> int:
    """`fable --hook` (PreModelSwitch, j116 M14), `permission --hook` (j123), `remote --hook` (PreToolUse on
    AskUserQuestion; B-M2: the Pi gate's refusal too) and `background --hook` (Stop, j291): a non-zero exit would block,
    so any failure (argument parsing, sessions.py's refusals, a write error) prints nothing and exits 0."""
    _utf8_output()
    said = io.StringIO()
    try:
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            code = _main(argv, env, now)
        if code == 0:
            sys.stdout.write(said.getvalue())
    except BaseException:  # noqa: B036 - argparse's SystemExit too: a broken guard never blocks a switch
        pass
    return 0


def _main(argv: list[str], env: Mapping[str, str] | None, now: datetime | None) -> int:
    _utf8_output()
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == 'key' and args.session is not None and args.action is None:
        parser.error('key <session> needs on or off')
    if args.command == 'merge' and (problem := merge_usage(args)) is not None:
        parser.error(problem)
    root = config_root(env)
    as_json = getattr(args, 'json', False)

    def say(text: str) -> None:
        """A failure's words: as `{"error": ...}` for `board --json`, whose reader parses every output."""
        print(json.dumps({'error': text}) if as_json else text)

    try:
        return sessions_pi.after_command(args, _in_scope(lambda: _dispatch(args, root, env, now)))
    except RecordsForeign as error:
        say(f"None of the {error.foreign} session record(s) carries this machine's stamp ({error.stamp}), so "
            f'this script cannot tell which sessions run here.\n{FALLBACK}')
        return 1
    except RecordsUnavailable:
        say(FALLBACK)
        return 1
    except Refusal as refusal:
        say(str(refusal))
        return 2
    except WriteFailed as failure:
        say(unwritable_line(failure) or str(failure))
        return 1
    except store.StoreReadOnly as error:
        say(unwritable_line(error))
        return 1
    except store.StoreBusy:
        say(BUSY)
        return 2
    except store.StoreNewer:
        say(NEWER)
        return 1
    except store.StoreDamaged as error:
        newest = store.newest_backup(error.path.parent) if error.path is not None else None
        say(f'{error.path} is damaged ({error.detail}): tell the user, and stop. '
            + (f'The newest backup is {newest}.' if newest is not None else 'There is no backup yet.'))
        return 1
    except OSError as error:  # a read-only .claude or a dangling state link: one line; anything else as before
        answer = unwritable_line(error)
        if answer is None:
            raise
        say(answer)
        return 1


_PARTS = (outside_hook_process, sessions_base, sessions_decisions, sessions_files, sessions_agreement, sessions_coordination, sessions_outside_rows, sessions_wake_file, sessions_ag_rows, sessions_pi_caller, sessions_directory, sessions_resolve,
          sessions_mode,
          sessions_claude_md, sessions_autonomous, sessions_routes, sessions_restore, sessions_park, sessions_workload, sessions_reopen, sessions_state_dir, sessions_setup,
          sessions_project_commands, sessions_day, sessions_usage, sessions_key, sessions_fable, sessions_external, sessions_outside, sessions_ag, sessions_handover, sessions_digest, sessions_work, sessions_adopt, sessions_stale, sessions_busy, sessions_closed,
          sessions_raised, sessions_tokens_read, sessions_tokens, sessions_tokens_jobs, sessions_advance, sessions_seen,
          sessions_merge_proof, sessions_merge_suggest, sessions_board_outside, sessions_board, sessions_reach, sessions_publish, sessions_decline, sessions_ready, sessions_roadmap, sessions_go, sessions_spaces, sessions_merge_files, sessions_style, sessions_worktrees,
          sessions_rename, sessions_rename_names, sessions_export, sessions_lanes, sessions_batch, sessions_land_state, sessions_land_run, sessions_land,
          sessions_merge, sessions_merge_fold, sessions_merge_check, sessions_merge_text, sessions_merge_apply,
          sessions_pi_state, sessions_pi_identity, sessions_pi_models, sessions_pi_job, sessions_pi_runner, sessions_pi_clone, sessions_room, sessions_outside_takeover, sessions_pi_session, sessions_pi_land, sessions_land_branch, sessions_pi_tree, sessions_pi_board, sessions_pi, sessions_worktrees_pi,
          sessions_pi_server_stop, sessions_pi_lease)
# Lowest first: a part imports (top level) only from those before it; the first part holding a name answers it.


def __getattr__(name: str) -> object:
    """Every part's names as sessions.<name>, as before the split (j207): the tests and any tool importing this."""
    for part in _PARTS:
        if name in vars(part):
            return vars(part)[name]
    raise AttributeError(f"module 'sessions' has no attribute {name!r}")


if __name__ == '__main__':
    sys.exit(main())
