"""design_system_core: hashing, token names, manifest checks, verify, checkout detection."""
import importlib.util
import json

import pytest

from conftest import REPO
from design_system_core import (REQUIRED_TOKENS, Refused, content_hash, inside_cide_checkout, python_name,
                                read_manifest, verify)


def test_content_hash_ignores_crlf():
    assert content_hash(b'a\r\nb\n') == content_hash(b'a\nb\n')
    assert content_hash(b'a\nb\n') != content_hash(b'a\nc\n')


def test_python_name():
    assert python_name('--surface-ground') == 'SURFACE_GROUND'
    assert python_name('--font-size-1') == 'FONT_SIZE_1'


def test_required_tokens_are_d1s_37():
    assert len(REQUIRED_TOKENS) == 37
    assert len(set(REQUIRED_TOKENS)) == 37
    assert REQUIRED_TOKENS[0] == '--surface-ground'
    assert '--success-tint' in REQUIRED_TOKENS
    assert '--radius-2' in REQUIRED_TOKENS


@pytest.mark.parametrize('field, value', [('name', 'Acme'), ('version', '1.0'), ('platforms', {'ios': 'x.swift'})])
def test_read_manifest_refuses_bad_slug_semver_platform(sample, field, value):
    path = sample / 'design-system.json'
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest[field] = value
    path.write_text(json.dumps(manifest), encoding='utf-8')
    with pytest.raises(Refused) as caught:
        read_manifest(sample)
    assert field in str(caught.value)


def test_verify_names_a_changed_and_a_missing_file(sample):
    assert verify(sample) == []
    (sample / 'build' / 'design_tokens.py').write_text('# edited\n', encoding='utf-8')
    (sample / 'guidance' / 'tone.md').unlink()
    problems = verify(sample)
    assert any('build/design_tokens.py' in line and 'changed' in line for line in problems), problems
    assert any('guidance/tone.md' in line and 'missing' in line for line in problems), problems


def test_verify_names_missing_required_tokens(sample):
    path = sample / 'build' / 'tokens.css'
    text = path.read_text(encoding='utf-8').replace('--line-strong:', '--line-heavy:')
    path.write_text(text, encoding='utf-8')
    problems = verify(sample)
    assert any('--line-strong' in line and 'build/tokens.css' in line for line in problems), problems


def test_inside_cide_checkout(tmp_path):
    fake = tmp_path / 'fake'
    (fake / 'cidelib').mkdir(parents=True)
    (fake / 'cide.py').write_text('', encoding='utf-8')
    (fake / 'sub' / 'deeper').mkdir(parents=True)
    other = tmp_path / 'other'
    other.mkdir()
    assert inside_cide_checkout(fake / 'sub' / 'deeper')
    assert not inside_cide_checkout(other)


def test_hash_matches_make_themes():
    spec = importlib.util.spec_from_file_location('make_themes', REPO / 'mods' / 'build' / 'make_themes.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.content_hash(b'x\r\ny') == content_hash(b'x\r\ny')
