"""A fake CIDE folder and a fake home with its Claude config dir, for every cide test."""
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class World:
    def __init__(self, tmp: Path, home_name: str = 'home', cide_name: str = 'CIDE'):
        self.cide = tmp / cide_name
        self.home = tmp / home_name
        self.claude = self.home / '.claude'
        self.env = {'USERPROFILE': str(self.home), 'HOME': str(self.home)}
        self.claude.mkdir(parents=True)
        self.machine({'system': 'windows', 'root': '{home}/dev', 'python': 'python', 'skills': [],
                      'third_party': [], 'rules': ['one'], 'settings': {}})
        self.shared({})
        self.cide_file('rules/one.md', '# One\n\nText.\n')

    def _write(self, path: Path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode('utf-8') if isinstance(data, str) else data)
        return path

    def cide_file(self, rel, data):
        return self._write(self.cide / rel, data)

    def live_file(self, rel, data):
        return self._write(self.claude / rel, data)

    def live_bytes(self, rel):
        path = self.claude / rel
        return path.read_bytes() if path.is_file() else None

    def machine(self, data, name='home'):
        self.cide_file(f'machines/{name}.json', json.dumps(data))

    def shared(self, data):
        self.cide_file('settings/shared.json', json.dumps(data))

    def settings(self, data=None):
        path = self.claude / 'settings.json'
        if data is None:
            return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else None
        self._write(path, json.dumps(data, indent=2))

    def run(self, *argv, python_ok=True, now=None):
        import cide  # here, not at the top: cide.py arrives in Task 5
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cide.main(list(argv), env=self.env, cide_dir=self.cide, now=now,
                             python_ok=lambda command: python_ok)
        return code, out.getvalue()
