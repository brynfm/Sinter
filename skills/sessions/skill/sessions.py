"""The Claude Code sessions on this machine: who each one is, what it handles, and how to reach it today.

The user runs several Claude sessions on a project, each carrying an outcome or a role (coordinator, tests, security
and so on), and the sessions hand each other work. A session's message address changes every time its editor
restarts; its conversation and its name do not. This joins Claude Code's own record of each running session with its conversation's name and with the file the session
keeps in its project: a note on what it handles, the requests it holds, and whom it waits on.

It reads Claude Code's files. Of them it changes only two, on a command: setup and tidy set the conversation
retention (cleanupPeriodDays) in ~/.claude/settings.json; tidy deletes old subagent transcripts. Else it writes only
in a project that has been set up: <project>/.claude/rules/sessions.md, the agreement every session there loads, and
<project>/.claude/session-roles/: sessions.db, every session's record and the coordinator's (sessions_store.py), and
the coordinator's notes (.md). Design: docs/ in the source folder.

    sessions.py                                       this project's sessions
    sessions.py all                                   every project's sessions on this machine
    sessions.py closed                                conversations closed in this folder, title only (adopting a project)
    sessions.py setup --user NAME [--project-part FILE] [--style workspace|per-project] [--own-board] [--dry-run]
                                                      a first setup writes the coordinator section unless --no-coordinator
    sessions.py setup --user NAME --coordinator --staged-roles [--dry-run]   first setup with a staged team
    sessions.py setup --project-part FILE [--dry-run]   first fill of an agreement whose project part is empty
    sessions.py setup --refresh [--style workspace|per-project] [--dry-run]
    sessions.py setup --coordinator | --no-coordinator [--dry-run]   a set-up project: add or remove the section
    sessions.py setup --state-dir PATH [--user NAME] [--dry-run]   from your own terminal: Linux Bash sandbox
    sessions.py register --note TEXT [--coordinator] [--role coordinator|pm|tests|security|backup] [--join ROLE]
    sessions.py ready [--json]                        is the setup in place: coordinator, core roles, board page
    sessions.py decline [--undo] ROLE                 record a declined session role in the agreement (ready counts it)
    sessions.py backlog                               this session's open requests, the first whole
    sessions.py backlog show j<id> ...                those requests, whole
    sessions.py notes [--all] [--for SESSION]         unread notes, marked read; --for: the coordinator, a closed one's
    sessions.py note n<id>                            one note, whole
    sessions.py relabel j<N>|n<N> --work|--note|--into j<M>   a job made a note or a note a job, text kept
    sessions.py backlog add --from SESSION --job LINE (--text TEXT | --text-file FILE)
    sessions.py backlog done j<id> [--note-file FILE]
    sessions.py wait --on SESSION --job LINE --then LINE | wait --done
    sessions.py status [--doing LINE] [--next LINE ...] [--stuck LINE [--job j<id>]]
    sessions.py open --name N --brief-file F [--model M] [--dry-run]   a new session, named and briefed, under this one
    sessions.py launch UUID                           an opened session's terminal runs it; never run it yourself
    sessions.py board                                 what every session here is doing, for the coordinator
    sessions.py board --brief                         the same without the Jobs block: counts for stuck work and projects
    sessions.py board --publish [--loop]              the board page, where the coordinator mod cannot load (-h: where)
    sessions.py seen <session | all>                  mark it seen now: the board's `finished, not seen` ends (j209)
    sessions.py batch <plan.md>                       prove a plan's `Batch:` mark (tasks run at once), print the steps (j207)
    sessions.py land --open <plan.md> <n> | land --agents <plan.md> <n> <task id>=<agent id> ...  a batch's lanes (j208)
    sessions.py land <plan.md> <task id> [--tests on|off]  one lane on main: rebase, tests only when --tests on, merge
    sessions.py push-main [--protected-ok d<N>] [--unproven-tests d<N>] [--no-good | --good-only] [--good-now d<N> [--check-good <sha>]] [--dry-run]  the coordinator: main to origin, on passed job runs or a full pass (j554), then good once soaked (j741)
    sessions.py push-rights [--role R on|off | --grant <session|role:R> <sha> | --revoke g<N>]  who may push besides the coordinator (j719)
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
    sessions.py catch-up j<id> [--json] | --drop --why LINE   a job's evidence and lean; --drop: yours, leftovers too
    sessions.py triage [--hints]                      your own list to triage: tagged and flagged first (j478 T)
    sessions.py triage close j<N>,j<M> --why LINE [--done]  close exactly those own jobs; triage done stamps it
    sessions.py park [SESSION] [--reason LINE [--until WHEN] | --off]  park a session (never ready, nudged, granted)
    sessions.py halt [stop|pause|wrap-up|resume --words "USER'S WORDS" [--relayed]]  the user's halt: automatic sends hold
    sessions.py grants                                the standing grants, the parks and the recent take-backs
    sessions.py advance [--json]                      the coordinator: finished grants back, the plan's next out
    sessions.py go --task LINE | --entry j<id>        before other work: exit 0 to go, 3 to stop
    sessions.py mode                                  autonomous or attended; switching it is the user's terminal only
    sessions.py decided ["WHAT" --where FILE|COMMIT [--taste] [--job j<id>]]  log a decision taken for the user
    sessions.py digest [--since DATE|last]            what was done and decided for the user, printed and saved
    sessions.py account [list]                        the Claude accounts the board tracks
    sessions.py account track|set|moved|not-now|never|reset|retire WHICH [--plan P] [--size N] [--name TEXT] [--into WHICH]
    sessions.py check                                 does it work on this machine?
    sessions.py role show|join|claim|release|fence|leave|check|hook|adopt-names [ROLE|POWER]   project roles (j508)
    sessions.py msg join --label L|admit CODE|revoke MEMBER|leave|trust [on|off]|members [--json]   chat members: Codex by code or trust (S2)
    sessions.py msg send --to WHO --text T|--text-file F|inbox [--peek] [--after mN]|read mN|sent [--all]   messages (S2)
    sessions.py worktrees [--clean] [NAME ...] [--brief] [--into BRANCH]   agent worktrees; --clean removes merged,
                                                      clean ones: NAME (its agent done), else those idle a day
    sessions.py fanout split LIST --out DIR | check DIR   a large reading job over many cheap agents (fan-out.md)
    sessions.py updates                               Anthropic's changes that touch Sinter, new since the last look (j18)
    sessions.py strays [--json] [--stop PID ...]      Tool calls running long, anything holding many handles; --stop ends one (CIDE #23)
    sessions.py rename-names --from-prefix P --to-prefix Q [--apply] [--json] [--projects-folder DIR | --project DIR]   session names, see -h
    sessions.py raise --title "<line>" --text-file F  Sinter work noticed here: a report in <sinter>/issues/
    sessions.py raised [--post FILE] [--refresh]      what was raised; --post makes a file a GitHub issue (the user runs it)
    sessions.py busy [--json] [--own]                 free for costly work? exit 75 while a heavy program runs or load;
                                                      plain and --own: also while this session's own processes are over
    sessions.py fable [--unattended] [--json] [--refresh]   Fable or opus now (SINTER_FABLE_SHARE); --hook: PreModelSwitch
    sessions.py permission --hook                     PermissionRequest hook: autonomous project, a prompt is refused (j123)
    sessions.py key [<session> on|off]                the key sessions and why; on|off flags one (j108)
    sessions.py tokens [--json] [--weeks N] [--project NAME] [--no-update]   where input tokens go, weekly ratio
    sessions.py tokens --jobs [--weeks N] [--json]   tokens per finished job of this project, by kind and week
    sessions.py tokens --update [--detach] [--if-older MINUTES] [--quiet]   token store: read what transcripts gained
    sessions.py speed [--weeks N] [--jobs] [--json]   delivery time per finished job of this project, by week
    sessions.py speed --roles [--days N] [--json]     test cost per session role, place-full minutes (j791)
    sessions.py place-full [--read]                   minutes every place was full while a job waited, last 7 days (j791)
    sessions.py calls [--day YYYY-MM-DD] [--by verb|caller|session]   this machine's sessions.py calls on one day

Run it from the Bash tool, as `python` on Windows and `python3` elsewhere.

Code: one module per area beside this file (j207); lower parts never import higher ones, in _PARTS order. This file
keeps check and dispatch, and imports a verb's part in that verb's branch: loading every part costs more than most verbs' own work. Find a part by this map (tests/test_types.py keeps it whole), then grep in it:

    sessions_base               constants, errors, time stamps; Claude Code's records: processes
    sessions_transcript         a conversation's transcript: find it, its title, its last request; warmth
    sessions_process_arguments  a process's command line as started; a `claude -p` run
    sessions_command_words      a session as a printed command's word: bare name, else its id key (leaf module)
    sessions_ask_items          asks and stuck lines: grouping, whose answer they wait on (split from sessions_files)
    sessions_files              project root, each session's own file, the database scope a command writes in
    sessions_store              the database, sessions.db
    sessions_upgrade_log        a store upgrade: refused under code changed on disk, else logged for rollback (j727)
    sessions_opened_store       opened sessions' rows: parent, opening -> running, merge, forget, stale (j404)
    sessions_coordinator_store  the coordinator's record: data, queue as queued jobs, triage stamps (j478; re-exported by store)
    sessions_external_store     outside work's rows: names, outside jobs, outbox replies (j478; re-exported by store)
    sessions_notes_store        schema 21's rows: notes, job links (folds, repeats), refused messages (j478)
    sessions_role_store         schema 22's rows: role members, seats, release notes, role log (j508)
    sessions_msg_store          schema 23's rows: chat members, messages, msg log, job harness columns (S2 D1)
    sessions_pi_roles_migrate   schema 24: `pi:<role>` seats as project roles; a Pi chat's member row (j614 S2b)
    sessions_msg_members        msg join, admit, revoke, leave, members; speaker: who a msg caller is (S2 D2)
    sessions_msg_trust          msg trust: the user's one yes per project; who it lets in (S2, j686)
    sessions_msg_task           a coordinator's task to a Codex chat: who may send it, its header and limits, open ones (S2, j686)
    sessions_codex_places       a Codex chat's open task holds a place: rows, text, codexPlaces[], release (j774)
    sessions_msg_ring           the doorbell: a stored message starts its Codex chat's turn (S2, j686)
    sessions_msg_ring_due       pending rings: settle, the hour freeing, the detached msg ring child (j772)
    sessions_codex_chats        Codex's own chat files, read only: thread id, folder, who started it (S2, j686)
    sessions_msg                msg: the parser and the sub-verb dispatch (S2)
    sessions_role               role: show, join, leave, check, hook; role_check, power_refusal, fence (j508)
    sessions_role_seat          role claim, owner takeover, release, owner fence switch: seat moves, holder_gone (j508)
    sessions_pi_seat            a Pi chat and a role's seat: join's refusals, owner moves to or from Pi (j614 S2b)
    sessions_pi_pick            pi session roles: what /sinter-join with no role offers, the role to retake (j614 S2b)
    sessions_harness_verb       harnesses: the harness table (harnesses.json) printed, read-only (j530)
    sessions_msg_unread         messages waiting for a session: advance's need, the unread line, held roles (S2, j684)
    sessions_msg_send           msg send, inbox, read, sent; the message frame, caps, dedupe (S2 D3, D4)
    sessions_harness            resume lines per harness; render: typed argv items -> one command line, no free text (j531)
    sessions_role_lines         role lines: seat state, chat mode, how each member continues a role; role show lines (j529)
    sessions_foreign_store      another project's database, read only as it is: `all`, the board (j552)
    sessions_route              labels (Work:, Note:, Into jN:), label warnings, duplicate checks; pure (j478)
    sessions_labels             labels on queue and backlog add: checks, notes, refused rows, warnings printed (j478)
    sessions_repeat             backlog copies caught, possible-repeat flags set and cleared (j478)
    sessions_notes              notes, note: reading notes; unread lines and counts, refused rows on the board (j478)
    sessions_fold               --replaces: old jobs folded under the new one; pickup lines, close together, unfold (j478)
    sessions_handed             --handed-to: a design-only job closed done, handed to the job that builds it (j567)
    sessions_tagged             untouched intake jobs tagged to triage, live; admin history notes (j478 B)
    sessions_relabel            relabel: job <-> note in one step, who may, the owner told; reopen undoes it (j478)
    sessions_owner              retitle: a job's new title, the old one kept in history (j478 F3)
    sessions_when               a park or pause stamp as text: its date when not today (j478 F4)
    sessions_agreement          the agreement's parts and rendering
    sessions_coordination       the coordinator's file: day, grants, usage budget, queue
    sessions_accounts           Claude accounts by weekly reset: the machine-wide registry, in use, prompts, requests
    sessions_level              the usage level: board data, plan hint, keep-level, register's line
    sessions_fanout             fanout: split a reading job into parts, check the workers' results; go's line
    sessions_other_usage        Codex and Antigravity usage beside the accounts, indication only; tools.json (j707)
    sessions_pace               the places at once the week's pace allows (day --pace on)
    sessions_spend              which tracked account to be on: spend order, switch advice
    sessions_outside_rows       AG, Pi rows: listing, verb refusal, grant line, Pi month cost, per-harness constants
    sessions_wake_file          a Pi row's wake file: made after the commit (grant, message, clear), its cap; grant line
    sessions_ag_rows            sessions_outside_rows' old name: its Antigravity names, re-exported
    sessions_pi_caller          pi session: a Pi caller, a refused Pi shell or none; a Pi caller's project (j353)
    sessions_caller_proof       a caller's env session id counts only when bound to the Claude process above (j676)
    sessions_directory          who is calling; the directory of sessions: rows, warnings
    sessions_listing            the listing's text (no command, all): columns, former names
    sessions_background         background --hook: a session idle on its own background run is working (j291)
    sessions_resolve            name -> session: the resolver, a merged session's retired names (j219)
    sessions_park               parks: the data a parked session is read from (j55)
    sessions_halt               halt: the user's stop, pause or wrap-up; every automatic send holds till resume (j765)
    sessions_workload           each session's work and ready counts; open me (j161)
    sessions_placement          offline preview of job requirements against a local session binding and host capabilities
    sessions_reopen             reopen files read: an ask's held place, failed reopens, why one did not start (j427)
    sessions_mode               autonomous mode's store: the switch, day start, shares of the week (j68)
    sessions_state_dir          setup --state-dir: the state outside .claude, linked
    sessions_state              state_dir, env_value: the state folder and settings read by old or new name (j285)
    sessions_setup              register, setup, tidy, migrate, backup
    sessions_projects           projects' rules: progress, date check, holds
    sessions_project_commands   project, projects, gates
    sessions_ask_record         ask records in a session's payload: put, scope check, unstick, lines (j414)
    sessions_handover           backlog, wait, status, asked
    sessions_shape_gate         a job's own close asks testing.py shape --job first, before the write
    sessions_ask                ask: commands and questions for the user, --for, relayed answers (j414)
    sessions_remote             remote: the switch, its check and PreToolUse hook (j631)
    sessions_relayed            ask --for S --answer: the coordinator's relayed answers, open-checked in the write (j377)
    sessions_claude_md          autonomous mode's files: the CLAUDE.md decision section, the pre-push hook (j68)
    sessions_autonomous         mode: autonomous project mode, its terminal-only switch and settings (j68)
    sessions_digest             decided, digest: decisions taken for the user, the digest (j68)
    sessions_routes             routes: Claude Code's undocumented open command and link, checked per version (j347)
    sessions_restore            restore: an autonomous project's sessions reopened, the logon task (j68)
    sessions_role_choices       role selection from checked membership, capabilities and allowance pools
    sessions_open               open: a named, briefed session under its opener; its row first, then its route (j404)
    sessions_launch             launch: an opened session's terminal starts or resumes it; model and env rules (j404)
    sessions_jobs               job stages a skill, plan script or gate moves
    sessions_next               a session's next lines as jobs
    sessions_work               queue, job, jobs, triage; job events
    sessions_adopt              adopt, forget, recover-prompt; the handoff note (j203)
    sessions_stale              jobs --stale: open jobs that look finished (j203)
    sessions_triage             triage: a session's own list, close, done; triage first when due (j478 T)
    sessions_day                day, grant, grants, park; day roll (j68); week-used readings
    sessions_usage              budget, usage, usage fable, agents, requests, account (j203)
    sessions_seen               seen: when the user last looked at each session, seen.json (j209)
    sessions_merge_proof        merge's proof: counts add up, no orphans; the board's orphan count (j219)
    sessions_merge_suggest      merge --suggest: candidates, pairs trading handovers and idle sessions; reads only (j235)
    sessions_board_outside      the board's Pi sessions block, piSessions[] and codexSessions[] items
    sessions_chat_view          one read model of every chat's state: board chats[], here chat (j614 S6)
    sessions_progress           plan progress from project ledgers for the board and roadmap (j775)
    sessions_board_jobs         jobs and projects on the text and JSON boards
    sessions_board_activity     session activity, stuck work and close eligibility
    sessions_board_views        board and here JSON fragments, optional summaries and test status
    sessions_board_text         text board and here presentation
    sessions_board              board, close-ask (j169)
    sessions_user_view          who reads the board as the user: the process walk, no harness on it (S2 D5)
    sessions_here               here, state; the caller's grant go reads
    sessions_tick               tick: the coordinator mod's cycle in one run: roll, board, advance, line
    sessions_nesting            board: opened sessions under their parent; parent, opened, did not start (j404)
    sessions_reach              reach: may a model's message go now; a merged source answers with its target (j219)
    sessions_publish            board --publish
    sessions_decline            decline: the agreement's Declined roles line (j387)
    sessions_ready              ready: the full setup's items and their fixes (j387)
    sessions_roadmap            roadmap: the page's data and files
    sessions_go                 go
    sessions_decisions          the owner's decisions: go prints them, grant and queue their count
    sessions_advance            plan, advance
    sessions_spaces             space, survey
    sessions_hosting            hosting signs, hosting.json cache, the brief's platform lines (j780)
    sessions_merge_files        merge's file planner: Spaces with former names, routing lines, mentions, prompts (j219)
    sessions_style              check: the work-style lines, split-board warnings (j226)
    sessions_check              check: run_check and its lines (records, agreement, retention, spaces, sandbox, lost transcripts)
    sessions_raised             raise, raised: Sinter work noticed in any project (j1)
    sessions_sinter_update      the board's Sinter update line, from the update check's cache
    sessions_gh_closed          ask --check-closed; the board's clearing of asks for closed GitHub issues (j189)
    sessions_busy               busy
    sessions_busy_top           which programs use the CPU or memory: process table snapshots
    sessions_own_load           busy's own-tree check: threads the calling session's child processes use (j497)
    sessions_updates            updates: Anthropic's changelog and model table against what Sinter relies on (j18)
    sessions_strays             strays: tool calls running long, anything holding many handles (CIDE #23)
    sessions_worktrees          worktrees: agent worktrees, cleaned once merged (CIDE #22)
    sessions_worktrees_pi       worktrees: left Pi role trees, cleaned once clean and landed (T4b-M8)
    sessions_worktrees_landed   worktrees, land --branch: j<N> trees removed once landed, branch kept (j548)
    sessions_catch_up           catch-up: a job's evidence and lean; --drop: owner check, leftovers, the drop (j703)
    sessions_catch_up_git       catch-up: own commits, paths, later commits, branches, merge-tree, job's trees (j703)
    sessions_rename             rename-project: Sinter's stores follow a project folder rename (j187)
    sessions_rename_names       rename-names: session names in each project's sessions.db take a new prefix (j285)
    sessions_tokens_read        tokens: transcript lines -> input token sums per category (j743)
    sessions_tokens             tokens: the store, sinter/tokens.db, its update, the weekly summary, the view (j743)
    sessions_tokens_jobs        tokens --jobs: tokens per finished job, its kind, look: flags (j71)
    sessions_tokens_cache       tokens: the summary cached until the store or its reader changes (j540)
    sessions_speed              speed: delivery time per finished job, where it went, weekly trend (j616)
    sessions_speed_roles        speed --roles: test cost per session role, place-full minutes (j791)
    sessions_machine            machine: chats working across projects vs the machine total (j497)
    sessions_place_full         place-full: minutes every place was full while a job waited, advance's log, the brief line (j791)
    sessions_calls              call log: one line per command-line run; calls: the day's table
    sessions_usage_probe        usage --fable: the Fable weekly window, asked of a headless claude (j74)
    sessions_key                key: the key sessions of an autonomous project, their flag (j108)
    sessions_fable              fable: the Fable spend guard's verdict, its hook, the board's fableGuard (j116)
    sessions_process_chain      the process tree above this process: chain_state (j260 D1a), walk_chain, markers_here
    sessions_external           external, send, inbox: outside work in, replies out; text made safe to print (j58)
    sessions_outside            outside harness verbs (Harness record, AG): caller check, row id, join, leave (Pi I10)
    sessions_outside_verbs      outside harness working verbs: status, inbox, go, done, send (split from sessions_outside)
    sessions_ag                 ag: an Antigravity chat's board row: caller check, row id, join..done (go_decision)
    sessions_codex_gate         which forms a Codex chat may run: caller test, allowlist (_dispatch, _terminal_only)
    sessions_ag_text            Antigravity text: the rewrite table, the leftover check, the size cap (install and bridge)
    sessions_codex_text         Codex text: Claude paths in Sinter's .md -> absolute paths (the Codex install)
    sessions_bridge             bridge: Claude rules -> .agents/rules, unsafe lines dropped; join's missing/stale check
    sessions_export             export --json: projects and jobs as one versioned object for outside readers (j199)
    sessions_lanes              batch: parses a plan's batch marks, task Files and Produces for `sessions.py batch` (j207)
    sessions_batch              batch: the command; its pass lines, run-and-land steps, --lane-paths (j207)
    sessions_batch_ready        batch --ready: which neighbouring tasks are free of each other, what ties the rest
    sessions_land_tests         land: the test run's setting (--tests on|off, its default and reason)
    sessions_land_state         land: git runner, main tree, batch record, landing lock, lane trees (j208)
    sessions_land_run           land: one lane landed: recovery, main, rebase, owned, names, tests, merge (j208)
    sessions_land               land: the command; --open, --agents, --accept, --close, --status, --snapshot (j208)
    sessions_merge              merge: the planner: refusals, reference lines, counts, retired names, plan id (j219)
    sessions_closed             a folder's closed Claude Code conversations: title, id, date, size; no transcript text (j257)
    sessions_merge_fold         merge: the database fold, one source's rows into the target by SQL (j219)
    sessions_merge_check        merge --check: every record's orphans, counts, rename, mentions, stored state (j219)
    sessions_merge_text         merge: the dry-run text, the first prompt, the command (j219)
    sessions_merge_apply        merge --apply: snapshot, one transaction, commit, then the files (j219)
    sessions_pi_state           pi: workers' state: {pi_state}, models.json, ledger, start lock, claims, spend (j240)
    sessions_pi_fingerprint     pi: model fingerprint: local server probe, seen-sets, lower-only reset, unstable (j325)
    sessions_pi_spend           pi: paid spend per provider: month total (workers + Pi sessions), levels, the level file (j402)
    sessions_pi_local           pi local: local-model provider records, URL and key rules, checksum, drift check (j272)
    sessions_pi_local_cli       pi local: setup, start, stop, status: records, key, Pi's provider, measure (j272)
    sessions_pi_local_estimate  pi local: memory class and budget, model need estimate, pre-download refusal (j299)
    sessions_pi_local_fetch     pi local fetch: one file over https, size + yes, disk floor, resume, sha256, unzip (j272)
    sessions_pi_local_fetch_named fetch --name: artefact placement, runner + companion zips, manifest, d336 (j299)
    sessions_pi_local_fit       pi local setup --fit: local-limits.json, the start's -c, the fit rule, trial loads (j374)
    sessions_pi_onboard         pi onboarding verbs: scan, propose, apply; their parser and dispatch (j299)
    sessions_pi_scan            pi scan: read-only machine scan, local servers on loopback, scan.json (j299)
    sessions_pi_smoke           pi smoke: one add_numbers tool-call request to a loopback local model (j299)
    sessions_pi_propose         pi propose: proposal verbs, steps, the proposals folder, hash, load re-check, ask (j299)
    sessions_pi_propose_rules   pi propose: content rules: start argv (R2), manifests (R5), Pi fields (R3), R30 text
    sessions_pi_apply           pi apply ID: owner's yes, steps in order, key prompt, one trust prompt, marker; --status
    sessions_pi_local_template  pi local setup: the GGUF chat template, later system turns allowed (j359)
    sessions_pi_manifest        pi local: artefact manifests, entry uses, file placement (R4, R19; j299)
    sessions_pi_remove          pi local remove: deletion rules (R15), stop first, removal, propose row, orphan identities
    sessions_pi_identity        pi: a worker's env allowlist; the kernel-state worker mark every verb but busy refuses (j240)
    sessions_pi_models          pi models: list, spend, track record, TIER_UP; add/set/remove/budget/apply; PI_PROBE (j240)
    sessions_pi_job             pi: the runner's kill-on-close Job Object, its end, kill_tree, breakaway check (j240)
    sessions_pi_runner          pi: the detached runner: Pi rounds, live cost and caps, tests, commit; launch (j240)
    sessions_pi_clone           pi run: the clone outside the project, room and workspace checks (j240)
    sessions_room               tree room: checkout estimate vs cap, disk floor; the worktree hook loads it (j353 R7)
    sessions_pi_private         pi run --private: model gate, run-folder deny, per-run model file, run folder (j277)
    sessions_pi_private_runner  pi: the runner of a private run: fresh Pi rounds, no report or test output, hand-over (j277)
    sessions_outside_takeover   pi session join: a successor's takeover of an ended Pi row's role (j353 D3)
    sessions_pi_session         `pi session <verb>`: PI harness verbs, a joined row's own worktree (j353 D3)
    sessions_pi_join_intent     `pi session join --add`: the one-shot intent the extension writes after the confirm (j403)
    sessions_pi_session_install `pi install-session`: Sinter's Pi extension into the Pi agent dir, its uninstall (j353)
    sessions_pi_land            pi verdict, land, clean: the track record line, the merge under the landing lock (j240)
    sessions_land_branch        land --branch: a Pi session's commit landed on main from a temp tree, per-role record (j353)
    sessions_land_worktree      land --branch for a worktree branch: names, no merge commits, the recorded OK (j562)
    sessions_push_main          push-main: main to origin, fast-forward, protected paths on the push-ok OK (j554)
    sessions_push_good          push-main's good step: origin/good to the canary's soaked proof, lease, holder only (j741)
    sessions_push_rights        push-rights: push roles and one-sha push grants the role fence reads; writer gate (j719)
    sessions_pi_tree            a Pi session branch beyond the target: tree holds landed commits, branch tip, rebase line
    sessions_pi_board           Pi runs on the board and in agent counts: the pi line, the board key, live runs per dispatcher (j240)
    sessions_pi                 pi: the parser; run, status, stop, report, the wait (j240)
    sessions_gpu                gpu: the GPU record gpu.json: holds, waiters, freed, needs; take, release, go check (j272)
    sessions_pi_server          pi local model server: lock, leases, start, verify, stop, orphans, GPU probes (j272)
    sessions_pi_server_os       pi local: the server's OS side: detached launcher, HTTP probe, tree kill, argv (j272)
    sessions_pi_run_local       pi run local: refusals, endpoint check, lease to every end, Pi-env key, wakes (j272)
    sessions_pi_server_stop     pi local: record files, owner check, stop and clear (GPU hold, woken waiters) (j272)
    sessions_pi_lease           pi session lease: a live Pi process's lease keeps its local model server up (j350)
    sessions_pi_billing         pi session billing: how a Pi session's provider bills (plan, key, unknown), in its
                                state file (j484)
    sessions_privacy            privacy on, off, check: privacy mode for a git repo; the check line, CLAUDE.md blocks (j277)
    sessions_privacy_report     privacy scan (the gate), history, share (j277)
    sessions_privacy_mark       privacy mark, unmark: plans and applies a mark; the private: check line (j277)
    sessions_privacy_paths      mark patterns, Read deny rules, the workspace, .gitignore and settings bytes (j277)
    sessions_trust              destination trust: level and trust ranks, identity, shipped defaults (j325)
    sessions_trust_change       store change file, its console text, helper choice, elevated launch (j325)
    sessions_trust_floor        project id, floors, privacy confirm/lower, mark's admin offer, guard paths (j325)
    sessions_trust_check        machine store diagnostics, guard paths refresh and board count (j325)
    sessions_trust_cli          store setup [--update-helper]; trust list, set, remove; privacy rules set (j325)
    sessions_high_water         high-water records: raise (never lower), inherit on re-key and Pi takeover (j325)
    sessions_sender_check       sender checks: free text only to readers the rule trusts; code-made titles (j325)
    sessions_parts              every part in import order, where sessions.<name> looks a name up
    sessions_parser             the commands and flags
    sessions_forms              the common forms, misspelled reads accepted, the error reply naming the right form
    sessions_sender_verbs       sender checks in verbs: text table, the _dispatch gate, named delivery check (j325)
"""

