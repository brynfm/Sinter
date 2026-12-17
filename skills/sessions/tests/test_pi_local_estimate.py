"""Memory check before a model download: the budget per memory class, the context the estimate uses, the limits keys
it reads, the capacity reader's loader. No real GPU, drive or reader: conftest's seams raise."""

import json
import sys

import pytest

import sessions_busy
import sessions_pi_local_estimate as estimate
import sessions_pi_local_fit as fit
from sessions_base import Refusal

RECIPE_BYTES = 17_659_407_264  # evidence: the recipe's model file, 16.45 GiB
CARD_24 = 23.99  # evidence: this PC's card
RESERVE, FLOOR = 2.5, 40960  # shipped vramReserveGb, contextFloor
READER_MODULES = ('sinter_capacity_read', 'sinter_capacity')


def no_cards(monkeypatch, capacity):
    monkeypatch.setattr(sessions_busy, 'gpu_cards', lambda: None)
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: capacity)


def limits_file(tmp_path, monkeypatch, **values):
    data = {'schema': 1, 'diskFloorGb': 20, 'vramReserveGb': 2.5, 'othersVramMaxGb': 2.0, 'contextFloor': 40960,
            'contextStep': 4096, 'unifiedShare': 0.6, 'kvFactor': 1.1, 'contextGbPer32k': 1.0, **values}
    limits = tmp_path / 'local-limits.json'
    limits.write_text(json.dumps(data), encoding='utf-8')
    monkeypatch.setattr(fit, 'LIMITS_FILE', limits)


# -- the context and the budget -----------------------------------------------------------------------------------------


def test_recipe_at_128k_passes_on_24gb_card():
    memory = estimate.machine_memory(cards=[(CARD_24, 0.55)])
    assert estimate.estimate_gib(RECIPE_BYTES, estimate.STANDARD_CONTEXT) > CARD_24 - 2.5
    assert estimate.pre_download_refusal('recipe', RECIPE_BYTES, estimate.STANDARD_CONTEXT, memory) is None


def test_card_too_small_for_floor_refused_with_numbers():
    memory = estimate.machine_memory(cards=[(16.0, 0.5)])
    need = RECIPE_BYTES / 1024 ** 3 * 1.1 + 1.0 * FLOOR / 32768
    assert estimate.pre_download_refusal('recipe', RECIPE_BYTES, estimate.STANDARD_CONTEXT, memory) == (
        f'Does not fit: recipe needs ~{need:.2f} GiB at {FLOOR} context; dedicated memory allows 13.50 GiB '
        '(card 16.00 GiB - vramReserveGb 2.5).')


def test_no_reader_uses_asked_context(monkeypatch):
    no_cards(monkeypatch, {'memory': 'dedicated', 'capacityMiB': 24566})
    memory = estimate.machine_memory()
    assert (memory.kind, memory.gib, memory.fit_measures) == ('dedicated', 23.99, False)
    assert estimate.check_context(estimate.STANDARD_CONTEXT, memory) == estimate.STANDARD_CONTEXT
    refusal = estimate.pre_download_refusal('recipe', RECIPE_BYTES, estimate.STANDARD_CONTEXT, memory)
    assert refusal is not None and 'needs ~22.09 GiB at 131072 context' in refusal


def test_two_cards_uses_asked_context():
    memory = estimate.machine_memory(cards=[(12.0, 0.1), (CARD_24, 0.55)])
    assert (memory.gib, memory.fit_measures) == (CARD_24, False)
    assert estimate.check_context(estimate.STANDARD_CONTEXT, memory) == estimate.STANDARD_CONTEXT
    refusal = estimate.pre_download_refusal('recipe', RECIPE_BYTES, estimate.STANDARD_CONTEXT, memory)
    assert refusal is not None and 'at 131072 context' in refusal


def test_unified_uses_share(monkeypatch):
    no_cards(monkeypatch, {'memory': 'unified', 'capacityMiB': 32768})
    memory = estimate.machine_memory()
    assert (memory.kind, memory.gib, memory.fit_measures) == ('unified', 32.0, False)
    refusal = estimate.pre_download_refusal('recipe', RECIPE_BYTES, FLOOR, memory)  # 19.34 > 32 x 0.6
    assert refusal is not None and 'unified memory allows 19.20 GiB (RAM 32.00 GiB x unifiedShare 0.6)' in refusal
    assert estimate.pre_download_refusal('small', 10 * 1024 ** 3, FLOOR, memory) is None


def test_unknown_memory_refused(monkeypatch):
    no_cards(monkeypatch, {'memory': 'unknown', 'capacityMiB': None})
    memory = estimate.machine_memory()
    assert memory.kind == 'unknown'
    assert estimate.pre_download_refusal('recipe', RECIPE_BYTES, FLOOR, memory) == (
        f'Memory unknown ({memory.source}): give --memory-gb N, or stay Claude-only.')
    assert estimate.summary_line(memory) == f'memory: unknown ({memory.source})'


