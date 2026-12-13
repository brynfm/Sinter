"""Compatibility for ISO timestamps on Python 3.10."""
from datetime import datetime
import re


def parse_timestamp(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    # The board permits 1-6 fractional digits. Older fromisoformat accepts 3 or 6.
    value = re.sub(r"\.([0-9]{1,5})(?=[+-][0-9]{2}:[0-9]{2}\Z)",
                   lambda m: "." + m[1].ljust(6, "0"), value)
    return datetime.fromisoformat(value)
