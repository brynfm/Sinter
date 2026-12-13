"""Synthetic studio records and disposable local output only. No editor or installer."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sinter_theme', ROOT / 'scripts/sinter_theme.py')
theme = importlib.util.module_from_spec(spec)
spec.loader.exec_module(theme)
PALETTE = json.loads((ROOT / 'mods/build/palette.json').read_bytes())


def sample(base='orbit'):
    return dict(version=1, id='custom-0123456789abcdef', name='Morning Sky', base=base,
                colors={r: values[base] for r, values in PALETTE['roles'].items()})


def raw(data):
    return json.dumps(data).encode()


class PackTests(unittest.TestCase):
    def test_all_bases_static_only(self):
        for base, desc in PALETTE['themes'].items():
            with self.subTest(base=base):
                item = sample(base)
                payload = raw(item)
                files = theme.render(payload)
                self.assertEqual(files, theme.render(payload))
                self.assertEqual(set(files), {'theme.vsix', 'theme.zed.json', 'theme.sinter.json'})
                self.assertEqual(files['theme.sinter.json'], payload)
                family = json.loads(files['theme.zed.json'])
                self.assertEqual(family['author'], '')
                [zed] = family['themes']
                self.assertEqual(zed['appearance'], desc['kind'])
                self.assertEqual(zed['name'], item['name'])
                self.assertEqual(zed['style']['editor.background'], item['colors']['ground'])
                self.assertEqual(zed['style']['syntax']['keyword']['color'], item['colors']['accent'])
                with zipfile.ZipFile(io.BytesIO(files['theme.vsix'])) as z:
                    self.assertIsNone(z.testzip())
                    self.assertCountEqual(z.namelist(), ['[Content_Types].xml', 'extension.vsixmanifest',
                                                        'extension/package.json', 'extension/themes/theme.json'])
                    types = ET.fromstring(z.read('[Content_Types].xml'))
                    self.assertEqual({n.get('Extension') for n in types}, {'json', 'vsixmanifest'})
                    manifest = ET.fromstring(z.read('extension.vsixmanifest'))
                    pkg = json.loads(z.read('extension/package.json'))
                    self.assertEqual(set(pkg), {'name', 'publisher', 'version', 'displayName', 'engines',
                                                'categories', 'contributes'})
                    identity = manifest.find('.//{*}Identity')
                    for key in ('Publisher', 'Version', 'Id'):
                        self.assertEqual(identity.get(key), pkg['name' if key == 'Id' else key.lower()])
                    [asset] = manifest.findall('.//{*}Asset')
                    self.assertEqual(asset.get('Path'), 'extension/package.json')
                    self.assertEqual(pkg['contributes'], {'themes': [{
                        'label': item['name'], 'path': './themes/theme.json',
                        'uiTheme': 'vs' if desc['kind'] == 'light' else 'vs-dark'}]})
                    editor = json.loads(z.read('extension/themes/theme.json'))
                    self.assertEqual(editor['type'], desc['kind'])
                    self.assertEqual(editor['name'], item['name'])
                    self.assertEqual(editor['colors']['editor.selectionBackground'], item['colors']['accent'] + '40')
                    self.assertNotIn('include', editor)
                    built = 'sinter' if base == 'sinter' else 'sinter-' + base
                    expected = ROOT / 'mods/sinter-extension/themes' / (built + '-color-theme.json')
                    self.assertEqual(editor, dict(json.loads(expected.read_bytes()), name=item['name']))

    def test_custom_values_are_used_verbatim(self):
        item = sample()
        item['colors']['accent'] = '#193b72'
        item['name'] = '7  Peaks'
        files = theme.render(raw(item))
        [zed] = json.loads(files['theme.zed.json'])['themes']
        self.assertEqual(zed['name'], '7  Peaks')
        self.assertEqual(zed['style']['text.accent'], '#193b72')
        with zipfile.ZipFile(io.BytesIO(files['theme.vsix'])) as z:
            self.assertEqual(json.loads(z.read('extension/themes/theme.json'))['colors']['focusBorder'], '#193b72')

    def test_malformed_inputs(self):
        good = raw(sample())
        for data in (b'null', b'[]', b'{}', b'['*1500, b'\xff', b'\xef\xbb\xbf'+good, good + b' '*4096,
                     good.replace(b'Morning', b'\\u004dorning'), good.replace(b'1,', b'1.0,'),
                     good.replace(b'1,', b'NaN,'), good.replace(b'1,', b'1,"version":1,'),
                     good.replace(b'"ground":', b'"ground":"#000000","ground":')):
            with self.assertRaises(ValueError):
                theme.render(data)
        for key, bad in [('version', True), ('id', 'custom-0123456789abcdeF'), ('name', ' Leading'),
                         ('name', 'Trail '), ('name', 'x'*41), ('name', 'Sw'), ('name', 'SInter   ORBIT'),
                         ('name', 'x&y'), ('name', 'x/y'), ('base', []), ('base', 'Dark'), ('id', None),
                         ('author', 'Test'), ('colors', []), ('colors', {}), ('main', 'run.js')]:
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                theme.render(raw(dict(sample(), **{key: bad})))
        for value in ('red', '#FFF', '#FFFFFFFF', '#00gg00', '#123456 ', 1, False, None):
            item = sample()
            item['colors']['accent'] = value
            with self.assertRaises(ValueError):
                theme.render(raw(item))
        item = sample()
        item['colors']['__proto__'] = '#111111'
        with self.assertRaises(ValueError):
            theme.render(raw(item))

    def test_contrast(self):
        self.assertEqual(len(theme.PAIRS), 63)
        for fg, bg, _ in theme.PAIRS:
            item = sample()
            item['colors'][fg] = item['colors'][bg]
            with self.subTest(fg=fg, bg=bg), self.assertRaisesRegex(ValueError, 'contrast'):
                theme.render(raw(item))


@unittest.skipUnless(sys.platform in ('linux', 'win32'), 'no local volume probe on this platform')
class DiskTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        # CI temp roots can themselves be beneath AppData. Only the fixture models user paths.
        parts = patch.object(theme, '_components', lambda p: p.relative_to(self.root).parts)
        parts.start()
        self.addCleanup(parts.stop)
        self.src = self.root / 'sample.json'
        self.src.write_bytes(raw(sample()))
        self.out = self.root / 'new pack'

    def run_cli(self, *args):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            result = theme.main([str(self.src), '--out', str(self.out), *args])
        self.assertNotIn('PRIVATE', log.getvalue())
        return result

    def test_dry_run_and_apply_once(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(list(self.root.iterdir()), [self.src])
        self.assertEqual(self.run_cli('--apply'), 0)
        before = {p.name:p.read_bytes() for p in self.out.iterdir()}
        self.assertEqual(before, theme.render(self.src.read_bytes()))
        self.assertNotEqual(self.run_cli('--apply'), 0)
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.out.iterdir()})

    def test_untrusted_or_low_contrast_no_writes(self):
        item = sample()
        item['colors']['queued'] = item['colors']['plot']
        for data in (b'{"x":"PRIVATE"}', raw(item)):
            self.src.write_bytes(data)
            self.assertNotEqual(self.run_cli('--apply'), 0)
            self.assertFalse(self.out.exists())

    def test_forbidden_or_missing_parent(self):
        for path in (self.root / '.config', self.root / 'AppData', self.root / 'absent'):
            if path.name != 'absent':
                path.mkdir()
            self.out = path / 'export'
            self.assertNotEqual(self.run_cli('--apply'), 0)
            self.assertFalse(self.out.exists())

    def test_disallowed_inputs(self):
        for name in ('settings.json', 'auth.json', 'other.txt'):
            self.src = self.root / name
            self.src.write_bytes(raw(sample()))
            self.assertNotEqual(self.run_cli('--apply'), 0)
            self.assertFalse(self.out.exists())

    def test_hardlink_symlink_or_other_reparse_point(self):
        original = Path.lstat
        for mode, links, attrs in ((stat.S_IFREG, 2, 0), (stat.S_IFLNK, 1, 0), (stat.S_IFREG, 1, 0x400)):
            def changed(path):
                if path == self.src:
                    return SimpleNamespace(st_mode=mode, st_nlink=links, st_ino=1, st_file_attributes=attrs)
                return original(path)

            with patch.object(Path, 'lstat', changed):
                self.assertNotEqual(self.run_cli('--apply'), 0)
                self.assertFalse(self.out.exists())

    def test_output_parent_link(self):
        path = self.root / 'link'
        path.mkdir()
        self.out = path / 'new'
        original = Path.lstat

        def reparse(p):
            if p == path:
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_ino=1, st_file_attributes=0x400)
            return original(p)

        with patch.object(Path, 'lstat', reparse):
            self.assertNotEqual(self.run_cli('--apply'), 0)
        self.assertFalse(self.out.exists())

    def test_abbreviated_apply_is_not_consent(self):
        with self.assertRaises(SystemExit) as refused:
            self.run_cli('--app')
        self.assertEqual(refused.exception.code, 2)
        self.assertFalse(self.out.exists())

    def test_existing_empty_directory_refused(self):
        self.out.mkdir()
        self.assertNotEqual(self.run_cli('--apply'), 0)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_partial_output_no_overwrite(self):
        create = theme._save

        def conflict(*args):
            (self.out / 'theme.vsix').write_bytes(b'untouched')
            create(*args)

        with patch.object(theme, '_save', conflict):
            self.assertNotEqual(self.run_cli('--apply'), 0)
        self.assertEqual((self.out / 'theme.vsix').read_bytes(), b'untouched')


if __name__ == '__main__':
    unittest.main()
