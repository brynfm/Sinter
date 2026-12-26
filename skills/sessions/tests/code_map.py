"""The parts whose change runs every sessions test. All parts, one line each: code_map.txt beside this file."""

# A change of one of these runs every sessions test: a guard, a record, privacy, messages or deleting stands on it, and
# the tests that would catch a fault reach it through the program, never naming it. conftest.py imports them, which is
# what makes the runner do so; a part it only stubs for the tests goes in stand_ins.py instead.
RUN_EVERY_TEST = (
    'outside_hook_high_water', 'outside_hook_honour', 'outside_hook_privacy', 'outside_hook_store', 'privacy_managed',
    'privacy_scan', 'role_identity', 'sessions_base', 'sessions_caller_proof', 'sessions_coordination',
    'sessions_directory', 'sessions_machine', 'sessions_pi_identity', 'sessions_pi_private', 'sessions_sender_check',
    'sessions_setup', 'sessions_store', 'sessions_trust_change', 'sessions_trust_floor', 'sessions_upgrade_log')
# Reached only through one of those: these run every test too.
AND_THROUGH_THEM = ('privacy_terms', 'privacy_text', 'sessions_listing', 'sessions_store_connection',
                    'sessions_store_undo', 'sessions_transcript')
