"""Pure, read-only terminal view. The caller owns input, selection and all terminal I/O."""

import re
import unicodedata as ud
from datetime import timezone

from .display_text import clean as _clean
from .timestamps import parse_timestamp


# Static Sinter palette roles, in order: strong, muted, accent, amber, green, selection, ground.
_PALETTES = {
    "sinter": "f2f4f5 999fa6 8abee7 f6cf6d 8fd4a1 253542 060709",
    "dark":   "f5f7f9 adb5be 8dc5f1 f7cb65 8fdca4 334759 151a1f",
    "light":  "101418 545c64 00538b 7c5000 15632f c9dcec ffffff",
    "orbit":  "1a1420 5e5468 254aa5 874704 245f42 e5ebff f6f1ea",
    "sw":     "fff2db b3c4d8 ffc477 c6def6 93dfac 38291d 070e1a",
    "lightside": "fff5de c3bfb2 ffb346 ffda94 abdda0 482e1d 26282a",
    "darkside": "f2f5ff bfc5d1 ff7067 ffd496 95e0bf 40191e 090a0c",
}
_SECTIONS = {"sessions": "Roles", "needs": "Needs you", "jobs": "Jobs"}
_RECORDED = "Recorded requests"  # a database read lists what is stored: not the published count of what waits
_COLUMNS = {"sessions": ("Role", "Harness"), "needs": ("Question", "From"), "jobs": ("Job", "Owner")}
_RESET = "\x1b[0m"
_SGR = re.compile(r"\x1b\[[0-9;]+m")


def _styles(palette):
    strong, muted, accent, amber, green, selection, ground = (
        ";".join(map(str, bytes.fromhex(code))) for code in palette.split()
    )

    def sgr(fg, bg=ground, bold=False):
        return "\x1b[" + ("1;" if bold else "") + f"38;2;{fg};48;2;{bg}m"

    return {
        "ground": f"\x1b[48;2;{ground}m",
        "text": sgr(strong), "dim": sgr(muted), "key": sgr(accent, bold=True),
        "warm": sgr(amber), "good": sgr(green), "title": sgr(strong, bold=True),
        "active": sgr(ground, accent, True), "selected": sgr(strong, selection, True),
        "pointer": sgr(accent, selection, True),
    }


_STYLES = {name: _styles(palette) for name, palette in _PALETTES.items()}


def _cells(ch):
    if ch.isascii():
        return 1
    # Budget two cells for ambiguous widths, symbols and emoji. Combining
    # sequences can use less than their budget on terminals that shape them.
    return 2 if ud.east_asian_width(ch) in "WFA" or ud.category(ch) == "So" else 1


def _size(text):
    return len(text) if text.isascii() else sum(map(_cells, text))


def _prefix(text, width):
    if text.isascii():
        return text[:max(0, width)]
    for i, ch in enumerate(text):
        width -= _cells(ch)
        if width < 0:
            return text[:i]
    return text


def _clip(text, width):
    if _size(text) <= width:
        return text
    dots = "." * min(3, width)
    return _prefix(text, width - len(dots)).rstrip() + dots


def _pad(text, width):
    fitted = _clip(text, width)
    return fitted + " " * (width - _size(fitted))


def _wrap(text, width, limit):
    """Word wrap, breaking long tokens by cell budget and marking omitted text."""
    lines = []
    while text and len(lines) < limit:
        if len(lines) + 1 == limit or _size(text) <= width:
            lines.append(_clip(text, width))
            break
        head = _prefix(text, width)
        if text[len(head)] != " " and " " in head:
            head = head.rsplit(" ", 1)[0]
        lines.append(head)
        text = text[len(head):].lstrip()
    return lines


def _timestamp(at, short):
    try:
        dt = parse_timestamp(at)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc)
            return dt.strftime("%Y-%m-%d %H:%M UTC" if short else "%Y-%m-%d %H:%M:%S UTC")
    except (ValueError, OverflowError):
        pass
    return at or "Time unavailable"


def _state_role(state):
    if state.casefold() in {"busy", "working", "running", "done", "complete", "active"}:
        return "good"
    if state.casefold() in {"at pc", "waiting", "blocked", "review", "needs you", "stuck"}:
        return "warm"
    return "dim"


def _fields(row, section):
    title = _clean(row["title"]) or "Untitled"
    ref = _clean(row["ref"]) if section != "sessions" else ""
    return ("  ".join(filter(None, (ref, title))), _clean(row["source"]), _clean(row["state"]))


