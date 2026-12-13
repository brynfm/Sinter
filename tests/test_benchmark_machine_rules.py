"""Benchmark config roots are rule paths only inside permission rules."""
import json
from pathlib import Path

from sinterlib import placeholders


def test_benchmark_deny_uses_the_selected_config_folder(tmp_path, monkeypatch):
    machine = json.loads((Path(__file__).resolve().parents[1] / 'benchmark/machine.json').read_text(encoding='utf-8'))
    home, config = tmp_path / 'user', tmp_path / 'logs' / 'sessions'
    monkeypatch.setattr(placeholders, 'pi_state_rule_value', lambda env: '~/unused')
    values = placeholders.rule_values(machine, config, {'HOME': str(home)})
    values['claude'] = config.as_posix()
    raw = machine['settings']['permissions']
    rules = placeholders.expand(raw, values)
    assert rules['additionalDirectories'] == [config.as_posix()]
    form = placeholders.rule_form(config, home)
    assert rules['deny'] == [f'Read({form}/.credentials.json)', f'Read({form}/history*)']
    assert placeholders.unexpand(rules, values) == raw
    assert 'claude_rule' not in placeholders.PATH_PLACEHOLDERS
