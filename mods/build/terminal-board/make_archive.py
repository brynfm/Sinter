"""Write a reproducible local zipapp to an existing output directory."""
from io import BytesIO
from pathlib import Path
import stat
import sys
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).absolute().parent
SHIPPED = ROOT.parents[2] / "mods/sinter-extension/workspace"
RUNTIME = ("__main__.py",) + tuple(f"board_viewer/{module}.py" for module in (
    "__init__", "cli", "demo", "display_text", "keyboard", "projection", "snapshot", "timestamps", "view",
))


def check_path(path, *, directory):
    meta = path.lstat()
    expected = stat.S_ISDIR(meta.st_mode) if directory else stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1
    if not expected or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Expected a regular local path without links")


def archive():
    check_path(ROOT, directory=True)
    for node in (SHIPPED.parents[1], SHIPPED.parent, SHIPPED, SHIPPED / "board_viewer"):
        check_path(node, directory=True)
    result = BytesIO()
    with ZipFile(result, "w") as target:
        for name in RUNTIME:
            path = (ROOT if name == "__main__.py" else SHIPPED) / name
            check_path(path, directory=False)
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            target.writestr(entry, path.read_bytes())
    return result.getvalue()


def write_archive(folder):
    if not folder or folder.replace("\\", "/").startswith("//") or ".." in Path(folder).parts:
        raise ValueError("Expected a local output directory")
    root = Path(folder).absolute()
    for parent in (*reversed(root.parents), root):
        check_path(parent, directory=True)
    data = archive()
    # Exclusive creation refuses existing files, including dangling links.
    with (root / "sinter-board.pyz").open("xb") as stream:
        stream.write(data)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: make_archive.py OUTPUT_DIRECTORY")
    try:
        write_archive(sys.argv[1])
    except (OSError, ValueError):
        raise SystemExit("Cannot create sinter-board.pyz. Use an existing local directory without links or a previous archive.") from None
