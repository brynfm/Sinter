"""The owner's POSIX console on a real terminal (pty): opens and reads the typed code. A terminal is not seekable."""
import os
import sys
import threading

import pytest

pytestmark = pytest.mark.skipif(sys.platform == 'win32', reason='POSIX pty only')


def test_the_console_opens_a_real_terminal_and_reads_the_code_typed_back():
    import pty

    import role_console
    master, follower = pty.openpty()
    console = None
    try:
        console = role_console.open_tty_console(os.ttyname(follower))
        assert console is not None

        def type_after_prompt() -> None:  # type-ahead is flushed, so type once the prompt shows
            seen = b''
            while b'Type' not in seen:
                seen += os.read(master, 256)
            os.write(master, b'ABCD\r')

        typist = threading.Thread(target=type_after_prompt, daemon=True)
        typist.start()
        assert console.ask('Type ABCD:', 10) == 'ABCD'
        typist.join(5)
    finally:
        if console is not None:
            console.tty.close()
        os.close(follower)
        os.close(master)
