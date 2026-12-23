"""Every part of sessions.py in import order, and PARTS: where `sessions.<name>` looks a name up. Part of sessions.py,
one module per area."""

from __future__ import annotations

import sessions_store as store  # beside this script: the project's sessions database (spec 2026-10-15)
import outside_hook_process
import sessions_base
import sessions_transcript
import sessions_process_arguments
import sessions_process_chain
import sessions_decisions
import sessions_ask_items
import sessions_files
import sessions_agreement
import sessions_coordination
import sessions_outside_rows
import sessions_wake_file
import sessions_ag_rows
import sessions_pi_caller
import sessions_sender_verbs
import sessions_directory
import sessions_listing
import sessions_resolve
import sessions_park
import sessions_workload
import sessions_reopen
import sessions_mode
import sessions_claude_md
import sessions_state_dir
import sessions_setup
import sessions_project_commands
import sessions_ask_record
import sessions_handover
import sessions_ask
import sessions_fold
import sessions_forms
import sessions_labels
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
import sessions_chat_view
import sessions_progress
import sessions_board_jobs
import sessions_board_activity
import sessions_board_views
import sessions_board_text
import sessions_hosting
import sessions_board
import sessions_here
import sessions_tick
import sessions_reach
import sessions_publish
import sessions_decline
import sessions_ready
import sessions_roadmap
import sessions_go
import sessions_notes
import sessions_relabel
import sessions_autonomous
import sessions_digest
import sessions_routes
import sessions_restore
import sessions_advance
import sessions_spaces
import sessions_merge_files
import sessions_style
import sessions_check
import sessions_busy
import sessions_busy_top
import sessions_closed
import sessions_worktrees
import sessions_tokens_read
import sessions_raised
import sessions_gh_closed
import sessions_tokens
import sessions_tokens_jobs
import sessions_place_full
import sessions_speed
import sessions_speed_roles
import sessions_calls
import sessions_rename
import sessions_rename_names
import sessions_export
import sessions_lanes
import sessions_batch
import sessions_batch_ready
import sessions_land_tests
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
import sessions_push_main
import sessions_push_good
import sessions_pi_tree
import sessions_pi_board
import sessions_pi
import sessions_gpu
import sessions_pi_server_stop
import sessions_pi_lease
import sessions_pi_billing
import sessions_privacy
import sessions_trust_cli
import sessions_worktrees_pi  # noqa: F401  (a part: its tuple below)
import sessions_worktrees_landed  # noqa: F401  (a part: its tuple below)
import sessions_catch_up_git
import sessions_catch_up
import sessions_fanout

# Lowest first: a part imports (top level) only from those before it; the first part holding a name answers it.
PARTS = (outside_hook_process, sessions_base, sessions_transcript, sessions_process_arguments, sessions_process_chain,
         sessions_decisions, sessions_ask_items, sessions_files, sessions_agreement, sessions_coordination,
         sessions_outside_rows, sessions_wake_file, sessions_ag_rows, sessions_pi_caller, sessions_directory,
         sessions_listing, sessions_resolve, sessions_mode, sessions_claude_md, sessions_autonomous, sessions_routes,
         sessions_restore, sessions_park, sessions_workload, sessions_reopen, sessions_state_dir, sessions_setup,
         sessions_project_commands, sessions_day, sessions_usage, sessions_key, sessions_fable, sessions_external,
         sessions_outside, sessions_ask_record, sessions_handover, sessions_ask, sessions_digest,
         sessions_work, sessions_adopt, sessions_stale, sessions_busy, sessions_busy_top, sessions_closed,
         sessions_raised, sessions_tokens_read, sessions_tokens, sessions_tokens_jobs, sessions_advance, sessions_seen,
         sessions_merge_proof, sessions_merge_suggest,
         sessions_place_full,  # after merge_suggest: sessions.brief_line stays merge_suggest's (first holder)
         sessions_board_outside, sessions_chat_view, sessions_progress,
         sessions_board_jobs, sessions_board_activity, sessions_board_views, sessions_board_text, sessions_hosting,
         sessions_board, sessions_here, sessions_tick, sessions_reach, sessions_publish, sessions_decline, sessions_ready,
         sessions_roadmap, sessions_go,
         sessions_ag,  # after handover and go: sessions.run_status and run_go stay theirs (first holder)
         sessions_notes, sessions_relabel, sessions_spaces, sessions_merge_files, sessions_style, sessions_check,
         sessions_worktrees, sessions_rename, sessions_rename_names, sessions_speed, sessions_speed_roles,
         sessions_calls, sessions_export,
         sessions_lanes, sessions_batch, sessions_batch_ready, sessions_land_tests, sessions_land_state,
         sessions_land_run, sessions_land,
         sessions_merge, sessions_merge_fold, sessions_merge_check, sessions_merge_text, sessions_merge_apply,
         sessions_pi_state, sessions_pi_identity, sessions_pi_models, sessions_pi_job, sessions_pi_runner,
         sessions_pi_clone, sessions_room, sessions_outside_takeover, sessions_pi_session, sessions_pi_land,
         sessions_land_branch, sessions_push_main, sessions_push_good, sessions_pi_tree, sessions_pi_board, sessions_pi,
         sessions_worktrees_pi, sessions_worktrees_landed, sessions_pi_server_stop, sessions_pi_lease,
         sessions_pi_billing, sessions_catch_up_git, sessions_catch_up,
         sessions_fanout)
