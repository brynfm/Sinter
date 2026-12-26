"""Finding programs: the user's on PATH, by the lookup in git_start.py, which every part holds; Windows' own by their folder."""
import os

from git_start import find_program

__all__ = ['find_program', 'windows_system']


def windows_system() -> str:
    """Windows' system folder: looked for by name, a program of that name laid in the project would run. Read from os.environ
    itself: a plain copy of it has the name in capitals alone."""
    return os.path.join(os.environ.get('SystemRoot') or r'C:\Windows', 'System32')
