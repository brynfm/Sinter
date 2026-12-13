"""One local capacity report for the CLI, terminal workspace and installed sessions skill."""
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    if not (sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site):
        raise SystemExit("Run this report with python -I -B -S.")
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import sinter_capacity_read  # noqa: E402


def snapshot():
    """Only an explicit request reaches the collector. No memory history or model probes."""
    return sinter_capacity_read.sample()


def _amount(value):
    if value is None:
        return "unknown"
    if value < 1024:
        return f"{value} MiB"
    return f"{value / 1024:.1f} GiB"


def _pair(free, total):
    if free is None and total is None:
        return "unavailable"
    return f"{_amount(free)} available / {_amount(total)} total"


def render(*, as_json=False):
    row = snapshot()
    if as_json:
        return json.dumps(row, allow_nan=False, separators=(",", ":"))
    lines = [
        "Local capacity  /  one reading",
        f"Physical RAM       {_pair(row['freeMiB'], row['ramMiB'])}",
    ]
    if row["commitFreeMiB"] is not None:
        lines.append(f"Windows commit     {_amount(row['commitFreeMiB'])} available")
    lines.append(f"System volume      {_pair(row['diskFreeMiB'], row['diskMiB'])}")
    if row["gpus"] is None:
        lines.append("Graphics           unavailable")
    elif not row["gpus"]:
        lines.append("Graphics           none reported")
    else:
        vendors = {"nvidia": "NVIDIA", "amd": "AMD", "intel": "Intel", "apple": "Apple", "other": "Other"}
        for i, gpu in enumerate(row["gpus"], 1):
            title = f"GPU {i}  {vendors[gpu['vendor']]}"
            lines.append(f"{title:<19}{_pair(gpu['freeMiB'], gpu['totalMiB'])}")
    if row["memory"] == "unknown":
        lines.append("Memory type        unknown")
    elif row["memory"] == "unified":
        lines.append("Memory type        unified, shared with system RAM")
    else:
        lines.append(f"Memory type        dedicated, {_amount(row['capacityMiB'])} on one adapter")
    return "\n".join([*lines, "Model fit unmeasured."])


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--json", action="store_true")
    try:
        print(render(as_json=parser.parse_args().json))
    except (OSError, RuntimeError, ValueError):
        raise SystemExit("Hardware check unavailable.") from None
