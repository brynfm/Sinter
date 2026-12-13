"""sinter.py chat-pack (j47, spec docs/2026-11-06-chat-pack-spec.md): Sinter's skills for Claude chat. Real-content tests
read the real chat/ and HEAD's sources; refusal tests run real git in tmp repos seeded from them."""
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from helpers import ROOT, World, installer
from sinterlib import admin_kit, chat_pack, config, process

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git is not installed')

NOW = datetime(2026, 11, 6, 9, 15, 0)
VERSION = '2026.11.6'
SKILLS = {'website', 'stacks', 'production-change', 'project-analysis', 'humanizer', 'knowledge', 'testing',
          'new-project', 'project-design', 'project-report', 'improve-codebase-architecture-sinter', 'working-habits',
          'brainstorming', 'writing-plans', 'executing-plans', 'test-driven-development',
          'verification-before-completion', 'requesting-code-review', 'receiving-code-review',
          'finishing-a-development-branch', 'subagent-driven-development', 'routine',
          'codebase-design', 'systematic-debugging', 'domain-modeling', 'grilling', 'writing-for-agents',
          'security-audit', 'design-direction', 'private-data'}
DUPLICATE_PAIRS = {'tdd': 'test-driven-development', 'diagnosing-bugs': 'systematic-debugging',
                   'improve-codebase-architecture': 'improve-codebase-architecture-sinter',
                   'grill-with-docs': 'brainstorming', 'writing-skills': 'writing-for-agents',
                   'frontend-design': 'design-direction'}  # dropped -> the packed skill Sinter names instead
TRIGGERS = ROOT / 'chat' / 'triggers.json'  # [{prompt, skill, keyword}]: which packed skill a prompt should fire
CONFUSABLE = ({'brainstorming', 'project-design', 'writing-plans'}, {'systematic-debugging', 'test-driven-development'},
              {'codebase-design', 'improve-codebase-architecture-sinter'},
              {'working-habits', 'verification-before-completion', 'finishing-a-development-branch'})
DONE_LINE = ('Done means proven: a check you ran and read (tests, a build, the page opened). Anything not checked is '
             'reported as unverified.')