def _row(fields, width, paint, selected=False, heading=False):
    title, source, state = fields
    marker = "> " if selected else "  "
    if width < 36:
        state_width = 0 if width < 25 else 9
        source_width = 0
    else:
        state_width = min(15, max(10, width // 5))
        source_width = min(22, max(16 if width >= 44 else 12, width // 4))
    sizes = [width - 2 - state_width - source_width, source_width, state_width]
    roles = ["text", "dim", _state_role(state)]
    parts = [paint("pointer" if selected else "text", marker)]
    last = 2 if state_width else 0
    for i, value in enumerate((title, source, state)):
        if not sizes[i]:
            continue
        gap = 0 if i == last else 1
        field = _pad(value, sizes[i] - gap) + " " * gap
        role = "dim" if heading else "selected" if selected else roles[i]
        parts.append(paint(role, field))
    return "".join(parts)


def _job_lines(data, row, width, height, paint):
    owners = data.get("jobOwners", {})
    if height < 5 or not owners or not row["key"]:
        return []
    jobs = [job for job in data["jobs"] if owners.get(job["ref"]) == row["key"]]
    if not jobs:
        return []
    # Leave at least three lines for the session. Keep publication order within each group.
    # Held takes precedence in the display label. Plain v1 rows only have the label.
    jobs.sort(key=lambda job: not getattr(job, "current", job["state"] == "Current"))
    shown = jobs[:min(3, height - 4)]
    count = f" ({len(shown)} of {len(jobs)})" if len(shown) < len(jobs) else ""
    lines = [paint("key", _clip("Open jobs" + count, width))]
    for job in shown:
        title, _, _ = _fields(job, "jobs")
        progress = getattr(job, "progress", "")
        line = paint("text", _clip(title, width))
        if progress and _size(title) + 2 + len(progress) <= width:
            line += paint("dim", "  " + progress)
        lines.append(line)
    return lines


def _inspector(data, row, section, width, height, detail, paint):
    title, source, state = _fields(row, section)
    jobs = _job_lines(data, row, width, height, paint) if detail and section == "sessions" else []
    height -= len(jobs)
    progress = getattr(row, "progress", "") if section == "jobs" else ""
    note = _clean(getattr(row, "note", row["detail"])) or ("" if jobs or progress else "No further detail.")
    meta = " / ".join(filter(None, (source, state)))
    if progress and _size(meta) + 2 + len(progress) <= width and not (height == 1 and detail):
        meta += "  " + progress
        progress = ""
    if height <= 2:
        lines = [paint("key", _clip(meta or title, width))]
        if height == 2:
            lines.append(paint("text", _clip(note or progress, width)))
        elif detail:
            lines[0] = paint("text", _clip(note or progress, width))
        return lines
    # Requests are answered in the asking chat; the board only points there.
    answer = "" if not (detail and section == "needs") else (
        f"Answer in {source}'s chat." if source else "Answer in the chat that asked.")
    titles = _wrap(title, width, min(height - 2, 4 if detail else 2))
    lines = [paint("title", line) for line in titles]
    if meta:
        lines.append(paint("key", _clip(meta, width)))
    if len(lines) + 2 < height:
        lines.append("")
    # Up to two lines, so a long role name keeps "'s chat.".
    answers = _wrap(answer, width, 2)
    budget = height - len(lines) - len(answers)
    lines.extend(paint("text", line) for line in _wrap(note, width, budget if detail else min(3, budget)))
    lines.extend(paint("key", line) for line in answers[:max(0, height - len(lines))])
    if progress and len(lines) < height:
        lines.append(paint("dim", progress))
    if jobs and len(lines) < height and lines[-1]:
        lines.append("")
    lines.extend(jobs)
    return lines


def _navigation_hints(width, available, navigation, detail, compact_clear):
    actions = {"jobs": "Esc back to Jobs", "needs": "Esc back to Needs",
               "owner": "o owner", "sender": "o sender", "blocked": "b job"}
    if width < 32:
        actions["jobs"] = actions["needs"] = "Esc back"
    if isinstance(navigation, str):
        navigation = [navigation]
    action = "  ".join(actions[key] for key in navigation)
    if len(navigation) == 1 and navigation[0] in ("owner", "sender") and width >= 80:
        action += " role"
    if compact_clear:
        if len("Esc clear  " + action) > width:
            action = actions[navigation[0]]
            if available >= 2:
                return ["Esc clear  " + action, "b job  j/k Enter q"]
        if available >= 2:
            return ["Esc clear  " + action, "j/k Enter /Tab r t q"]
        return ["Esc clear " + actions[navigation[0]] + " q"]
    toggle = "Enter less" if detail else "Enter detail"
    first = f"j/k  {action}  {toggle}  / filter  Tab next"
    second = "r refresh  t theme  q quit"
    if len(first) + 2 + len(second) <= width:
        return [first + "  " + second]
    if available >= 2 and width >= len(first):
        return [first, second]
    if available >= 2 and width >= max(32, len(action) + 12):
        return [f"{action}  j/k  Enter", "/ filter  Tab next  r  t  q quit"]
    if available >= 2:
        if len(action) + 5 > width:
            return [action, "j/k Enter /Tab r t q"]
        return [action + "  j/k", "Enter / Tab r t q"]
    return [action + ("  j/k  q" if len(action) + 8 <= width else "  q")]


def _hints(width, available, editing, detail, compact_clear, navigation):
    if editing:
        long = "Enter apply   Esc clear   Backspace delete"
        if width >= len(long):
            return [long]
        if width < 22 and available >= 2:
            return ["Enter apply", "Esc clear  Backspace"]
        hints = ["Enter apply  Esc clear" if width >= 22 else "Enter apply  Esc clr"]
        if available >= 2:
            hints.append("Backspace delete")
        return hints
    if navigation:
        return _navigation_hints(width, available, navigation, detail, compact_clear)
    if compact_clear:
        if available >= 2:
            return ["Esc clear  / edit", "j/k Enter /Tab r t q"]
        return ["Esc clear  / edit  q"]
    toggle = "Enter less" if detail else "Enter detail"
    first = f"Up/Down j/k  {toggle}  / filter  Tab next"
    second = "r refresh  t theme  q quit"
    if len(first) + len(second) + 2 <= width:
        return [first + "  " + second]
    if available >= 2 and width >= len(first):
        return [first, second]
    if available >= 2 and width >= 34:
        return [f"j/k  {toggle}  / filter", "Tab next  r refresh  t theme  q"]
    if width >= 32:
        return ["j/k  Enter  /  Tab  r  t  q quit"]
    return ["j/k Enter / Tab r t q" if width >= 21 else "j/k Enter /Tab r t q"]


def render(data, *, section, selected, width, height, theme, query, detail, banner, interactive,
           filtered=None, navigation=None) -> str:
    """Render prefiltered rows. An edit buffer supersedes the applied filter."""
    styles = _STYLES.get(theme)

    def paint(role, text):
        return styles[role] + text + _RESET if styles and text else text

    rows = data[section]
    count = len(rows)
    selected = max(0, min(selected, count - 1))
    pos = f"{selected + 1 if count else 0}/{count}"
    editing = query is not None
    applied = "" if editing else _clean(filtered)
    filtering = editing or bool(applied)
    name = _clean(data["name"]) or "Workspace"
    tag = _clean(banner) or "Snapshot"
    time = _timestamp(_clean(data["at"]), width < 56)
    output = []
    if width >= 56:
        time = _clip(time, 23)
        tag = _clip(tag, min(width - 39, 36))
        room = width - 7 - 4 - _size(tag) - _size(time)
        output.append(paint("key", "SINTER ") + paint("title", _pad(name, room))
                      + paint("warm", "  " + tag) + paint("dim", "  " + time))
    else:
        tag = _clip(tag, max(9, width // 3))
        prefix = "SINTER " if width - _size(tag) >= 13 else ""
        output.append(paint("key", prefix) + paint("title", _pad(name, width - len(prefix) - _size(tag) - 1))
                      + paint("warm", " " + tag))
        output.append(paint("dim", _clip(time, width)))

    open_count = data["open"]
    if type(open_count) is not int or not 0 <= open_count <= 999_999_999:
        open_count = len(data["needs"])
    recorded = data.get("local") is True
    if recorded:
        open_count = len(data["needs"])
    hidden = 0 if filtering or section != "needs" else max(0, open_count - count)
    more = f"{hidden} more: see the board page" if hidden else ""
    counts = [len(data["sessions"]), open_count, len(data["jobs"])]
    labels = []
    for i, ((key, label), number) in enumerate(zip(_SECTIONS.items(), counts), 1):
        label = _RECORDED if recorded and key == "needs" else label
        text = f"{i} {label}" if interactive else label
        suffix = " open" if filtering and key == "needs" else ""
        labels.append((key, f" {text} {number}{suffix} "))
    length = sum(len(text) + 1 for _, text in labels)
    if length + len(pos) + 1 <= width:
        parts = []
        for key, text in labels:
            if section == key:
                if not styles:
                    text = "[" + text[1:-1] + "]"
                role = "active"
            else:
                role = "warm" if key == "needs" and open_count else "dim"
            parts.append(paint(role, text) + " ")
        output.append("".join(parts) + " " * (width - length - len(pos)) + paint("dim", pos))
    else:
        index = list(_SECTIONS).index(section)
        label = labels[index][1].strip()
        pos = _clip(pos, width // 2)
        if filtering and section == "needs":
            for compact in (f"{'Requests' if recorded else 'Needs'} {open_count} open", f"{open_count} open"):
                if len(label) + len(pos) + 1 <= width:
                    break
                label = compact
        output.append(paint("key", _pad(label, width - len(pos) - 1)) + paint("dim", " " + pos))

    compact_clear = bool(applied) and width < 36
    if filtering:
        prompt = "Filter  "
        value = _clean(query) if editing else applied
        clear = "   Esc clear" if applied and interactive and not compact_clear else ""
        matches = f"   {count} " + ("match" if count == 1 else "matches")
        room = width - len(prompt) - len(clear)
        if room - len(matches) < min(16, _size(value)) or not value:
            matches = ""
        room -= len(matches)
        if _size(value) > room:
            value = "..." + _prefix(value[::-1], room - 3)[::-1]
        output.append(paint("key", prompt) + paint("text", _pad(value, room))
                      + paint("dim", matches) + paint("warm", clear))

    remaining = height - len(output)
    footer = (_hints(width, remaining - 1, editing, detail, compact_clear, navigation)
              if interactive and remaining > 1 else [])
    room = remaining - len(footer)
    if room >= 7:
        output.append("")
        room -= 1

    if not rows:
        if filtering:
            message = "No matches."
        elif more:
            message = more
        else:
            message = {
                "sessions": "No published roles.", "jobs": "No jobs.",
                "needs": "No recorded requests." if recorded else "Nothing needs you.",
            }[section]
        output.extend(paint("dim", s) for s in _wrap(message, width, room))
    else:
        side = width >= 80 and room >= 5
        inspector_width = min(86, width // 2 if detail else width * 2 // 5) if side else width
        list_width = width - inspector_width - 3 if side else width
        headers = list_width >= 36 and room >= 4
        capacity = room - int(headers)
        if more and capacity < 4:
            more = ""  # a pane this small keeps its rows: the count above still says there are more
        capacity -= bool(more)
        if side:
            inspect_height = capacity
        else:
            inspect_height = min(capacity - 1, (capacity * 2 // 3 if detail else min(4, capacity // 3)))
            capacity -= inspect_height
        start = max(0, min(selected - capacity // 2, count - capacity))
        stop = min(count, start + capacity)
        if headers:
            title, source = _COLUMNS[section]
            line = _row((title, source, "State"), list_width, paint, heading=True)
            if side:
                line += paint("dim", " | " + ("Details" if detail else "Selected"))
            output.append(line)
        left = [_row(_fields(rows[i], section), list_width, paint, selected == i) for i in range(start, stop)]
        if more:
            left.append(paint("dim", _pad(more, list_width)))
        right = _inspector(data, rows[selected], section, inspector_width, inspect_height,
                           detail, paint) if inspect_height else []
        if side:
            for i in range(max(len(left), len(right))):
                line = left[i] if i < len(left) else " " * list_width
                if i < len(right):
                    line += paint("dim", " | ") + right[i]
                output.append(line)
        else:
            output.extend(left)
            if right and len(left) + len(right) + int(headers) < room:
                output.append("")
            output.extend(right)

    if footer:
        if len(output) + len(footer) < height:
            output.append("")
        for hint in footer:
            # Shortcuts stay visible at low contrast without relying on color alone.
            parts = hint.split("  ")
            chunks = []
            for part in parts:
                key, space, label = part.partition(" ")
                chunks.append(paint("key", key) + paint("dim", space + label))
            output.append("  ".join(chunks))
    if not styles:
        return "\n".join(line.rstrip() for line in output).rstrip("\n")

    # Keep gutters and short lines on the same ground, even when the terminal
    # itself uses the opposite color scheme. Every line gives the terminal back.
    def finish(line):
        ground = styles["ground"]
        padding = " " * (width - _size(_SGR.sub("", line)))
        return ground + line.replace(_RESET, _RESET + ground) + padding + _RESET

    return "\n".join(map(finish, output))
