"""Canonical visible text for redaction, filtering and rendering."""
import re
import unicodedata as ud


# Consume whole terminal control strings, including their payload and 8-bit forms.
_CONTROL = re.compile(
    r'(?:\x1b\]|\x9d).*?(?:\x07|\x1b\\|\x9c|\Z)'
    r'|(?:\x1b[PX^_]|[\x90\x98\x9e\x9f]).*?(?:\x1b\\|\x9c|\Z)'
    r'|(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]|\x1b[ -/]*[0-~]', re.S)


def clean(value):
    raw = _CONTROL.sub("", value[:16384]) if isinstance(value, str) else ""
    # Remove format controls, bidi overrides, surrogates and invisible marks.
    # NFC preserves composed accents. No leading mark can attach to a UI label.
    safe = []
    for ch in ud.normalize("NFC", raw):
        category = ud.category(ch)
        if category.startswith("C") or category in ("Zl", "Zp"):
            safe.append(" ")
        elif category not in ("Mn", "Me"):
            safe.append(ch)
    return ud.normalize("NFC", " ".join("".join(safe).split()))
