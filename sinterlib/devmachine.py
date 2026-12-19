"""The install plan's Windows Defender / Dev Drive offer: an offer only, never a change to any antivirus setting.

Real-time scanning on (Get-MpComputerStatus, no admin) and a drive Sinter uses not a Dev Drive (its file system is not
ReFS; GetVolumeInformationW, no admin, no locale) -> offer lines. Any failure -> say nothing.
Limits: reads each drive's root, so a Dev Drive mounted into a folder reads as its parent volume (a false offer; Dev
Drives usually get a letter); the volume read has no timeout (a dead mapped drive could stall the plan; the PowerShell
call is the bounded one)."""
import ntpath
import os
import sys
from typing import Callable, Iterable

from sinterlib.config import DEFENDER_OFFER_KEY
from sinterlib.process import run_bounded

DEV_DRIVE_PAGE = 'https://learn.microsoft.com/en-us/windows/dev-drive/'
REPORT_SCRIPT = '.claude/skills/setup-sinter/defender-report.ps1'  # relative to the Sinter clone the plan runs from
POWERSHELL = ('System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')  # under %SystemRoot%: never a PATH lookup
REAL_TIME_QUERY = '(Get-MpComputerStatus).RealTimeProtectionEnabled'
TIMEOUT_SECONDS = 10
DEV_DRIVE_FILE_SYSTEM = 'ReFS'  # a Dev Drive is always ReFS
OFFER = ('Windows Defender scans {drives} in real time. Many Sinter sessions start Python often and each start is '
         'scanned (2026-12-14: Defender at 20-60% CPU with 7 sessions). Microsoft\'s documented option: a Dev Drive in '
         'performance mode (asynchronous scanning for code on it). Pros: less CPU, faster builds and tests. Cons: a new '
         'volume to create and move code to; scanning is delayed, not off. Sinter changes no antivirus setting. Measure '
         'first (admin PowerShell, 60 s): ' + REPORT_SCRIPT)
DETAILS = ('  Dev Drive: ' + DEV_DRIVE_PAGE + '. Not wanted: "' + DEFENDER_OFFER_KEY + '": false in the machine list '
           'hides this offer.')

Runner = Callable[[list], 'str | None']
VolumeReader = Callable[[str], 'str | None']


def run_powershell(args: list) -> str | None:
    """Windows PowerShell's output for `args` (after the program); None when it fails, times out or is missing."""
    system_root = os.environ.get('SystemRoot') or os.environ.get('SYSTEMROOT')
    if not system_root:
        return None
    program = ntpath.join(system_root, *POWERSHELL)
    ran = run_bounded([program, '-NoProfile', '-NonInteractive', *args], timeout=TIMEOUT_SECONDS)
    return ran.out if ran is not None and ran.code == 0 else None


def volume_file_system(root: str) -> str | None:
    """The file system name of the volume at `root` (`C:\\`); None when Windows cannot say."""
    try:
        import ctypes
        name = ctypes.create_unicode_buffer(261)
        done = ctypes.windll.kernel32.GetVolumeInformationW(ctypes.c_wchar_p(root), None, 0, None, None, None, name,
                                                             len(name))
    except (AttributeError, OSError, ValueError):
        return None
    return name.value if done and name.value else None


def _drives(paths: Iterable[str]) -> list[str]:
    """Each path's drive (`C:`, or a UNC share), once each, in order; a path with no drive is left out."""
    out, seen = [], set()
    for path in paths:
        drive = ntpath.splitdrive(str(path or ''))[0]
        drive = drive.upper() if len(drive) == 2 else drive
        if drive and drive.casefold() not in seen:
            seen.add(drive.casefold())
            out.append(drive)
    return out


def defender_offer(drives: Iterable[str], runner: Runner | None = None, volume_reader: VolumeReader | None = None,
                   platform: str | None = None) -> list[str]:
    """Offer lines for the drives of `drives` (paths) that real-time scanning covers and that are not Dev Drives; []
    says nothing. Not Windows -> [] with nothing run."""
    if (sys.platform if platform is None else platform) != 'win32':
        return []
    named = _drives(drives)
    if not named:
        return []
    runner = run_powershell if runner is None else runner
    volume_reader = volume_file_system if volume_reader is None else volume_reader
    answer = runner(['-Command', REAL_TIME_QUERY])
    if answer is None or answer.strip() != 'True':
        return []
    offered = []
    for drive in named:
        file_system = volume_reader(drive + '\\')
        if file_system is not None and file_system.casefold() != DEV_DRIVE_FILE_SYSTEM.casefold():
            offered.append(drive)
    if not offered:
        return []
    return [OFFER.format(drives=' and '.join(offered)), DETAILS]


def plan_lines(ctx, sinter, runner: Runner | None = None, volume_reader: VolumeReader | None = None,
               platform: str | None = None) -> list[str]:
    """The install plan's offer: the Sinter clone's drive and the projects folder's (`root`); the machine list's
    `"defender_offer": false` silences it."""
    if ctx.machine.get(DEFENDER_OFFER_KEY) is False:
        return []
    return defender_offer([str(sinter), ctx.values.get('root', '')], runner, volume_reader, platform)
