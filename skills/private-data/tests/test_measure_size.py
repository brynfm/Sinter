"""measure_size.py's workbook builder: each size stays within the cap it measures (the page refuses a file over it)."""
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import measure_size  # noqa: E402


def test_a_built_workbook_stays_within_its_size_and_close_to_it(tmp_path):
    target = 3 * measure_size.MEGABYTE
    path = tmp_path / 'size-3.xlsx'
    rows = measure_size.build(path, target)
    size = path.stat().st_size
    assert size <= target, f'{size:,} bytes over the {target:,} cap'
    assert size >= target - measure_size.MEGABYTE, f'{size:,} bytes: too far under {target:,}'
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
    assert rows > 0
