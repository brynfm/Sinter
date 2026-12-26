"""A project's instruction files: AGENTS.md and CLAUDE.md, both names read. The file a section lives in: the one
holding its heading, else the one Claude Code loads (new_section_file). Both holding it -> BothHold: writers refuse
naming both, readers count the section present (privacy stays on when two files disagree). Section parsing (BOM, line
ends, fence-aware headings) for every reader. Stdlib only; design-systems carries a byte-equal copy (a test holds it)."""
from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Iterator
from pathlib import Path

NAMES = ('AGENTS.md', 'CLAUDE.md')  # reading order
SHADOWING = ('CLAUDE.md', '.claude/CLAUDE.md', 'CLAUDE.local.md')  # at or above a project: Claude Code skips its AGENTS.md
LINK = '@AGENTS.md\n'  # a CLAUDE.md of this line alone: Claude Code loads AGENTS.md through it
BOM = b'\xef\xbb\xbf'
TOP_HEADING = re.compile(rb'##?(?:[ \t]|$)')  # `# ` or `## ` ends a section; `### ` stays inside


class BothHold(Exception):
    """Both instruction files hold `heading` (`paths`: AGENTS.md, CLAUDE.md)."""

    def __init__(self, heading: str, paths: tuple[Path, Path]):
        super().__init__(f'{paths[0].name} and {paths[1].name} both hold {heading}')
        self.heading = heading
        self.paths = paths


def _same_file(first: Path, second: Path) -> bool:
    try:
        return os.path.samefile(first, second)
    except OSError:
        return False


def instruction_files(root: Path) -> list[Path]:
    """The instruction files present in `root`, NAMES order. A linked pair is one file, listed once: by the name that is
    no symbolic link, a hard-linked one as CLAUDE.md (Claude Code loads that name)."""
    agents, claude = present = [root / name for name in NAMES]
    if _same_file(agents, claude):
        return [agents if claude.is_symlink() and not agents.is_symlink() else claude]
    return [path for path in present if path.is_file()]


def only_links(text: str) -> bool:
    """A CLAUDE.md that is LINK and nothing more: no text of its own."""
    return text.strip() == LINK.strip()


