"""A hook script's main() called in this process, standing in for `python <script>`: each call a fresh load of the
file, the given environment, folder and stdin, output captured. Saves one Python start a call (j539). Not covered,
so each script keeps a real subprocess test: the interpreter's own start, a hang (no timeout here), writes to the
file descriptors."""
from __future__ import annotations

import io
import locale
import os
import subprocess
import sys
import tempfile
import traceback
import types
from pathlib import Path


def _stream(encoding: str, data: bytes = b'') -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(data), encoding=encoding, newline=None if data else os.linesep)


def _from_a_script_folder(module) -> bool:
    """A module of Sinter's own scripts, as opposed to Python's or pytest's: a fresh process would not hold it."""
    file = getattr(module, '__file__', None)
    return bool(file) and not file.startswith((sys.base_prefix, sys.prefix)) and \
        bool({'skills', 'hooks'} & set(Path(file).parts))


def run_script(script, data: bytes = b'', env=None, cwd=None, args=(), patch=None) -> subprocess.CompletedProcess:
    """As subprocess.run([python, script, *args], input=data, capture_output=True, env=env, cwd=cwd).
    patch(module): changes made to the loaded script before its main() runs."""
    script = Path(script)
    env = dict(os.environ if env is None else env)
    io_encoding = env.get('PYTHONIOENCODING', '').split(':')[0]  # `name:errors`, as python reads it
    encoding = io_encoding or ('utf-8' if env.get('PYTHONUTF8') == '1' else locale.getpreferredencoding(False))
    saved = (dict(os.environ), os.getcwd(), sys.argv, sys.path[:], sys.stdin, sys.stdout, sys.stderr,
             tempfile.tempdir, set(sys.modules))
    stdin, stdout, stderr = _stream(encoding, data or b''), _stream(encoding), _stream(encoding)
    code = 0
    # Already imported by a test (the checkout's copy): the script would get it instead of the one beside itself.
    held = {name: module for name, module in list(sys.modules.items()) if _from_a_script_folder(module)}
    try:
        for name in held:
            del sys.modules[name]
        os.environ.clear()
        os.environ.update(env)
        if cwd is not None:
            os.chdir(cwd)
        sys.argv = [str(script), *args]
        sys.path.insert(0, str(script.parent))
        sys.stdin, sys.stdout, sys.stderr = stdin, stdout, stderr
        tempfile.tempdir = None  # cached from this process's environment otherwise
        try:
            # Unpatched, it is __main__: its own last lines turn main()'s result into the exit code.
            module = types.ModuleType('_script_under_test' if patch else '__main__')  # compiled here: the loader would write a __pycache__
            module.__file__ = str(script)
            exec(compile(script.read_bytes(), str(script), 'exec'), module.__dict__)
            if patch:
                patch(module)
                code = module.main()
        except SystemExit as stop:
            code = stop.code
        except Exception:
            traceback.print_exc()
            code = 1
        stdout.flush()
        stderr.flush()
    finally:
        environment, folder, sys.argv, sys.path[:], sys.stdin, sys.stdout, sys.stderr, tempfile.tempdir, loaded = saved
        os.environ.clear()
        os.environ.update(environment)
        os.chdir(folder)
        for name in set(sys.modules) - loaded:  # the script's own siblings: the next call loads them anew
            if _from_a_script_folder(sys.modules[name]):
                del sys.modules[name]
        sys.modules.update(held)
    return subprocess.CompletedProcess([sys.executable, str(script), *args], code if isinstance(code, int) else
                                       int(code is not None), stdout.buffer.getvalue(), stderr.buffer.getvalue())
