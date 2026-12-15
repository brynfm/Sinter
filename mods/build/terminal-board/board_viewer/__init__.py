"""Keep the developer commands and tests on the same code shipped in the editors."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[4] / "mods/sinter-extension/workspace/board_viewer")]
