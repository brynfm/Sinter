"""Whether a path in a project leads to another host, read from its links' text before anything behind them is opened:
Windows sends the user's login to a host a link names, and `budget --start-line` runs at a chat's start. Copied from the
sessions skill's outside_hook_paths.py (this skill also runs without it); a test keeps the copies equal. Part of
knowledge.py."""

from __future__ import annotations

import os
import re

BACKSLASH = chr(92)
NETWORK = (BACKSLASH * 2, '//')
LINKS_MOST = 40  # as Linux counts them
LOCAL_DRIVE = re.compile(r'^\\\\\?\\(?=[A-Za-z]:)')  # how Windows spells a link's local target
NETWORK_PLACE = re.compile(r'^\\\\\?\\UNC\\', re.I)  # and one on another host
LOCAL_VOLUME = re.compile(r'\\\\\?\\Volume\{[^\\]*\}\\?$', re.I)
KERNEL_NAME = re.compile(r'\\(?:Device|DosDevices|Global|GLOBAL\?\?|Sessions|\?\?)\\', re.I)  # a link made by hand can name a host this way
VERBATIM_START = '\\\\?\\'


def on_network(path: str | os.PathLike[str]) -> bool:
    """A path as written, or as the system reads it (`/\\host` too), that names another host."""
    text = os.fspath(path)
    return text.startswith(NETWORK) or os.path.normpath(text).startswith(NETWORK)


def short_form(target: str) -> str:
    """A link's target without the long spelling Windows gives it; any other text as it is."""
    return NETWORK_PLACE.sub(lambda found: found[0][:2], LOCAL_DRIVE.sub('', target))


def long_form(path: str) -> str:
    """A full Windows path in the spelling that has no length limit."""
    return VERBATIM_START + ('UNC' + path[1:] if on_network(path) else path)


def share_of(path: str) -> str:
    """The host and share a network path starts with, in one spelling; '' for any other path."""
    text = os.path.normpath(short_form(path))
    return os.path.normcase(os.path.splitdrive(text)[0]) if on_network(text) else ''


def hides_links(text: str, is_target: bool = False) -> bool:
    """A kernel name; or a text Windows walks as written, its long spelling and a link's target: to tidy a name's last
    dot away, or a `..` in the first, would miss a link."""
    is_long = text.startswith(VERBATIM_START)
    return os.name == 'nt' and (KERNEL_NAME.match(text) is not None or (is_long or is_target) and any(
        part.endswith(('.', ' ')) and (is_long or part not in ('.', '..')) for part in re.split(r'[/\\]', text)))


def leads_to_network(path: str | os.PathLike[str], opened: str | os.PathLike[str] | None = None) -> bool:
    """Whether opening `path` would ask another host, with the user's login on Windows: each part's link is read as
    text before anything behind it is opened. More links than LINKS_MOST: yes. `opened`: a folder the chat already
    works in; the share it lies on is no news."""
    if hides_links(os.fspath(path)):
        return True
    at, names, links = '', [os.path.abspath(short_form(os.fspath(path)))], 0
    own: list[str] = []

    def is_foreign(text):
        if not on_network(text):
            return False
        if opened is not None and not own:  # asked once: on a share it is slow
            own.append(share_of(os.path.realpath(opened)))
        return not own or share_of(text) != own[0] or not own[0]
    while names:
        name = names.pop()
        there = os.path.join(at, name)
        if is_foreign(there):
            return True
        if os.path.isabs(name):
            at, rest = os.path.splitdrive(name)
            at += os.sep
            names += [part for part in reversed(re.split(r'[/\\]' if os.name == 'nt' else '/', rest)) if part]
            continue
        if os.name == 'nt' and (name[-1] in '. ' or ':' in name):  # Windows opens another name than the one written
            return True
        try:  # verbatim: a path past the old length limit is read too
            target = os.readlink(long_form(there) if os.name == 'nt' else there)
        except (OSError, ValueError):  # no link, or nothing there
            at = there
            continue
        links += 1
        if links > LINKS_MOST:
            return True
        if LOCAL_VOLUME.match(target):  # a disk mounted in a folder: read as that folder
            at = there
            continue
        if hides_links(target, is_target=True):
            return True
        target = short_form(target)
        if is_foreign(target):
            return True
        names.append(os.path.abspath(os.path.join(at, target)))
    return False
