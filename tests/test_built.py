"""The side bar's and the board page's generated JS against their TypeScript (spec
docs/2026-10-17-side-bar-typescript-design.md D7): mods/build/built.json records each output's hash and its inputs'.
Needs no compiler, so every machine catches a stale or hand-edited output."""
# testing-select: reads mods/coordinator/dashboard/**/*.js, mods/coordinator/dashboard/**/*.ts, mods/coordinator/roadmap/**/*.js, mods/coordinator/roadmap/**/*.ts, mods/sinter-extension/**/*.js, mods/sinter-extension/**/*.ts
import hashlib
import json
import re
from pathlib import Path

import pytest

from helpers import ROOT

MANIFEST = 'build/built.json'
SOURCE_FOLDERS = ('sinter-extension', 'coordinator/dashboard', 'coordinator/roadmap')
COMMAND = ('ELECTRON_RUN_AS_NODE=1 "<VS Code>/Code.exe" mods/build/build.mts from the Sinter root (Linux: '
           '/usr/share/code/code; or node mods/build/build.mts, Node >= 22.18)')
# The word any as a type: not a property access (Promise.any), part of a name, or a key/parameter name (any: 1).
ANY_TYPE = re.compile(r'(?<![\w$.])any(?![\w$])(?!\s*:)')
RUNTIME_MODULE_SYNTAX = re.compile(r'^\s*(import|export)\s')
GENERATED = '// Generated from '
# Every output's inputs hold these besides its own .ts and its folder's tsconfig.json (build.mts records them).
BUILD_INPUTS = ('build/build.mts', 'build/lib.mts', 'build/lock.json')
SKIPPED_FOLDERS = {'test', 'node_modules'}
# build.mts JOINED: outputs joined from their tsconfig's `files` parts (lib.mts joinParts), not one .ts each.
JOINED = ('coordinator/dashboard/app.js',)
HEADER_END = ' by mods/build/build.mts: edit the .ts and rebuild.'


def hash_text(text: str) -> str:
    """sha256 hex of the text with CRLF as LF; mods/build/lib.mts hashText is the same function."""
    return hashlib.sha256(text.replace('\r\n', '\n').encode('utf-8')).hexdigest()


def header(source_name: str) -> str:
    return f'{GENERATED}{source_name}{HEADER_END}'


def joined_parts(mods: Path, key: str, first_line: str):
    """The parts a joined output's header names, when its tsconfig's `files` lists each, in that order; else None.
    Type-only parts emit nothing, so the header may skip some."""
    if not (first_line.startswith(GENERATED) and first_line.endswith(HEADER_END)):
        return None
    files = json.loads(_read(mods / Path(key).parent / 'tsconfig.json') or '{}').get('files', [])
    names = first_line[len(GENERATED):-len(HEADER_END)].split(', ')
    places = [files.index(name) for name in names if name in files]
    return names if len(places) == len(names) and places == sorted(set(places)) else None


def blank_comments_and_strings(text: str) -> str:
    """Comments and string/template literals as spaces, newlines kept: the word "any" in prose is not a type."""
    out, i, n = [], 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two in ('//', '/*'):
            end = text.find('\n', i) if two == '//' else text.find('*/', i + 2) + 2
            end = n if end <= 1 or end == -1 else end
        elif text[i] in '\'"`':
            end, quote = i + 1, text[i]
            while end < n and text[end] != quote and not (quote != '`' and text[end] == '\n'):
                end += 2 if text[end] == '\\' else 1
            end = min(end + 1, n)
        else:
            out.append(text[i])
            i += 1
            continue
        out.append(''.join(c if c == '\n' else ' ' for c in text[i:end]))
        i = end
    return ''.join(out)


def _read(path: Path):
    return path.read_text(encoding='utf-8') if path.is_file() else None


def _swept(mods: Path, pattern: str):
    """Files under SOURCE_FOLDERS at any depth, test/ and node_modules/ left out."""
    for folder in SOURCE_FOLDERS:
        for path in sorted((mods / folder).rglob(pattern)):
            if not SKIPPED_FOLDERS & set(path.relative_to(mods / folder).parts[:-1]):
                yield path, path.relative_to(mods).as_posix()


