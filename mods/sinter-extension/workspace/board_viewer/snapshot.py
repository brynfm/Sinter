"""Read one published Sinter snapshot on the machine where this command runs."""

from contextlib import ExitStack
from datetime import timezone
import json
import math
import os
from pathlib import Path
import re
import stat

from .projection import project
from .timestamps import parse_timestamp

PARTS = (".claude", "session-roles", "dashboard", "board-data.js")
MAX_BYTES = 12 * 1024 * 1024
_PREFIX = re.compile(r"[ \t\r\n]*window\.__BOARD__[ \t\r\n]*=[ \t\r\n]*")
_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", re.ASCII)
_DEVICE = re.compile(r"(?:con(?:in\$|out\$)?|prn|aux|nul|(?:com|lpt)[0-9¹²³])(?:\.|$)", re.IGNORECASE)


class Unavailable(Exception):
    """A bounded user-facing failure, with no file data, exception text or paths.

    reason: None, or a fixed code from the raising check's closed set.
    """

    def __init__(self, message="", reason=None):
        super().__init__(message)
        self.reason = reason


def _require(ok):
    if not ok:
        raise ValueError("Invalid snapshot")


def _local(path):
    _require(isinstance(path, str) and path and not path.startswith(("\\\\", "//")))
    p = Path(path)
    _require(".." not in p.parts and all(c.isprintable() for c in path))
    if os.name == "nt":
        _require(not p.drive or re.fullmatch("[A-Za-z]:", p.drive) and p.is_absolute())
        _require(not p.root or p.drive)
        parts = p.parts[1:] if p.anchor else p.parts
        _require(all(not any(c in part for c in ':*?"<>|') and not part.endswith((" ", "."))
                     and not _DEVICE.match(part) for part in parts))
    return p


def _identity(meta):
    _require(not stat.S_ISLNK(meta.st_mode))
    _require(not getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return meta.st_dev, meta.st_ino


def _fingerprint(meta):
    _require(stat.S_ISREG(meta.st_mode) and meta.st_nlink == 1 and 0 < meta.st_size <= MAX_BYTES)
    # Windows has inconsistent creation/change-time semantics for lstat vs fstat.
    return _identity(meta), meta.st_size, meta.st_mtime_ns, None if os.name == "nt" else meta.st_ctime_ns


def _walk(base):
    for parent in (*reversed(base.parents), base):
        meta = parent.lstat()
        _require(stat.S_ISDIR(meta.st_mode))
        yield _identity(meta)


def _read(root):
    # Pin the entire chain. POSIX also opens each component relative to its parent
    # and rejects symlinks atomically. Windows rechecks against the open handle.
    target = root.joinpath(*PARTS)
    chain = tuple(_walk(target.parent))
    before = _fingerprint(target.lstat())
    with ExitStack() as stack:
        if os.name == "posix":
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            fd = None
            for component in target.parent.parts:
                fd = os.open(component, flags, dir_fd=fd)
                stack.callback(os.close, fd)
            number = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            stream = stack.enter_context(os.fdopen(number, "rb"))
        else:
            stream = stack.enter_context(target.open("rb"))
        _require(before == _fingerprint(os.fstat(stream.fileno())))
        raw = stream.read(MAX_BYTES + 1)
        _require(before == _fingerprint(os.fstat(stream.fileno())) and len(raw) == before[1])
    _require(chain == tuple(_walk(target.parent)) and before == _fingerprint(target.lstat()))
    return raw


def _distinct(pairs):
    output = {}
    for key, value in pairs:
        _require(key not in output)
        output[key] = value
    return output


def _finite(text):
    number = float(text)
    _require(math.isfinite(number))
    return number


def decode(raw, root, *, links=False):
    """Never evaluate the board's JavaScript, including its assignment wrapper."""
    _require(0 < len(raw) <= MAX_BYTES)
    source = raw.decode("utf-8")
    match = _PREFIX.match(source)
    _require(match)
    decoder = json.JSONDecoder(object_pairs_hook=_distinct, parse_constant=_finite, parse_float=_finite)
    envelope, end = decoder.raw_decode(source, match.end())
    _require(source[end:].strip(" \n\t\r") == ";")
    _require(type(envelope) is dict and envelope.get("error") in (None, ""))
    board = envelope.get("board")
    _require(type(board) is dict and isinstance(board.get("generatedAt"), str))
    _require(_AT.fullmatch(board["generatedAt"]))
    parse_timestamp(board["generatedAt"]).astimezone(timezone.utc)
    # No filesystem lookups using a path read from the file.
    declared = _local(board.get("project"))
    _require(declared.is_absolute() and declared == root)
    return project(board, links=links)


def _guard(action):
    try:
        return action()
    except FileNotFoundError:
        raise Unavailable("No saved Sinter board here. Use the project root or try --demo.") from None
    except (ValueError, OSError, RecursionError, OverflowError, TypeError, KeyError):
        raise Unavailable("Cannot verify this project's saved board. Check its location and publish again.") from None


def reader(path, *, links=False):
    # A viewer belongs to the original root for its whole lifetime. Never retarget
    # it if a directory is replaced at that path or the working directory changes.
    def bind():
        root = _local(str(_local(os.fspath(path)).absolute()))
        _require(root.is_absolute() and not str(root).startswith(("\\", "//")))
        chain = tuple(_walk(root))

        def current():
            _require(chain == tuple(_walk(root)))
            data = decode(_read(root), root, links=links)
            _require(chain == tuple(_walk(root)))
            return data
        return lambda: _guard(current)
    return _guard(bind)


def load(path):
    return reader(path)()
