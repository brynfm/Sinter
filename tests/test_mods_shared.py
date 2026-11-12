"""Files two mods each carry: one plugin installs alone and cannot import the other's at run time, so both keep a copy."""

from helpers import ROOT

MODS = ROOT / 'mods'


def test_the_screen_share_flag_reader_is_the_same_file_in_both_mods():
    # D-F5: the coordinator hides its text by the same switch rule screen-share draws by.
    own = MODS / 'screen-share' / 'hooks' / 'screenshareflag.ts'
    copy = MODS / 'coordinator' / 'hooks' / 'screenshareflag.ts'
    assert own.is_file() and copy.is_file()
    assert copy.read_bytes() == own.read_bytes(), 'edit mods/screen-share/hooks/screenshareflag.ts, then copy it over the coordinator one'