def problems(mods: Path) -> list:
    """Every way the outputs disagree with their sources; empty = fresh."""
    found = []
    manifest = _read(mods / MANIFEST)
    outputs = json.loads(manifest)['outputs'] if manifest else {}
    listed = set()
    for key, entry in outputs.items():
        name = Path(key).stem
        source_key = Path(key).with_suffix('.ts').as_posix()
        for required in (source_key, (Path(key).parent / 'tsconfig.json').as_posix(), *BUILD_INPUTS):
            if required not in entry['inputs']:
                found.append(f'{key}: built.json does not list {required} among its inputs')
        text = _read(mods / key)
        if text is None:
            found.append(f'{key}: missing: run {COMMAND}')
            continue
        if hash_text(text) != entry['sha256']:
            found.append(f'{key} edited by hand: edit {name}.ts and rebuild')
        first_line = text.replace('\r\n', '\n').split('\n')[0]
        if key in JOINED:
            parts = joined_parts(mods, key, first_line)
            if parts is None:
                found.append(f'{key}: first line is not the generated header naming its tsconfig parts in order')
            else:
                texts = [_read(mods / Path(key).parent / part) for part in parts]
                # Each part's lines in place; the header, `(() => {`, 'use strict' and `})()` add four.
                expected = 4 + sum(len(part.replace('\r\n', '\n').split('\n')) for part in texts if part is not None)
                # Split on '\n' as the parts are: splitlines() also breaks at U+2028, U+0085, form feed in a literal.
                count = len(text.replace('\r\n', '\n').split('\n')) - 1  # the output ends with a newline
                if None not in texts and count != expected:
                    found.append(f'{key}: {count} lines for {expected} from its parts')
        elif first_line != header(f'{name}.ts'):
            found.append(f'{key}: first line is not the generated header')
        for number, line in enumerate(text.splitlines(), 1):
            if RUNTIME_MODULE_SYNTAX.match(line):
                found.append(f'{key}:{number}: runtime import/export in generated JS')
        source_text = _read(mods / source_key)
        # Type stripping keeps every line in place, and the header adds one.
        if (key not in JOINED and source_text is not None
                and len(text.splitlines()) != len(source_text.splitlines()) + 1):
            found.append(f'{key}: {len(text.splitlines())} lines for {len(source_text.splitlines())} in {source_key}')
        for source, digest in entry['inputs'].items():
            listed.add(source)
            source_text = _read(mods / source)
            if source_text is None or hash_text(source_text) != digest:
                found.append(f'stale: {source} changed since {key} was built: run {COMMAND}')
    for path, key in _swept(mods, '*.js'):
        if key not in outputs and path.read_text(encoding='utf-8').startswith(GENERATED):
            found.append(f'{key}: generated, but no build lists it: delete it, or run {COMMAND}')
    for path, key in _swept(mods, '*.ts'):
        if not path.name.endswith('.d.ts'):
            if key not in listed:
                found.append(f'{key}: not built: run {COMMAND}')
            blanked = blank_comments_and_strings(path.read_text(encoding='utf-8'))
            for number, line in enumerate(blanked.split('\n'), 1):
                if ANY_TYPE.search(line):
                    found.append(f'{key}:{number}: any type')
    return found


TS = 'const a: number = 1\n'
BUILD_FILES = ('sinter-extension/tsconfig.json', 'build/build.mts', 'build/lib.mts', 'build/lock.json')


