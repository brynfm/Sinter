"""Mark paths (j277 T9; spec D22; plan P9, P10): mark patterns from what the user typed, Claude Code's Read deny rule
for a pattern (T1 forms), the workspace a repo sits in and the deny lines a renamed repo left there, and the bytes of
a .gitignore or settings.json with a mark's line added or taken out. No file written here: sessions_privacy_mark plans
and applies. Part of sessions.py, one module per area (j207)."""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from outside_hook_privacy import ConfigUnreadable, check_pattern
from privacy_hooks_install import Change
from sessions_base import AGREEMENT, Refusal, _home, _real
from sessions_claude_md import CLAUDE_MD
from sessions_files import _key

SETTINGS = Path('.claude') / 'settings.json'  # Claude Code project settings: `Read(/x)` = x below that root (T1)
GLOB_CHARS = '*?['
OUTSIDE = '{target}: outside this repo: a file outside the project needs no mark (private-data rule 5)'
NOT_A_MARK = ('{target}: not a pattern a mark can hold (empty, a backslash, a `.`/`..` name, a leading `!` or `#`, a '
              'line break or a trailing space): write / between names')


class SettingsUnreadable(Exception):
    """A settings.json that is not a JSON object with a permissions.deny list: refused, never overwritten."""



# -- patterns and rules (P10, T1) ---------------------------------------------------------------------------------

def _fold() -> bool:
    return sys.platform in ('win32', 'darwin')  # case-insensitive volumes, as privacy_scan


def _same(first: str, second: str) -> bool:
    return first.casefold() == second.casefold() if _fold() else first == second


def _checked(pattern: str, target: str) -> str:
    try:
        check_pattern(pattern)
    except ConfigUnreadable:
        raise Refusal(NOT_A_MARK.format(target=target)) from None
    if pattern[:1] in ('!', '#') or pattern != pattern.rstrip() or any(ord(char) < 32 for char in pattern):
        raise Refusal(NOT_A_MARK.format(target=target))
    return pattern


def _under(top: str, path: str) -> bool:
    return os.path.normcase(path).startswith(os.path.normcase(top).rstrip(os.sep) + os.sep)


def mark_pattern(root: Path, target: str) -> str:
    """P10: a glob (holds `*?[`) as typed (win32: `\\` -> `/`; a leading `./` dropped); a path (from the current folder,
    or absolute) anchored at the repo root: `/a/b.xlsx`, a folder `/a/`. A `/`-led path not on disk = root-relative."""
    text = target.replace(chr(92), '/') if sys.platform == 'win32' else target
    if any(char in GLOB_CHARS for char in text):
        return _checked(text[2:] if text.startswith('./') else text, target)
    top, path = os.path.abspath(root), os.path.abspath(target)
    if not _under(top, path) and _under(os.path.realpath(top), os.path.realpath(path)):
        top, path = os.path.realpath(top), os.path.realpath(path)  # the current folder reached through a link
    folder = text.endswith('/') or os.path.isdir(path)
    if not _under(top, path):
        if os.path.normcase(path) == os.path.normcase(top):
            raise Refusal(f'{target}: the whole repo: mark a folder or file in it')
        if not text.startswith('/') or os.path.lexists(path):
            raise Refusal(OUTSIDE.format(target=target))
        relative = text.strip('/')  # `/a/b.csv`: gitignore's root-relative form
        folder = folder or os.path.isdir(os.path.join(top, relative))
    else:
        relative = Path(os.path.relpath(path, top)).as_posix()
    if relative.split('/')[0].casefold() == '.git':
        raise Refusal(f'{target}: inside .git: nothing there to mark')
    return _checked('/' + relative + ('/' if folder else ''), target)


def _class_aware(text: str, literal: bool) -> str:
    """`(` `)` as `[(]` `[)]`: Claude Code reads a bare parenthesis as the rule's end. `literal` (a folder path): every
    glob character too; else a `[...]` class passes whole."""
    out, index = '', 0
    while index < len(text):
        char = text[index]
        if not literal and char == '[' and ']' in text[index + 2:]:
            close = text.index(']', index + 2)
            out, index = out + text[index:close + 1], close + 1
            continue
        out += f'[{char}]' if char in ('()[]*?' if literal else '()') else char
        index += 1
    return out


def deny_rule(pattern: str, prefix: str = '') -> str:
    """P10 + T1: the Read deny for a mark, `/` = the settings file's project root; `prefix` = the repo's POSIX path from
    the workspace (its settings). Folder -> `/<folder>/**`; slash-less -> `/**/<pattern>`; anchored -> `/<pattern>`."""
    anchored = pattern.startswith('/') or '/' in pattern.rstrip('/')
    body = ('' if anchored else '**/') + pattern.strip('/') + ('/**' if pattern.endswith('/') else '')
    lead = prefix.strip('/')
    return f'Read(/{_class_aware(lead + "/", True) if lead else ""}{_class_aware(body, False)})'


