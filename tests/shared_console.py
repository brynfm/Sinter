"""For a conftest: the programs a test run starts use the run's own hidden console."""
import ctypes
import subprocess
import sys


def share_console() -> None:
    """A child started with CREATE_NO_WINDOW gets a console host of its own: half of each git start. A test run
    has a hidden console already, so its children use that one. Below Popen: a test that reads the flags sees them. No
    console: nothing changes, else a window would open."""
    if sys.platform != 'win32' or not ctypes.windll.kernel32.GetConsoleCP():
        return
    api = getattr(subprocess, '_winapi')
    start, flag = api.CreateProcess, subprocess.CREATE_NO_WINDOW
    api.CreateProcess = lambda *args: start(*args[:5], args[5] & ~flag, *args[6:])