def built_tree(tmp: Path, ts=TS, js=None, extra_inputs=()) -> Path:
    """mods/ holding sinter-extension/x.ts, its x.js (the source's own lines unless given) and a built.json that says
    they match, with the inputs every output lists."""
    mods = tmp / 'mods'
    for name in BUILD_FILES:
        (mods / name).parent.mkdir(parents=True, exist_ok=True)
        (mods / name).write_text('{}\n', encoding='utf-8', newline='\n')
    board = mods / 'sinter-extension'
    (board / 'x.ts').write_text(ts, encoding='utf-8', newline='\n')
    (board / 'x.js').write_text(f"{header('x.ts')}\n{ts if js is None else js}", encoding='utf-8', newline='\n')
    rebuild_manifest(mods, extra_inputs)
    return mods


def rebuild_manifest(mods: Path, extra_inputs=(), leave_out=()):
    names = [key for key in ('sinter-extension/x.ts', *BUILD_FILES, *extra_inputs) if key not in leave_out]
    inputs = {key: hash_text(_read(mods / key)) for key in names}
    output = {'sha256': hash_text(_read(mods / 'sinter-extension/x.js')), 'inputs': inputs}
    (mods / MANIFEST).write_text(json.dumps({'outputs': {'sinter-extension/x.js': output}}), encoding='utf-8')


def test_fresh_pair_passes(tmp_path):
    assert problems(built_tree(tmp_path)) == []


JOINED_KEY = 'coordinator/dashboard/app.js'


def joined_tree(tmp: Path, header_line=None, drop_line=False) -> Path:
    """mods/ holding the board page as parts (types.ts emits nothing; a.ts and app.ts joined into app.js as build.mts
    joinParts writes it) and a built.json that says they match."""
    mods = tmp / 'mods'
    for name in BUILD_INPUTS:
        (mods / name).parent.mkdir(parents=True, exist_ok=True)
        (mods / name).write_text('{}\n', encoding='utf-8', newline='\n')
    page = mods / 'coordinator' / 'dashboard'
    page.mkdir(parents=True)
    sources = {'types.ts': 'type N = number\n', 'a.ts': 'const a: N = 1\n', 'app.ts': 'const b = a + 1\n'}
    (page / 'tsconfig.json').write_text(json.dumps({'files': list(sources)}) + '\n', encoding='utf-8', newline='\n')
    for name, text in sources.items():
        (page / name).write_text(text, encoding='utf-8', newline='\n')
    body = ['const a    = 1', '', 'const b = a + 1', ''][:3 if drop_line else 4]
    lines = [header_line or header('a.ts, app.ts'), '(() => {', "'use strict'", *body, '})()', '']
    (page / 'app.js').write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    inputs = [f'coordinator/dashboard/{name}' for name in (*sources, 'tsconfig.json')] + list(BUILD_INPUTS)
    output = {'sha256': hash_text(_read(page / 'app.js')),
              'inputs': {key: hash_text(_read(mods / key)) for key in inputs}}
    (mods / MANIFEST).write_text(json.dumps({'outputs': {JOINED_KEY: output}}), encoding='utf-8')
    return mods


def test_joined_output_passes(tmp_path):
    assert problems(joined_tree(tmp_path)) == []


def test_joined_output_missing_a_line_named(tmp_path):
    assert problems(joined_tree(tmp_path, drop_line=True)) == [f'{JOINED_KEY}: 7 lines for 8 from its parts']


@pytest.mark.parametrize('names', ['a.ts, b.ts', 'app.ts, a.ts'])
def test_joined_header_naming_parts_out_of_its_tsconfig_named(tmp_path, names):
    found = problems(joined_tree(tmp_path, header_line=header(names)))
    assert found == [f'{JOINED_KEY}: first line is not the generated header naming its tsconfig parts in order']


def test_hand_edited_output_named(tmp_path):
    mods = built_tree(tmp_path)
    with open(mods / 'sinter-extension/x.js', 'a', encoding='utf-8', newline='\n') as js:
        js.write('a = 2\n')
    assert [p for p in problems(mods) if 'x.js edited by hand: edit x.ts and rebuild' in p]