from __future__ import annotations

import time
_STARTED = time.perf_counter()  # first: the call log (sessions_calls) times the whole run, imports included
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

import sessions_calls
import sessions_caller_proof
import sessions_directory
import sessions_pi_caller
import sessions_pi_identity
import sessions_sender_verbs
from sessions_base import config_root, Refusal
from sessions_codex_gate import codex_allowed, codex_caller, CODEX_VERBS
from sessions_directory import (
    antigravity_caller, build_directory, OUTSIDE_VERBS, outside_allowed, pi_allowed, pi_context, _terminal_only, _utf8_output)
from sessions_files import _in_scope, project_root
from sessions_forms import accepted
from sessions_parser import build_parser


CLOSING_VERBS = ('job', 'status', 'backlog')  # the verbs sessions_shape_gate asks about


def run_check(root: Path, env: Mapping[str, str]) -> int:
    """Show the optional store diagnostics without changing the session checks' exit status."""
    from sessions_pi_remove import orphan_identity_lines
    from sessions_trust_check import store_check_lines
    for line in store_check_lines(env) + orphan_identity_lines(env):
        print('info  ' + line)
    from sessions_check import run_check as _run_check
    return _run_check(root, env)


def _dispatch(args: argparse.Namespace, root: Path, env: Mapping[str, str], now: datetime) -> int:
    """One command, as the command line named it."""
    sessions_caller_proof.COMMAND = args.command or sessions_caller_proof.LISTING  # j676: an unproven kept env id runs identity-free verbs only
    if args.command != 'busy' and (worker := sessions_pi_identity.worker_refusal(env)):  # j240 D4: Pi worker code
        raise Refusal(worker)
    if args.command == 'role' and args.role_verb == 'show':  # j508 D8: read-only, before the Pi and AG gates
        from sessions_role import run_role
        return run_role(root, args, env, now)
    if args.command == 'resume':  # j531 D4: read-only, before the Pi and AG gates
        from sessions_harness import run_resume
        return run_resume(root, env, now, args.target, args.json, args.shell)
    if args.command == 'harnesses':  # j530 D6: read-only table, before the Pi and AG gates
        from sessions_harness_verb import run_harnesses
        return run_harnesses(args.json)
    markers = functools.cache(sessions_directory._markers_above)  # one ancestor walk for the Pi, AG and Codex gates
    pi = pi_context(env, markers)  # j353 D2: agy above, then Pi, then ANTIGRAVITY_, then Claude Code
    if not pi_allowed(args, pi):
        raise Refusal(pi.reason)
    if pi.kind == 'caller' and args.command == 'external':  # Pi spec D5: a bound row's list needs the mark too
        sessions_pi_caller.require_extension_listing(env, pi.session_id or '', now)
    if pi.kind == 'none' and not outside_allowed(args) and antigravity_caller(env, markers):  # j215 D3
        raise Refusal(OUTSIDE_VERBS)
    if codex_caller(env, markers) and not codex_allowed(args):  # whatever Pi or AG marks the chat's shell also holds
        raise Refusal(CODEX_VERBS)
    sessions_sender_verbs.sender_gate(args, env, now, pi, markers)  # j325 R20: before any verb, one walk
    if args.command in (None, 'all'):
        directory = build_directory(root, env, now, everything=args.command == 'all')
        for path in directory.stale:
            with contextlib.suppress(OSError):
                path.unlink()
        from sessions_listing import format_directory
        print(format_directory(directory))
        return 0
    if args.command == 'role':
        from sessions_role import run_role
        return run_role(root, args, env, now)
    if args.command == 'msg':
        from sessions_msg import run_msg
        return run_msg(root, args, env, now)
    if args.command == 'setup':
        from sessions_setup import run_setup
        return run_setup(root, env, args.user, args.project_part, args.refresh, args.dry_run, args.coordinator,
                         args.state_dir, args.style, args.own_board, staged=args.staged_roles,
                         resume_staged=args.resume_staged)
    if args.command == 'register':
        from sessions_setup import run_register
        return run_register(root, env, now, args.note, args.coordinator, role=args.role, join=args.join)
    if args.command == 'ready':
        from sessions_ready import run_ready
        return run_ready(root, env, args.json)
    if args.command == 'decline':
        from sessions_decline import run_decline
        return run_decline(root, env, now, args.role, args.undo)
    if args.command == 'backlog':
        from sessions_handover import run_backlog
        from sessions_labels import flags_of
        return run_backlog(root, env, now, args.action, getattr(args, 'sender', None),
                           getattr(args, 'job', None), getattr(args, 'text_file', None),
                           getattr(args, 'number', None), numbers=getattr(args, 'numbers', ()), project=getattr(args, 'project', None),
                           phase=getattr(args, 'phase', None), text=getattr(args, 'text', None),
                           note_file=getattr(args, 'note_file', None), replaces=getattr(args, 'replaces', None),
                           handed_to=getattr(args, 'handed_to', None), **flags_of(args))
    if args.command == 'wait':
        from sessions_handover import run_wait
        return run_wait(root, env, now, args.on, args.job, args.then, args.done)
    if args.command == 'status':
        from sessions_handover import run_status
        return run_status(root, env, now, args.doing, args.upcoming, args.stuck, args.on, args.job_done, job=args.job,
                          handed_to=args.handed_to)
    if args.command == 'state':
        from sessions_here import run_state
        return run_state(root, env, args.session)
    if args.command == 'open':
        from sessions_open import run_open
        return run_open(root, env, now, args.name, args.brief_file, args.model, args.harness, args.dry_run)
    if args.command == 'launch':
        from sessions_launch import run_launch
        return run_launch(root, env, args.session)
    if args.command == 'reach':
        from sessions_reach import run_reach
        return run_reach(root, env, now, args.to, as_json=args.json)
    if args.command == 'merge' and args.suggest:
        from sessions_merge_suggest import run_merge_suggest
        return run_merge_suggest(root, env, now)
    if args.command == 'merge':
        from sessions_merge_apply import apply_merge
        from sessions_merge_text import run_merge
        return apply_merge(root, env, now, args, args.plan) if args.apply else run_merge(root, env, now, args)
    if args.command == 'here':
        from sessions_here import run_here
        return run_here(root, env, now, as_json=args.json)
    if args.command == 'asked':
        from sessions_handover import run_asked
        return run_asked(root, env, now, args.question, args.answered, args.dialog)
    if args.command == 'spoke':
        from sessions_handover import run_spoke
        return run_spoke(root, env, now, typed=args.typed)
    if args.command == 'remote':
        if args.hook and (args.hold or args.typed_at is not None):  # T6-m1: the hook branch refuses nothing
            raise Refusal('--hook takes no --hold or --typed-at.')
        from sessions_remote import run_remote
        return run_remote(root, env, now, args.action, check=args.check, agent=args.agent,
                          hook=sys.stdin.buffer.read().decode('utf-8-sig', 'replace') if args.hook else None,
                          buzz=args.buzz, hold=args.hold, typed_at=args.typed_at)
    if args.command == 'after-clear':
        from sessions_handover import run_after_clear
        return run_after_clear(root, env, sys.stdin.buffer.read().decode('utf-8-sig', 'replace'))
    if args.command == 'background':
        from sessions_background import run_background_hook
        return run_background_hook(root, env, _hook_input(), now)
    if args.command == 'adopt':
        from sessions_adopt import run_adopt
        return run_adopt(root, env, now, args.session)
    if args.command == 'forget':
        from sessions_adopt import run_forget
        return run_forget(root, env, now, args.session)
    if args.command == 'recover-prompt':
        from sessions_adopt import run_recover_prompt
        return run_recover_prompt(root, env, now, args.session)
    if args.command == 'ask' and args.check_closed:
        if any(value is not None for value in (args.why, args.for_session, args.detail, args.answer, args.text, args.job)):
            raise Refusal('ask --check-closed takes no other option: it clears the asks for closed GitHub issues.')
        from sessions_gh_closed import run_check_closed
        return run_check_closed(root, env, now)
    if args.command == 'ask':
        from sessions_ask import run_ask
        return run_ask(root, env, now, args.run, args.why, args.done, ran=args.ran, for_session=args.for_session,
                       also=args.also, detail=args.detail, at_pc=args.at_pc, answer=args.answer, text=args.text,
                       job=args.job, later=args.later)
    if args.command == 'board' and args.brief and (args.json or args.publish or args.loop):
        raise Refusal('--brief is the text page alone: it takes no --json, --publish or --loop.')
    if args.command == 'board' and (args.publish or args.loop):
        if not args.publish:
            raise Refusal('--loop goes with --publish.')
        from sessions_publish import run_publish
        return run_publish(root, env, now, loop=args.loop)
    if args.command == 'board':
        from sessions_board import run_board
        return run_board(root, env, now, as_json=getattr(args, 'json', False), brief=args.brief)
    if args.command == 'grants':
        from sessions_day import run_grants
        return run_grants(root, env, now)
    if args.command == 'roadmap':
        from sessions_roadmap import run_roadmap
        return run_roadmap(root, env, now)
    if args.command == 'go':
        from sessions_go import run_go
        return run_go(root, env, now, args.task, args.entry, needs=args.needs and args.needs.removeprefix('gpu:'))
    if args.command == 'mode':
        from sessions_autonomous import run_mode
        return run_mode(root, env, now, args.action, args.share, args.start, args.rewrite)
    if args.command == 'decided':
        from sessions_digest import run_decided
        return run_decided(root, env, now, args.text, args.where, args.taste, args.job)
    if args.command == 'asked-most':
        from sessions_digest import run_asked_most
        return run_asked_most(root, env, now, args.days)
    if args.command == 'digest':
        from sessions_digest import run_digest
        return run_digest(root, env, now, args.since)
    if args.command == 'plan':
        from sessions_advance import run_plan
        return run_plan(root, env, now, args.action or 'list', session=getattr(args, 'session', None),
                        count=getattr(args, 'count', None), tasks=getattr(args, 'tasks', None),
                        item=getattr(args, 'item', None), before=getattr(args, 'before', None))
    if args.command == 'tick':  # the mod's cycle; each part its own write scope (sessions_tick)
        from sessions_tick import run_tick
        return run_tick(root, env, now, pane=args.pane)
    if args.command == 'advance':
        from sessions_advance import run_advance
        return run_advance(root, env, now, as_json=args.json)
    if args.command == 'grant':
        from sessions_day import run_grant
        return run_grant(root, env, now, args.session, args.count, args.tasks)
    if args.command == 'halt':
        from sessions_halt import run_halt
        return run_halt(root, env, now, args.action, args.words, args.relayed, as_json=args.json)
    if args.command == 'park':
        from sessions_day import run_park
        return run_park(root, env, now, args.session, args.reason, args.until, args.off)
    if args.command == 'restore':
        from sessions_restore import run_restore
        return run_restore(root, env, now, args.dry_run, args.task, at_logon=args.at_logon)
    if args.command == 'day' and args.action == 'roll':
        from sessions_day import run_day_roll
        return run_day_roll(root, env, now, as_json=args.json)
    if args.command == 'day':
        from sessions_day import run_day
        return run_day(root, env, now, args.action, getattr(args, 'at_once', None), getattr(args, 'total', None),
                       getattr(args, 'unlimited', False), getattr(args, 'auto', None),
                       getattr(args, 'until', None), getattr(args, 'reason', None),
                       pace={'on': True, 'off': False}.get(getattr(args, 'pace', None) or ''))
    if args.command == 'budget':
        from sessions_usage import run_budget
        return run_budget(root, env, now, args.percent, args.resets_at, args.at)
    if args.command == 'usage' and args.fable:
        from sessions_usage import run_usage_fable
        return run_usage_fable(root, env, now)
    if args.command == 'permission':
        from sessions_mode import permission_denial
        denial = permission_denial(_hook_input())
        if denial:
            print(denial)
        return 0
    if args.command == 'key':
        from sessions_key import run_key
        return run_key(root, env, now, args.session, args.action)
    if args.command == 'fable':
        from sessions_fable import run_fable
        return run_fable(root, env, now, args.unattended, args.json, args.refresh,
                         hook=_hook_input() if args.hook else None)
    if args.command == 'usage':
        from sessions_usage import run_usage
        return run_usage(root, env, now, args.seven_day, args.seven_day_resets, args.five_hour, args.five_hour_resets)
    if args.command == 'agents':
        from sessions_usage import run_agents
        return run_agents(root, env, now, args.running)
    if args.command == 'requests':
        from sessions_usage import run_requests
        return run_requests(root, env, now)
    if args.command == 'account':
        from sessions_usage import run_account
        return run_account(root, env, now, args.words, args.plan, args.size, args.name, args.into, args.off)
    if args.command == 'external':
        from sessions_external import run_external
        return run_external(root, env, now, args.action, args.name, force=args.force)
    if args.command == 'send':
        from sessions_external import run_send
        return run_send(root, env, now, args.external, args.to, args.text, args.text_file)
    if args.command == 'inbox':
        from sessions_external import run_inbox
        return run_inbox(root, env, now, args.external, args.peek)
    if args.command == 'ag':
        from sessions_ag import run_ag
        return run_ag(root, env, now, args)
    if args.command == 'bridge':
        from sessions_bridge import run_bridge
        return run_bridge(Path.cwd(), args.apply)
    if args.command == 'pi':
        from sessions_pi import run_pi
        return run_pi(root, env, now, args)
    if args.command == 'gpu':
        from sessions_gpu import run_gpu
        return run_gpu(root, env, now, args)
    if args.command == 'privacy':
        from sessions_privacy import run_privacy
        return run_privacy(root, env, now, args)
    if args.command == 'store':
        from sessions_trust_cli import run_store
        return run_store(root, env, now, args)
    if args.command == 'trust':
        from sessions_trust_cli import run_trust
        return run_trust(root, env, now, args)
    if args.command == 'queue':
        from sessions_work import run_queue
        from sessions_labels import flags_of
        return run_queue(root, env, now, args.session, args.job, args.text_file, args.drop, project=args.project,
                         phase=args.phase, text=args.text, replaces=args.replaces, **flags_of(args))
    if args.command == 'job':
        from sessions_work import run_job
        return run_job(root, env, now, args.words, args.stage, args.title, args.merge, args.event_file, args.project,
                       args.phase, args.after, agent_seen=args.agent_seen, why=args.why,
                       not_repeat=args.not_repeat, replaces=args.replaces, unfold=args.unfold,
                       keep_current=args.keep_current, for_owner=args.for_owner, because=args.because,
                       to_triage=args.to_triage, owner=args.owner, refold=args.refold, handed_to=args.handed_to)
    if args.command == 'catch-up':
        from sessions_catch_up import run_catch_up
        return run_catch_up(root, env, now, args.handle, args.json, args.drop, args.why)
    if args.command == 'triage':
        from sessions_work import run_triage
        return run_triage(root, env, now, args.words, args.hints, args.why, args.done)
    if args.command == 'notes':
        from sessions_notes import run_notes
        return run_notes(root, env, now, args.all, args.for_session)
    if args.command == 'note':
        from sessions_notes import run_note, note_number
        return run_note(root, env, now, note_number(args.handle))
    if args.command == 'relabel':
        from sessions_relabel import run_relabel
        return run_relabel(root, env, now, args.handle, args.work, args.note, args.into)
    if args.command == 'close-ask':
        from sessions_board import run_close_ask
        return run_close_ask(root, env, now, args.session)
    if args.command == 'seen':
        from sessions_seen import run_seen
        return run_seen(root, env, now, args.session)
    if args.command == 'batch':
        from sessions_batch import run_batch_command
        return run_batch_command(Path.cwd(), Path(args.plan), args.lane_paths, args.task, args.range, args.repo,
                                 args.ready, args.from_task)
    if args.command == 'land':
        from sessions_land import run_land
        return run_land(Path.cwd(), args, env, now)
    if args.command == 'push-main':
        from sessions_push_main import run_push_main
        return run_push_main(Path.cwd(), env, args.protected_ok, args.dry_run, args.unproven_tests, now,
                             args.no_good, args.good_only, args.good_now, args.check_good)
    if args.command == 'push-rights':
        from sessions_push_rights import run_push_rights
        return run_push_rights(Path.cwd(), env, now, args.role, args.grant, args.revoke, args.protected_ok,
                               args.unproven_tests)
    if args.command == 'project':
        from sessions_project_commands import run_project
        return run_project(root, env, now, args.words, args.name, args.due, args.why, args.start, args.lead,
                           args.anyway, docs=args.docs, note=args.note, as_json=args.json, rank=args.rank)
    if args.command == 'projects':
        from sessions_project_commands import run_projects
        return run_projects(root, env, now, args.everything, as_json=args.json)
    if args.command == 'jobs':
        if args.stale:
            if args.everyone or args.closed or args.since is not None:
                raise Refusal('--stale goes alone: it lists every running session of the project.')
            from sessions_stale import run_stale_jobs
            return run_stale_jobs(root, env, now)
        from sessions_work import run_jobs
        return run_jobs(root, env, now, args.everyone, args.closed, args.since)
    if args.command == 'gates':
        from sessions_project_commands import run_gates
        return run_gates(root, env, now, args.patterns, args.clear)
    if args.command == 'space':
        action = getattr(args, 'space_action', None)
        from sessions_spaces import run_space
        return run_space(root, env, now, action, args.session if action == 'move' else getattr(args, 'name', None),
                         purpose=getattr(args, 'purpose', None), rename=getattr(args, 'rename', None),
                         sessions=getattr(args, 'members', None), folders=getattr(args, 'folders', None),
                         to=getattr(args, 'target', None), dry_run=getattr(args, 'dry_run', False))
    if args.command == 'survey':
        from sessions_spaces import run_survey
        return run_survey(root, env, args.days)
    if args.command == 'tidy':
        from sessions_setup import run_tidy
        return run_tidy(root, now, args.subagent_days, args.conversation_days, args.dry_run)
    if args.command == 'migrate':
        from sessions_setup import run_migrate
        return run_migrate(root, env, now, args.dry_run)
    if args.command == 'backup':
        from sessions_setup import run_backup
        return run_backup(root, env, now)
    if args.command == 'busy':
        from sessions_own_load import caller_load
        own = functools.partial(caller_load, root, env)
        if args.own:
            from sessions_busy import run_own
            return run_own(env, args.json, own)
        from sessions_busy import run_busy
        return run_busy(env, args.json, args.ignore_disk, own=None if args.json else own)  # --json: machine only
    if args.command == 'routes':
        from sessions_routes import run_routes
        return run_routes(env, Path.home(), now, args.fresh, args.json)
    if args.command == 'closed':
        from sessions_closed import run_closed
        return run_closed(root, env, now)
    if args.command == 'strays':
        from sessions_strays import run_strays
        return run_strays(args.json, args.stop)
    if args.command == 'raise':
        from sessions_raised import run_raise
        return run_raise(root, now, args.title, args.text_file)
    if args.command == 'raised':
        if args.post:  # a public GitHub write: the user's terminal only (F1)
            _terminal_only(env)
            from sessions_raised import post as post_raised
            return post_raised(root, Path(args.post))
        if args.refresh:
            from sessions_raised import refresh as refresh_raised
            refresh_raised(root, now)  # detached, nothing reads its output: the cache holds why it failed
            return 0
        from sessions_raised import run_raised
        return run_raised(root, now)
    if args.command == 'worktrees':
        from sessions_worktrees import run_worktrees
        return run_worktrees(Path.cwd(), now, args.clean, args.brief, args.into, args.names)
    if args.command == 'fanout':
        import sessions_fanout
        project, folder = project_root(Path.cwd()), Path(args.folder)
        if args.fanout_verb == 'check':
            return sessions_fanout.run_check(project, folder)
        return sessions_fanout.run_split(project, Path(args.list_file), folder)
    if args.command == 'rename-project':
        from sessions_rename import run_rename_project
        return run_rename_project(root, env, now, args.old, args.new, args.apply, args.history)
    if args.command == 'rename-names':
        from sessions_rename_names import run_rename_names
        return run_rename_names(project_root(Path.cwd()), args.projects_folder, args.from_prefix, args.to_prefix,
                                args.apply, args.json, only=args.project)
    if args.command == 'updates':
        from sessions_updates import run_updates
        return run_updates(root, now)
    if args.command == 'tokens':
        from sessions_tokens import run_tokens
        code = run_tokens(root, env, now, args)
        if args.weekly_checks:  # the detached scan only: a failure there is the next day's retry
            from sessions_updates import run_updates
            run_updates(root, now, weekly=True)
        return code
    if args.command == 'speed':
        from sessions_speed import run_speed
        return run_speed(root, env, now, args)
    if args.command == 'place-full':
        from sessions_place_full import run_place_full
        from sessions_tokens_jobs import working_project
        return run_place_full(working_project(), now, args.read)  # a worktree's main tree, as speed --roles reads
    if args.command == 'machine':
        from sessions_machine import run_machine
        return run_machine(env, now, args.places)
    if args.command == 'calls':
        return sessions_calls.run_calls(env, now, args.day, args.by)
    if args.command == 'export':
        from sessions_export import run_export
        return run_export(root, env, now, args.json, args.project, args.since, args.with_text)
    if args.command == 'snapshot':
        from sessions_export import run_snapshot
        return run_snapshot(root, env, now, args.folder, args.where)
    return run_check(root, env)


