"""Reviewed screenshots from the Sinter UI with a fictional project. No user images or remote URLs."""
import base64
import hashlib
import html
from pathlib import Path
from typing import NamedTuple

from .config import Refusal


class Screen(NamedTuple):
    sha256: str
    width: int
    height: int
    alt: str
    caption: str


# Recheck the actual screen, private data and PNG metadata before replacing a digest.
SCREENS = {
    'board': Screen(
        '7f3fe2f01adca2d234ea000ea74e38eff24d457e1dab077ad3d281cd2c6204fd', 1952, 1020,
        'Design asks about metres and feet. Cartography, Field notes and Accessibility are still working.',
        'The session board separates decisions that need you from work in progress. Summit Trail is a fictional example.'),
    'workspace': Screen(
        '8072bc4cf10041573ec58d780b1855f8fe490ab49217acac688a350efe59b858', 1800, 1624,
        'The Design role has a question and open jobs below the project terminals.',
        'In VS Code, choose a role to see its work. Choose a terminal to return to a conversation.'),
    'roadmap': Screen(
        '6b050428ff57b00cc19733a7c284291028e4a1743e4d1ab3b03f561bff463942', 2112, 1464,
        'A radial task map shows the summit label between the finished height check and the upcoming contrast check.',
        'The roadmap shows which checks are complete and what depends on the selected job.'),
}
_PREFIX = 'data:image/png;base64,'
_MAX_BYTES = 160_000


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
    return label, (f'<figure class="screen"><img width="{screen.width}" height="{screen.height}" '
                   f'alt="{html.escape(screen.alt, quote=True)}" src="{_src(data)}">\n'
                   f'<figcaption>{html.escape(screen.caption)}</figcaption></figure>')
