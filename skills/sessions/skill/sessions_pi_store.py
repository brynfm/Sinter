"""Whose git store a folder has, and whether a clone's context files stay in it: a Pi worker sends what it reads to an
outside model, so it gets the files of the repository it was started in and no other. Part of sessions.py."""
from __future__ import annotations

import os
import re
import stat
from collections.abc import Iterable, Iterator
from pathlib import Path

from sessions_base import Refusal

POINTER = 'gitdir: '
POINTER_MOST = 8192  # characters read of a file that holds one path
LINKS_MOST = 40  # what Linux follows
MOUNT_POINT = 0xA0000003  # stat.IO_REPARSE_TAG_MOUNT_POINT, on Windows only: a junction

NO_STORE = '{folder} has no git store of its own: '
PLAIN_CLONE = 'Make a plain clone of it on this computer (`git clone`) and run pi run from there.'
NOT_ITS_OWN = (NO_STORE + '{file} names {store}, and a Pi worker would get the files of that repository. A worktree moved by '
               'hand: `git worktree repair` in its main repository, then run pi run again. Any other folder, one made with '
               '--separate-git-dir too: ' + PLAIN_CLONE)
UNTOLD = NO_STORE + '{file} is a link, empty, or names a folder on another computer. ' + PLAIN_CLONE
LINKED = NO_STORE + '{file} is a link, and a Pi worker would get the files of the repository behind it. ' + PLAIN_CLONE
BORROWS = ('{file}: this repository takes commits from another one (cloned with --shared or --reference), and a Pi worker '
           'could get the files of that one. Run `git repack -a -d` in {folder}, delete the file, then run pi run again.')
STORE_WITHIN = NO_STORE + '{file} is there, and git would read that one. Take it away, then run pi run again.'
STORE_PARTS = ('HEAD', 'packed-refs')  # beside objects and refs, which are looked at with all below them
LED_OUT = ('{path} is a link that leads out of the Pi clone: Pi would send the file behind it to the model. Make it a '
           'plain file or a link inside the repository, commit, then run pi run again.')


def is_link(path: str) -> bool:
    try:
        held = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(held.st_mode) or getattr(held, 'st_reparse_tag', 0) == MOUNT_POINT


def is_same(one: str, other: str) -> bool:
    return os.path.normcase(os.path.realpath(one)) == os.path.normcase(os.path.realpath(other))


def _told(file: str, base: str, start: str = '') -> str | None:
    """The path `file` holds, from `base`. None: no such text, or a network path, judged by its text: asking the disk
    about one signs in to that host; nor is a link followed to it."""
    if is_link(file):
        return None
    try:
        with open(file, encoding='utf-8', errors='surrogateescape') as held:
            text = held.read(POINTER_MOST).rstrip('\r\n')
    except OSError:
        return None
    path = text[len(start):]
    if not text.startswith(start) or not path or '\0' in path or re.match(r'[\\/]([\\/]|\?\?)', path):
        return None
    return os.path.normpath(os.path.join(base, path))


def top_of(folder: str) -> str | None:
    """The nearest folder from `folder` up with a `.git`, found without git: git would follow what that names."""
    at = os.path.abspath(folder)
    while True:
        held = os.path.join(at, '.git')
        if is_link(held) or os.path.isfile(held) or os.path.lexists(os.path.join(held, 'HEAD')):
            return at
        if os.path.dirname(at) == at:
            return None
        at = os.path.dirname(at)


def _own_part(top: str) -> tuple[str, str]:
    """(the store, this work tree's own part of it) of `top`; Refusal when neither its place nor the store's own
    record says that they belong together."""
    file = os.path.join(top, '.git')
    if not is_link(file) and os.path.isdir(file):
        if not os.path.lexists(os.path.join(file, 'commondir')):  # with one, git reads another store
            return file, file
        raise Refusal(NOT_ITS_OWN.format(folder=top, file=os.path.join(file, 'commondir'), store='another store'))
    part = None if is_link(file) else _told(file, top, POINTER)
    if part is None:
        raise Refusal(UNTOLD.format(folder=top, file=file))
    store = os.path.dirname(os.path.dirname(part))
    bound = os.path.lexists(os.path.join(part, 'commondir'))
    if bound and os.path.basename(os.path.dirname(part)) == 'worktrees':
        common, back = _told(os.path.join(part, 'commondir'), part), _told(os.path.join(part, 'gitdir'), part)
        if common and back and is_same(common, store) and is_same(back, file):
            return store, part
    elif not bound:
        above = top_of(os.path.dirname(top))
        modules = os.path.join(os.path.realpath(_own_part(above)[1]), 'modules', '') if above else ''
        if modules and os.path.normcase(os.path.realpath(part)).startswith(os.path.normcase(modules)):
            return part, part
    raise Refusal(NOT_ITS_OWN.format(folder=top, file=file, store=part))


def _links_below(folder: str) -> Iterator[str]:
    """`folder` itself when it is a link, else each link below it; none is entered."""
    if is_link(folder):
        yield folder
        return
    try:
        held = list(os.scandir(folder))
    except (FileNotFoundError, NotADirectoryError):
        return
    for entry in held:
        if entry.is_dir(follow_symlinks=False) or entry.is_symlink():
            yield from _links_below(entry.path)


def own_store(top: Path | str) -> str:
    """The store with the commits of `top`, by its real path; Refusal too when parts of it are another repository's."""
    folder = os.path.abspath(top)
    store, part = _own_part(folder)
    if os.path.lexists(within := os.path.join(store, '.git')):  # where a clone of `store` looks first
        raise Refusal(STORE_WITHIN.format(folder=folder, file=within))
    single = [os.path.join(place, name) for place in {store, part} for name in STORE_PARTS]
    linked = next((path for path in single if is_link(path)), None) \
        or next((path for name in ('objects', 'refs') for path in _links_below(os.path.join(store, name))), None)
    if linked:
        raise Refusal(LINKED.format(folder=folder, file=linked))
    borrows = os.path.join(store, 'objects', 'info', 'alternates')
    if os.path.isfile(borrows) and os.path.getsize(borrows):
        raise Refusal(BORROWS.format(folder=folder, file=borrows))
    return os.path.realpath(store)


def refuse_led_out(clone: Path | str, names: Iterable[str]) -> None:
    """Refusal for one of `names` in the clone's root that is a link out of it, by the links' text alone."""
    for name in names:
        at: list[str] = []
        parts, links = [name], 0
        while parts:
            part = parts.pop(0)
            here = os.path.join(clone, *at, part)
            if part == '..' and at:
                at.pop()
            elif part == '..':
                raise Refusal(LED_OUT.format(path=os.path.join(clone, name)))
            elif part not in ('', '.') and is_link(here):
                links += 1
                target = os.readlink(here)
                if links > LINKS_MOST or os.path.splitdrive(target)[0] or target[:1] in ('/', os.sep):
                    raise Refusal(LED_OUT.format(path=os.path.join(clone, name)))
                parts = [*target.replace(os.sep, '/').split('/'), *parts]
            elif part not in ('', '.'):
                at.append(part)
