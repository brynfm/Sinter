"""Public licence (owner decision 2026-12-05): root LICENSE = Apache-2.0 text; the extension's package says the same."""
import hashlib
import json

from helpers import ROOT

APACHE_2_0_SHA256 = 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'  # apache.org LICENSE-2.0.txt


def test_root_licence_is_the_apache_2_0_text():
    assert hashlib.sha256((ROOT / 'LICENSE').read_bytes()).hexdigest() == APACHE_2_0_SHA256


def test_extension_package_declares_apache_2_0():
    package = json.loads((ROOT / 'mods/sinter-extension/package.json').read_text(encoding='utf-8'))
    assert package['license'] == 'Apache-2.0'
