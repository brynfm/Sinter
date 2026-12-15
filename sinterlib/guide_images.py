"""Reviewed screenshots from the Sinter UI with a fictional project. No user images or remote URLs."""
import base64
import hashlib
import html
import os
from pathlib import Path
from typing import Callable, NamedTuple

from .config import Refusal


class Screen(NamedTuple):
    sha256: str
    width: int
    height: int
    alt: str
    caption: str


# Recheck the actual screen, private data and PNG metadata before replacing a digest. A lossless re-encode (same
# decoded image data, same IHDR/IEND, no ancillary chunk) keeps that review: board and roadmap were re-encoded so
# no name-list entry matches by chance inside their base64.
SCREENS = {
    'board': Screen(
        '9794b10116d7c90cb5250e2947e10b5c69c2b45624300cab3381880301196e6d', 1952, 1020,
        'Design asks about metres and feet. Cartography, Field notes and Accessibility are still working.',
        'The session board separates decisions that need you from work in progress. Summit Trail is a fictional example.'),
    'workspace': Screen(
        '8072bc4cf10041573ec58d780b1855f8fe490ab49217acac688a350efe59b858', 1800, 1624,
        'The Design role has a question and open jobs below the project terminals.',
        'In VS Code, choose a role to see its work. Choose a terminal to return to a conversation.'),
    'roadmap': Screen(
        'db3e801d9ce4e62628a1ea40fbaed6d3d7cc76d9d35992a4ad597ec30c358c69', 2112, 1464,
        'A radial task map shows the summit label between the finished height check and the upcoming contrast check.',
        'The roadmap shows which checks are complete and what depends on the selected job.'),
}
_PREFIX = 'data:image/png;base64,'
_MAX_BYTES = 160_000


def _list_hits(root: Path) -> Callable[[str], int]:
    """Publish's own matcher over its name lists: a hit in an image's base64 is chance, but publish refuses it and a
    history rebuild replaces it, corrupting the image."""
    from . import publish, publish_checks
    matcher = publish_checks._scanner().matcher_of(publish._names(root, os.environ))
    return lambda text: len(matcher.hits(text))


NAME_HITS: Callable[[Path], Callable[[str], int]] = _list_hits  # seam: tests never read the machine's lists


def approved(value: str) -> bool:
    """Only the exact reviewed PNGs can be inlined. In particular, never accept arbitrary data URLs or SVG."""
    if not value.startswith(_PREFIX) or len(value) > len(_PREFIX) + 4 * ((_MAX_BYTES + 2) // 3):
        return False
    try:
        data = base64.b64decode(value[len(_PREFIX):], validate=True)
    except ValueError:
        return False
    digest = hashlib.sha256(data).hexdigest()
    return any(digest == screen.sha256 for screen in SCREENS.values()) and value == _src(data)


def _src(data: bytes) -> str:
    return _PREFIX + base64.b64encode(data).decode('ascii')


def figure(root: Path, name: str) -> tuple[str, str]:
    """Build a self-contained image from a fixed file. The source marker cannot name a path."""
    screen = SCREENS[name]
    label = f'guide/images/sinter-{name}.png'
    path = root / label
    try:
        if path.resolve(strict=True) != root.resolve() / label or not path.is_file():
            raise Refusal(f'Expected an ordinary file at {label}.')
        with path.open('rb') as source:
            data = source.read(_MAX_BYTES + 1)
    except (OSError, RuntimeError) as error:
        raise Refusal(f'Cannot read {label}. Restore the reviewed screenshot.') from error
    if len(data) > _MAX_BYTES or hashlib.sha256(data).hexdigest() != screen.sha256:
        raise Refusal(f'{label} changed. Review the screenshot and its metadata before updating the guide.')
    if NAME_HITS(root)(_src(data)):
        raise Refusal(f'{label}: a name-list entry matches by chance inside its base64. Re-encode it losslessly '
                      '(same pixels, no new chunks) until it is clean, then update its digest.')
    return label, (f'<figure class="screen"><img width="{screen.width}" height="{screen.height}" '
                   f'alt="{html.escape(screen.alt, quote=True)}" src="{_src(data)}">\n'
                   f'<figcaption>{html.escape(screen.caption)}</figcaption></figure>')