NO_CREDIT_LINE = 'No AI credit in commits, PR bodies or files: no `Co-Authored-By` trailer, no "Generated with" line.'
SUBAGENT_LINE = 'Where a subagent tool exists, use one for an independent review of a spec, a plan or a finished branch.'
PRIVATE = 'Zorblax'  # the tmp repos' private-names list
BROWSER_FLAGS = {'--render', '--render-url', '--shots', '--url'}  # chat has no browser and may have no network
RECORD = """# Patch vault cluster firmware to 4.2.1

Drafted 2026-10-17 · Ticket: none · Task: none · Project: none · Status: draft
**Verdict:** risk=Low · impact=Low · abort-safe=yes · window 2026-10-20 18:00→19:00 (out-of-hours)
Sources: docs/runbooks/vault-firmware.md; vendor release notes 4.2.1
Runbook: 2026-10-20-patch-vault-runbook.md

## Executive Summary

Both vault nodes move from firmware 4.1.9 to 4.2.1, one at a time. The vendor advisory closes a certificate rotation
defect. The work runs on 2026-10-20 from 18:00 to 19:00, and users notice nothing because the peer node serves.

## Description and Justification

**What changes.** Both nodes move from 4.1.9 to 4.2.1.
**Driver.** The vendor advisory closes a certificate rotation defect.
**Material changes.** Audit log format gains a node field.
**Known issues.** The web console caches the old version string until a reload.

## Risk and Impact

**Affected services and users.** Firmware on the two vault nodes, one node at a time.
**Impact during the change.** Each node reboots once; the peer serves during the reboot.
**Risk.** A node fails to boot on the new image.
**Backout readiness.** Yes. The console reflash restores the old image in ten minutes.
**Change window.** Out of hours from 18:00.
**Approvals.** Peer reviewer plus team lead.
**Communication.** Monitoring on-call before and after.

## Summary and Services

**Summary.** Patch vault cluster firmware to 4.2.1.
**Affected services.** Vault cluster.
**Category.** Infrastructure.

## Schedule

**Start.** 2026-10-20 18:00
**End.** 2026-10-20 19:00

## Classification

**Change type.** Normal.
**Risk.** Low.
**Impact.** Low, not Medium.

## Implementation Plan

**Stages.** Two, one per node; each takes twenty minutes.
**Service.** Reads continue through the peer during each reboot.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)

## Test Plan

**Proven.** Rehearsed on the lab pair last week.
**Success.** Both nodes report 4.2.1 and the health check is green.
**Backout trigger.** A health check red for five minutes.

## Backout Plan

**Path.** Reflash the previous image from the console, one node at a time.
**Abort-safe.** Yes; fifteen minutes per node.
Full steps: [runbook](2026-10-20-patch-vault-runbook.md)
"""  # copied from skills/sessions/tests/test_change_record.py PASSING (task id cut), not imported
GENERATED_PAGE = """<!doctype html>
<html lang="en">
<head><meta name="viewport" content="width=device-width, initial-scale=1"><title>Acme</title>
<style>.btn { transition: all .2s ease; }</style></head>
<body><h1>Hello {{ name }}</h1><p>Lorem ipsum dolor sit amet</p><a class="btn" href="/start">Start</a></body>
</html>
"""
HTML_APP = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Shift rota</title>
<style>
body { font-family: system-ui, sans-serif; margin: 2rem; color: #1d2733; background: #f6f4ef; }
table { border-collapse: collapse; margin-top: 1rem; }
td, th { border: 1px solid #b9b3a7; padding: .4rem .6rem; text-align: left; }
</style>
</head>
<body>
<main>
<h1>Shift rota</h1>
<p>Pick a week to see who is on call each day, then print the table for the office wall.</p>
<label for="week">Week</label>
<select id="week"><option value="1">Week 1</option><option value="2">Week 2</option></select>
<table><thead><tr><th>Day</th><th>On call</th></tr></thead><tbody id="rows"></tbody></table>
</main>
<script>
const rota = {1: ['Ana', 'Ben'], 2: ['Cho', 'Dev']};
const week = document.getElementById('week');
function show() {
  document.getElementById('rows').innerHTML = rota[week.value]
    .map((name, day) => '<tr><td>Day ' + (day + 1) + '</td><td>' + name + '</td></tr>').join('');
}
week.addEventListener('change', show);
show();
</script>
</body>
</html>
"""
PUBLIC_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Harbour walks: guided routes along the old docks</title>
<meta name="description" content="Three guided walking routes along the old docks, with maps, distances and opening times.">
<link rel="canonical" href="https://walks.example.org/">
</head>
<body><main><h1>Harbour walks</h1><p>Three routes along the old docks, from one to four kilometres.</p></main></body>
</html>
"""


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(['git', '-c', 'user.name=Test Person', '-c', 'user.email=test@example.com',
                           '-c', 'commit.gpgsign=false', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def real_reader(prefixes: list[str]) -> dict[str, bytes]:
    """The working tree, sources included: a run records its PASS for this content, so an edited pinned source must
    fail here, before its commit (build reads HEAD; its dirty check makes the two equal)."""
    return chat_pack.tree_reader(ROOT)(prefixes)


def check_lines(text: str, script: str = 'check.py') -> list[list[str]]:
    """The arguments of each `script` command in a code span or fenced block, placeholders as `x`, optional
    `[...]` brackets dropped (every optional flag is then parsed)."""
    pattern = re.compile(rf'(?<![\w/]){re.escape(script)}((?:[ \t]+[^\s`]+)*)')
    code, fenced = [], False
    for line in text.replace(chat_pack.SKILL_FOLDER, '').splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        elif fenced:
            code.append(line)
        else:
            code += chat_pack.SPAN.findall(line)
    return [shlex.split(re.sub(r'<[^>]+>', 'x', match.group(1)).replace('[', '').replace(']', '')) for part in code
            for match in pattern.finditer(part)]


@pytest.fixture(scope='module')
def real():
    files = chat_pack.contents(real_reader, VERSION)
    manifest = json.loads((ROOT / chat_pack.MANIFEST).read_text(encoding='utf-8'))
    return files, manifest, chat_pack.zips(files)


@pytest.fixture(scope='module')
def listed() -> list[str]:
    return chat_pack.tree_lister(ROOT)(['skills', 'third-party'])


def section(text: str, heading: str) -> str:
    """The lines of one `##` part, its heading included: to the next `#` or `##` heading outside a fence."""
    found, inside, fenced = [], False, False
    for line in text.splitlines():
        if line.lstrip().startswith('```'):
            fenced = not fenced
        elif not fenced and line.startswith(('# ', '## ')):
            inside = line == heading
        if inside:
            found.append(line)
    return '\n'.join(found)


def entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def extract(data: bytes, folder: Path) -> Path:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        archive.extractall(folder)
    return folder


def run_python(script: Path, *args: str, cwd: Path, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, '-I', '-S', str(script), *args], cwd=cwd, capture_output=True,
                          text=True, encoding='utf-8', errors='replace', timeout=120, env=env)


# Real content: the real chat/ and HEAD's sources.

def test_each_skill_zip_holds_one_top_folder_named_for_the_skill(real):
    files, manifest, made = real
    assert set(manifest['skills']) == SKILLS
    assert {name for name in made if name.startswith('skills/')} == {f'skills/{name}.zip' for name in SKILLS}
    for name in SKILLS:
        inside = entries(made[f'skills/{name}.zip'])
        assert inside and {path.split('/', 1)[0] for path in inside} == {name}
        assert f'{name}/SKILL.md' in inside


def test_each_skill_md_has_the_frontmatter_claude_ai_takes(real):
    files, manifest, made = real
    for name in SKILLS:
        raw = entries(made[f'skills/{name}.zip'])[f'{name}/SKILL.md']
        assert raw.startswith(b'---\n') and not raw.startswith(b'\xef\xbb\xbf'), name
        fields = chat_pack.frontmatter(raw.decode('utf-8'))
        assert fields is not None and set(fields) == {'name', 'description'}, name
        assert fields['name'] == name and re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', name) and len(name) <= 64
        assert 'anthropic' not in name and 'claude' not in name
        assert not any(mark in value for value in fields.values() for mark in '<>'), name
        assert 0 < len(fields['description']) <= 200, (name, len(fields['description']))
    assert chat_pack.frontmatter_problems(files) == []


def test_the_frontmatter_check_catches_each_fault():
    def skill(text: str) -> dict[str, bytes]:
        return {'skills/demo/SKILL.md': text.encode('utf-8')}
    assert chat_pack.frontmatter_problems(skill('---\nname: demo\ndescription: Does one thing.\n---\nBody\n')) == []
    faults = ['name: demo\ndescription: x\n', '---\nname: demo\n---\n', '---\nname: other\ndescription: x\n---\n',
              '---\nname: demo\ndescription: x\nlicense: MIT\n---\n', '---\nname: demo\ndescription: a <b>\n---\n',
              '---\nname: demo\ndescription: ' + 'x' * 201 + '\n---\n', '---\nname: demo\ndescription: a: b\n---\n',
              '﻿---\nname: demo\ndescription: x\n---\n', '---\nname: demo\ndescription: true\n---\n',
              '---\nname: demo\ndescription: 42\n---\n', '---\nname: demo\ndescription: Notes:\n---\n',
              '---\nname: demo\ndescription: ~\n---\n', '---\nname: demo\ndescription: null\n---\n']
    for text in faults:
        assert chat_pack.frontmatter_problems(skill(text)), text
    assert chat_pack.frontmatter_problems({'skills/claude-demo/SKILL.md':
                                           b'---\nname: claude-demo\ndescription: x\n---\n'})


@pytest.mark.parametrize('value, written', [
    ('Does one thing.', 'Does one thing.'), ('true', '"true"'), ('No', '"No"'), ('42', '"42"'), ('-1.5', '"-1.5"'),
    ('~', '"~"'), ('null', '"null"'), ('Notes:', '"Notes:"'), ('a: b', '"a: b"'), ('#x', '"#x"')])
def test_a_generated_value_is_quoted_unless_plain(value, written):
    assert chat_pack._yaml_value(value) == written
    assert chat_pack.frontmatter(f'---\nname: demo\ndescription: {written}\n---\n') == {
        'name': 'demo', 'description': value}


def test_no_packed_text_file_carries_a_banned_word(real):
    files, manifest, made = real
    plugin = entries(made[chat_pack.PLUGIN_ZIP])
    for name in SKILLS:  # each skill zip holds what the plugin zip holds for it
        assert {f'skills/{path}': data for path, data in entries(made[f'skills/{name}.zip']).items()} == {
            path: data for path, data in plugin.items() if path.startswith(f'skills/{name}/')}
    scanned = {**plugin, 'INSTRUCTIONS.md': files['INSTRUCTIONS.md']}
    chat_only = chat_pack.chat_only_paths(manifest)
    assert 'INSTRUCTIONS.md' in chat_only
    assert chat_pack.ban_hits(scanned, manifest.get('allow', []), chat_only=chat_only) == []


@pytest.mark.parametrize('term', [*chat_pack.UNIVERSAL_TERMS, 'j<id>', 'p<id>', 'j47'])
def test_a_universal_term_is_caught_anywhere(term):
    line = f'Run it with {term} today.'
    planted = {'skills/demo/SKILL.md': f'# Demo\n\n{line}\n\n## In chat\n\n{line}\n'.encode('utf-8'),
               'skills/demo/x.py': f'# {line}\n'.encode('utf-8'), 'skills/demo/scripts/go': f'echo {line}\n'.encode()}
    in_chat = [f'skills/demo/SKILL.md:7: {hit}' for hit in chat_pack.CHAT_BANS.findall(term)]  # `.claude/skills`
    assert chat_pack.ban_hits(planted, []) == [f'skills/demo/SKILL.md:3: {term}', f'skills/demo/SKILL.md:7: {term}',
                                               *in_chat, f'skills/demo/scripts/go:1: {term}',
                                               f'skills/demo/x.py:1: {term}']
    assert chat_pack.ban_hits(planted, [{'file': 'skills/demo/SKILL.md', 'term': term, 'why': 'test'}]) == [
        *in_chat, f'skills/demo/scripts/go:1: {term}', f'skills/demo/x.py:1: {term}']


@pytest.mark.parametrize('term', chat_pack.CHAT_TERMS)
def test_a_chat_term_is_caught_in_chat_parts_and_chat_only_files(term):
    line = f'Run it with {term} today.'
    planted = {'skills/demo/SKILL.md': f'# Demo\n\n## In chat\n\n{line}\n\n## In Claude Code\n\n{line}\n'.encode(),
               'INSTRUCTIONS.md': f'{line}\n'.encode('utf-8'), 'skills/demo/x.py': f'# {line}\n'.encode('utf-8')}
    assert chat_pack.ban_hits(planted, [], chat_only={'INSTRUCTIONS.md'}) == [
        f'INSTRUCTIONS.md:1: {term}', f'skills/demo/SKILL.md:5: {term}']
    assert chat_pack.ban_hits(planted, []) == [f'skills/demo/SKILL.md:5: {term}']


def test_the_chat_part_runs_to_the_next_heading_of_level_two_or_less():
    assert chat_pack.chat_lines('# T\n## In chat\na\n### s\nb\n```\n## x\n```\nc\n## Steps\nd\n') == {
        2, 3, 4, 5, 6, 7, 8, 9}


def test_the_ban_scan_leaves_ordinary_words():
    assert chat_pack.ban_hits({'skills/demo/a.md': b'jq, pj7x, project p2 step, bash-like, a subject, an obsession, '
                                                b'sessional work, a session, Sessions, compaction.\n'}, []) == []


def test_no_real_packed_or_chat_file_holds_a_private_name(real):
    names = chat_pack.pack._names(ROOT)
    if not names:
        pytest.skip(f'no {chat_pack.pack.PRIVATE_NAMES} here')
    files, manifest, made = real
    pattern = chat_pack.pack.private_pattern(names)
    scanned = {**files, **chat_pack.tree_reader(ROOT)([chat_pack.CHAT])}  # manifest why lines, INSTRUCTIONS, HOW-TO
    found = sorted(path for path, data in scanned.items() if pattern.search(data.decode('utf-8', 'replace')))
    assert found == [] and not pattern.search('\n'.join(scanned))  # paths only: a name never reaches the log


def test_the_real_pack_has_no_problem_build_refuses_on(real, listed):
    files, manifest, made = real
    assert chat_pack.problems(files, manifest, listed) == []


def test_every_relative_path_a_packed_md_names_is_in_its_zip(real):
    files, manifest, made = real
    assert chat_pack.broken_links(files, manifest.get('allow', []), needs=chat_pack.needs_of(manifest),
                                  project_files=chat_pack.project_files_of(manifest)) == []


def test_the_link_check_follows_scripts_and_needs():
    files = {'skills/a/SKILL.md': b'Run `bash scripts/go`, `node v.cjs`, `bash ../b/scripts/brief`, `bash ../c/x.sh`.\n'
             b'And `bash scripts/gone`, `node w.js`, `GLOSSARY.md`.\n',
             'skills/a/scripts/go': b'', 'skills/a/v.cjs': b'', 'skills/b/scripts/brief': b'', 'skills/c/x.sh': b''}
    assert chat_pack.broken_links(files, [], needs={'a': ['b']}, project_files={'GLOSSARY.md'}) == [
        'skills/a/SKILL.md:1: ../c/x.sh', 'skills/a/SKILL.md:2: scripts/gone', 'skills/a/SKILL.md:2: w.js']
    files = {'skills/demo/SKILL.md': b'Run `python <skill folder>/check.py design <folder>`; read `refs/a.md`.\n'
                                     b'See [b](refs/b.md#top) and `missing.py`.\n',
             'skills/demo/check.py': b'', 'skills/demo/refs/a.md': b'[up](../SKILL.md) `a.md` `<slug>-x.md`\n',
             'skills/demo/refs/b.md': b'```\npython gone.py\n```\n'}
    assert chat_pack.broken_links(files, []) == ['skills/demo/SKILL.md:2: missing.py',
                                                 'skills/demo/refs/b.md:2: gone.py']


def test_a_packed_script_called_without_its_interpreter_is_caught():
    files = {'skills/demo/SKILL.md': b'Run `scripts/go PLAN 1` and `bash scripts/go PLAN 2`.\n'
             b'Then `python -I <skill folder>/t.py run` and `<skill folder>/t.py run --x`.\n'
             b'Mention `t.py` alone.\n```\nnode scripts/v.cjs a\nscripts/v.cjs b\n```\n',
             'skills/demo/scripts/go': b'', 'skills/demo/t.py': b'', 'skills/demo/scripts/v.cjs': b''}
    assert chat_pack.bare_script_calls(files, []) == ['skills/demo/SKILL.md:1: scripts/go',
                                                      'skills/demo/SKILL.md:2: t.py',
                                                      'skills/demo/SKILL.md:6: scripts/v.cjs']


@pytest.mark.parametrize('call, hit', [
    ('cd x && python t.py', False), ('FOO=1 python t.py', False), ('FOO=1 BAR=2 python -I t.py run', False),
    ('python t.py a; python t.py b', False), ('ls | python t.py', False), ('false || python t.py', False),
    ('cd x && t.py', True), ('FOO=1 t.py', True), ('cd x; t.py a', True), ('ls | t.py', True), ('cd x || t.py', True)])
def test_the_script_call_check_reads_each_shell_segment(call, hit):
    files = {'skills/demo/SKILL.md': f'Run `{call}`.\n```\n{call}\n```\n'.encode(), 'skills/demo/t.py': b''}
    assert chat_pack.bare_script_calls(files, []) == (
        ['skills/demo/SKILL.md:1: t.py', 'skills/demo/SKILL.md:3: t.py'] if hit else [])


def test_a_parent_path_in_a_subfolder_is_never_read_from_the_skill_root():
    files = {'skills/a/SKILL.md': b'See `references/a.md`.\n', 'skills/a/references/a.md': b'Run `bash ../b/x.sh`.\n',
             'skills/b/x.sh': b''}
    assert chat_pack.broken_links(files, [], needs={'a': ['b']}) == ['skills/a/references/a.md:1: ../b/x.sh']
    files['skills/a/b/x.sh'] = b''  # references/../b/x.sh is the skill's own b/x.sh
    assert chat_pack.broken_links(files, [], needs={'a': ['b']}) == []


def test_chat_only_paths_are_instructions_and_each_surface_chat_entry():
    manifest = {'skills': {'demo': {'files': [{**_copy('refs/a.md'), 'surface': 'chat'}, _copy('b.md', 'src/b.md')]}}}
    assert chat_pack.chat_only_paths(manifest) == {'INSTRUCTIONS.md', 'skills/demo/refs/a.md'}


def test_a_variant_of_a_non_skill_md_keeps_its_own_frontmatter_keys():
    skill = {**VARIANT, 'variant_of': 'rules/r.md', 'pins': {'rules/r.md': _sha('rules/r.md')}, 'files': []}
    files = chat_pack.contents(_planted(_one(skill)), VERSION)
    assert files['skills/demo/SKILL.md'].startswith(b'---\nname: demo\n')


def test_a_based_on_skill_notice_claims_no_upstream_commit():
    origin = {'url': 'https://example.com/p', 'commit': 'abc123', 'licence': 'MIT',
              'licence_file': 'third-party/p/LICENSE'}
    skill = {**VARIANT, 'files': [], 'origin': 'p', 'based_on': 'an earlier upstream version of demo',
             '_manifest': {'origins': {'p': origin}}}
    notice = chat_pack.contents(_planted(_one(skill)), VERSION)['skills/demo/NOTICE.txt'].decode('utf-8')
    assert notice.startswith('demo\n\nOrigin: https://example.com/p\n'
                             'Based on an earlier upstream version of demo; no upstream commit claimed.\n')
    assert 'Upstream commit' not in notice and 'abc123' not in notice
    skill['based_on'] = None
    notice = chat_pack.contents(_planted(_one(skill)), VERSION)['skills/demo/NOTICE.txt'].decode('utf-8')
    assert 'Upstream commit: abc123\n' in notice


def test_every_skill_a_packed_md_names_is_packed_or_built_in(real, listed):
    files, manifest, made = real
    assert chat_pack.unknown_skills(files, manifest, names=chat_pack.skill_names(listed)) == []


def test_the_skill_name_check_flags_an_unpacked_skill_folder_name():
    manifest = {'skills': {'a': {}, 'improve-codebase-architecture-sinter': {}}}
    files = {'skills/a/SKILL.md': b'Use using-git-worktrees. Then `backup`. Not improve-codebase-architecture-sinter.\n'
                                  b'Implement it; make a backup.\n'}
    names = {'a', 'using-git-worktrees', 'backup', 'improve-codebase-architecture',
             'improve-codebase-architecture-sinter', 'implement'}
    assert sorted(chat_pack.unknown_skills(files, manifest, names=names)) == [
        'skills/a/SKILL.md:1: backup', 'skills/a/SKILL.md:1: using-git-worktrees']
    manifest = {'skills': {'demo': {}}, 'other_skills': {'docx': 'built-in'}}
    files = {'skills/demo/SKILL.md': b'Use the demo skill, then the docx skill. Run `/demo`.\n'
                                     b'Then the toolbox skill, `/sessions`, `superpowers:brainstorming`.\n'}
    assert chat_pack.unknown_skills(files, manifest) == ['skills/demo/SKILL.md:2: toolbox',
                                                         'skills/demo/SKILL.md:2: sessions',
                                                         'skills/demo/SKILL.md:2: superpowers:brainstorming']


def test_skill_names_are_the_folders_under_skills_and_third_party():
    assert chat_pack.skill_names(['skills/testing/skill/SKILL.md', 'skills/README.md',
                                  'third-party/superpowers/LICENSE', 'third-party/superpowers/brainstorming/SKILL.md',
                                  'third-party/mattpocock/tdd/tests.md']) == {'testing', 'brainstorming', 'tdd'}


def test_every_check_py_line_in_a_chat_skill_parses(real, tmp_path):
    files, manifest, made = real
    texts = [files[f'skills/{name}/SKILL.md'].decode('utf-8') for name in SKILLS]
    lines = [line for text in texts for line in check_lines(text)]
    assert lines, 'the website variant names no check.py line'
    references = [files[f'skills/website/references/{name}.md'].decode('utf-8') for name in ('audit', 'seo', 'gates')]
    reference_lines = [line for text in references for line in check_lines(text)]
    assert len(reference_lines) >= 6, 'the website references name no check.py lines'
    lines += reference_lines
    outside = [line for text in texts
               for line in check_lines(text.replace(section(text, chat_pack.IN_CLAUDE_CODE), ''))]
    assert not [args for args in outside if set(args) & BROWSER_FLAGS], 'chat has no browser: flags in Claude Code only'
    folder = extract(made['skills/website.zip'], tmp_path) / 'website'
    script = ('import json, sys\nsys.path.insert(0, sys.argv[1])\nimport check\n'
              'for args in json.loads(sys.argv[2]):\n    check.build_parser().parse_args(args)\n')
    done = subprocess.run([sys.executable, '-I', '-S', '-c', script, str(folder), json.dumps(lines)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, (lines, done.stderr)


def test_check_lines_come_from_code_only():
    text = ('Prose: check.py design --render is not code.\nRun `python <skill folder>/check.py design <folder>`.\n'
            '```\npython check.py seo site --base /docs\n```\nAfter check.py --shots x.\n')
    assert check_lines(text) == [['design', 'x'], ['seo', 'site', '--base', '/docs']]
    assert check_lines('`check.py seo <site> [--base <a b>] [--url <live>]`') == [['seo', 'x', '--base', 'x', '--url', 'x']]


def test_the_plugin_zip_holds_one_manifest_and_each_skill(real):
    files, manifest, made = real
    inside = entries(made[chat_pack.PLUGIN_ZIP])
    assert [path for path in inside if path.endswith('plugin.json')] == ['.claude-plugin/plugin.json']
    plugin = json.loads(inside['.claude-plugin/plugin.json'])
    assert plugin['name'] == 'sinter' and plugin['version'] == VERSION and plugin.get('description')
    assert {path.split('/')[1] for path in inside if path.startswith('skills/')} == SKILLS
    assert all(f'skills/{name}/SKILL.md' in inside for name in SKILLS)
    assert all(path.startswith(('.claude-plugin/', 'skills/')) for path in inside)


def test_zips_are_fixed_and_hold_no_bytecode(real):
    files, manifest, made = real
    for data in made.values():
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            assert [info.filename for info in infos] == sorted(info.filename for info in infos)
            for info in infos:
                assert info.date_time == chat_pack.ZIP_DATE and info.create_system == 3
                assert info.external_attr == chat_pack.ZIP_MODE and '\\' not in info.filename
                assert '__pycache__' not in info.filename and not info.filename.endswith('.pyc')
    assert chat_pack.zips(files) == made


def test_the_website_checker_runs_from_the_extracted_folder(real, tmp_path):
    files, manifest, made = real
    check = extract(made['skills/website.zip'], tmp_path / 'skill') / 'website' / 'check.py'
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    generated, app, public = tmp_path / 'generated', tmp_path / 'app', tmp_path / 'public'
    for folder, page in ((generated, GENERATED_PAGE), (app, HTML_APP), (public, PUBLIC_PAGE)):
        folder.mkdir()
        (folder / 'index.html').write_text(page, encoding='utf-8', newline='\n')
    failed = run_python(check, 'design', str(generated), cwd=elsewhere)
    assert failed.returncode == 1 and 'FAIL' in failed.stdout, failed.stdout + failed.stderr
    passed = run_python(check, 'design', str(app), cwd=elsewhere)
    assert passed.returncode == 0, passed.stdout + passed.stderr
    seo = run_python(check, 'seo', str(public), cwd=elsewhere)
    assert seo.returncode in (0, 1) and 'Error' not in seo.stderr and 'not built yet' not in seo.stdout, (
        seo.stdout + seo.stderr)


def test_the_change_record_gate_runs_from_the_extracted_folder(real, tmp_path):
    files, manifest, made = real
    gate = extract(made['skills/production-change.zip'], tmp_path / 'skill') / 'production-change' / 'scripts' / \
        'check_record.py'
    record = tmp_path / 'records' / '2026-10-20-patch-vault.md'
    record.parent.mkdir()
    record.write_text(RECORD, encoding='utf-8', newline='\n')
    done = run_python(gate, str(record), cwd=tmp_path)
    assert done.returncode == 0 and 'RESULT: PASS' in done.stdout, done.stdout + done.stderr


def test_the_knowledge_scripts_run_from_the_extracted_pack(real, tmp_path):
    files, manifest, made = real
    script = extract(made['skills/knowledge.zip'], tmp_path / 'skill') / 'knowledge' / 'knowledge.py'
    project = tmp_path / 'project'
    project.mkdir()
    git(project, 'init', '-q')
    setup = run_python(script, 'setup', cwd=project)  # -I: the script's folder is not on sys.path by itself
    assert setup.returncode == 0, setup.stdout + setup.stderr
    with (project / 'docs' / 'knowledge' / 'glossary.md').open('a', encoding='utf-8', newline='\n') as glossary:
        glossary.write('- **sprocket** -- a toothed wheel; defined in README.md\n')
    for args in (('index',), ('find', 'sprocket'), ('check',), ('show', 'docs/knowledge/glossary.md')):
        done = run_python(script, *args, cwd=project)
        assert done.returncode == 0, (args, done.stdout + done.stderr)
        if args[0] == 'find':
            assert 'sprocket' in done.stdout
    assert '# Glossary' in done.stdout  # show of a long file prints its outline


def test_no_packed_knowledge_file_names_a_home_skill_path(real):
    files, manifest, made = real
    knowledge = {path: data for path, data in files.items() if path.startswith('skills/knowledge/')}
    assert 'skills/knowledge/templates/knowledge-rule.md' in knowledge
    assert [path for path, data in knowledge.items() if b'.claude/skills' in data or b'$HOME/.claude' in data] == []


def test_knowledge_says_commit_in_claude_code(real):
    text = real[0]['skills/knowledge/SKILL.md'].decode('utf-8')
    assert 'commit' in section(text, chat_pack.IN_CLAUDE_CODE)


def test_packed_knowledge_text_carries_the_decision_notes(real):  # j194 review T3-m5: pins catch source drift only
    files = real[0]
    for name in ('SKILL.md', 'capture.md', 'templates/knowledge-rule.md'):
        text = ' '.join(files[f'skills/knowledge/{name}'].decode('utf-8').split())
        assert 'find --decisions' in text and 'knowledge.py decide' in text, name
    for name in ('SKILL.md', 'capture.md'):
        assert 'a replacing choice updates' in files[f'skills/knowledge/{name}'].decode('utf-8'), name


TESTS_MAP = {'version': 1, 'full': {'budget_minutes': 5},
             'targets': [{'name': 'a', 'paths': ['a/**'], 'command': ['{python}', '-c', 'pass']},
                         {'name': 'b', 'paths': ['b/**'], 'command': ['{python}', '-c', 'pass']}],
             'no_tests': ['docs/**', '.claude/**']}  # skills/testing/tests/conftest.py _simple_map's shape
TESTING_FLAGS = ('OVER BUDGET', 'SLOWER', 'FELL BACK', 'CHECK DUE')


def repo_with_a_test_map(tmp_path: Path) -> Path:
    """A repo with a test map, two commits: the second touches a/x.py."""
    folder = tmp_path / 'project'
    for rel, text in {'.claude/tests.json': json.dumps(TESTS_MAP, indent=2) + '\n', 'a/x.py': 'x = 1\n',
                      'b/y.py': 'y = 1\n'}.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding='utf-8', newline='\n')
    git(folder, 'init', '-q', '-b', 'main')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    (folder / 'a' / 'x.py').write_text('x = 2\n', encoding='utf-8', newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    return folder


def home_env(home: Path) -> dict:
    """A cloud machine's: a fresh home, no Claude config folder or record override set."""
    home.mkdir(exist_ok=True)
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in ('CLAUDE_CONFIG_DIR', 'SINTER_TESTS_DIR', 'SINTER_TESTS_NOW')}
    return {**env, 'HOME': str(home), 'USERPROFILE': str(home)}


def runner_from_pack(made: dict[str, bytes], tmp_path: Path) -> Path:
    return extract(made['skills/testing.zip'], tmp_path / 'skill') / 'testing' / 'testing.py'


def test_every_testing_py_line_in_the_testing_skill_parses(real, tmp_path):
    files, manifest, made = real
    lines = [line for path in ('SKILL.md', 'adopt.md')  # a bare `python testing.py` names the runner: no command
             for line in check_lines(files[f'skills/testing/{path}'].decode('utf-8'), script='testing.py') if line]
    assert len(lines) >= 4, lines
    folder = runner_from_pack(made, tmp_path).parent
    script = ('import json, sys\nsys.path.insert(0, sys.argv[1])\nimport testing\n'
              'for args in json.loads(sys.argv[2]):\n    testing.build_parser().parse_args(args)\n')
    done = subprocess.run([sys.executable, '-I', '-S', '-c', script, str(folder), json.dumps(lines)],
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, (lines, done.stderr)


def test_the_testing_runner_plans_from_the_extracted_pack_with_no_claude_folder(real, tmp_path):
    project, home = repo_with_a_test_map(tmp_path), tmp_path / 'home'
    done = run_python(runner_from_pack(real[2], tmp_path), 'run', '--plan', '--full', cwd=project,
                      env=home_env(home))
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (home / '.claude' / 'skills').exists()


def test_the_testing_record_stays_outside_the_repo_and_a_rerun_is_reused(real, tmp_path):
    # `--since HEAD` on a clean tree selects nothing to reuse (spec I5's wording): HEAD~1 selects target a.
    project, home = repo_with_a_test_map(tmp_path), tmp_path / 'home'
    script, env = runner_from_pack(real[2], tmp_path), home_env(home)
    first = run_python(script, 'run', '--since', 'HEAD~1', cwd=project, env=env)
    assert first.returncode == 0 and 'REUSED' not in first.stdout, first.stdout + first.stderr
    second = run_python(script, 'run', '--since', 'HEAD~1', cwd=project, env=env)
    assert second.returncode == 0 and 'REUSED' in second.stdout, second.stdout + second.stderr
    assert git(project, 'status', '--porcelain') == ''
    assert (home / '.claude' / 'sinter' / 'tests').is_dir()


def test_the_testing_runner_names_a_shallow_clone(real, tmp_path):
    project, home = repo_with_a_test_map(tmp_path), tmp_path / 'home'
    git(tmp_path, 'clone', '-q', '--depth', '1', project.as_uri(), 'shallow')
    script, env, shallow = runner_from_pack(real[2], tmp_path), home_env(home), tmp_path / 'shallow'
    known = run_python(script, 'run', '--plan', '--since', 'origin/main', cwd=shallow, env=env)
    assert known.returncode == 2 and 'nothing changed' in known.stderr  # origin/main is HEAD: nothing to compare
    assert 'shallow clone' not in known.stdout + known.stderr
    cut = run_python(script, 'run', '--plan', '--since', 'HEAD~1', cwd=shallow, env=env)
    output = cut.stdout + cut.stderr
    assert cut.returncode == 2 and 'shallow clone' in output and 'pick --since' in output, output
    assert 'Traceback' not in output


FLAG_VERB = re.compile(r'\b(Name|Compare|Map|Fix)\b')  # the action each flag's line gives


def test_the_testing_skill_says_what_each_flag_means(real):
    text = real[0]['skills/testing/SKILL.md'].decode('utf-8').partition('\n---\n')[2]  # the body: not the description
    for flag in TESTING_FLAGS:
        others = [other for other in TESTING_FLAGS if other != flag]
        assert [line for line in text.splitlines() if flag in line and len(line) > len(flag) + 20
                and not any(other in line for other in others) and FLAG_VERB.search(line)], flag


def test_new_project_ships_a_small_claude_md_with_compact_instructions(real):
    text = real[0]['skills/new-project/templates/CLAUDE.md'].decode('utf-8')
    lines = text.splitlines()
    # spec j257 rev 4 M12 adds `## Names`; the cap holds because each Names bullet is one line
    assert '## Compact Instructions' in lines and '## Names' in lines and len(lines) <= 35
    assert DONE_LINE not in text and NO_CREDIT_LINE not in text
    assert not re.search(r'(?i)\bbackup\b|\bsession|done means', text)
    assert 'run --since <BASE>' in text and 'testing' in text
    block = ' '.join(section(text, '## Compact Instructions').splitlines()[1:]).split()
    rule = (ROOT / 'rules' / 'compact-instructions.md').read_text(encoding='utf-8').split()
    assert block and rule[3:3 + len(block)] == block  # the rule's own words, after its heading


def packed_text(files: dict[str, bytes], name: str) -> dict[str, str]:
    """{path inside the skill: text} for each text file packed in skill `name`."""
    return {path: data.decode('utf-8') for path, data in chat_pack.skills_of(files)[name].items()
            if chat_pack._text(data) is not None}


def test_project_design_runs_in_one_conversation(real):
    files, manifest, made = real
    packed = packed_text(files, 'project-design')
    assert 'handovers.md' not in packed and not manifest['skills']['project-design'].get('stub')
    assert not [path for path, text in packed.items() if re.search(r'(?i)handover|coordinator|\bjobs?\b', text)]
    template = packed['design-template.md']
    assert all(f'## {part}' in template for part in ('Decisions', 'Pieces', 'Seams', 'Exit gate', 'Parked'))
    skill = packed['SKILL.md']
    chat, code = section(skill, chat_pack.IN_CHAT), section(skill, chat_pack.IN_CLAUDE_CODE)
    assert 'knowledge skill' in skill and 'questions' in chat and 'forward' in chat
    assert 'subagent' in code  # the user or a subagent answers, never another session
    assert 'The analysis arrives pasted or uploaded' in chat
    outside = skill.replace(chat, '').replace(code, '')
    assert 'subagent' not in outside and 'session' not in outside


def test_project_report_reads_the_users_figures(real):
    files, manifest, made = real
    packed = packed_text(files, 'project-report')
    skill = packed['SKILL.md']
    assert not manifest['skills']['project-report'].get('stub') and '--json' not in skill
    for field in ('project', 'start', 'due', 'due_reason', 'last_report', 'task', 'state', 'owner', 'done_on', 'note'):
        assert f'`{field}`' in skill, field
    for state in ('todo', 'doing', 'done', 'held', 'blocked'):
        assert state in skill, state
    for rule in ('scope grew', 'No effort', 'whole percent'):
        assert rule in skill, rule
    template = packed['report-template.md']
    assert '`Reported:`' in template and 'Progress: <done>/<counted>' in template
    assert 'docs/reports/<date>-status.md' in section(skill, chat_pack.IN_CLAUDE_CODE)
    assert 'outputs folder' in section(skill, chat_pack.IN_CHAT)
    chat, code = section(skill, chat_pack.IN_CHAT), section(skill, chat_pack.IN_CLAUDE_CODE)
    assert 'when there are several projects' in skill and 'rounded down' in skill and 'derived from the rows' in skill
    assert 'previous report' in chat and '`Progress:`' in chat and 'scope comparison is unavailable' in chat
    assert 'previous report file' in code and 'docs/reports/' in code
    state_line = ' '.join(re.search(r'^- State.*?(?=^- |\n\n)', skill, re.M | re.S).group(0).split())
    words = ['no tasks yet', 'done', 'no date', 'late', 'at risk', 'on track']  # the order the rules read them in
    found = [state_line.index(f'-> {word}' if word != 'on track' else 'else on track') for word in words]
    assert found == sorted(found) and len(set(found)) == 6


def test_the_report_names_the_at_risk_gap_sessions_uses():
    source = (ROOT / 'skills/sessions/skill/sessions_projects.py').read_text(encoding='utf-8')
    gap = float(re.search(r'^AT_RISK_GAP = ([0-9.]+)', source, re.M).group(1))  # a regex: the module imports sessions_next
    skill = chat_pack.tree_reader(ROOT)(['chat/skills/project-report/SKILL.md'])['chat/skills/project-report/SKILL.md']
    assert f'more than {round(gap * 100)} points' in skill.decode('utf-8')


def test_the_architecture_skill_uses_glossary_md_and_ships_mit_notice(real):
    files, manifest, made = real
    name = 'improve-codebase-architecture-sinter'
    packed = packed_text(files, name)
    assert not manifest['skills'][name].get('stub')
    assert sorted(packed) == ['DEEPENING.md', 'HTML-REPORT.md', 'INTERFACE-DESIGN.md', 'LANGUAGE.md', 'LICENSE.txt', 'NOTICE.txt',
                              'SKILL.md']
    assert not [path for path, text in packed.items() if 'CONTEXT.md' in text]
    assert packed['SKILL.md'].count('GLOSSARY.md') >= 5
    assert packed['HTML-REPORT.md'].count('GLOSSARY.md') == 2 and packed['INTERFACE-DESIGN.md'].count('GLOSSARY.md') == 1
    for copied in ('LANGUAGE.md', 'DEEPENING.md'):
        assert packed[copied] == (ROOT / 'skills' / name / 'skill' / copied).read_text(encoding='utf-8'), copied
    for linked in ('GLOSSARY-FORMAT.md', 'ADR-FORMAT.md'):
        word = f'../domain-modeling/{linked}'
        assert word in packed['SKILL.md']
        assert chat_pack._resolve(name, 'SKILL.md', word, files, chat_pack.needs_of(manifest)) \
            == f'skills/domain-modeling/{linked}'
    skill = packed['SKILL.md']
    chat, code = section(skill, chat_pack.IN_CHAT), section(skill, chat_pack.IN_CLAUDE_CODE)
    assert 'outputs folder' in chat and 'one after another' in chat
    assert 'temp directory' in code and 'temp directory' not in skill.replace(code, '')
    assert 'a path on the cloud machine is no use' in code
    interface = packed['INTERFACE-DESIGN.md']
    assert 'else write the designs yourself one after another' in interface
    assert 'while the sub-agents work in parallel' not in interface


def test_the_instructions_pin_each_rule_they_copy(real):
    # A-F17: Done = proven, deliver, risk (working-with-the-user); tests (testing); one source (values); writing
    _files, manifest, _zips = real
    assert sorted(manifest['instructions']['pins']) == ['rules/testing.md', 'rules/values.md',
                                                        'rules/working-with-the-user.md', 'rules/writing.md']


def test_the_instructions_fit_a_project(real):
    files, manifest, made = real
    assert 0 < len(files['INSTRUCTIONS.md'].decode('utf-8')) <= 3000


def test_the_stacks_index_lists_the_packed_entries_only(real):
    files, manifest, made = real
    index = files['skills/stacks/INDEX.md'].decode('utf-8')
    listed = [line for line in index.splitlines() if line.startswith('- [')]
    packed = sorted(path[len('skills/stacks/'):] for path in files
                    if re.fullmatch(r'skills/stacks/(stacks|pieces)/[a-z0-9-]+\.md', path))
    assert sorted(re.search(r'\]\(([^)]+)\)', line).group(1) for line in listed) == packed
    source = (ROOT / 'skills/stacks/skill/INDEX.md').read_text(encoding='utf-8').splitlines()
    copied = {entry['path'] for entry in manifest['skills']['stacks']['files'] if entry['action'] == 'copy'}
    for line in listed:  # a copied entry's line is the source's own line
        if re.search(r'\]\(([^)]+)\)', line).group(1) in copied:
            assert line in source, line


STACKS_EXCLUDED = {'stacks/claude-tooling.md', 'pieces/shared-tree-sessions.md', 'stacks/local-data-web-app.md',
                   'pieces/dash.md', 'pieces/plotly.md', 'pieces/clientside-js-module.md',
                   'pieces/design-tokens-mirror.md', 'pieces/thin-callbacks-pure-core.md',
                   'pieces/local-model-runners.md'}  # + contribute, integrate
ROLES_KEPT = {'stacks/dashboard.md', 'stacks/presentation.md', 'stacks/recurring-report.md'}


def test_stacks_packs_every_entry_but_the_excluded(real):
    files, manifest, made = real
    source = {f'{folder}/{path.name}' for folder in ('stacks', 'pieces')
              for path in (ROOT / 'skills/stacks/skill' / folder).glob('*.md')}
    packed = {path[len('skills/stacks/'):] for path in files
              if re.fullmatch(r'skills/stacks/(stacks|pieces)/[a-z0-9-]+\.md', path)}
    assert STACKS_EXCLUDED <= source
    assert packed == source - STACKS_EXCLUDED
    for name in ('contribute.md', 'integrate.md'):
        assert f'skills/stacks/{name}' not in files
    for path in packed:  # Office stacks retain the responsibility for one chat Project per output.
        text = files[f'skills/stacks/{path}'].decode('utf-8')
        assert not re.search(r'(?m)^## Sessions$', text), path
        assert bool(re.search(r'(?m)^## Roles$', text)) == (path in ROLES_KEPT), path
    dropped = {entry['source']: entry['why'] for entry in manifest['skills']['stacks']['files']
               if entry['action'] == 'drop'}
    for name in STACKS_EXCLUDED | {'contribute.md', 'integrate.md'}:
        assert dropped.get(f'skills/stacks/skill/{name}'), name


REMOVED_STACK_WORDS = re.compile(r'(?i:\btoolbox\b|archify|hallmark|playwright cli)|\bREA\b')  # Sinter-only tools


def test_no_packed_stack_or_piece_names_a_dropped_entry_or_a_sinter_only_tool(real):
    files, manifest, made = real
    stems = [path.rpartition('/')[2].removesuffix('.md') for path in STACKS_EXCLUDED]
    assert 'dash' in stems and 'local-data-web-app' in stems
    for path, data in files.items():
        if re.fullmatch(r'skills/stacks/(stacks|pieces)/[a-z0-9-]+\.md', path):
            text = data.decode('utf-8')
            assert not [stem for stem in stems if re.search(rf'\b{re.escape(stem)}\b', text)], path
            assert not REMOVED_STACK_WORDS.search(text), path


def test_the_stacks_routing_names_every_packed_entry(real):
    files, manifest, made = real
    routing = section(files['skills/stacks/SKILL.md'].decode('utf-8'), '## Choosing')
    linked = {match.group(1) for match in re.finditer(r'\]\(((?:stacks|pieces)/[a-z0-9-]+\.md)\)', routing)}
    packed = {path[len('skills/stacks/'):] for path in files
              if re.fullmatch(r'skills/stacks/(stacks|pieces)/[a-z0-9-]+\.md', path)}
    assert packed - linked == set()


def test_humanizer_ships_its_body_licence_and_notice(real):
    files, manifest, made = real
    source = (ROOT / 'third-party/humanizer/humanizer/SKILL.md').read_text(encoding='utf-8')
    packed = files['skills/humanizer/SKILL.md'].decode('utf-8')
    body = source.split('\n---\n', 1)[1].lstrip('\n')
    assert body.startswith('# ') and packed.endswith(body.split('\n', 1)[1].lstrip('\n'))
    assert files['skills/humanizer/LICENSE.txt'] == (ROOT / 'third-party/humanizer/LICENSE').read_bytes()
    assert 'skills/humanizer/LICENSE' not in files and 'skills/humanizer/NOTICE' not in files
    origin = (ROOT / 'third-party/humanizer/SOURCE.md').read_text(encoding='utf-8')
    commit = re.search(r'commit ([0-9a-f]{40})', origin).group(1)
    notice = files['skills/humanizer/NOTICE.txt'].decode('utf-8')
    assert 'https://github.com/blader/humanizer\n' in notice and commit in notice and 'frontmatter shortened' in notice
    assert 'LICENSE.txt beside this file' in notice
    assert 'skills/humanizer/SOURCE.md' not in files


def test_every_chat_or_drop_entry_says_why_and_every_chat_copy_is_pinned(real):
    files, manifest, made = real
    for name, skill in manifest['skills'].items():
        for entry in skill.get('files', []):
            if entry['action'] in ('chat', 'drop'):
                assert entry.get('why'), (name, entry)
            if entry['action'] == 'chat':
                assert entry['source'] in skill['pins'], (name, entry)
                assert (ROOT / 'chat' / 'skills' / name / entry['path']).is_file()


def test_the_pack_fits_the_listing_budget(real):
    files, manifest, made = real
    assert len(chat_pack.skills_of(files)) == len(SKILLS) == 30 <= chat_pack.SKILL_LIMIT == 30
    total = sum(len(chat_pack.frontmatter(inner['SKILL.md'].decode('utf-8'))['description'])
                for inner in chat_pack.skills_of(files).values())
    assert total <= chat_pack.DESCRIPTION_SUM_LIMIT and chat_pack.budget_problems(files) == []


PRIVATE_DATA_FILES = {'stand-in-maker.html', 'page.json', 'guide.md', 'scripts/hand_out.py', 'scripts/check_stand_in.py',
                      'LICENSE-sheetjs.txt'}
PRIVATE_DATA_RULES = ('before any file is asked for', 'no answer = yes', 'never opens, lists or previews', 'No AI run',
                      'hold no real value', 'compared locally', 'column names only',
                      'outside every folder Claude was given', 'already reached the server',
                      'after real data went into it')  # T9's ten rule phrases (skills/private-data/tests/test_skill.py)


def test_the_private_data_zip_holds_its_files(real):
    files, manifest, made = real
    inner = chat_pack.skills_of(files)['private-data']
    assert set(inner) == {'SKILL.md', *PRIVATE_DATA_FILES}  # no origin: no NOTICE.txt, no LICENSE.txt
    assert set(entries(made['skills/private-data.zip'])) == {f'private-data/{path}' for path in inner}
    assert inner['stand-in-maker.html'] == (ROOT / 'skills/private-data/skill/stand-in-maker.html').read_bytes()
    assert inner['LICENSE-sheetjs.txt'] == (ROOT / 'third-party/sheetjs/LICENSE').read_bytes()
    assert 'private-data' not in manifest['dropped']


def test_private_data_needs_stacks(real):
    # its step 5 builds by the stacks skill's dashboard and presentation entries: a zip installed alone lacks them
    files, manifest, made = real
    assert manifest['skills']['private-data']['needs'] == ['stacks']
    for entry in ('stacks/dashboard.md', 'stacks/presentation.md', 'pieces/excel-workbook.md'):
        assert f'skills/stacks/{entry}' in files, entry


def test_hand_out_runs_from_the_extracted_private_data_zip(real, tmp_path):
    extract(real[2]['skills/private-data.zip'], tmp_path / 'zip')
    target = tmp_path / 'outputs'
    target.mkdir()
    ran = subprocess.run([sys.executable, str(tmp_path / 'zip/private-data/scripts/hand_out.py'), str(target)],
                         capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0 and ran.stdout.rstrip().endswith('Checked: unchanged.'), ran
    assert (target / 'stand-in-maker.html').read_bytes() == real[0]['skills/private-data/stand-in-maker.html']


def test_private_data_variant_carries_the_rules(real):
    text = real[0]['skills/private-data/SKILL.md'].decode('utf-8')
    both, chat = section(text, chat_pack.BOTH_SURFACES), section(text, chat_pack.IN_CHAT)
    for phrase in (*PRIVATE_DATA_RULES, 'never reads, prints or edits'):
        assert phrase in both, phrase
    assert 'outputs folder' in chat and 'outside any folder Claude was given' in chat
    for script in ('hand_out.py', 'check_stand_in.py'):
        assert f'python {chat_pack.SKILL_FOLDER}scripts/{script}' in text, script
    assert chat_pack.ban_hits({'SKILL.md': real[0]['skills/private-data/SKILL.md']}, []) == []


ROUTINE_FILES = {'SKILL.md', 'routine-template.md', 'guide.md', 'scripts/make_routine.py'}


def test_the_routine_zip_holds_its_files_and_dispatching_parallel_agents_is_gone(real):
    files, manifest, made = real
    packed = chat_pack.skills_of(files)
    assert set(packed['routine']) == ROUTINE_FILES  # routine.md is the user's file: project_files, never packed
    assert set(entries(made['skills/routine.zip'])) == {f'routine/{path}' for path in packed['routine']}
    assert 'dispatching-parallel-agents' not in packed and 'dispatching-parallel-agents' in manifest['dropped']
    assert manifest['dropped']['dispatching-parallel-agents']['why'].startswith('splits work across helper agents')
    assert 'schedule' in manifest['other_skills']
    assert 'routine.md' in manifest['skills']['routine']['project_files'] and 'routine.md' not in manifest['project_files']
    hits = [path for path, data in files.items() if chat_pack._text(data) is not None
            and 'dispatching-parallel-agents' in data.decode('utf-8')]
    assert hits == []
    for name in ('triggers.json', 'HOW-TO.md'):
        assert 'dispatching-parallel-agents' not in (ROOT / 'chat' / name).read_text(encoding='utf-8'), name


def test_routine_needs_private_data_and_the_variant_names_it(real):
    files, manifest, made = real
    assert manifest['skills']['routine']['needs'] == ['private-data']
    text = files['skills/routine/SKILL.md'].decode('utf-8')
    assert 'the private-data skill' in text and chat_pack.IN_CHAT in text and chat_pack.IN_CLAUDE_CODE in text
    assert chat_pack.BOTH_SURFACES in text and '${CLAUDE_SKILL_DIR}' not in text and '.claude/skills' not in text
    assert "the project's skills folder" in text
    assert "4. Every routine starts by hand. Never offer a schedule, never use Claude Code's `/schedule`" in text
    assert "- Never scheduled: Claude Code's `/schedule` is not used for a routine." in text
    assert 'Exit 1 -> relay its one line word for word' in text
    assert 'Exit 2 -> the call was wrong; re-read the command line above and run again.' in text
    assert 'Use the exact field values' in text and 'confidential: no' in text
    flat = ' '.join(text.split())
    assert 'never opened, listed or previewed until the answer is no' in flat and 'already reached the server' in flat


def test_make_routine_runs_from_the_extracted_routine_zip(real, tmp_path):
    extract(real[2]['skills/routine.zip'], tmp_path / 'zip')
    source = tmp_path / 'routine.md'
    source.write_bytes((ROOT / 'skills/routine/tests/fixtures/weekly-note.md').read_bytes())
    out = tmp_path / 'out'
    out.mkdir()
    ran = subprocess.run([sys.executable, '-I', str(tmp_path / 'zip/routine/scripts/make_routine.py'), str(source),
                          str(out), '--today', '2026-11-22'], capture_output=True, text=True, timeout=60,
                         env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'})
    assert ran.returncode == 0, ran
    assert (out / 'routine-weekly-note.zip').is_file() and (out / 'routine-weekly-note-instructions.md').is_file()


def descriptions(files: dict[str, bytes]) -> dict[str, str]:
    return {name: chat_pack.frontmatter(inner['SKILL.md'].decode('utf-8'))['description']
            for name, inner in chat_pack.skills_of(files).items()}


def triggers() -> list[dict]:
    return json.loads(TRIGGERS.read_text(encoding='utf-8'))


def test_each_trigger_keyword_belongs_to_one_description(real):
    """Two descriptions matching one prompt: the wrong skill fires. Each prompt's keyword is in its skill's description
    and no other."""
    found = descriptions(real[0])
    for row in triggers():
        assert set(row) == {'prompt', 'skill', 'keyword'}, row
        keyword = row['keyword'].lower()
        name = row['skill']  # a keyword naming its skill proves nothing about the description
        assert name not in keyword and name.replace('-', ' ') not in keyword and keyword in row['prompt'].lower(), row
        assert keyword in found[row['skill']].lower(), row
        assert [name for name, text in found.items() if keyword in text.lower()] == [row['skill']], row


def test_every_packed_skill_has_a_trigger_row(real):
    rows = triggers()
    assert {row['skill'] for row in rows} == set(chat_pack.skills_of(real[0])) == SKILLS
    for group in CONFUSABLE:  # skills one prompt could fire: two prompts each
        for name in group:
            assert sum(row['skill'] == name for row in rows) >= 2, name


def test_working_habits_holds_the_load_bearing_lines(real):
    text = real[0]['skills/working-habits/SKILL.md'].decode('utf-8')
    surfaces = section(text, chat_pack.IN_CHAT) + '\n' + section(text, chat_pack.IN_CLAUDE_CODE)
    for line in (DONE_LINE, NO_CREDIT_LINE):  # shared text: both surfaces read it
        assert line in text and line not in surfaces, line
    assert SUBAGENT_LINE in section(text, chat_pack.IN_CLAUDE_CODE)
    assert not [line for line in text.splitlines() if re.search(r'(?i)\blanguages?\b', line)]  # no language stance
    assert len(text.splitlines()) <= 110


def test_security_audit_fires_only_on_an_explicit_ask(real):
    assert 'only when the user explicitly asks for an audit' in descriptions(real[0])['security-audit']


def test_every_skill_md_says_which_part_applies(real):
    files, manifest, made = real
    assert chat_pack.surface_problems(files) == []
    line, chat, code = chat_pack.SURFACE_LINE, chat_pack.IN_CHAT, chat_pack.IN_CLAUDE_CODE
    planted = {'skills/ok/SKILL.md': f'# T\n\n{line}\n\n{chat}\n\nx\n\n{code}\n\ny\n'.encode(),
               'skills/nochat/SKILL.md': f'# T\n\n{line}\n\n{code}\n\ny\n'.encode(),
               'skills/twice/SKILL.md': f'# T\n\n{line}\n\n{line}\n\n{chat}\n\nx\n\n{code}\n\ny\n'.encode()}
    assert chat_pack.surface_problems(planted) == [
        f'skills/nochat/SKILL.md: {chat} 0 times, not once',
        'skills/twice/SKILL.md: the surface line 2 times, not once']


def test_every_third_party_skill_ships_its_licence_and_notice(real):
    files, manifest, made = real
    origins = manifest['origins']
    for name, skill in manifest['skills'].items():
        sources = [skill.get('variant_of', '')] + [entry.get('source', '') for entry in skill.get('files', [])
                                                     if entry.get('generator') == 'frontmatter']
        if any(source.startswith('third-party/') for source in sources):
            assert skill.get('origin') in origins, name
        if skill.get('origin'):
            origin = origins[skill['origin']]
            assert files[f'skills/{name}/LICENSE.txt'] == (ROOT / origin['licence_file']).read_bytes(), name
            notice = files[f'skills/{name}/NOTICE.txt'].decode('utf-8')
            assert notice.startswith(f'{name}\n') and f"Licence: {origin['licence']}, LICENSE.txt" in notice, name


def test_the_sinter_variant_of_an_upstream_skill_claims_no_upstream_commit(real):
    files, manifest, made = real
    notice = files['skills/improve-codebase-architecture-sinter/NOTICE.txt'].decode('utf-8')
    assert 'Upstream commit' not in notice and manifest['origins']['mattpocock']['commit'] not in notice
    assert 'Based on an earlier upstream version of improve-codebase-architecture; no upstream commit claimed.\n' \
        in notice
    assert files['skills/improve-codebase-architecture-sinter/LICENSE.txt'] == \
        (ROOT / 'third-party/mattpocock/LICENSE').read_bytes()
    assert manifest['origins']['mattpocock']['url'] in notice


def test_each_origin_matches_its_source_md(real):
    files, manifest, made = real
    for pack, origin in manifest['origins'].items():
        source = (ROOT / 'third-party' / pack / 'SOURCE.md').read_text(encoding='utf-8')
        assert (origin.get('commit') or origin['version']) in source, pack
        assert (origin.get('url') or origin['plugin']) in source, pack
        assert (ROOT / origin['licence_file']).is_file(), pack


def test_duplicate_pairs_keep_the_skill_sinter_names(real):
    files, manifest, made = real
    dropped = manifest['dropped']
    assert {name: entry['for'] for name, entry in dropped.items() if 'for' in entry} == DUPLICATE_PAIRS
    for gone, kept in DUPLICATE_PAIRS.items():
        assert kept in manifest['skills'] and gone not in manifest['skills'], gone


def test_every_unpacked_skill_folder_is_dropped_with_a_why(real, listed):
    files, manifest, made = real
    assert chat_pack.skill_names(listed) - SKILLS == set(manifest['dropped'])
    assert all(entry.get('why') for entry in manifest['dropped'].values())


def test_every_file_in_a_packed_skills_source_folder_is_accounted(real, listed):
    files, manifest, made = real
    assert chat_pack.unaccounted(manifest, listed) == []


SUPERPOWERS = ('brainstorming', 'writing-plans', 'executing-plans', 'test-driven-development', 'systematic-debugging',
               'verification-before-completion', 'finishing-a-development-branch', 'requesting-code-review',
               'receiving-code-review', 'subagent-driven-development')
NOT_IN_CHAT = {'executing-plans', 'finishing-a-development-branch', 'subagent-driven-development'}  # say so, one line
UNPACKED_SUPERPOWERS = re.compile(r'using-git-worktrees|writing-skills|using-superpowers|dispatching-parallel-agents|'
                                  r'visual-companion|visual companion', re.IGNORECASE)


def bare_variable_calls(text: str, scripts: set[str]) -> list[str]:
    """Each `"$var/<script>"` call in a shell script whose line does not put `bash` or `"${BASH:-bash}"` just before it:
    an upload drops exec bits, so a packed script cannot be run by path."""
    here = r'\$\(cd "\$\(dirname "\$0"\)" && pwd\)'  # the script's own folder
    pattern = re.compile(rf'(?P<before>(?:bash|"\$\{{BASH:-bash\}}")\s+)?"(?:\$\{{?\w+\}}?|{here})/(?P<name>[A-Za-z0-9_.-]+)"')
    return [f"{match.group('name')}" for line in text.splitlines() if not line.lstrip().startswith('#')
            for match in pattern.finditer(line) if match.group('name') in scripts and not match.group('before')]


def test_the_static_script_call_check_catches_a_bare_call():
    scripts = {'task-brief'}
    assert bare_variable_calls('out=$("$sdd/task-brief" "$plan" "$n")\n', scripts) == ['task-brief']
    assert bare_variable_calls('out=$(bash "$sdd/task-brief" "$plan")\n', scripts) == []
    assert bare_variable_calls('dir=$("${BASH:-bash}" "$sdd/task-brief" "$plan")\n', scripts) == []
    assert bare_variable_calls('# "$sdd/task-brief" is run by bash\ncd "$sdd/other"\n', scripts) == []
    own = '"$(cd "$(dirname "$0")" && pwd)/task-brief"'
    assert bare_variable_calls(f'out=$({own} "$plan")\n', scripts) == ['task-brief']
    assert bare_variable_calls(f'out=$(bash {own} "$plan")\n', scripts) == []
    assert bare_variable_calls(f'out=$("${{BASH:-bash}}" {own} "$plan")\n', scripts) == []


def test_no_packed_script_calls_a_packed_script_by_path(real):
    files, manifest, made = real
    scripts = {path.rsplit('/', 1)[-1] for path in files if re.search(r'(^|/)scripts/[^/]+$', path)}
    shell = {path: data.decode('utf-8') for path, data in files.items()
             if re.search(r'(^|/)scripts/[^/.]+$|\.sh$', path) and chat_pack._text(data) is not None}
    assert {'task-start', 'task-done', 'task-brief', 'sdd-workspace', 'review-package'} <= scripts and shell
    assert [(path, call) for path, text in sorted(shell.items()) for call in bare_variable_calls(text, scripts)] == []


def test_no_packed_superpowers_file_says_worktree_outside_finishing_a_branch(real):
    files = real[0]
    for name in SUPERPOWERS:
        for path, each in packed_text(files, name).items():
            if path.endswith('.md') and name != 'finishing-a-development-branch':  # a script comment may say it
                # `git worktree add` is a command; a code example's identifier (WorktreeManager) is no route
                assert not re.search(r'(?<!git )\bworktrees?\b', each, re.IGNORECASE), (name, path)


def test_the_superpowers_set_is_packed_for_both_surfaces(real):
    files, manifest, made = real
    for name in SUPERPOWERS:
        text = files[f'skills/{name}/SKILL.md'].decode('utf-8')
        assert not manifest['skills'][name].get('stub') and 'Stub.' not in text.splitlines(), name
        assert chat_pack.IN_CHAT in text and chat_pack.IN_CLAUDE_CODE in text, name
        assert 'variant' not in manifest['skills'][name], name  # generated from the upstream SKILL.md
        for path, each in packed_text(files, name).items():  # NOTICE.txt lists what was cut, by name
            assert path == 'NOTICE.txt' or not UNPACKED_SUPERPOWERS.search(each), (name, path)
        chat = section(text, chat_pack.IN_CHAT)
        assert ('Not available in chat' in chat) == (name in NOT_IN_CHAT), name


def test_brainstorming_ships_no_visual_companion(real):
    files, manifest, made = real
    packed = packed_text(files, 'brainstorming')
    assert {'SKILL.md', 'builder-check-prompt.md', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    assert not [path for path in files if path.startswith('skills/brainstorming/scripts')]
    notice = packed['NOTICE.txt']
    assert 'visual-companion.md: not shipped' in notice and 'scripts/server.cjs: not shipped' in notice
    assert 'docs/superpowers/specs' in section(packed['SKILL.md'], chat_pack.IN_CLAUDE_CODE)
    assert 'outputs' in section(packed['SKILL.md'], chat_pack.IN_CHAT)


def test_writing_plans_saves_a_download_in_chat_and_a_commit_in_claude_code(real):
    text = real[0]['skills/writing-plans/SKILL.md'].decode('utf-8')
    assert 'agentic workers' in section(text, chat_pack.IN_CHAT) and 'outputs' in section(text, chat_pack.IN_CHAT)
    assert 'docs/superpowers/plans' in section(text, chat_pack.IN_CLAUDE_CODE)
    assert 'docs/superpowers/plans' not in section(text, chat_pack.IN_CHAT)
    assert 'For agentic workers' in section(text, chat_pack.IN_CLAUDE_CODE)


def test_executing_plans_runs_every_script_through_bash(real):
    files, manifest, made = real
    packed = packed_text(files, 'executing-plans')
    assert {'scripts/task-start', 'scripts/task-done'} <= set(packed)
    text = packed['SKILL.md']
    assert 'bash <skill folder>/scripts/task-start' in text and 'bash <skill folder>/scripts/task-done' in text
    assert 'bash <skill folder>/../subagent-driven-development/scripts/sdd-workspace' in text
    assert 'bash <skill folder>/../subagent-driven-development/scripts/review-package' in text
    assert 'systematic-debugging' in text and 'diagnosing-bugs' not in text and 'work on a branch' in text.lower()
    for script in ('scripts/task-start', 'scripts/task-done'):
        assert '"${BASH:-bash}" "$sdd/' in packed[script], script
    assert chat_pack.bare_script_calls(files, manifest['allow'], None, chat_pack.needs_of(manifest)) == []
    assert {'subagent-driven-development', 'requesting-code-review'} == set(manifest['skills']['executing-plans']['needs'])


def test_tdd_carries_the_confine_rule(real):
    files, manifest, made = real
    text = files['skills/test-driven-development/SKILL.md'].decode('utf-8')
    assert 'confine the test before its first run' in text
    assert not re.search(r'\bj\d+\b|Sinter local change|mattpocock', text)  # the rule, without the job that made it
    assert 'confine the test before its first run' in files['skills/test-driven-development/NOTICE.txt'].decode()
    assert 'writing-skills' not in files['skills/test-driven-development/writing-good-tests.md'].decode()


def test_the_habit_lines_also_sit_where_the_moment_is(real):
    files = real[0]
    assert DONE_LINE in files['skills/verification-before-completion/SKILL.md'].decode('utf-8')
    assert NO_CREDIT_LINE in files['skills/finishing-a-development-branch/SKILL.md'].decode('utf-8')


def test_finishing_a_branch_on_the_web_opens_the_pr_in_the_web_ui(real):
    text = real[0]['skills/finishing-a-development-branch/SKILL.md'].decode('utf-8')
    part = section(text, chat_pack.IN_CLAUDE_CODE)
    assert 'gh pr create' in part and 'web' in part.lower() and 'worktree' in part
    assert 'CLAUDE_CODE_REMOTE' in part and 'push' in part
    assert 'Not available in chat' in section(text, chat_pack.IN_CHAT)


def test_receiving_a_review_on_the_web_names_what_gh_can_do(real):
    text = real[0]['skills/receiving-code-review/SKILL.md'].decode('utf-8')
    part = section(text, chat_pack.IN_CLAUDE_CODE)
    assert '`gh` is not available' not in text and 'gh api repos/' in part and 'GraphQL' in part


def test_requesting_a_review_on_the_web_takes_the_base_from_the_default_branch(real):
    part = section(real[0]['skills/requesting-code-review/SKILL.md'].decode('utf-8'), chat_pack.IN_CLAUDE_CODE)
    assert 'git merge-base origin/HEAD HEAD' in part and 'origin/main' not in part


def test_requesting_a_review_in_chat_reviews_the_pasted_diff(real):
    files, manifest, made = real
    chat = section(files['skills/requesting-code-review/SKILL.md'].decode('utf-8'), chat_pack.IN_CHAT)
    assert 'diff' in chat and 'code-reviewer.md' in chat
    assert any(entry['term'] == 'coordinator' and entry.get('why') for entry in manifest['allow'])


def test_no_subagent_driven_file_runs_a_script_from_a_relative_path(real):
    for path, each in packed_text(real[0], 'subagent-driven-development').items():
        assert 'bash scripts/' not in each, path  # the repo is the working folder, not the skill folder


def test_the_subagent_driven_scripts_ship_with_the_skill(real):
    packed = set(packed_text(real[0], 'subagent-driven-development'))
    assert {'scripts/sdd-workspace', 'scripts/task-brief', 'scripts/review-package', 'implementer-prompt.md',
            're-review-prompt.md', 'task-reviewer-prompt.md'} <= packed


@pytest.mark.skipif(sys.platform == 'win32', reason='a zip extracted on Windows keeps no unix mode: the 0644 case '
                    'needs a unix extract, and Windows bash may be WSL, which sees a different filesystem')
@pytest.mark.skipif(shutil.which('bash') is None, reason='bash is not installed')
def test_task_start_runs_at_mode_0644_from_the_extracted_pack(real, tmp_path):
    plugin = extract(real[2]['sinter-chat.zip'], tmp_path / 'plugin')
    script = plugin / 'skills' / 'executing-plans' / 'scripts' / 'task-start'
    script.chmod(0o644)
    for each in (plugin / 'skills' / 'subagent-driven-development' / 'scripts').iterdir():
        each.chmod(0o644)
    project = tmp_path / 'project'
    (project / 'docs').mkdir(parents=True)
    git(project, 'init', '-q', '-b', 'main')
    (project / 'docs' / 'plan.md').write_text('# Plan\n\n### Task 1: Thing\n\n- [ ] **Step 1: do it**\n',
                                              encoding='utf-8', newline='\n')
    git(project, 'add', 'docs/plan.md')
    git(project, 'commit', '-q', '-m', 'plan')
    done = subprocess.run(['bash', str(script), 'docs/plan.md', '1'], cwd=project, capture_output=True, text=True,
                          timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    assert 'brief:' in done.stdout and 'base:' in done.stdout, done.stdout


MATTPOCOCK = ('codebase-design', 'domain-modeling', 'grilling', 'writing-for-agents')


def test_the_mattpocock_set_and_design_direction_are_packed_for_both_surfaces(real):
    files, manifest, made = real
    for name in (*MATTPOCOCK, 'security-audit', 'design-direction'):
        text = files[f'skills/{name}/SKILL.md'].decode('utf-8')
        assert not manifest['skills'][name].get('stub') and 'Stub.' not in text.splitlines(), name
        assert 'variant' not in manifest['skills'][name], name  # generated from the upstream SKILL.md
        assert chat_pack.IN_CHAT in text and chat_pack.IN_CLAUDE_CODE in text, name
        assert section(text, chat_pack.IN_CHAT).strip().count('\n') >= 2, name
        for path, each in packed_text(files, name).items():
            if name != 'security-audit' or path != 'NOTICE.txt':  # its NOTICE names run-node as not shipped
                assert '<skill-dir>' not in each and 'run-node' not in each, (name, path)


def test_codebase_design_designs_the_options_in_sequence_in_chat(real):
    files, manifest, made = real
    packed = packed_text(files, 'codebase-design')
    assert {'SKILL.md', 'DEEPENING.md', 'DESIGN-IT-TWICE.md', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    chat = section(packed['SKILL.md'], chat_pack.IN_CHAT)
    assert 'in sequence' in chat and 'DESIGN-IT-TWICE.md' in chat
    assert 'where you have no sub-agents' in packed['DESIGN-IT-TWICE.md']  # the shared file says it too
    assert 'DESIGN-IT-TWICE.md: ' in packed['NOTICE.txt']


def test_systematic_debugging_works_on_uploaded_code_in_the_sandbox_in_chat(real):
    """j92: the superpowers debugging skill is packed, diagnosing-bugs dropped for it (test_skill_pairs.py)."""
    files, manifest, made = real
    packed = packed_text(files, 'systematic-debugging')
    assert {'SKILL.md', 'root-cause-tracing.md', 'defense-in-depth.md', 'condition-based-waiting.md',
            'condition-based-waiting-example.ts', 'find-polluter.sh', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    chat = section(packed['SKILL.md'], chat_pack.IN_CHAT)
    assert 'uploaded' in chat and 'sandbox' in chat and 'no repo history' in chat
    assert 'test-driven-development' in packed['SKILL.md'] and 'verification-before-completion' in packed['SKILL.md']
    assert "bash <skill folder>/find-polluter.sh '.git'" in packed['root-cause-tracing.md']
    assert chat_pack.bare_script_calls(files, manifest['allow'], None, chat_pack.needs_of(manifest)) == []


def test_domain_modeling_hands_the_files_over_as_downloads_in_chat(real):
    files, manifest, made = real
    packed = packed_text(files, 'domain-modeling')
    assert {'SKILL.md', 'GLOSSARY-FORMAT.md', 'ADR-FORMAT.md', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    chat = section(packed['SKILL.md'], chat_pack.IN_CHAT)
    assert 'outputs' in chat and 'download' in chat and 'GLOSSARY.md' in chat
    assert 'commit' in section(packed['SKILL.md'], chat_pack.IN_CLAUDE_CODE).lower()
    kept = {'GLOSSARY-MAP.md', '0001-slug.md', '0002-slug.md'}
    assert kept <= set(manifest['skills']['domain-modeling']['project_files'])
    assert sum(1 for entry in manifest['allow'] if entry['file'] == 'skills/domain-modeling/GLOSSARY-FORMAT.md') == 3


def test_grilling_looks_facts_up_in_the_thread_or_asks_in_chat(real):
    files, manifest, made = real
    text = files['skills/grilling/SKILL.md'].decode('utf-8')
    chat = section(text, chat_pack.IN_CHAT)
    assert 'look each fact up yourself in this thread' in chat and 'ask the user only' in chat
    body = text.replace(chat, '')
    assert 'dispatch a sub-agent to find it' not in body and 'with a sub-agent where you have one' in body


def test_writing_for_agents_ships_its_skill_mechanics_and_names_the_files(real):
    files, manifest, made = real
    packed = packed_text(files, 'writing-for-agents')
    assert {'SKILL.md', 'SKILL-MECHANICS.md', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    assert 'outputs' in section(packed['SKILL.md'], chat_pack.IN_CHAT)
    assert 'edit' in section(packed['SKILL.md'], chat_pack.IN_CLAUDE_CODE).lower()


def test_each_generated_part_holds_its_manifest_surface_text_and_none_of_the_shared_body(real):
    files, manifest, made = real
    generated = {name: skill['surfaces'] for name, skill in manifest['skills'].items() if skill.get('surfaces')}
    assert len(generated) >= 8
    for name, surfaces in generated.items():
        text = files[f'skills/{name}/SKILL.md'].decode('utf-8')
        for heading, key in ((chat_pack.IN_CHAT, 'chat'), (chat_pack.IN_CLAUDE_CODE, 'claude_code')):
            part = section(text, heading).split('\n', 1)[1].strip('\n')
            assert part == surfaces[key].strip('\n'), (name, heading)


def test_security_audit_in_chat_names_no_node_script(real):
    chat = section(real[0]['skills/security-audit/SKILL.md'].decode('utf-8'), chat_pack.IN_CHAT)
    assert chat.strip() and '.cjs' not in chat and 'node ' not in chat
    assert 'guidance' in chat.lower() and 'pasted' in chat and 'uploaded' in chat


def test_security_audit_ships_no_tests_or_run_node(real):
    files, manifest, made = real
    packed = packed_text(files, 'security-audit')
    assert not [path for path in files if path.startswith('skills/security-audit/') and
                (path.endswith('.test.cjs') or 'run-node' in path)]
    assert {'validate-findings.cjs', 'validate-coverage-ledger.cjs', 'report-schema.json'} <= set(packed)
    assert 'node <skill folder>/validate-findings.cjs <output-dir>/findings.json' in packed['VALIDATION-AND-REPORTING.md']
    assert 'node <skill folder>/validate-coverage-ledger.cjs' in packed['RECONNAISSANCE.md']
    assert not [path for path, each in packed.items() if 'Sinter:' in each or 'python3 <skill' in each], 'run-node lines'
    notice = packed['NOTICE.txt']
    assert 'run-node.py: not shipped' in notice and 'validate-findings.test.cjs: not shipped' in notice
    assert 'validate-coverage-ledger.test.cjs: not shipped' in notice
    assert 'only when the user explicitly asks for an audit' in descriptions(files)['security-audit']


def test_no_packed_file_names_the_claude_security_plugin(real):
    files = real[0]
    assert not [path for path, data in files.items() if b'claude-security' in data]


def test_design_direction_is_the_frontend_design_source_under_its_own_name(real):
    files, manifest, made = real
    text = files['skills/design-direction/SKILL.md'].decode('utf-8')
    assert text.startswith('---\nname: design-direction\n') and '\n# Design Direction\n' in text
    assert 'Frontend Design' not in text and 'name: frontend-design' not in text
    packed = packed_text(files, 'design-direction')
    assert {'SKILL.md', 'LICENSE.txt', 'NOTICE.txt'} == set(packed)
    assert 'Frontend Design' in packed['NOTICE.txt'] and 'Design Direction' in packed['NOTICE.txt']
    assert files['skills/design-direction/LICENSE.txt'] == \
        (ROOT / 'third-party/frontend-design/frontend-design/LICENSE.txt').read_bytes()
    edit = manifest['skills']['design-direction']['files'][0]['replace']
    assert edit == [{'old': '# Frontend Design', 'new': '# Design Direction', 'count': 1}]
    assert 'outputs' in section(text, chat_pack.IN_CHAT)


def test_a_skill_that_needs_another_names_it(real):
    manifest = {'skills': {'a': {'needs': ['b']}, 'b': {}}}
    assert chat_pack.needs_problems({'skills/a/SKILL.md': b'Uses b.\n', 'skills/b/SKILL.md': b''}, manifest) == [
        'skills/a/SKILL.md: needs b but never names the b skill']
    assert chat_pack.needs_problems({'skills/a/SKILL.md': b'Needs the `b` skill beside it.\n'}, manifest) == []
    files, manifest, made = real
    assert chat_pack.needs_problems(files, manifest) == []


def test_unaccounted_names_a_new_upstream_file():
    manifest = {'skills': {'s': {
        'frontmatter': {'name': 's', 'description': 'x'}, 'pins': {'third-party/p/s/SKILL.md': 'x'},
        'files': [{'path': 'SKILL.md', 'source': 'third-party/p/s/SKILL.md', 'action': 'generate',
                   'generator': 'frontmatter'}, {'path': 'a.md', 'source': 'third-party/p/s/a.md', 'action': 'copy'}]}}}
    listed = ['third-party/p/LICENSE', 'third-party/p/s/SKILL.md', 'third-party/p/s/a.md', 'third-party/p/s/new.md',
              'third-party/p/s/tests/t.py', 'third-party/p/s/__pycache__/a.cpython-313.pyc']
    assert chat_pack.unaccounted(manifest, listed) == ["third-party/p/s/new.md: in s's source folder, neither packed "
                                                       "nor dropped"]
    manifest['skills']['s']['stub'] = True
    assert chat_pack.unaccounted(manifest, listed) == []


def test_the_budget_check_catches_too_many_skills_and_a_long_sum():
    def skills(count: int, length: int) -> dict[str, bytes]:
        return {f'skills/s{index}/SKILL.md': f'---\nname: s{index}\ndescription: {"x" * length}\n---\n'.encode()
                for index in range(count)}
    assert chat_pack.budget_problems(skills(30, 10)) == []
    assert [problem for problem in chat_pack.budget_problems(skills(31, 10)) if '31 skills' in problem]
    long = chat_pack.DESCRIPTION_SUM_LIMIT // 2 + 1
    assert [problem for problem in chat_pack.budget_problems(skills(2, long)) if 'description' in problem]


J47_PARTS = {'website': 'check.py', 'production-change': 'docs/changes/', 'project-analysis': 'docs/analysis/',
             'stacks': 'the repo'}  # hand-written variants: what each Claude Code part names


def parts(text: str) -> dict[str, list[str]]:
    """{heading: its non-empty lines, heading aside} for the two surface parts."""
    return {heading: [line for line in section(text, heading).splitlines()[1:] if line.strip()]
            for heading in (chat_pack.IN_CHAT, chat_pack.IN_CLAUDE_CODE)}


def test_every_j47_variant_has_a_real_claude_code_part(real):
    files, manifest, made = real
    for name, token in J47_PARTS.items():
        text = files[f'skills/{name}/SKILL.md'].decode('utf-8')
        for heading, lines in parts(text).items():
            assert len(lines) >= 3, (name, heading)
        code = '\n'.join(parts(text)[chat_pack.IN_CLAUDE_CODE])
        assert token in code and 'commit' in code.lower(), name
    text = files['skills/humanizer/SKILL.md'].decode('utf-8')
    found = parts(text)
    assert all(len(lines) >= 3 for lines in found.values())
    chat, code = ('\n'.join(found[heading]) for heading in (chat_pack.IN_CHAT, chat_pack.IN_CLAUDE_CODE))
    assert 'pasted' in chat and 'upload' in chat and 'in place' in code
    assert 'design-direction' in files['skills/website/SKILL.md'].decode('utf-8')


def test_the_production_change_claude_code_part_confirms_the_folder_and_warns_a_cloud_machine(real):
    text = real[0]['skills/production-change/SKILL.md'].decode('utf-8')
    code = '\n'.join(parts(text)[chat_pack.IN_CLAUDE_CODE])
    assert 'CLAUDE_CODE_REMOTE' in code and 'confirm' in code and 'never edit `.gitignore`' in code


def test_each_j47_variant_opens_with_its_two_parts(real):
    files, manifest, made = real
    for name in J47_PARTS:
        body = files[f'skills/{name}/SKILL.md'].decode('utf-8').split('---\n', 2)[2]
        lines = body.splitlines()
        assert lines[0].startswith('# ') and lines[2] == chat_pack.SURFACE_LINE and lines[4] == chat_pack.IN_CHAT, name
        headings = [line for line in lines if line.startswith('## ')]
        assert headings[:2] == [chat_pack.IN_CHAT, chat_pack.IN_CLAUDE_CODE], name
        assert headings[2] == chat_pack.BOTH_SURFACES, name


def test_no_real_skill_is_a_stub(real):
    files, manifest, made = real
    assert not [name for name, skill in manifest['skills'].items() if 'stub' in skill]
    assert chat_pack.stub_problems(files) == []
    planted = {'skills/a/SKILL.md': b'# A\n\n## In chat\n\nStub.\n', 'skills/b/SKILL.md': b'Stub. later\n',
               'skills/c/SKILL.md': b'- Stub.\nStub\nThe stubbed part, a stub in prose.\nStub the network call.\n',
               'skills/a/notes.md': b'Stub.\n'}
    said = 'a line starts with Stub: its part is not written'
    assert chat_pack.stub_problems(planted) == [f'skills/a/SKILL.md:5: {said}', f'skills/b/SKILL.md:1: {said}',
                                                f'skills/c/SKILL.md:1: {said}', f'skills/c/SKILL.md:2: {said}']


def test_every_chat_copy_is_chat_only_or_read_on_both_surfaces(real):
    files, manifest, made = real
    for name, skill in manifest['skills'].items():
        for entry in skill.get('files', []):
            if entry['action'] != 'chat':
                continue
            assert entry.get('surface') in ('chat', 'both'), (name, entry['path'])
            if entry['surface'] == 'chat':  # Claude Code reads the source's own copy at another path
                assert [other for other in skill['files'] if other is not entry and other.get('action') == 'copy'
                        and other.get('source') == entry['source']], (name, entry['path'])


def how_to_gaps(text: str, manifest: dict) -> list[tuple[str, str | None]]:
    """(skill, None) when the skill has no line of its own (`- name `), (skill, need) when no line names both."""
    lines = text.splitlines()

    def named(name: str, line: str) -> bool:
        return re.search(rf'(?<![\w-]){re.escape(name)}(?![\w-])', line) is not None
    gaps = []
    for name, skill in manifest['skills'].items():
        if not [line for line in lines if line.startswith(f'- {name} ')]:
            gaps.append((name, None))
        gaps += [(name, need) for need in skill.get('needs', [])
                 if not [line for line in lines if named(name, line) and named(need, line)]]
    return gaps


def test_the_how_to_names_every_skill_and_each_needs_pair(real):
    files, manifest, made = real
    text = files['HOW-TO.md'].decode('utf-8')
    assert how_to_gaps(text, manifest) == []
    dropped = next(line for line in text.splitlines() if line.startswith('- requesting-code-review '))
    assert how_to_gaps(text.replace(dropped + '\n', ''), manifest) == [('requesting-code-review', None)]


def test_the_how_to_names_only_the_plugin_zip(real):
    how = real[0]['HOW-TO.md'].decode('utf-8')
    assert chat_pack.PLUGIN_ZIP in how and not re.search(r'sinter-chat-\d', how)


# Manifest faults, over a reader of planted files.

A_SHA = hashlib.sha256(b'a\n').hexdigest()
FRONT = {'name': 'demo', 'description': 'Does one thing.'}
DEMO_SOURCE = b'---\nname: demo\nlicense: MIT\ndescription: long <x>\n---\n# Demo\n\nBody.\n'
THIRD_SOURCE = b'---\nname: demo\ndescription: x\n---\n# Demo\n\nBody.\n'
VARIANT_BODY = b'# Demo\n\n## In chat\n\nx\n\n## In Claude Code\n\ny\n'
PLANTED = {'src/a.md': b'a\n', 'src/b.md': b'b\n', 'src/c.md': b'one two one\n', 'src/demo/SKILL.md': DEMO_SOURCE,
           'src/user/SKILL.md': b'---\nname: demo\ndescription: x\ndisable-model-invocation: true\n---\n# Demo\n',
           'src/tools/SKILL.md': b'---\nname: demo\ndescription: x\nallowed-tools: Read\n---\n# Demo\n',
           'third-party/p/LICENSE': b'licence text\n', 'third-party/p/demo/SKILL.md': THIRD_SOURCE,
           'third-party/p/demo/a.md': b'keep\ncut\n', 'third-party/p/demo/b.md': b'b\n',
           'third-party/p/demo/c.md': b'c\n', 'chat/skills/demo/b.md': b'chat b\n',
           'chat/skills/demo/SKILL.md': VARIANT_BODY, 'chat/skills/demo/FRONT.md': b'---\nname: demo\n---\n# Demo\n',
           'rules/r.md': b'---\npaths:\n  - "src/**"\n---\n# R\n'}
VARIANT = {'frontmatter': FRONT, 'variant': 'chat/skills/demo/SKILL.md', 'variant_of': 'src/a.md',
           'pins': {'src/a.md': A_SHA}}
SURFACES = {'chat': 'Paste it.', 'claude_code': 'Run it.'}
ORIGIN = {'plugin': 'x@y', 'version': '1.0', 'licence': 'Apache-2.0', 'licence_file': 'third-party/p/LICENSE'}


def _sha(path: str) -> str:
    return hashlib.sha256(PLANTED[path]).hexdigest()


def _generated(source: str = 'src/demo/SKILL.md', **keys) -> dict:
    return {'frontmatter': FRONT, 'surfaces': SURFACES, 'pins': {source: _sha(source)},
            'files': [{'path': 'SKILL.md', 'source': source, 'action': 'generate', 'generator': 'frontmatter'}], **keys}


def _third(**keys) -> dict:
    """A third-party variant with its origin; `_manifest` carries the origins."""
    return {'frontmatter': FRONT, 'variant': 'chat/skills/demo/SKILL.md', 'variant_of': 'third-party/p/demo/SKILL.md',
            'pins': {'third-party/p/demo/SKILL.md': _sha('third-party/p/demo/SKILL.md')}, 'origin': 'p',
            'changes': ['Rewritten.'], '_manifest': {'origins': {'p': ORIGIN}}, **keys}


def _planted(manifest: dict, plugin: bytes = b'{"name": "sinter"}') -> chat_pack.Reader:
    tree = {'chat/manifest.json': json.dumps(manifest).encode('utf-8'), 'chat/plugin.json': plugin,
            'chat/INSTRUCTIONS.md': b'x\n', 'chat/HOW-TO.md': b'x\n', **PLANTED}
    return lambda prefixes: {path: data for path, data in tree.items()
                             if any(path == prefix or path.startswith(prefix + '/') for prefix in prefixes)}


def _one(skill) -> dict:
    """{'skills': {'demo': skill}} plus the skill's `_manifest` top keys; a None value drops its key."""
    if not isinstance(skill, dict):
        return {'skills': {'demo': skill}}
    skill = {key: value for key, value in skill.items() if value is not None}
    return {**skill.pop('_manifest', {}), 'skills': {'demo': skill}}


def _copy(path: str, source: str = 'src/a.md') -> dict:
    return {'path': path, 'source': source, 'action': 'copy'}


@pytest.mark.parametrize('skill, said', [
    ({**VARIANT, 'files': [{'path': 'a.md', 'source': 'src/a.md', 'action': 'move'}]}, 'action'),
    ({**VARIANT, 'files': [{'path': 'b.md', 'source': 'src/b.md', 'action': 'chat', 'why': 'x'}]}, 'pins its source'),
    ({**VARIANT, 'files': [{'source': 'src/a.md', 'action': 'drop'}]}, 'says why'),
    ({**VARIANT, 'files': [{'path': 'a.md', 'source': 'src/*.md', 'action': 'chat', 'why': 'x'}]},
     'glob only for copy'),
    ({**VARIANT, 'files': [_copy('a.md', 'src/gone.md')]}, 'missing source src/gone.md'),
    ({**VARIANT, 'files': [_copy('', 'src/*.py')]}, 'glob matching no file'),
    ({**VARIANT, 'files': [_copy('../a.md')]}, 'bad path'),
    ({**VARIANT, 'files': [_copy('refs/../../a.md')]}, 'bad path'),
    ({**VARIANT, 'files': [_copy('/a.md')]}, 'bad path'),
    ({**VARIANT, 'files': [_copy('refs\\a.md')]}, 'bad path'),
    ({**VARIANT, 'files': [_copy('refs/')]}, 'bad path'),
    ({**VARIANT, 'files': [_copy('refs', 'src/*.md')]}, 'a glob copies into a folder'),
    ({**VARIANT, 'files': [_copy('a.md'), _copy('a.md', 'src/b.md')]}, 'two entries write skills/demo/a.md'),
    ({**VARIANT, 'files': [_copy('', 'src/*.md'), _copy('b.md', 'src/b.md')]}, 'two entries write skills/demo/b.md'),
    ({**VARIANT, 'files': [_copy('SKILL.md')]}, 'two entries write skills/demo/SKILL.md'),
    ({'frontmatter': FRONT, 'variant': 'chat/skills/demo/SKILL.md', 'files': []}, 'variant_of'),
    ({'frontmatter': FRONT, 'variant': 'chat/skills/demo/SKILL.md', 'variant_of': 'src/a.md', 'files': []},
     'variant_of'),
    (_generated(files=[{'path': 'SKILL.md', 'action': 'generate', 'generator': 'frontmatter'}]), 'reads a source'),
    (_third(files=[_copy('NOTICE.txt')]), 'two entries write skills/demo/NOTICE.txt'),
    (_third(files=[_copy('LICENSE.txt')]), 'two entries write skills/demo/LICENSE.txt'),
    ('a skill', 'skill demo is not an object'),
    ({**VARIANT, 'files': ['a.md']}, 'skill demo, entry 1 is not an object'),
    ({**VARIANT, 'files': 'a.md'}, 'skill demo: files is not a list'),
    ({**VARIANT, 'frontmatter': None}, 'frontmatter'),
    ({**VARIANT, 'frontmatter': {'name': 'other', 'description': 'x'}}, 'frontmatter name other'),
    ({**VARIANT, 'frontmatter': {'name': 'demo'}}, 'exactly name and description'),
    ({**VARIANT, 'surfaces': SURFACES}, 'not both'),
    ({'frontmatter': FRONT, 'files': []}, 'neither'),
    (_generated(files=[]), 'frontmatter generator'),
    (_generated(surfaces={'chat': 'x'}), 'surfaces'),
    ({**VARIANT, 'variant': 'chat/skills/demo/FRONT.md'}, 'body only'),
    (_generated('src/user/SKILL.md'), 'user-only'),
    (_generated('src/tools/SKILL.md'), 'allowed-tools'),
    ({**VARIANT, 'files': [{**_copy('b.md', 'src/b.md'), 'replace': [{'old': 'b', 'new': 'c'}], 'why': 'x'}]},
     'pins'),
    ({**VARIANT, 'files': [{**_copy('a.md'), 'replace': [{'old': 'a', 'new': 'c'}]}]}, 'why'),
    ({**VARIANT, 'files': [{**_copy('', 'src/*.md'), 'replace': [{'old': 'a', 'new': 'c'}], 'why': 'x'}]},
     'one file'),
    ({**VARIANT, 'files': [{**_copy('a.md'), 'replace': [{'old': '', 'new': 'c'}], 'why': 'x'}]}, 'replace'),
    ({**VARIANT, 'needs': ['zzz']}, 'needs zzz, which is not packed'),
    ({**VARIANT, 'needs': ['demo']}, 'needs itself'),
    ({**VARIANT, 'origin': 'zzz'}, 'origin zzz'),
    (_third(origin=None), 'names its origin'),
    (_third(changes=[]), 'changes'),
    (_third(_manifest={'origins': {'p': {**ORIGIN, 'licence_file': ''}}}), 'licence_file'),
    (_third(_manifest={'origins': {'p': {'licence': 'MIT', 'licence_file': 'third-party/p/LICENSE'}}}),
     'url and commit, or plugin and version'),
    (_third(_manifest={'origins': {'p': {**ORIGIN, 'plugin': None, 'url': 'https://example.com/p'}}}),
     'url without commit'),
    ({**VARIANT, 'files': [], 'based_on': 'x'}, 'based_on goes with an origin'),
    (_third(based_on=''), 'based_on'),
    ({**VARIANT, 'files': [{**_copy('', 'src/*.md'), 'surface': 'chat'}]}, 'surface on a glob'),
    ({**VARIANT, 'files': [{**_copy('a.md'), 'surface': 'chat only'}]}, "surface is 'chat'"),
    ({**VARIANT, 'files': [{'path': 'a.md', 'source': 'src/a.md', 'action': 'chat', 'why': 'x'}]},
     "a chat copy says its surface: 'chat' or 'both'"),
    ({**VARIANT, 'files': [], 'stub': True}, 'skill demo is a stub'),
    ({**VARIANT, 'files': [], '_manifest': {'dropped': {'demo': {'why': 'x'}}}}, 'also packed'),
    ({**VARIANT, 'files': [], '_manifest': {'dropped': {'old': {'why': 'x', 'for': 'zzz'}}}}, 'for zzz'),
    ({**VARIANT, 'files': [], '_manifest': {'dropped': {'old': {}}}}, 'says why'),
    ({**VARIANT, 'files': [{'path': 'x.md', 'source': 'src/a.md', 'action': 'generate', 'generator': 'nope'}]},
     'generator nope is none of frontmatter, stacks-index'),
    (_generated(pins={}), 'the frontmatter generator pins its source'),
    ({**VARIANT, 'files': [{'path': 'x.md', 'source': 'src/a.md', 'action': 'generate', 'generator': 'frontmatter'}]},
     'the frontmatter generator writes SKILL.md'),
    (_third(_manifest={'origins': {'p': {**ORIGIN, 'licence': ''}}}), 'no licence.'),
    (_third(_manifest={'origins': {'p': {**ORIGIN, 'local_changes': 'x'}}}), 'local_changes is not a list'),
    (_third(_manifest={'origins': {'p': {**ORIGIN, 'licence_file': 'third-party/p/GONE'}}}),
     'missing licence_file third-party/p/GONE'),
    ({**VARIANT, 'needs': 'zzz'}, 'needs is not a list'),
    ({**VARIANT, 'changes': 'x'}, 'changes is not a list'),
    ({**VARIANT, 'project_files': {'a.md': ''}}, 'project_files (demo)'),
    ({**VARIANT, 'files': [], '_manifest': {'project_files': ['a.md']}}, 'project_files (top)'),
])
def test_a_manifest_fault_refuses(skill, said):
    with pytest.raises(config.Refusal) as refused:
        chat_pack.contents(_planted(_one(skill)), VERSION)
    assert said in str(refused.value)


@pytest.mark.parametrize('plugin, said', [(b'[]', 'not an object'), (b'"sinter"', 'not an object'),
                                           (b'{"description": "x"}', 'no name'), (b'{"name": ""}', 'no name')])
def test_a_plugin_json_fault_refuses(plugin, said):
    with pytest.raises(config.Refusal) as refused:
        chat_pack.contents(_planted({'skills': {'demo': {**VARIANT, 'files': []}}}, plugin), VERSION)
    assert said in str(refused.value) and chat_pack.PLUGIN in str(refused.value)


def test_a_sound_planted_manifest_packs():
    manifest = {'skills': {'demo': {**VARIANT, 'files': [_copy('refs/', 'src/*.md'), _copy('extra.md')]}}}
    files = chat_pack.contents(_planted(manifest), VERSION)
    assert sorted(path for path in files if path.startswith('skills/')) == [
        'skills/demo/SKILL.md', 'skills/demo/extra.md', 'skills/demo/refs/a.md', 'skills/demo/refs/b.md',
        'skills/demo/refs/c.md']


def test_a_generated_skill_md_gets_frontmatter_surface_line_and_parts():
    files = chat_pack.contents(_planted({'skills': {'demo': _generated()}}), VERSION)
    assert files['skills/demo/SKILL.md'] == (
        f'---\nname: demo\ndescription: Does one thing.\n---\n# Demo\n\n{chat_pack.SURFACE_LINE}\n\n## In chat\n\n'
        f'Paste it.\n\n## In Claude Code\n\nRun it.\n\n## Both surfaces\n\nBody.\n').encode()


def test_the_opening_body_text_of_a_generated_skill_gets_its_own_shared_heading():
    skill = {'frontmatter': FRONT, 'surfaces': SURFACES}
    head = f'---\nname: demo\ndescription: Does one thing.\n---\n'
    parts = f'{chat_pack.SURFACE_LINE}\n\n## In chat\n\nPaste it.\n\n## In Claude Code\n\nRun it.'
    assert chat_pack._skill_md(skill, 'Body.\n') == f'{head}{parts}\n\n## Both surfaces\n\nBody.\n'.encode()
    assert chat_pack._skill_md(skill, '\nBody.\n') == f'{head}{parts}\n\n## Both surfaces\n\nBody.\n'.encode()
    assert chat_pack._skill_md(skill, '\n# Demo\n\n\nBody.\n\n## Later\n\nMore.\n') == (
        f'{head}# Demo\n\n{parts}\n\n## Both surfaces\n\nBody.\n\n## Later\n\nMore.\n').encode()


def test_a_generated_skill_whose_body_opens_with_a_part_heading_gets_no_shared_heading():
    skill = {'frontmatter': FRONT, 'surfaces': SURFACES}
    head = f'---\nname: demo\ndescription: Does one thing.\n---\n'
    parts = f'{chat_pack.SURFACE_LINE}\n\n## In chat\n\nPaste it.\n\n## In Claude Code\n\nRun it.'
    assert chat_pack._skill_md(skill, '## Later\n\nMore.\n') == f'{head}{parts}\n\n## Later\n\nMore.\n'.encode()
    assert chat_pack._skill_md(skill, '# Demo\n\n## Later\n\nMore.\n') == (
        f'{head}# Demo\n\n{parts}\n\n## Later\n\nMore.\n').encode()
    assert chat_pack._skill_md(skill, '# Demo\n') == f'{head}# Demo\n\n{parts}\n'.encode()


def test_a_variant_gets_the_manifest_frontmatter_and_the_surface_line():
    files = chat_pack.contents(_planted({'skills': {'demo': {**VARIANT, 'files': []}}}), VERSION)
    assert files['skills/demo/SKILL.md'] == (
        f'---\nname: demo\ndescription: Does one thing.\n---\n# Demo\n\n{chat_pack.SURFACE_LINE}\n\n## In chat\n\n'
        f'x\n\n## In Claude Code\n\ny\n').encode()


def test_replace_edits_apply_in_order_and_refuse_a_miss():
    def packed(edits: list[dict]) -> dict[str, bytes]:
        entry = {**_copy('c.md', 'src/c.md'), 'replace': edits, 'why': 'shorter'}
        skill = {**VARIANT, 'pins': {**VARIANT['pins'], 'src/c.md': _sha('src/c.md')}, 'files': [entry]}
        return chat_pack.contents(_planted({'skills': {'demo': skill}}), VERSION)
    assert packed([{'old': 'one', 'new': '1', 'count': 2}, {'old': '1 two', 'new': 'x'}])['skills/demo/c.md'] == \
        b'x 1\n'
    for edits in ([{'old': 'three', 'new': '3'}], [{'old': 'one', 'new': '1'}],
                  [{'old': 'one', 'new': '1', 'count': 2}, {'old': 'one', 'new': 'x'}]):
        with pytest.raises(config.Refusal) as refused:
            packed(edits)
        assert 'replace' in str(refused.value) and 'demo' in str(refused.value) and 'c.md' in str(refused.value)


def test_the_notice_names_origin_licence_and_every_changed_file():
    skill = _generated('third-party/p/demo/SKILL.md', origin='p', changes=['One change.'])
    skill['pins'] = {**skill['pins'], 'third-party/p/demo/a.md': _sha('third-party/p/demo/a.md'),
                     'third-party/p/demo/b.md': _sha('third-party/p/demo/b.md')}
    skill['files'] = [*skill['files'],
                      {**_copy('a.md', 'third-party/p/demo/a.md'), 'replace': [{'old': 'cut\n', 'new': ''}],
                       'why': 'a line cut'},
                      {'path': 'b.md', 'source': 'third-party/p/demo/b.md', 'action': 'chat', 'why': 'a chat copy',
                       'surface': 'both'},
                      {'source': 'third-party/p/demo/c.md', 'action': 'drop', 'why': 'not for chat'}]
    manifest = {'origins': {'p': {**ORIGIN, 'local_changes': ['One local change.']}}, 'skills': {'demo': skill}}
    files = chat_pack.contents(_planted(manifest), VERSION)
    notice = files['skills/demo/NOTICE.txt'].decode('utf-8')
    assert notice.startswith('demo\n\nOrigin: plugin x@y\nVersion: 1.0\n')
    assert 'Licence: Apache-2.0, LICENSE.txt beside this file.\n' in notice and 'frontmatter shortened' in notice
    for line in ('- a.md: a line cut\n', '- b.md: a chat copy\n', '- c.md: not shipped: not for chat\n',
                 '- One change.\n', "Sinter's copy also differs from upstream:\n- One local change.\n"):
        assert line in notice, line
    assert 'rewritten for claude.ai' not in notice
    assert files['skills/demo/LICENSE.txt'] == b'licence text\n' and files['skills/demo/a.md'] == b'keep\n'
    assert 'rewritten for claude.ai' in chat_pack.contents(_planted(_one(_third())), VERSION)[
        'skills/demo/NOTICE.txt'].decode('utf-8')


# Readers over a tmp repo.

def small_repo(tmp_path: Path) -> Path:
    folder = tmp_path / 'small'
    for rel, text in {'src/a.md': 'a\n', 'src/deep/b.md': 'b\n', 'src/gone.md': 'g\n', 'tests/t.py': 't\n',
                      '.gitignore': 'src/ignored.md\n'}.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text, encoding='utf-8', newline='\n')
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def test_the_tree_reader_reads_the_working_tree_as_the_next_commit(tmp_path):
    folder = small_repo(tmp_path)
    (folder / 'src/a.md').write_text('edited\n', encoding='utf-8', newline='\n')
    (folder / 'src/new.md').write_text('new\n', encoding='utf-8', newline='\n')
    (folder / 'src/ignored.md').write_text('ignored\n', encoding='utf-8', newline='\n')
    (folder / 'src/gone.md').unlink()
    read = chat_pack.tree_reader(folder)
    assert read(['src', 'tests', 'absent']) == {'src/a.md': b'edited\n', 'src/deep/b.md': b'b\n',
                                                'src/new.md': b'new\n'}  # tests/ is export-ignore
    assert chat_pack.head_reader(folder, git(folder, 'rev-parse', 'HEAD'))(['src']) == {
        'src/a.md': b'a\n', 'src/deep/b.md': b'b\n', 'src/gone.md': b'g\n'}


def test_the_head_reader_reads_the_given_commit_in_chunks(tmp_path, monkeypatch):
    folder = small_repo(tmp_path)
    first = git(folder, 'rev-parse', 'HEAD')
    (folder / 'src/a.md').write_text('second\n', encoding='utf-8', newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    prefixes = ['src/a.md', 'src/deep', 'src/gone.md', 'absent/one.md']
    whole = chat_pack.head_reader(folder, first)(prefixes)
    assert whole == {'src/a.md': b'a\n', 'src/deep/b.md': b'b\n', 'src/gone.md': b'g\n'}
    calls = []
    real_git = chat_pack.pack._git

    def counting(sinter, *args, **kwargs):
        if 'archive' in args:
            calls.append(args)
        return real_git(sinter, *args, **kwargs)
    monkeypatch.setattr(chat_pack, 'ARGV_CHUNK_CHARS', 12)
    monkeypatch.setattr(chat_pack.pack, '_git', counting)
    assert chat_pack.head_reader(folder, first)(prefixes) == whole
    assert len(calls) == 3 and not any('absent/one.md' in call for call in calls)  # one confirmed prefix each


# Tmp git repos seeded from the real chat/ and HEAD's sources.

@pytest.fixture(scope='module')
def seed() -> dict[str, bytes]:
    manifest = json.loads((ROOT / chat_pack.MANIFEST).read_text(encoding='utf-8'))
    return chat_pack.tree_reader(ROOT)(['chat', *chat_pack._wanted(manifest)])


def repo(tmp_path: Path, seed: dict[str, bytes]) -> Path:
    folder = tmp_path / 'Team Folder' / 'Sinter'  # a space in the path
    planted = {**seed, 'other.txt': b'other\n', '.gitignore': b'private-names.local.txt\n'}
    for rel, data in planted.items():
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_bytes(data)
    shutil.copyfile(ROOT / '.gitattributes', folder / '.gitattributes')
    (folder / 'private-names.local.txt').write_text(f'{PRIVATE}\n', encoding='utf-8', newline='\n')
    git(folder, 'init', '-q')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '-m', 'one')
    return folder


def commit(folder: Path, rel: str, text: str) -> None:
    path = folder / rel
    path.write_bytes(path.read_bytes() + text.encode('utf-8'))
    git(folder, 'commit', '-q', '-am', 'two')


def refusal(folder: Path, out: Path) -> str:
    with pytest.raises(config.Refusal) as refused:
        chat_pack.build(folder, out, NOW, None)
    return str(refused.value)


def test_a_pack_writes_the_zips_and_the_texts(tmp_path, seed):
    folder = repo(tmp_path, seed)
    sha = git(folder, 'rev-parse', 'HEAD')
    lines = chat_pack.build(folder, tmp_path / 'out', NOW, None)
    final = tmp_path / 'out' / f'sinter-chat-2026-11-06-{sha[:7]}'
    assert sorted(path.relative_to(final).as_posix() for path in final.rglob('*') if path.is_file()) == sorted(
        ['sinter-chat.zip', 'INSTRUCTIONS.md', 'HOW-TO.md', 'stand-in-maker.html',
         *(f'skills/{name}.zip' for name in SKILLS)])
    assert (final / 'INSTRUCTIONS.md').read_bytes() == seed['chat/INSTRUCTIONS.md']
    assert 'Not run' in lines[0] and lines[1].startswith('SHA-256 sinter-chat.zip ')
    assert sorted(path.name for path in (tmp_path / 'out').iterdir()) == [final.name]  # no temp sibling left


def test_the_pack_folder_page_is_the_zips_and_the_repos(tmp_path, seed):
    folder = repo(tmp_path, seed)
    sha = git(folder, 'rev-parse', 'HEAD')
    lines = chat_pack.build(folder, tmp_path / 'out', NOW, None)
    final = tmp_path / 'out' / f'sinter-chat-2026-11-06-{sha[:7]}'
    zipped = entries((final / 'skills/private-data.zip').read_bytes())['private-data/stand-in-maker.html']
    repo_page = (ROOT / 'skills/private-data/skill/stand-in-maker.html').read_bytes()
    assert (final / 'stand-in-maker.html').read_bytes() == zipped == repo_page
    assert ', INSTRUCTIONS.md, HOW-TO.md, stand-in-maker.html. Plugin ' in lines[0]


def test_a_top_copy_not_packed_refuses(tmp_path, seed, monkeypatch):
    folder = repo(tmp_path, seed)
    monkeypatch.setattr(chat_pack, 'TOP_COPIES', {'page.html': 'skills/none/page.html'})
    assert refusal(folder, tmp_path / 'out') == 'No packed skills/none/page.html for the pack folder.'
    assert not (tmp_path / 'out').exists()


def test_an_uncommitted_manifest_source_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    (folder / 'skills/website/skill/check.py').write_text('changed\n', encoding='utf-8', newline='\n')
    said = refusal(folder, tmp_path / 'out')
    assert 'uncommitted' in said and 'skills/website/skill/check.py' in said
    git(folder, 'checkout', '--', 'skills/website/skill/check.py')
    (folder / 'skills/website/skill/data/new.json').write_text('{}\n', encoding='utf-8', newline='\n')  # a glob's
    assert 'skills/website/skill/data/new.json' in refusal(folder, tmp_path / 'out')
    (folder / 'skills/website/skill/data/new.json').unlink()
    (folder / 'skills/website/skill/website_css.py').unlink()  # deleted in the tree: ` D`
    assert 'skills/website/skill/website_css.py' in refusal(folder, tmp_path / 'out')


def test_an_uncommitted_chat_file_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    (folder / 'chat/skills/website/notes.md').write_text('x\n', encoding='utf-8', newline='\n')
    assert 'chat/skills/website/notes.md' in refusal(folder, tmp_path / 'out')


def test_an_uncommitted_file_elsewhere_does_not_refuse(tmp_path, seed):
    folder = repo(tmp_path, seed)
    (folder / 'other.txt').write_text('changed\n', encoding='utf-8', newline='\n')
    (folder / 'skills/website/skill/notes.txt').write_text('untracked\n', encoding='utf-8', newline='\n')
    chat_pack.build(folder, tmp_path / 'out', NOW, None)


@pytest.mark.parametrize('source, rewrite', [
    ('skills/website/skill/SKILL.md', 'chat/skills/website/SKILL.md'),
    ('skills/production-change/skill/record.md', 'chat/skills/production-change/record.md'),
    ('third-party/humanizer/humanizer/SKILL.md', 'chat/manifest.json frontmatter'),
    ('skills/stacks/skill/pieces/python.md', 'chat/manifest.json skill stacks, pieces/python.md replace'),
    ('rules/values.md', 'chat/INSTRUCTIONS.md'),  # A-F17: the always-on Project text copies the rules by hand
])
def test_a_changed_pinned_source_refuses_naming_it(tmp_path, seed, source, rewrite):
    folder = repo(tmp_path, seed)
    commit(folder, source, '\nA new line.\n')
    said = refusal(folder, tmp_path / 'out')
    assert said.startswith('Pin mismatch') and f'{rewrite} rewrites {source}' in said
    assert hashlib.sha256((folder / source).read_bytes()).hexdigest() in said


def test_every_stale_pin_refuses_in_one_message(tmp_path, seed):
    # j90B M10: a rule both INSTRUCTIONS.md and working-habits copy, plus a skill's source: one refusal names all three
    folder = repo(tmp_path, seed)
    commit(folder, 'rules/values.md', '\nA new line.\n')
    commit(folder, 'skills/website/skill/SKILL.md', '\nA new line.\n')
    said = refusal(folder, tmp_path / 'out')
    assert said.startswith('Pin mismatch')
    assert 'chat/INSTRUCTIONS.md rewrites rules/values.md' in said
    assert 'chat/skills/working-habits/SKILL.md rewrites rules/values.md' in said
    assert 'chat/skills/website/SKILL.md rewrites skills/website/skill/SKILL.md' in said


def test_a_private_name_in_chat_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    commit(folder, 'chat/HOW-TO.md', f'Ask {PRIVATE.lower()} for access.\n')
    said = refusal(folder, tmp_path / 'out')
    assert 'private name' in said and 'HOW-TO.md' in said and not (tmp_path / 'out').exists()


def test_a_private_name_in_the_manifest_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    path = folder / chat_pack.MANIFEST
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest['skills']['website']['files'][-1]['why'] += f', as {PRIVATE} said'  # a drop: nothing packed holds it
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    said = refusal(folder, tmp_path / 'out')
    assert 'private name' in said and chat_pack.MANIFEST in said and not (tmp_path / 'out').exists()


def test_a_private_name_in_a_packed_path_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    path = folder / chat_pack.MANIFEST
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest['skills']['website']['files'].append(
        {'path': f'references/{PRIVATE.lower()}-notes.md', 'source': 'skills/website/skill/references/craft.md',
         'action': 'copy'})
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    said = refusal(folder, tmp_path / 'out')
    assert 'private name' in said and 'packed paths' in said


def test_a_ban_term_in_a_variant_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    path = folder / 'chat/skills/website/SKILL.md'  # a chat word bans only inside the chat part
    text = path.read_text(encoding='utf-8')
    assert text.count('## In chat\n\n') == 1
    path.write_text(text.replace('## In chat\n\n', '## In chat\n\nThen use the Bash tool.\n'), encoding='utf-8',
                    newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    said = refusal(folder, tmp_path / 'out')
    assert 'fails its checks' in said and 'skills/website/SKILL.md' in said and 'Bash' in said


def test_a_failed_swap_keeps_the_last_pack(tmp_path, seed, monkeypatch):
    folder = repo(tmp_path, seed)
    chat_pack.build(folder, tmp_path / 'out', NOW, None)
    (final,) = (tmp_path / 'out').iterdir()
    before = {path.relative_to(final): path.read_bytes() for path in final.rglob('*') if path.is_file()}
    real_replace = chat_pack.os.replace

    def failing(source, target):  # the new folder's rename fails; putting the old one back works
        if Path(target) == final and '-old-' not in Path(source).name:
            raise OSError('disk full')
        return real_replace(source, target)
    monkeypatch.setattr(chat_pack.os, 'replace', failing)
    assert 'could not be written' in refusal(folder, tmp_path / 'out')
    monkeypatch.undo()
    assert [path.name for path in (tmp_path / 'out').iterdir()] == [final.name]
    assert {path.relative_to(final): path.read_bytes() for path in final.rglob('*') if path.is_file()} == before


SKIP_LINE = ('No private-names list here: the pack was not scanned for private names '
             '(published files passed that scan at publish).')


def test_no_private_names_list_builds_and_says_the_scan_was_skipped(tmp_path, seed):
    folder = repo(tmp_path, seed)
    (folder / 'private-names.local.txt').unlink()
    lines = chat_pack.build(folder, tmp_path / 'out', NOW, None)
    assert SKIP_LINE in lines
    assert any(line.startswith('SHA-256 sinter-chat.zip ') for line in lines)  # validate's line: other tests
    assert len(list((tmp_path / 'out').iterdir())) == 1


def test_a_private_names_list_scans_and_says_nothing_of_a_skip(tmp_path, seed):
    folder = repo(tmp_path, seed)
    assert SKIP_LINE not in chat_pack.build(folder, tmp_path / 'out', NOW, None)


@pytest.mark.parametrize('entry, said', [
    ({'path': 'extra.md', 'source': 'skills/website/skill/gone.md', 'action': 'copy'},
     'missing source skills/website/skill/gone.md'),
    ({'path': 'extra/', 'source': 'skills/website/skill/data/*.yaml', 'action': 'copy'}, 'glob matching no file'),
])
def test_a_missing_source_or_an_empty_glob_refuses(tmp_path, seed, entry, said):
    folder = repo(tmp_path, seed)
    path = folder / chat_pack.MANIFEST
    manifest = json.loads(path.read_text(encoding='utf-8'))
    manifest['skills']['website']['files'].append(entry)
    path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    git(folder, 'commit', '-q', '-am', 'two')
    assert said in refusal(folder, tmp_path / 'out')


def test_out_inside_sinter_refuses(tmp_path, seed):
    folder = repo(tmp_path, seed)
    assert 'inside the Sinter folder' in refusal(folder, folder / 'out')


def test_two_packs_are_byte_equal(tmp_path, seed):
    folder = repo(tmp_path, seed)
    chat_pack.build(folder, tmp_path / 'one', NOW, None)
    chat_pack.build(folder, tmp_path / 'two', NOW, None)
    first = {path.relative_to(tmp_path / 'one'): path.read_bytes() for path in (tmp_path / 'one').rglob('*')
             if path.is_file()}
    second = {path.relative_to(tmp_path / 'two'): path.read_bytes() for path in (tmp_path / 'two').rglob('*')
              if path.is_file()}
    assert first and first == second


def test_a_rerun_replaces_the_folder(tmp_path, seed):
    folder = repo(tmp_path, seed)
    chat_pack.build(folder, tmp_path / 'out', NOW, None)
    (final,) = (tmp_path / 'out').iterdir()
    (final / 'stale.txt').write_text('old\n', encoding='utf-8')
    (final / 'skills' / 'website.zip').write_bytes(b'old')
    chat_pack.build(folder, tmp_path / 'out', NOW, None)
    assert [path.name for path in (tmp_path / 'out').iterdir()] == [final.name]
    assert not (final / 'stale.txt').exists() and zipfile.is_zipfile(final / 'skills' / 'website.zip')


def test_claude_validates_the_extracted_plugin(tmp_path, seed, monkeypatch):
    folder = repo(tmp_path, seed)
    seen = []

    def passes(claude, target, cwd):
        seen.append(sorted(path.relative_to(target).as_posix() for path in target.rglob('*') if path.is_file()))
        return process.Ran(0, 'Validation passed', '')
    monkeypatch.setattr(chat_pack, '_run_validate', passes)
    lines = chat_pack.build(folder, tmp_path / 'out', NOW, 'claude')
    assert 'validated by Claude Code' in lines[0] and '.claude-plugin/plugin.json' in seen[0]
    monkeypatch.setattr(chat_pack, '_run_validate', lambda claude, target, cwd: process.Ran(1, 'Validation failed', ''))
    assert 'validate failed' in refusal_with(folder, tmp_path / 'out2', 'claude')
    monkeypatch.setattr(chat_pack, '_run_validate', lambda claude, target, cwd: process.Ran(1, 'unknown command', ''))
    assert 'Not run' in chat_pack.build(folder, tmp_path / 'out3', NOW, 'claude')[0]


def refusal_with(folder: Path, out: Path, claude: str) -> str:
    with pytest.raises(config.Refusal) as refused:
        chat_pack.build(folder, out, NOW, claude)
    return str(refused.value)


def test_the_chat_pack_target_covers_every_path_the_pack_reads(seed, listed):
    sys.path.insert(0, str(ROOT / 'skills' / 'testing' / 'skill'))
    import testing
    targets = {target['name']: target for target in
               json.loads((ROOT / '.claude' / 'tests.json').read_text(encoding='utf-8'))['targets']}
    target = targets['chat-pack']
    patterns = target['paths'] + target.get('inputs', [])
    assert 'tests/test_chat_pack.py' in target['command'] and 'sinterlib/chat_pack.py' in target['paths']
    assert not testing.matches(targets['root']['paths'], 'chat/manifest.json')
    assert '--ignore=tests/test_chat_pack.py' in targets['root']['command']
    manifest = json.loads(seed[chat_pack.MANIFEST])
    assert set(chat_pack._wanted(manifest)) <= {path for path in seed} | {path.rsplit('/', 1)[0] for path in seed}
    assert [path for path in sorted(seed) if not testing.matches(patterns, path)] == []  # every file it reads
    assert [path for path in listed if path.startswith(('skills/', 'third-party/'))
            and not testing.matches(patterns, path)] == []  # the listing reads all of skills/: known names, unaccounted


def test_sinter_py_chat_pack_takes_out(tmp_path, seed, monkeypatch):
    sinter = installer()
    folder = repo(tmp_path, seed)
    sha = git(folder, 'rev-parse', 'HEAD')
    monkeypatch.setattr(admin_kit, 'find_claude', lambda: None)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = sinter.main(['chat-pack', '--out', str(tmp_path / 'given')], env=World(tmp_path / 'w').env,
                         sinter_dir=folder, now=NOW)
    assert code == 0 and (tmp_path / 'given' / f'sinter-chat-2026-11-06-{sha[:7]}' / 'sinter-chat.zip').is_file()
    assert out.getvalue().startswith('Chat pack ')


def test_compact_instructions_keep_decision_note_paths_last():
    """j194 D5 (owner, a145): the summary keeps decision note paths; an unrecorded owner decision keeps its words. Last,
    after the hand-off sentence, so the chat template's block stays the rule's leading words."""
    rule = ' '.join((ROOT / 'rules' / 'compact-instructions.md').read_text(encoding='utf-8').split())
    tail = rule[rule.index('need not repeat it.'):]
    assert tail == ('need not repeat it. Decisions: keep the note paths; an owner decision with no note yet: keep its '
                    'words, date and artefact paths verbatim.')


def test_project_report_portfolio_counts_states_and_splits_waits(real):  # j202: as the Sinter skill's portfolio
    files, manifest, made = real
    packed = packed_text(files, 'project-report')
    skill, template = ' '.join(packed['SKILL.md'].split()), packed['report-template.md']
    assert 'a person (a decision, an answer) split from another team' in skill
    assert 'Portfolio: projects counted by state and both waiting lists' in skill
    portfolio = template[template.index('# Portfolio'):]
    assert 'By state: on track <n> · at risk <n> · late <n> · no date <n> · no tasks yet <n>' in portfolio
    assert '## Waiting on a person' in portfolio and '## Waiting on another team' in portfolio
    assert 'an unclear note goes under a person, marked unclear' in skill
    assert '`waiting_on`' not in packed['SKILL.md'] + template  # the chat rows have no export fields