def test_given_memory_only_when_unknown():
    measured = estimate.machine_memory(cards=[(CARD_24, 0.55)])
    with pytest.raises(Refusal) as refused:
        estimate.memory_given(measured, 24)
    assert str(refused.value) == ('Memory is measured (dedicated 24.0 GiB, nvidia-smi): --memory-gb is only for '
                                  'unknown memory.')
    given = estimate.memory_given(estimate.Memory('unknown', None, estimate.READER_NOT_FOUND, False), 24)
    assert (given.kind, given.gib, given.fit_measures) == ('given', 24, False)
    assert estimate.summary_line(given) == 'memory 24 GB: given, not measured'


def test_given_memory_minus_reserve():
    given = estimate.memory_given(estimate.Memory('unknown', None, estimate.READER_NOT_FOUND, False), 24)
    refusal = estimate.pre_download_refusal('recipe', RECIPE_BYTES, estimate.STANDARD_CONTEXT, given)
    assert refusal is not None and 'given memory allows 21.50 GiB (--memory-gb 24 - vramReserveGb 2.5)' in refusal
    assert estimate.pre_download_refusal('recipe', RECIPE_BYTES, FLOOR, given) is None


# -- the limits keys ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize('key, value', [
    ('unifiedShare', 1.5), ('unifiedShare', 0), ('kvFactor', 0.5), ('kvFactor', None), ('contextGbPer32k', 0),
    ('contextGbPer32k', '1.0')])
def test_new_keys_checked_by_rule(tmp_path, monkeypatch, key, value):
    limits_file(tmp_path, monkeypatch, **{key: value})
    with pytest.raises(Refusal, match=key):
        fit.local_limit(key)


def test_bad_fit_key_never_stops_fetch_floor(tmp_path, monkeypatch):
    limits_file(tmp_path, monkeypatch, unifiedShare=1.5, kvFactor=0.5, contextGbPer32k='x')
    assert fit.local_limit('diskFloorGb') == 20
    assert fit.local_limit('contextFloor') == 40960  # only the asked key is checked
    limits_file(tmp_path, monkeypatch, unifiedShare=1)
    assert fit.local_limit('unifiedShare') == 1


# -- the capacity reader ------------------------------------------------------------------------------------------------


def test_capacity_seam_raises_in_tests():
    with pytest.raises(AssertionError, match='sessions_pi_local_estimate.CAPACITY'):
        estimate.machine_memory(cards=[])


@pytest.fixture
def fresh_reader_modules():
    for name in READER_MODULES:
        sys.modules.pop(name, None)
    yield
    for name in READER_MODULES:
        sys.modules.pop(name, None)


def fake_reader(folder):
    folder.mkdir(parents=True)
    (folder / 'sinter_capacity.py').write_text('ORIGIN = __file__\n', encoding='utf-8')
    (folder / 'sinter_capacity_read.py').write_text(
        'from sinter_capacity import ORIGIN\n\n\ndef sample():\n'
        "    return {'memory': 'unified', 'capacityMiB': 2048, 'origin': ORIGIN}\n", encoding='utf-8')


def test_capacity_loader_installed_layout(tmp_path, fresh_reader_modules):
    skill = tmp_path / 'skills' / 'sessions' / 'skill'
    fake_reader(skill / 'hardware')
    fake_reader(tmp_path / 'mods' / 'sinter-extension' / 'workspace')  # installed wins over a repo copy
    before = list(sys.path)
    sample = estimate.capacity_sample(here=skill)
    assert sys.path == before
    assert sample is not None and sample['origin'].startswith(str(skill / 'hardware'))
    assert estimate.machine_memory(cards=[], capacity=sample).kind == 'unified'


def test_capacity_loader_repo_layout(tmp_path, fresh_reader_modules):
    skill = tmp_path / 'skills' / 'sessions' / 'skill'
    skill.mkdir(parents=True)
    workspace = tmp_path / 'mods' / 'sinter-extension' / 'workspace'
    fake_reader(workspace)
    assert estimate.reader_folder(here=skill) is None  # FL-7: no sinter.py beside it, not the repo: never imported
    (tmp_path / 'sinter.py').write_text('', encoding='utf-8')
    before = list(sys.path)
    sample = estimate.capacity_sample(here=skill)
    assert sys.path == before
    assert sample is not None and sample['origin'].startswith(str(workspace))


def test_capacity_loader_other_layout_not_served_from_cache(tmp_path, fresh_reader_modules):
    first, second = (tmp_path / name / 'skills' / 'sessions' / 'skill' for name in ('one', 'two'))
    fake_reader(first / 'hardware')
    fake_reader(second / 'hardware')
    one, two = estimate.capacity_sample(here=first), estimate.capacity_sample(here=second)
    assert one is not None and one['origin'].startswith(str(first / 'hardware'))
    assert two is not None and two['origin'].startswith(str(second / 'hardware'))  # not the first call's cached module


def test_capacity_loader_missing_names_source(tmp_path, monkeypatch, fresh_reader_modules):
    skill = tmp_path / 'skills' / 'sessions' / 'skill'
    skill.mkdir(parents=True)
    before = list(sys.path)
    assert estimate.capacity_sample(here=skill) is None
    assert sys.path == before
    monkeypatch.setattr(estimate, 'CAPACITY', lambda: estimate.capacity_sample(here=skill))
    memory = estimate.machine_memory(cards=[])
    assert (memory.kind, memory.source) == ('unknown', 'capacity reader not found')
    assert 'capacity reader not found' in str(estimate.pre_download_refusal('recipe', RECIPE_BYTES, FLOOR, memory))
