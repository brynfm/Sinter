"""One terminal client, with an explicit sample or a single saved local board."""

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
import json
import os
import shutil
import sys

from . import demo, keyboard
from .display_text import clean
from .projection import blocked_index, owner_index
from .snapshot import Unavailable, reader
from .timestamps import parse_timestamp
from .view import render

SECTIONS = ("sessions", "needs", "jobs")
THEMES = ("sinter", "dark", "light", "orbit", "sw", "lightside", "darkside", "plain")
SEARCH_FIELDS = ("ref", "title", "source", "state", "detail")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Avoid echoing untrusted command-line strings to a terminal.
        self.exit(2, "Invalid options. Use --help for the available choices.\n")


def options(argv):
    p = Parser(prog="sinter-board", allow_abbrev=False,
               description="Inspect a saved Sinter board. No account or live commands. Refresh is manual.")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--demo", action="store_true", help="use fictional data without opening a project")
    source.add_argument("--project", default=".", metavar="ROOT", help="exact project root (default: here)")
    output = p.add_mutually_exclusive_group()
    output.add_argument("--plain", action="store_true", help="print once in plain text")
    output.add_argument("--json", action="store_true", help="all display rows in JSON, including titles and status")
    p.add_argument("--links", nargs="?", const="owners", choices=("owners", "all"),
                   help="include job owners in --json. Use --links all to also link requests to open jobs")
    p.add_argument("--view", choices=SECTIONS, default="sessions")
    p.add_argument("--theme", choices=THEMES, default="sinter")
    p.add_argument("--find", default="", metavar="TEXT", help="filter the initial view")
    p.add_argument("--width", type=int, metavar="N", help="maximum columns (20-220)")
    p.add_argument("--height", type=int, metavar="N", help="maximum lines (6-75)")
    args = p.parse_args(argv)
    if ((args.width is not None and not 20 <= args.width <= 220)
            or (args.height is not None and not 6 <= args.height <= 75)
            or len(args.find) > 100 or not args.find.isprintable()
            or (args.links and not args.json)
            or (args.json and (args.find or args.width or args.height or args.view != "sessions"))):
        p.error("invalid combination")
    args.find = clean(args.find)
    return args


