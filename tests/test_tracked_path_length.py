"""Every tracked path fits a deep clone: Windows MAX_PATH (260) minus a clone folder up to 150 characters. A 141-character
test vector path broke coder-start's clone under the runner's long temp folder (j325 T9 fix round 3)."""
import subprocess

from helpers import ROOT

PATH_MOST = 110


def test_tracked_paths_fit_a_deep_clone():
    done = subprocess.run(['git', '-C', str(ROOT), 'ls-files', '-z'], capture_output=True, check=False)
    assert done.returncode == 0, done.stderr.decode('utf-8', 'replace')
    paths = [path.decode('utf-8', 'surrogateescape') for path in done.stdout.split(b'\0') if path]
    assert paths, 'git ls-files listed nothing'
    longer = sorted(((len(path), path) for path in paths if len(path) > PATH_MOST), reverse=True)
    assert not longer, f'tracked paths over {PATH_MOST} characters (shorten them):\n' + '\n'.join(
        f'{size} {path}' for size, path in longer)
