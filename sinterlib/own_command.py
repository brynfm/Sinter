"""A sinter.py command as a person can run it from any folder: this system's usual Python name and this clone's path."""
import sys
from pathlib import Path

CLONE = Path(__file__).resolve().parents[1]


def python_name() -> str:
    return 'python' if sys.platform == 'win32' else 'python3'


def sinter_command(words: str) -> str:
    return f'{python_name()} "{CLONE.as_posix()}/sinter.py" {words}'
