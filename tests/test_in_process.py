"""in_process.run_script stands in for a fresh python: it must read PYTHONIOENCODING the way python does."""
import pytest

from in_process import run_script


@pytest.mark.parametrize('value', ['utf-8:surrogateescape', 'utf-8', 'utf-8:'])
def test_the_encoding_is_the_part_of_pythonioencoding_before_the_colon(tmp_path, value):
    script = tmp_path / 'echo.py'
    script.write_text("import sys\n\ndef main():\n    print(sys.stdin.read().strip() + ' ü')\n\nif __name__ == '__main__':\n    main()\n", encoding='utf-8')
    done = run_script(script, 'é\n'.encode('utf-8'), env={'PYTHONIOENCODING': value}, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert done.stdout.decode('utf-8').strip() == 'é ü'
