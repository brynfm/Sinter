"""D-F15: values the coordinator mod copies from sessions_base.py and sessions_external.py stay equal (one source
rule)."""
import re
from pathlib import Path

import sessions_base as base
import sessions_external as external

HOOKS = Path(__file__).resolve().parents[3] / 'mods' / 'coordinator' / 'hooks'


def text_in(file_name, constant):
    source = (HOOKS / file_name).read_text(encoding='utf-8')
    found = re.search(rf"^(?:export )?const {constant} = '([^'\n]*)'", source, re.M)
    assert found, f'{file_name}: no single-quoted `{constant}`'
    return found.group(1)


def number_in(file_name, constant):
    source = (HOOKS / file_name).read_text(encoding='utf-8')
    found = re.search(rf'^(?:export )?const {constant} = (\d+)\b', source, re.M)
    assert found, f'{file_name}: no numeric `{constant}`'
    return int(found.group(1))


def plans_in(file_name, constant):
    source = (HOOKS / file_name).read_text(encoding='utf-8')
    found = re.search(rf'^(?:export )?const {constant} = \[([^\]]*)\]', source, re.M)
    assert found, f'{file_name}: no list `{constant}`'
    return re.findall(r"'([^']+)'", found.group(1))


def test_a_filed_job_line_and_message_are_cut_at_the_same_lengths_in_the_mod_and_the_script():
    assert number_in('send.ts', 'JOB_LINE_MAX') == base.LINE_MAX
    assert number_in('send.ts', 'FILED_TEXT_MAX') == base.TEXT_MAX


def test_the_carry_on_for_cleared_outside_work_is_the_same_in_the_mod_and_the_script():
    # j58 final review N7: the text lives twice (decide.ts sends it); this pins the two equal
    assert text_in('decide.ts', 'EXTERNAL_CARRY_ON') == external.NUDGE


def test_a_window_is_at_its_limit_at_the_same_percent_in_the_mod_and_the_script():
    assert number_in('decide.ts', 'LIMIT_PERCENT') == base.LIMIT_PERCENT


def test_the_plans_with_no_five_hour_window_are_the_same_in_the_mod_and_the_script():
    # the mod's list = plan keys outside FIVE_HOUR_PLANS, plus the old key of each (stored or typed)
    without = {plan for plan in base.PLAN_SIZES if plan not in base.FIVE_HOUR_PLANS}
    expected = without | {old for old, new in base.OLD_PLANS.items() if new in without}
    assert set(plans_in('decide.ts', 'NO_FIVE_HOUR_PLANS')) == expected
