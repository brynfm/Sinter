"""A project-local wish list, never a grant. No servers, credentials or settings."""
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from board_viewer import snapshot
from connectors import catalog

SERVICES = {"github": "GitHub", "drive": "Google Drive", "custom": "Custom MCP"}
# This order defines the on-disk format. A future expansion needs a new version.
_ORDER = tuple((service, tool) for service in SERVICES for tool in ("pi", "claude", "codex", "agy"))


def _require(value):
    if not value:
        raise ValueError("Cannot verify this setup list.")


def _encode(token, chosen):
    flags = "".join("1" if pair in chosen else "0" for pair in _ORDER)
    return f"Sinter setup 1\n{token}\n{flags}\n".encode("ascii")


def _read(path, token):
    empty = _encode(token, set())
    try:
        chain = tuple(snapshot._walk(path.parent))
        stamp = snapshot._fingerprint(path.lstat())
    except FileNotFoundError:
        return set(), sha256(empty).hexdigest()
    _require(stamp[1] == len(empty) and path.resolve(strict=True) == path)
    with path.open("rb") as data:
        _require(snapshot._fingerprint(os.fstat(data.fileno())) == stamp)
        raw = data.read(len(empty) + 1)
    _require(len(raw) == len(empty) and snapshot._fingerprint(path.lstat()) == stamp)
    _require(tuple(snapshot._walk(path.parent)) == chain)
    chosen = {pair for pair, value in zip(_ORDER, raw[-len(_ORDER)-1:-1]) if value == ord("1")}
    _require(_encode(token, chosen) == raw)
    return chosen, sha256(raw).hexdigest()


def _change(local, path, token, pair, expected, check):
    _require(pair in _ORDER and re.fullmatch("[a-f0-9]{64}", expected))
    check()
    _require(to_local(local))
    for directory in (local / "sinter", local / "sinter/workspace", path.parent):
        directory.mkdir(exist_ok=True)
        _require(to_local(directory))
    chain = tuple(snapshot._walk(path.parent))
    lock = path.with_suffix(".lock")
    auto = getattr(os, "O_TEMPORARY", 0)
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_RDWR | auto, 0o600)
    try:
        chosen, prior = _read(path, token)
        _require(prior == expected)
        chosen.symmetric_difference_update([pair])
        desired = _encode(token, chosen)
        # Name taken before the write, so a failed write (disk full) is removed too.
        staging = NamedTemporaryFile(dir=path.parent, delete=False, prefix=".setup-")
        tmp = Path(staging.name)
        try:
            with staging:
                staging.write(desired)
            check()
            _require(chain == tuple(snapshot._walk(path.parent)) and _read(path, token)[1] == prior)
            _require(_read(tmp, token)[0] == chosen)
            os.replace(tmp, path)
        finally:
            if chain == tuple(snapshot._walk(path.parent)):
                tmp.unlink(missing_ok=True)
        _require(_read(path, token)[0] == chosen)
    finally:
        os.close(fd)
        if not auto and chain == tuple(snapshot._walk(path.parent)):
            lock.unlink()


def to_local(directory):
    return (directory.is_absolute() and not str(directory).startswith(("\\", "//"))
            and all(ino for _, ino in snapshot._walk(directory)) and directory.resolve(strict=True) == directory)


def view(local, root, token, service, change, available, check):
    check()
    _require(service in SERVICES and re.fullmatch("[a-f0-9]{64}", token))
    path = local / "sinter/workspace/connections" / (token + ".list")
    _require(not path.is_relative_to(root) and not root.is_relative_to(path.parent) and to_local(local))
    if change is not None:
        tool, expected = change
        _change(local, path, token, (service, tool), expected, check)
    chosen, etag = _read(path, token)
    records = []
    for item in catalog(available):
        tool = item["harness"]
        direction = item.get(service, "Choose an approved MCP server. Check its transport and account scope.")
        records.append({
            "id": tool, "name": item["label"], "installed": item["available"] is True,
            "supported": True, "access": "unknown", "scope": item["scope"],
            "wanted": (service, tool) in chosen,
            "steps": [direction, item["route"], "Review the tools and resource scope before granting access."],
            "notes": item["platform"] + " " + item["limits"],
        })
    check()
    return {"project": token, "etag": etag, "service": service, "entries": records}