def _hook_input() -> str:
    """A hook's JSON on stdin; '' when there is none to read (the hook then says nothing)."""
    try:
        return sys.stdin.buffer.read().decode('utf-8-sig', 'replace')
    except (AttributeError, OSError, ValueError):
        return ''


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None,
         now: datetime | None = None) -> int:
    words = sys.argv[1:] if argv is None else list(argv)
    if words == ['background', '--hook']:
        from sessions_background import hook_main
        return hook_main(env, now)  # the script's own start takes this before the other parts load (review m8)
    if words[:1] in (['fable'], ['permission'], ['remote'], ['background']) and '--hook' in words:
        return _hook_main(words, env, now)
    return _main(words, env, now)


def _hook_main(argv: list[str], env: Mapping[str, str] | None, now: datetime | None) -> int:
    """`--hook` of fable, permission, remote (the Pi gate too), background: non-zero blocks, so any failure exits 0."""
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
    argv = accepted(argv)
    parser = build_parser(argv[0] if argv else None)
    args = parser.parse_args(argv)
    if args.command == 'setup' and args.staged_roles and '--staged-roles' not in argv:
        parser.error('spell out --staged-roles to choose a staged team')
    if args.command == 'setup' and args.resume_staged and '--resume-staged' not in argv:
        parser.error('spell out --resume-staged to reuse an empty state directory')
    if args.command == 'key' and args.session is not None and args.action is None:
        parser.error('key <session> needs on or off')
    if args.command == 'merge':
        from sessions_merge_text import merge_usage
        if (problem := merge_usage(args)) is not None:
            parser.error(problem)
    root = config_root(env)
    as_json = getattr(args, 'json', False)

    def say(text: str) -> None:
        """A failure's words: as `{"error": ...}` for `board --json`, whose reader parses every output."""
        print(json.dumps({'error': text}) if as_json else text)

    try:
        if args.command in CLOSING_VERBS:
            from sessions_shape_gate import before_close
            before_close(args, root, env)
        code = _in_scope(lambda: _dispatch(args, root, env, now))
        if getattr(args, 'pi_wait', None) is None:
            return code
        from sessions_pi import after_command
        return after_command(args, code)
    except Exception as error:  # noqa: BLE001 - failure_of names the ones with words; the rest raise as before
        from sessions_tick import failure_of
        failure = failure_of(error)
        if failure is None:
            raise
        say(failure[0])
        return failure[1]


def __getattr__(name: str) -> object:
    """Every part's names as sessions.<name>, as before the split (j207): the tests and any tool importing this."""
    import sessions_parser
    import sessions_parts  # every part, in its order: for the tests, never a command
    if name == '_PARTS':
        return sessions_parts.PARTS
    for part in (*sessions_parts.PARTS, sessions_parser, sessions_parts):  # the last two: names only the parser reads, the modules
        if name in vars(part):
            return vars(part)[name]
    raise AttributeError(f"module 'sessions' has no attribute {name!r}")


if __name__ == '__main__':
    with sessions_calls.recording(sys.argv[1:], os.environ, _STARTED) as call:
        call.exit = main()
    sys.exit(call.exit)
