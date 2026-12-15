"""land's test run setting: whether one landing runs its tests, and why. `--tests on|off` wins; else on for a
pi/ branch (outside-written code), off at build stage (the push batch runs the full tier). Part of sessions.py, one
module per area."""

from __future__ import annotations

PI_BRANCH_PREFIX = 'pi/'
TESTS_CHOSEN = 'set by --tests'
OUTSIDE_WRITTEN = 'outside-written code'
BUILD_STAGE = 'build stage'
TESTS_OFF = 'off'  # the landing's `tests` field when the run was skipped
TESTS_OFF_TEXT = 'off at landing (push batch runs the full tier)'  # a `tests:` line's text for TESTS_OFF


def landing_tests_on(branch: str, choice: str | None) -> tuple[bool, str]:
    """(on, reason) for landing `branch`; choice = the `--tests` word, None when absent."""
    if choice in ('on', 'off'):
        return choice == 'on', TESTS_CHOSEN
    if branch.startswith(PI_BRANCH_PREFIX):
        return True, OUTSIDE_WRITTEN
    # the stage intensity rule goes here: a level above light turns the run on
    return False, BUILD_STAGE


def tests_shown(result: str, choice: str | None, reason: str) -> str:
    """A run's `tests:` text: its result, the reason added when the default turned the run on."""
    return result if choice is not None else f'{result} (on: {reason})'


def tests_text(field: str) -> str:
    """A stored `tests` field as a `tests:` line shows it."""
    return TESTS_OFF_TEXT if field == TESTS_OFF else field