# -- workspace (P9) --------------------------------------------------------------------------------------------------

def workspace_of(repo_top: Path) -> Path | None:
    """P9: the nearest folder above the repo holding .claude/settings.json, CLAUDE.md, the agreement or .git. The walk
    stops below home (sessions_files.project_root) and at a folder whose .claude is Claude Code's own config."""
    home = _home()
    homes = {_key(home), _real(home)} if home is not None else set()
    config = os.environ.get('CLAUDE_CONFIG_DIR')
    for candidate in Path(os.path.abspath(repo_top)).parents:
        if _key(candidate) in homes or _real(candidate) in homes:
            return None
        if config and _real(candidate / '.claude') == _real(Path(config)):
            return None
        if any((candidate / name).is_file() for name in (SETTINGS, CLAUDE_MD, AGREEMENT)) or \
                (candidate / '.git').exists():
            return candidate
    return None


def _prefix(top: Path, workspace: Path) -> str:
    return Path(os.path.relpath(os.path.abspath(top), workspace)).as_posix()


def stale_rules(deny: Iterable[Any], workspace: Path, prefix: str, patterns: Iterable[str]) -> list[str]:
    """Workspace deny lines for these marks under another repo path, gone from the workspace (renamed or moved)."""
    bodies = [deny_rule(pattern)[len('Read('):-1] for pattern in patterns]
    ours = _class_aware(prefix, True)
    stale = []
    for rule in deny:
        if not (isinstance(rule, str) and rule.startswith('Read(/') and rule.endswith(')')):
            continue
        inner = rule[len('Read('):-1]
        for body in bodies:
            other = inner[:-len(body)].strip('/') if inner.endswith(body) and len(inner) > len(body) else ''
            plain = re.sub(r'\[(.)\]', r'\1', other)
            if other and other != ours and not any(char in other.replace('[*]', '').replace('[?]', '') for char in '*?') \
                    and not (workspace / plain).is_dir():
                stale.append(rule)
                break
    return stale


# -- files -----------------------------------------------------------------------------------------------------------

def _bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Refusal(f'{path.name} cannot be read ({type(error).__name__}): run again') from None



def _gitignore_change(path: Path, pattern: str, keep: bool) -> Change | None:
    """The .gitignore with the pattern's line added (`keep`) or taken out; None when already so."""
    before = _bytes(path)
    data = before or b''
    lines = data.splitlines(keepends=True)
    held = [line.decode('utf-8-sig', 'replace').strip() == pattern for line in lines]
    if keep:
        if any(held):
            return None
        ending = b'\r\n' if b'\r\n' in data else b'\n'
        after = data + (ending if data and not data.endswith((b'\n', b'\r')) else b'') + pattern.encode('utf-8') + ending
    else:
        if not any(held):
            return None
        after = b''.join(line for line, match in zip(lines, held) if not match)
    return Change(path, 'file', before, after)


def read_settings(path: Path) -> tuple[bytes | None, dict[str, Any]]:
    """A settings file's bytes and object ({} when absent); raises SettingsUnreadable for anything else."""
    try:
        before = path.read_bytes()
    except FileNotFoundError:
        return None, {}
    except OSError as error:
        raise SettingsUnreadable(f'cannot be read ({type(error).__name__})') from None
    try:
        data = json.loads(before.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError):
        raise SettingsUnreadable('not valid JSON') from None
    permissions = data.get('permissions', {}) if isinstance(data, dict) else None
    if not isinstance(permissions, dict) or not isinstance(permissions.get('deny', []), list):
        raise SettingsUnreadable('not a JSON object with a permissions.deny list')
    return before, data


def deny_of(data: Mapping[str, Any]) -> list[Any]:
    return list(data.get('permissions', {}).get('deny', []))


def _json_bytes(data: dict[str, Any], before: bytes | None) -> bytes:
    """Re-serialised in the file's own indent, line ending and BOM; other keys and their order kept."""
    text = (before or b'').decode('utf-8-sig', 'replace')
    found = re.match(r'\s*\{[ \t]*\r?\n([ \t]+)\S', text)
    out = json.dumps(data, indent=found.group(1) if found else 2, ensure_ascii=False) + '\n'
    if before and b'\r\n' in before:
        out = out.replace('\n', '\r\n')
    return (b'\xef\xbb\xbf' if before and before.startswith(b'\xef\xbb\xbf') else b'') + out.encode('utf-8')