def normal(text: str) -> list[str]:
    """Lines as compared: CRLF as LF, each line's trailing spaces cut, blank lines at the end dropped."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    while lines and not lines[-1]:
        lines.pop()
    return lines


def split(data: bytes) -> tuple[bytes, bytes, bytes]:
    """(BOM or b'', the rest, the file's line ending: CRLF when any line has it, else LF)."""
    bom = BOM if data.startswith(BOM) else b''
    body = data[len(bom):]
    return bom, body, b'\r\n' if b'\r\n' in body else b'\n'


def locate(body: bytes, heading_text: str) -> tuple[tuple[int, int, bool] | None, int]:
    """The first section in `body`: (its heading line's offset, the offset after its last non-blank line, runs to
    EOF), None when absent; and how many heading lines the file holds (2+ = a copy: `edited`, T2-M2). Lines inside a
    ``` or ~~~ fence are text, never a heading (T2-M1). Blank lines after it stay outside: bytes outside the section
    are never touched. `heading_text`: the section's heading line."""
    heading = heading_text.encode('utf-8')
    offset, end, copies = 0, 0, 0
    start: int | None = None
    found: tuple[int, int, bool] | None = None
    fence: bytes | None = None
    for line in body.splitlines(keepends=True):
        bare = line.rstrip(b'\r\n')
        unindented = bare.lstrip(b' ')
        marker = unindented[:3] if len(bare) - len(unindented) <= 3 else b''
        inside = start is not None and found is None
        if fence is not None or marker in (b'```', b'~~~'):
            fence = None if fence is not None and marker == fence else fence or marker
            if inside:
                end = offset + len(line)
        elif bare.rstrip() == heading:
            copies += 1
            if start is None:
                start, end = offset, offset + len(line)
            elif inside:
                found = (start, end, False)
        elif start is not None and inside and TOP_HEADING.match(bare):
            found = (start, end, False)
        elif inside and bare.strip():
            end = offset + len(line)
        offset += len(line)
    if start is not None and found is None:
        found = (start, end, True)
    return found, copies


def section_text(path: Path, heading: str) -> str | None:
    """The section under `heading` in `path` as written (heading line to its last non-blank line); None when the
    file or the section is absent. A read error other than a missing file propagates."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    _, body, _ = split(data)
    found, _ = locate(body, heading)
    return None if found is None else body[found[0]:found[1]].decode('utf-8', errors='replace')


def _main_tree(worktree: Path) -> Path | None:
    """The main tree of a linked worktree (its `.git` file names `<main>/.git/worktrees/<name>`); else None."""
    try:
        said = (worktree / '.git').read_text(encoding='utf-8').strip()
    except (OSError, UnicodeDecodeError):  # a folder: a repository of its own
        return None
    store = worktree / said.removeprefix('gitdir:').strip()
    return store.parents[2] if store.parent.name == 'worktrees' and store.parents[1].name == '.git' else None


def _loading_folders(root: Path) -> list[Path]:
    """`root` and the folders above whose instruction files Claude Code loads with it: up to the home folder, the
    filesystem root left out; from a linked worktree inside its main tree, none of the main tree's."""
    base = root.absolute()
    folders = [base, *(folder for folder in base.parents if folder.parent != folder)]
    top = next((index for index, folder in enumerate(folders) if os.path.lexists(folder / '.git')), None)
    main = None if top is None else _main_tree(folders[top])
    if top is not None and main is not None:
        above = next((index for index, folder in enumerate(folders) if _same_file(folder, main)), top)
        folders = folders[:top + 1] + folders[above + 1:]
    home = next((index for index, folder in enumerate(folders) if _same_file(folder, Path.home())), len(folders))
    return folders[:home + 1]


def _loaded(root: Path, names: tuple[str, ...]) -> Iterator[Path]:
    """Files so named at or above `root`, nearest first; the user's own ~/.claude/ holds none of a project's."""
    for folder in _loading_folders(root):
        for name in names:
            if (folder / name).is_file() and not (name.startswith('.claude/') and _same_file(folder, Path.home())):
                yield folder / name


def shadowing_file(root: Path) -> Path | None:
    """The file that makes Claude Code skip `root`'s AGENTS.md, None when it loads it (as CLAUDE.md too: a linked pair)."""
    agents = root / NAMES[0]
    if _same_file(agents, root / NAMES[1]):
        return None
    return next((path for path in _loaded(root, SHADOWING) if not _same_file(path, agents)), None)


def new_section_file(root: Path) -> Path:
    """Where a section none holds is written: AGENTS.md, there or new, where one at or above `root` is loaded, else
    CLAUDE.md. The other name would silence the files already loaded, or bind nobody (a privacy block). A CLAUDE.md that
    only links stays so: a section in it would make it the guide."""
    agents, claude = root / NAMES[0], root / NAMES[1]
    if _same_file(agents, claude):
        return instruction_files(root)[0]
    if agents.is_file() and claude.is_file() and only_links(claude.read_bytes().decode('utf-8-sig', errors='replace')):
        return agents
    follows_agents = shadowing_file(root) is None and any(_loaded(root, (NAMES[0], '.claude/' + NAMES[0])))
    return agents if follows_agents else claude


def section_read(root: Path, heading: str) -> bool:
    """An instruction file that can be read holds `heading`'s section."""
    for path in instruction_files(root):
        with contextlib.suppress(OSError):
            if section_text(path, heading) is not None:
                return True
    return False


def section_file(root: Path, heading: str) -> Path:
    """The file `heading`'s section lives in: the one holding it, else new_section_file. BothHold when both hold it."""
    present = instruction_files(root)
    holding = [path for path in present if section_text(path, heading) is not None]
    if len(holding) > 1:
        raise BothHold(heading, (holding[0], holding[1]))
    if holding:
        return holding[0]
    return new_section_file(root)


def other_holder(path: Path, heading: str) -> Path | None:
    """The other instruction file beside `path` when it holds `heading` (a write to `path` would leave both holding
    it); None when `path` is no instruction file, the other is absent, the same file, or does not hold it."""
    if path.name not in NAMES:
        return None
    for name in NAMES:
        other = path.parent / name
        if name != path.name and other.is_file() and not _same_file(path, other) and \
                section_text(other, heading) is not None:
            return other
    return None
