"""stacks.py: shipped stacks merged with one organisation folder; `index` and `show` (spec
docs/2026-12-11-j460-org-stacks-design.md). Confined: temp config, temp home, temp org folders, env var cleared."""
import errno
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / 'skill'
sys.path.insert(0, str(SKILL))
import stacks  # noqa: E402

ENV = 'SINTER_ORG_STACKS'
BACKSLASH = chr(92)
SHIPPED_TEXT = (SKILL / 'INDEX.md').read_text(encoding='utf-8')
SHIPPED_LINES = [line for line in SHIPPED_TEXT.splitlines() if line.startswith('- [')]
LONGEST = max(len(line.split(': ', 1)[1]) for line in SHIPPED_LINES)
COLLAPSED = 'warning: 1 organisation entries fail check: run stacks.py check'


@pytest.fixture(autouse=True)
def config(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    folder = tmp_path / 'config'
    folder.mkdir()
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('CLAUDE_CONFIG_DIR', str(folder))
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('USERPROFILE', str(home))
    return folder


def piece(name, realm='web', status='suggested', description='An example piece.', kind='piece'):
    proven_by = 'a project' if status in ('proven', 'tried') else ''
    return (f'---\nname: {name}\nkind: {kind}\nrealm: {realm}\nstatus: {status}\nproven_by: {proven_by}\n'
            f'description: {description}\n---\n\n## Pick it when\n\n- x\n\n## Pros\n\n- x\n\n## Cons\n\n- x\n\n'
            '## Lessons\n\n- x\n\n## Proven by\n\n## Instead\n\n- x\n')


def stack(name, realm='web', status='suggested', description='An example stack.'):
    return (f'---\nname: {name}\nkind: stack\nrealm: {realm}\nstatus: {status}\nproven_by:\n'
            f'description: {description}\n---\n\n## Pick it when\n\n- x\n\n## Not for\n\n- x\n\n'
            '## Pieces\n\n- [python](../pieces/python.md): x\n\n## Sessions\n\n- one session (suggested): x\n\n'
            '## Tools\n\n- a tool (suggested): x\n\n## Proven by\n\n## Gaps\n\n- x\n')


def org(root: Path, label='Example Org', hide=(), raw=None) -> Path:
    """An organisation folder: org.json (label None and no hide = none), stacks/ and pieces/ ready."""
    for kind_folder in ('stacks', 'pieces'):
        (root / kind_folder).mkdir(parents=True, exist_ok=True)
    if raw is not None:
        (root / 'org.json').write_bytes(raw.encode('utf-8'))
    elif label is not None or hide:
        data = {'hide': list(hide)}
        if label is not None:
            data['name'] = label
        (root / 'org.json').write_bytes(json.dumps(data).encode('utf-8'))
    return root


def put(root: Path, kind_folder: str, name: str, text=None) -> Path:
    path = root / kind_folder / f'{name}.md'
    if text is None:
        text = piece(name) if kind_folder == 'pieces' else stack(name)
    path.write_bytes(text.encode('utf-8') if isinstance(text, str) else text)
    return path


def link_folder(target: Path, link: Path) -> None:
    """A folder symlink; on Windows without symlink rights a junction (resolve() follows both); else skip."""
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError:
        if sys.platform != 'win32':
            pytest.skip('symlinks need rights here')
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def machine_list(config: Path, value: str) -> None:
    (config / 'sinter').mkdir(exist_ok=True)
    (config / 'sinter' / 'stacks.json').write_text(json.dumps({'org': value}), encoding='utf-8')


def entry_lines(text):
    return [line for line in text.splitlines() if line.startswith('- [')]


def warnings(text):
    return [line for line in text.splitlines() if line.startswith('warning:')]


def index():
    return stacks.index_text(os.environ)


def test_no_source_index_equals_shipped_index():
    text = index()
    assert text.splitlines()[0] == 'Stacks index: shipped'
    assert entry_lines(text) == SHIPPED_LINES
    assert warnings(text) == []


def test_env_beats_machine_list(tmp_path, monkeypatch, config):
    first = org(tmp_path / 'first')
    put(first, 'pieces', 'first-one')
    second = org(tmp_path / 'second')
    put(second, 'pieces', 'second-one')
    machine_list(config, str(second))
    text = index()
    assert 'org:pieces/second-one.md' in text and 'first-one' not in text
    assert '(machine list, ' in text.splitlines()[0]
    monkeypatch.setenv(ENV, str(first))
    text = index()
    assert 'org:pieces/first-one.md' in text and 'second-one' not in text
    header = text.splitlines()[0]
    assert f'(env SINTER_ORG_STACKS, {first.as_posix()})' in header
    assert header.endswith(f'; machine list {second.as_posix()} ignored')
    source = stacks.org_source(os.environ)
    assert source.kind == 'env SINTER_ORG_STACKS' and source.folder == first and source.ignored


def test_tilde_and_windows_paths(tmp_path, monkeypatch):
    folder = org(tmp_path / 'home' / 'org')
    put(folder, 'pieces', 'home-one')
    monkeypatch.setenv(ENV, '~/org')
    assert stacks.org_source(os.environ).folder == folder
    assert 'org:pieces/home-one.md' in index()
    if sys.platform != 'win32':
        return
    forward = stacks.org_source({ENV: 'C:/x/org/'}).folder
    back = stacks.org_source({ENV: BACKSLASH.join(['C:', 'x', 'org'])}).folder
    assert forward == back


def test_refused_inside_config_and_sinter_checkout(tmp_path, monkeypatch, config):
    checkout = tmp_path / 'checkout'
    (checkout / 'sinterlib').mkdir(parents=True)
    (checkout / 'sinter.py').write_text('', encoding='utf-8')
    for folder in (org(config / 'skills' / 'stacks' / 'x'), org(checkout / 'sub' / 'org')):
        put(folder, 'pieces', 'refused-one')
        assert stacks.refused(folder, os.environ)
        for use_env in (True, False):
            if use_env:
                monkeypatch.setenv(ENV, str(folder))
            else:
                monkeypatch.delenv(ENV)
                machine_list(config, str(folder))
            text = index()
            assert 'refused-one' not in text
            assert entry_lines(text) == SHIPPED_LINES
            assert len(warnings(text)) == 1 and folder.as_posix() in warnings(text)[0]
        (config / 'sinter' / 'stacks.json').unlink()
    if sys.platform == 'win32':  # a drive letter in the other case is the same folder
        folder = config / 'skills' / 'stacks' / 'x'
        text = str(folder)
        swapped = Path(text[0].swapcase() + text[1:])
        assert stacks.refused(swapped, os.environ)


def test_missing_folder_header_note_not_warning(tmp_path, monkeypatch, config):
    for use_env in (True, False):
        if use_env:
            monkeypatch.setenv(ENV, str(tmp_path / 'nowhere'))
        else:
            monkeypatch.delenv(ENV)
            machine_list(config, str(tmp_path / 'unmounted'))
        text = index()
        assert 'organisation folder not on this machine' in text.splitlines()[0]
        assert warnings(text) == []
        assert entry_lines(text) == SHIPPED_LINES
        assert stacks.load(os.environ)[4] == 'organisation folder not on this machine'
        assert stacks.main(['index']) == 0


def test_hidden_shipped_absent_and_org_marked(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org', hide=['vercel', 'no-such-entry'])
    put(folder, 'pieces', 'org-hosting', piece('org-hosting', status='tried'))
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    lines = text.splitlines()
    assert lines[0] == (f'Stacks index: shipped + organisation "Example Org" (env SINTER_ORG_STACKS, '
                        f'{folder.as_posix()}), 1 shipped hidden')
    assert '[vercel]' not in text
    org_line = '- [org-hosting](org:pieces/org-hosting.md) piece, org, tried: An example piece.'
    assert org_line in lines
    position = lines.index(org_line)
    web_and_after = SHIPPED_TEXT.split('\n## web\n', 1)[1].split('\n## ', 1)
    web = [line for line in web_and_after[0].splitlines() if line.startswith('- [') and '[vercel]' not in line]
    next_heading = '## ' + web_and_after[1].splitlines()[0]
    assert lines[position - 1] == web[-1] and lines[position + 2] == next_heading
    kept = [line for line in SHIPPED_LINES if '[vercel]' not in line]
    cut = kept.index(web[-1]) + 1
    assert entry_lines(text) == kept[:cut] + [org_line] + kept[cut:]
    assert len(warnings(text)) == 1 and 'no-such-entry' in warnings(text)[0]
    hidden = stacks.load(os.environ)[1]
    assert hidden == {'vercel'}


def test_realm_emptied_by_hides_drops_its_heading(tmp_path, monkeypatch):
    desktop = [line.split(']')[0][3:] for line in SHIPPED_TEXT.split('## desktop')[1].split('## ')[0].splitlines()
               if line.startswith('- [')]
    folder = org(tmp_path / 'org', hide=desktop)
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert '## desktop' not in text and '## game' in text
    assert f'{len(desktop)} shipped hidden' in text.splitlines()[0]


def test_clash_with_shipped_name_skipped_with_warning(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'python')
    put(folder, 'pieces', 'own-one')
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'org:pieces/python.md' not in text and 'org:pieces/own-one.md' in text
    assert [line for line in entry_lines(text) if line.startswith('- [python]')] == \
        [line for line in SHIPPED_LINES if line.startswith('- [python]')]
    assert len(warnings(text)) == 1 and 'python' in warnings(text)[0]


def test_broken_entry_collapsed_warning(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'good-one')
    put(folder, 'pieces', 'broken-one', '---\nname: broken-one\nthis line has no key\n---\nbody\n')
    put(folder, 'pieces', 'loose-one', '---\nname: loose-one\nkind: piece\nrealm: tools\nstatus: tried\n'
                                       'proven_by: a project\ndescription: Sections missing.\n---\n\nbody\n')
    put(folder, 'pieces', 'stem-one', piece('other-name'))
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'org:pieces/good-one.md' in text and 'org:pieces/loose-one.md' in text
    assert 'broken-one' not in '\n'.join(entry_lines(text)) and 'other-name' not in text.split('warning:')[0]
    found = warnings(text)
    assert len(found) == 3 and found[-1] == COLLAPSED
    assert any('broken-one.md' in line for line in found) and any('stem-one.md' in line for line in found)


def test_bounds(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'huge-one', piece('huge-one') + 'x' * 300_000)
    put(folder, 'pieces', 'long-one', piece('long-one', description='a' * (LONGEST + 500)))
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'huge-one' in '\n'.join(warnings(text)) and 'org:pieces/huge-one.md' not in text
    long_line = next(line for line in entry_lines(text) if line.startswith('- [long-one]'))
    assert long_line.split(': ', 1)[1] == 'a' * LONGEST
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'evil.md').write_bytes(piece('evil').encode('utf-8'))
    escaping = org(tmp_path / 'escaping')
    (escaping / 'pieces').rmdir()
    link_folder(outside, escaping / 'pieces')  # the kind folder itself leads out of the organisation folder
    monkeypatch.setenv(ENV, str(escaping))
    text = index()
    assert 'org:pieces/evil.md' not in text and any('evil.md' in line for line in warnings(text))


def test_entry_file_linking_outside_is_skipped(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'kept-one')
    outside = tmp_path / 'evil.md'
    outside.write_bytes(piece('evil').encode('utf-8'))
    try:
        os.symlink(outside, folder / 'pieces' / 'evil.md')
    except OSError:
        pytest.skip('file symlinks need rights here (a junction cannot link a file)')
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'org:pieces/kept-one.md' in text and 'org:pieces/evil.md' not in text
    assert len(warnings(text)) == 1 and 'evil.md' in warnings(text)[0]


def test_org_folder_os_error_is_one_warning(tmp_path, monkeypatch, capsys):
    folder = org(tmp_path / 'org', hide=['vercel'])
    put(folder, 'pieces', 'io-one')
    monkeypatch.setenv(ENV, str(folder))
    for method in ('is_dir', 'resolve'):  # a stale or unmounted network folder: EIO from stat or resolve
        original = getattr(Path, method)

        def failing(self, *args, _original=original, **kwargs):
            if self == folder:
                raise OSError(errno.EIO, 'Input/output error')
            return _original(self, *args, **kwargs)
        monkeypatch.setattr(Path, method, failing)
        assert stacks.main(['index']) == 0, method
        text = capsys.readouterr().out
        assert entry_lines(text) == SHIPPED_LINES, method
        assert len(warnings(text)) == 1 and folder.as_posix() in warnings(text)[0], method
        monkeypatch.setattr(Path, method, original)


def test_unusable_env_falls_back_to_machine_list(tmp_path, monkeypatch, config):
    listed = org(tmp_path / 'listed')
    put(listed, 'pieces', 'listed-one')
    machine_list(config, str(listed))
    inside = org(config / 'inside')
    put(inside, 'pieces', 'inside-one')
    for value, shown in (('relative/org', 'relative/org'), (str(inside), inside.as_posix())):
        monkeypatch.setenv(ENV, value)
        text = index()
        assert 'org:pieces/listed-one.md' in text and 'inside-one' not in text, value
        assert '(machine list, ' in text.splitlines()[0], value
        assert len(warnings(text)) == 1 and shown in warnings(text)[0], value


def test_label_capped_and_control_characters_stripped(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org', label='\x1b[1m' + 'L' * (LONGEST + 100), hide=['vercel'])
    put(folder, 'pieces', 'esc-one', piece('esc-one', description='Red \x1b[31mtext\x07 here.\x7f'))
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    label = re.search(r'organisation "(.*)" \(', text.splitlines()[0]).group(1)
    assert len(label) == LONGEST and label.startswith('[1mL')
    assert '- [esc-one](org:pieces/esc-one.md) piece, org, suggested: Red [31mtext here.' in text.splitlines()
    assert not re.search('[\x00-\x08\x0b-\x1f\x7f]', text)
    assert stacks.show('vercel', os.environ)[2] == f'hidden by {label}\n'


def test_vanishing_file_is_warning(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'kept-one')
    put(folder, 'pieces', 'gone-one')
    original = stacks.read_text

    def vanishing(path):
        if path.name == 'gone-one.md':
            raise FileNotFoundError(path)
        return original(path)
    monkeypatch.setattr(stacks, 'read_text', vanishing)
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'org:pieces/kept-one.md' in text and 'org:pieces/gone-one.md' not in text
    assert len(warnings(text)) == 1 and 'gone-one.md' in warnings(text)[0]


def test_show_org_shipped_hidden_unknown(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org', hide=['vercel'])
    put(folder, 'pieces', 'org-hosting')
    monkeypatch.setenv(ENV, str(folder))
    code, out, err = stacks.show('org-hosting', os.environ)
    assert code == 0 and 'name: org-hosting' in out and err == ''
    code, out, err = stacks.show('python', os.environ)
    shipped = (SKILL / 'pieces' / 'python.md').read_text(encoding='utf-8-sig').replace('\r\n', '\n')
    assert code == 0 and out == shipped and err == ''
    code, out, err = stacks.show('vercel', os.environ)
    assert code == 0 and 'name: vercel' in out and 'hidden by Example Org' in err
    assert stacks.show('nope', os.environ)[0] == 2
    for bad in ('../x', 'x/../../y', 'x.md', '', 'Python'):
        code, out, err = stacks.show(bad, os.environ)
        assert code == 2 and out == '' and err, bad


def test_index_exit_zero_with_bad_org_json(tmp_path, monkeypatch, capsys):
    folder = org(tmp_path / 'labelled-folder', raw='{not json')
    put(folder, 'pieces', 'still-listed')
    monkeypatch.setenv(ENV, str(folder))
    assert stacks.main(['index']) == 0
    text = capsys.readouterr().out
    assert 'organisation "labelled-folder"' in text.splitlines()[0]
    assert 'org:pieces/still-listed.md' in text and '[vercel]' in text
    assert len(warnings(text)) == 1 and 'org.json' in warnings(text)[0]


def test_paths_both_sources(tmp_path, monkeypatch, config):
    folder = org(tmp_path / 'home' / 'org')
    put(folder, 'pieces', 'path-one')
    for value in ('~/org', str(folder), folder.as_posix() + '/'):
        monkeypatch.setenv(ENV, value)
        assert 'org:pieces/path-one.md' in index(), value
        monkeypatch.delenv(ENV)
        machine_list(config, value)
        assert 'org:pieces/path-one.md' in index(), value
        (config / 'sinter' / 'stacks.json').unlink()
    monkeypatch.setenv(ENV, 'relative/org')
    text = index()
    assert text.splitlines()[0] == 'Stacks index: shipped'
    assert len(warnings(text)) == 1 and 'relative/org' in warnings(text)[0]
    monkeypatch.delenv(ENV)
    machine_list(config, 'relative/org')
    text = index()
    assert text.splitlines()[0] == 'Stacks index: shipped' and len(warnings(text)) == 1


def test_bom_crlf_entry_through_index(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'crlf-one', ('\ufeff' + piece('crlf-one', description='Windows line ends.'))
        .replace('\n', '\r\n').encode('utf-8'))
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert '- [crlf-one](org:pieces/crlf-one.md) piece, org, suggested: Windows line ends.' in text.splitlines()
    assert warnings(text) == []
    assert '\r' not in stacks.show('crlf-one', os.environ)[1]


def test_org_name_twice_across_kinds_warns(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'stacks', 'twice')
    put(folder, 'pieces', 'twice')
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert len([line for line in entry_lines(text) if line.startswith('- [twice]')]) == 1
    assert len(warnings(text)) == 1 and 'twice' in warnings(text)[0]


def test_other_read_errors_are_warnings(tmp_path, monkeypatch):
    folder = org(tmp_path / 'org')
    put(folder, 'pieces', 'fine-one')
    put(folder, 'pieces', 'locked-one')
    put(folder, 'pieces', 'bad-bytes', b'---\nname: bad-bytes\n\xff\xfe\xfa\n---\n')
    (folder / 'pieces' / 'x.md').mkdir()
    original = stacks.read_text

    def locked(path):
        if path.name == 'locked-one.md':
            raise PermissionError(path)
        return original(path)
    monkeypatch.setattr(stacks, 'read_text', locked)
    monkeypatch.setenv(ENV, str(folder))
    text = index()
    assert 'org:pieces/fine-one.md' in text
    found = warnings(text)
    assert len(found) == 3
    for name in ('locked-one.md', 'bad-bytes.md', 'x.md'):
        assert any(name in line for line in found), name


def test_symlinked_org_folder(tmp_path, monkeypatch, config):
    inside = org(config / 'real-org')
    put(inside, 'pieces', 'linked-in')
    elsewhere = org(tmp_path / 'real-org')
    put(elsewhere, 'pieces', 'linked-out')
    link_folder(inside, tmp_path / 'link-in')
    link_folder(elsewhere, tmp_path / 'link-out')
    monkeypatch.setenv(ENV, str(tmp_path / 'link-in'))
    text = index()
    assert 'linked-in' not in '\n'.join(entry_lines(text)) and len(warnings(text)) == 1
    monkeypatch.setenv(ENV, str(tmp_path / 'link-out'))
    text = index()
    assert 'org:pieces/linked-out.md' in text and warnings(text) == []


def listing(*folders):
    return {folder: sorted(str(path) for path in folder.rglob('*')) for folder in folders}


def test_index_and_show_write_nothing(tmp_path, monkeypatch, config, capsys):
    folder = org(tmp_path / 'org', hide=['vercel'])
    put(folder, 'pieces', 'quiet-one')
    machine_list(config, str(folder))
    stacks.index_text(os.environ)  # first call may import; the listing counts from here
    before = listing(config, folder, SKILL)
    index()
    for name in ('quiet-one', 'vercel', 'python', 'nope', '../x'):
        stacks.show(name, os.environ)
    stacks.main(['index'])
    stacks.main(['show', 'quiet-one'])
    capsys.readouterr()
    assert listing(config, folder, SKILL) == before


def copy_skill(target: Path) -> Path:
    target.mkdir(parents=True)
    for name in ('stacks.py', 'stacks_rules.py', 'INDEX.md'):
        shutil.copy2(SKILL / name, target / name)
    for kind_folder in ('stacks', 'pieces'):
        shutil.copytree(SKILL / kind_folder, target / kind_folder)
    return target / 'stacks.py'


def run(script: Path, *args, env=None):
    return subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding='utf-8',
                          env=env or dict(os.environ), timeout=60)


def test_cli_runs_alone_with_exit_codes(tmp_path):
    script = copy_skill(tmp_path / 'copy')
    done = run(script, 'index')
    assert done.returncode == 0 and done.stdout.splitlines()[0] == 'Stacks index: shipped', done.stderr
    assert entry_lines(done.stdout) == SHIPPED_LINES
    assert run(script, 'bogus').returncode == 2
    done = run(script, 'show', 'nope')
    assert done.returncode == 2 and 'nope' in done.stderr
    assert not (tmp_path / 'copy' / '__pycache__').exists()


def test_antigravity_layout(tmp_path):
    home = tmp_path / 'aghome'
    script = copy_skill(home / '.gemini' / 'config' / 'plugins' / 'sinter' / 'skills' / 'stacks')
    folder = org(tmp_path / 'agorg')
    put(folder, 'pieces', 'ag-piece')
    (home / '.claude' / 'sinter').mkdir(parents=True)
    (home / '.claude' / 'sinter' / 'stacks.json').write_text(json.dumps({'org': str(folder)}), encoding='utf-8')
    env = {key: value for key, value in os.environ.items() if key not in ('CLAUDE_CONFIG_DIR', ENV)}
    env.update(HOME=str(home), USERPROFILE=str(home))
    done = run(script, 'index', env=env)
    assert done.returncode == 0, done.stderr
    assert '- [ag-piece](org:pieces/ag-piece.md) piece, org, suggested: An example piece.' in done.stdout
