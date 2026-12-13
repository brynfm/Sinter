"""j491. Check the published release pin without fetching or executing any third-party content."""
import unittest
from pathlib import Path

ENTRY = Path(__file__).resolve().parents[1] / 'skill' / 'tools' / 'archify.md'
TAG = 'v3.3.5'
SHA256 = '9bd02384334090925b39bd08475b08853969c123bd8d120e85eefcc11c903277'


class TestArchifyPin(unittest.TestCase):
    def test_archify_release_and_verification_before_copy(self):
        text = ENTRY.read_text(encoding='utf-8')
        setup = text.split('\n## Setup\n')[1].split('\n## Check\n')[0]
        release = 'https://github.com/tt-a1i/archify/releases'
        assert 'releases/latest' not in text and 'zipfile -e' not in text
        assert f'{release}/tag/{TAG}' in setup and f'{release}/expanded_assets/{TAG}' in setup
        steps = [f'{release}/download/{TAG}/archify.zip', 'For either route', 'On any error, stop',
                 "data = pathlib.Path('archify.zip').read_bytes()",
                 f"hashlib.sha256(data).hexdigest() == '{SHA256}' or sys.exit(",
                 'zipfile.ZipFile(io.BytesIO(data)).extractall()', '.claude/skills/archify/']
        positions = [setup.index(step) for step in steps]
        assert positions == sorted(positions)
        update = text.split('\n## Update\n')[1].split('\n## Remove\n')[0]
        assert 'tag and SHA-256 together' in update
        assert update.index('verification and unpacking') < update.index('replace the old skill folder')
