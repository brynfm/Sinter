"""pi local setup's chat template (j359): the model's own template read from its GGUF header, and the one fix known:
a Qwen-family template that raises on a system turn after the first renders it instead (Claude Code sends them). The
template text is derived from the model file, never shipped (design 2026-12-10-j359-local-template-fix-design.md)."""
from __future__ import annotations

import os
import struct
from collections.abc import Mapping
from pathlib import Path
from typing import BinaryIO

from sessions_pi_local import local_root

MAGIC = b'GGUF'
VERSIONS = (2, 3)  # v1 sized counts as u32: not read
TEMPLATE_KEY = 'tokenizer.chat_template'
KEY_CAP = 1 << 16  # bytes: a key longer is no GGUF this reader trusts
STRING_CAP = 1 << 24  # bytes: any string value, the template included
KV_CAP = 1 << 20  # header entries
DEPTH_CAP = 2  # arrays of arrays, at most
ARRAY_COUNT_CAP = 1 << 22  # items in one array; a real vocab or merges list: ~2.5e5 (Qwen3.8 27B, 2026-12-10)
HEADER_BYTES_CAP = 1 << 26  # bytes read or skipped before the template key; Qwen3.8 27B: ~10.9 MB (2026-12-10)
STRING, ARRAY = 8, 9
FIXED_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}  # GGUF value type -> bytes
STRING_MIN = 8  # a string's u64 length alone

LATER_SYSTEM_RAISE = "{{- raise_exception('System message must be at the beginning.') }}"
LATER_SYSTEM_TURN = r"{{- '<|im_start|>system\n' + content + '<|im_end|>\n' }}"  # Jinja escapes: backslash-n kept
FAMILY_MARK = '<|im_start|>'  # the family (Qwen) whose loop sets `content` to the turn's text
CONTENT_SET = 'set content'  # must come before the raise: else `content` there is unset or stale


class _Unreadable(Exception):
    """Not GGUF as this reader takes it: truncated, absurd sizes, an unknown type."""


class _Header:
    """Bounded forward reads over the file: never past its end, never a size past the caps."""

    def __init__(self, handle: BinaryIO, size: int) -> None:
        self.handle, self.left = handle, min(size, HEADER_BYTES_CAP)  # past the cap reads as truncated

    def take(self, count: int) -> bytes:
        if count > self.left:
            raise _Unreadable
        data = self.handle.read(count)
        if len(data) != count:
            raise _Unreadable
        self.left -= count
        return data

    def skip(self, count: int) -> None:
        if count > self.left:
            raise _Unreadable
        self.handle.seek(count, os.SEEK_CUR)
        self.left -= count

    def u32(self) -> int:
        return struct.unpack('<I', self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack('<Q', self.take(8))[0]

    def string(self, cap: int) -> str:
        return self.take(self._length(cap)).decode('utf-8')

    def _length(self, cap: int) -> int:
        length = self.u64()
        if length > cap:
            raise _Unreadable
        return length

    def skip_value(self, kind: int, depth: int = 0) -> None:
        if kind in FIXED_SIZES:
            self.skip(FIXED_SIZES[kind])
        elif kind == STRING:
            self.skip(self._length(STRING_CAP))
        elif kind == ARRAY and depth < DEPTH_CAP:
            element, count = self.u32(), self.u64()
            if count > ARRAY_COUNT_CAP:
                raise _Unreadable
            if element in FIXED_SIZES:
                self.skip(count * FIXED_SIZES[element])
                return
            if count * STRING_MIN > self.left:  # strings and arrays each take 8 bytes at least
                raise _Unreadable
            for _ in range(count):
                self.skip_value(element, depth + 1)
        else:
            raise _Unreadable


def gguf_chat_template(path: Path) -> str | None:
    """The value of `tokenizer.chat_template` in the GGUF header of `path`; None when absent, not GGUF (v2/v3,
    little-endian), truncated or past a cap. Reads the header up to that key, never the tensors."""
    try:
        with open(path, 'rb') as handle:
            header = _Header(handle, os.fstat(handle.fileno()).st_size)
            if header.take(4) != MAGIC or header.u32() not in VERSIONS:
                return None
            header.u64()  # tensor count
            entries = header.u64()
            if entries > KV_CAP:
                return None
            for _ in range(entries):
                key = header.string(KEY_CAP)
                kind = header.u32()
                if key == TEMPLATE_KEY:
                    return header.string(STRING_CAP) if kind == STRING else None
                header.skip_value(kind)
    except (OSError, _Unreadable, UnicodeDecodeError):
        return None
    return None


def later_system_fixed(template: str) -> str | None:
    """`template` with its one later-system raise rendering that turn instead; None (no fix known) unless exactly one
    raise, the `<|im_start|>` family and `content` set before the raise."""
    if template.count(LATER_SYSTEM_RAISE) != 1 or FAMILY_MARK not in template:
        return None
    if not 0 <= template.find(CONTENT_SET) < template.find(LATER_SYSTEM_RAISE):
        return None
    return template.replace(LATER_SYSTEM_RAISE, LATER_SYSTEM_TURN)


def template_path(env: Mapping[str, str], provider: str) -> Path:
    """<localRoot>/templates/<provider>.jinja: the template setup writes for that provider's server."""
    return local_root(env) / 'templates' / f'{provider}.jinja'