def _tag(data, sample):
    if sample:
        return "Demo"
    if data.get("local") is True:
        return "Database read"
    stamp = parse_timestamp(data["at"])
    seconds = (datetime.now(timezone.utc) - stamp).total_seconds()
    if seconds < -60:
        return "Clock mismatch"
    if seconds >= 3600:
        return "Saved · {}h ago".format(int(seconds // 3600))
    return "Saved snapshot"


def _too_small(width, height):
    return width < 20 or height < 6


@dataclass
class Board:
    data: dict
    section: str = "sessions"
    theme: str = "sinter"
    sample: bool = False
    query: str = ""
    editing: bool = False
    detail: bool = False
    positions: dict = field(default_factory=dict)
    # Needs -> Jobs -> Sessions is the longest path. Never reuse a position after reload.
    origins: list[tuple[str, int, str, bool]] = field(default_factory=list, init=False)

    def rows(self):
        rows = self.data[self.section]
        word = clean(self.query).casefold()
        if not word:
            return rows
        return [row for row in rows if any(word in clean(row[k]).casefold() for k in SEARCH_FIELDS)]

    @property
    def index(self):
        return self.positions.get(self.section, 0)

    def _filter(self, value):
        self.query = value
        self.positions[self.section] = 0

    def _target(self, rows, blocked=False):
        if not 0 <= self.index < len(rows):
            return None
        row = rows[self.index]
        if blocked:
            return blocked_index(self.data, row) if self.section == "needs" else None
        return owner_index(self.data, self.section, row)

    def _inspect(self, blocked=False):
        target = self._target(self.rows(), blocked)
        if target is None:
            return
        self.origins.append((self.section, self.index, self.query, self.detail))
        self.query = ""
        self.section = "jobs" if blocked else "sessions"
        self.detail = True
        self.positions[self.section] = target

    def frame(self, width, height, interactive, color):
        if _too_small(width, height):
            return "Resize · q exits"[:max(0, width)]
        banner = _tag(self.data, self.sample)
        rows = self.rows()
        navigation = [self.origins[-1][0]] if self.origins else []
        if interactive and not self.editing:
            if self._target(rows) is not None:
                navigation.append("owner" if self.section == "jobs" else "sender")
            if self._target(rows, blocked=True) is not None:
                navigation.append("blocked")
        return render(self.data | {self.section: rows}, section=self.section, selected=self.index,
                      width=width, height=height, theme=self.theme if color else "plain", detail=self.detail,
                      query=self.query if self.editing else None, banner=banner, interactive=interactive,
                      filtered=self.query if self.query and not self.editing else None, navigation=navigation)

    def refresh(self, load):
        # After a republish, prefer the same entity even if the row moved.
        rows = self.rows()
        anchor = rows[self.index]["key"] if rows else None
        self.origins.clear()
        self.data = load()
        self.positions.clear()
        for i, row in enumerate(self.rows()):
            if row["key"] == anchor:
                self.positions[self.section] = i
                return
        self.detail = False

    def step(self, key, load, height=24):
        if key == "quit":
            return False
        if self.editing:
            if key in ("esc", "enter"):
                self.editing = False
                self._filter("" if key == "esc" else clean(self.query))
            elif key == "back":
                self._filter(self.query[:-1])
            elif len(key) == 1 and key.isprintable() and len(self.query) < 100:
                self._filter(self.query + key)
            return True
        if key == "q":
            return False
        if key in ("1", "2", "3", "tab"):
            self.origins.clear()
            idx = (SECTIONS.index(self.section) + 1) % 3 if key == "tab" else int(key) - 1
            if SECTIONS[idx] != self.section:
                if self.query:
                    self._filter("")
                self.section, self.detail = SECTIONS[idx], False
        elif key in ("o", "b"):
            self._inspect(blocked=key == "b")
        elif key == "/":
            self.origins.clear()
            self.editing = True
        elif key == "esc" and self.origins:
            self.section, index, self.query, self.detail = self.origins.pop()
            self.positions[self.section] = index
        elif key == "esc":
            self._filter("")
            self.detail = False
        elif key == "enter":
            self.detail = not self.detail
        elif key == "t":
            self.theme = THEMES[(THEMES.index(self.theme) + 1) % len(THEMES)]
        elif key == "r":
            self.refresh(load)
        else:
            last, page = max(0, len(self.rows()) - 1), max(1, height - 9)
            delta = {"j": 1, "k": -1, "up": -1, "down": 1, "home": -last, "end": last,
                     "pageup": -page, "pagedown": page}.get(key, 0)
            self.positions[self.section] = max(0, min(last, self.index + delta))
        return True


def dimensions(args, live):
    if not live:
        return args.width or 100, args.height or 24
    # A shell can leave COLUMNS and LINES set to the size before a pane split.
    try:
        w, h = os.get_terminal_size()
    except OSError:
        w, h = shutil.get_terminal_size((80, 24))
    # Reserve the final column to avoid wrapping on the right edge of a PTY.
    return max(0, min(w - 1, args.width or 220)), min(h, args.height or 75)


def write_plain(text, stream):
    # Windows redirects the default text stream using a legacy code page. Define
    # the wire format for pipes here, without changing shell or console settings.
    if not stream.isatty() and hasattr(stream, "buffer"):
        stream.buffer.write((text + "\n").encode("utf-8"))
        stream.buffer.flush()
    else:
        print(text, file=stream)


def run(args, load=None):
    links = "all" if not args.json or args.links == "all" else bool(args.links)
    if load is None:
        load = partial(demo.sample, links=links) if args.demo else reader(args.project, links=links)
    data = load()
    if args.json:
        print(json.dumps({"demo": args.demo, **data}, ensure_ascii=True, separators=(",", ":")))
        return 0
    state = Board(data, args.view, args.theme, args.demo, args.find)
    if args.demo and args.view == "sessions" and not args.find:
        state.positions["sessions"] = next(i for i, r in enumerate(state.rows()) if r["source"] == "Pi")
    with keyboard.console(not args.plain) as read:
        if read is None:
            write_plain(state.frame(*dimensions(args, False), False, False), sys.stdout)
            return 0
        with keyboard.screen(sys.stdout) as paint:
            drawn = None
            while True:
                size = dimensions(args, True)
                if size != drawn:
                    paint(state.frame(*size, True, not os.environ.get("NO_COLOR")))
                    drawn = size
                key = read()
                if key is None:
                    continue  # Idle timeout. Only a size change needs a new frame.
                # Resize can happen while input waits. Respect both the displayed
                # quit hint and a newly hidden filter, before acting on this key.
                current = dimensions(args, True)
                if _too_small(*size) or _too_small(*current):
                    if key in ("q", "quit"):
                        return 0
                    continue  # Do not edit a hidden filter or act on unseen rows.
                if not state.step(key, load, current[1]):
                    return 0
                drawn = None


def main(argv=None, *, load=None):
    try:
        args = options(argv)
        return run(args) if load is None else run(args, load)
    except Unavailable as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 0
    except (OSError, UnicodeError):
        print("Terminal unavailable. Try --plain in a UTF-8 shell, or --json.", file=sys.stderr)
        return 2
