"""CIDE is now Sinter. This file only forwards to sinter.py beside it: same arguments, same exit code.
Stdlib and old syntax only: it must start on any Python, so sinter.py's own version check can speak."""
import os
import subprocess
import sys

if __name__ == '__main__':
    sys.stderr.write('CIDE is now Sinter: run sinter.py\n')
    sys.stderr.flush()
    installer = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sinter.py')
    sys.exit(subprocess.call([sys.executable, installer] + sys.argv[1:]))