def test_stale_input_named_with_command(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/x.ts').write_text('const a: number = 2\n', encoding='utf-8')
    found = problems(mods)
    assert len(found) == 1 and 'stale' in found[0] and 'mods/build/build.mts' in found[0]


def test_crlf_checkout_still_fresh(tmp_path):
    mods = built_tree(tmp_path)
    for path in [mods / 'sinter-extension/x.ts', mods / 'sinter-extension/x.js', mods / MANIFEST]:
        path.write_bytes(path.read_bytes().replace(b'\n', b'\r\n'))
    assert problems(mods) == []


def test_unlisted_ts_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/y.ts').write_text('export type Y = string\n', encoding='utf-8')
    found = problems(mods)
    assert len(found) == 1 and 'sinter-extension/y.ts: not built' in found[0]


def test_unlisted_ts_without_manifest_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / MANIFEST).unlink()
    (mods / 'sinter-extension/x.js').unlink()
    found = problems(mods)
    assert len(found) == 1 and 'sinter-extension/x.ts: not built' in found[0]


def test_missing_header_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/x.js').write_text(f'{TS}\n', encoding='utf-8', newline='\n')
    rebuild_manifest(mods)
    assert [p for p in problems(mods) if 'sinter-extension/x.js: first line is not the generated header' in p]


def test_any_type_named(tmp_path):
    mods = built_tree(tmp_path, ts='let v: any = 1\n')
    assert [p for p in problems(mods) if 'sinter-extension/x.ts:1: any type' in p]


def test_any_in_comment_passes(tmp_path):
    mods = built_tree(tmp_path, ts="// time only: any seven days\nconst s = 'as any'\nconst t = `<any>`\n")
    assert problems(mods) == []


def test_runtime_module_syntax_named(tmp_path):
    mods = built_tree(tmp_path, ts='const y = 1\n', js="import x from 'y'\n")
    assert [p for p in problems(mods) if 'sinter-extension/x.js:2: runtime import/export' in p]


def test_missing_output_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/x.js').unlink()
    assert [p for p in problems(mods) if 'sinter-extension/x.js: missing' in p]


@pytest.mark.parametrize('declaration', ['let v: Record<string, any> = {}', 'let f: () => any', 'let u: string | any',
                                         'let m: Map<any, string>', 'let w: any[]', 'let c = 1 as any'])
def test_any_forms_named(tmp_path, declaration):
    mods = built_tree(tmp_path, ts=f'{declaration}\n')
    assert [p for p in problems(mods) if 'sinter-extension/x.ts:1: any type' in p]


def test_any_word_in_code_passes(tmp_path):
    mods = built_tree(tmp_path, ts='const p = Promise.any([])\nconst o = { any: 1 }\n')
    assert problems(mods) == []


def test_unlisted_ts_in_subfolder_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/sub').mkdir()
    (mods / 'sinter-extension/sub/z.ts').write_text('export type Z = 1\n', encoding='utf-8')
    assert [p for p in problems(mods) if 'sinter-extension/sub/z.ts: not built' in p]


def test_orphan_output_named(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/old.js').write_text(f"{header('old.ts')}\nconst o = 1\n", encoding='utf-8')
    found = problems(mods)
    assert len(found) == 1 and 'sinter-extension/old.js: generated, but no build lists it' in found[0]


def test_plain_js_passes(tmp_path):
    mods = built_tree(tmp_path)
    (mods / 'sinter-extension/vendor.js').write_text('// not generated\n', encoding='utf-8')
    assert problems(mods) == []


@pytest.mark.parametrize('name', ['sinter-extension/x.ts', *BUILD_FILES])
def test_missing_required_input_named(tmp_path, name):
    mods = built_tree(tmp_path)
    rebuild_manifest(mods, leave_out=(name,))
    assert [p for p in problems(mods) if f'does not list {name} among its inputs' in p]


def test_line_count_mismatch_named(tmp_path):
    mods = built_tree(tmp_path, js=f'{TS}extra = 1\n')
    assert [p for p in problems(mods) if 'sinter-extension/x.js: 3 lines for 1 in sinter-extension/x.ts' in p]


def test_repo_is_fresh():
    assert problems(ROOT / 'mods') == []
