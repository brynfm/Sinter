#!/usr/bin/env python3
"""Inventory a Dash GUI page before redesigning/merging it.

Lists the page's route, its layout/callback files, and — most importantly — the set
of component ids the callbacks depend on (the "must-survive" set). A merge that drops
or renames one of those ids breaks the page, so this is the safety net for MERGE mode.

A page's callbacks are often SPLIT across several modules (e.g. reports_callbacks.py +
reports_export_callbacks.py + reports_filter_callbacks.py). This finds them two ways
so the must-survive set is complete: by sibling filename AND by id-usage (any callback
module that references one of the page's layout ids). Don't trust a single <page>_callbacks.py.

Best-effort, regex-based (no imports of the app). Verify anything surprising by hand;
pattern-matching/dict ids and dynamically-built ids may not be captured.

Usage:
    python inventory_page.py <page> [--root <app-root>]
    python inventory_page.py data
    python inventory_page.py reports --root C:/.../my-app

<page> is the route/layout stem, e.g. home, reports, settings.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# string id=  ->  id="comp-id"
RE_LAYOUT_ID = re.compile(r"""\bid\s*=\s*(['"])([\w\-]+)\1""")
# dict / pattern-matching id=  ->  id={"type": ...}
RE_DICT_ID = re.compile(r"""\bid\s*=\s*\{""")
# callback refs:  Input("comp-id", "prop"), Output('x', ...), State(...)
RE_CALLBACK_ID = re.compile(r"""\b(?:Input|Output|State)\s*\(\s*(['"])([\w\-]+)\1""")
# stateful components whose ids must persist verbatim
RE_STATEFUL = re.compile(
    r"""\bdcc\.(Store|Interval|Download|Location|Geolocation)\s*\([^)]*?"""
    r"""\bid\s*=\s*(['"])([\w\-]+)\2""",
    re.DOTALL,
)


def find_app_root(start: Path, override: str | None) -> Path:
    if override:
        r = Path(override).resolve()
        if not (r / "gui" / "layouts").is_dir():
            sys.exit(f"--root {r} has no gui/layouts/")
        return r
    for base in (start, *start.parents):
        if (base / "gui" / "layouts").is_dir():
            return base
    sys.exit("Could not locate the app root (a dir containing gui/layouts/). "
             "Pass --root.")


def collect_files(root: Path, subdir: str, page: str, always_glob: bool = False) -> list[Path]:
    """Find layout/callback files for a page under gui/<subdir>/.

    A page's callbacks are commonly SPLIT across several sibling modules
    (e.g. reports_callbacks.py + reports_export_callbacks.py +
    reports_filter_callbacks.py). Pass always_glob=True (used for callbacks) so the
    sibling glob ALWAYS runs, not only when the exact-name file is missing — otherwise
    the must-survive set is silently under-reported.
    """
    d = root / "gui" / subdir
    out: list[Path] = []
    stem = "layout" if subdir == "layouts" else "callbacks"
    short = page.rstrip("s")  # charts -> chart
    candidates = [
        d / f"{page}_{stem}.py",
        d / f"{page}.py",
        d / page,  # package dir
    ]
    for c in candidates:
        if c.is_dir():
            out.extend(sorted(c.rglob("*.py")))
        elif c.is_file():
            out.append(c)
    # Sibling modules by name. Always for callbacks (they split by concern); a fallback
    # for layouts (usually one file). The broad `*{page}*.py` runs only as a last resort.
    if always_glob or not out:
        pats = [f"*{page}*{stem}*.py", f"*{short}*{stem}*.py"]
        if not out:
            pats.append(f"*{page}*.py")
        for pat in pats:
            out.extend(p for p in d.glob(pat) if p.is_file())
    return sorted(set(out))


def callback_modules_using(root: Path, layout_ids: set[str], exclude: set[Path]) -> list[Path]:
    """Callback modules that reference one of THIS page's layout ids but weren't matched
    by filename — catches split/renamed callback files the name-glob misses. Page ids are
    page-prefixed (pf-*, data-*), so an Input/Output/State on one is genuinely this page's.
    """
    d = root / "gui" / "callbacks"
    if not d.is_dir() or not layout_ids:
        return []
    hits: list[Path] = []
    for p in sorted(d.rglob("*.py")):
        if p in exclude:
            continue
        refs = {m.group(2) for m in RE_CALLBACK_ID.finditer(read(p))}
        if refs & layout_ids:
            hits.append(p)
    return hits


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8", errors="replace")


def find_route(root: Path, page: str) -> str:
    app = root / "gui" / "app.py"
    if not app.is_file():
        return "(gui/app.py not found)"
    txt = read(app)
    short = page.rstrip("s")
    for fn in (f"create_{page}_layout", f"create_{short}_layout"):
        for m in re.finditer(re.escape(fn), txt):
            # the `pathname == "/x"` is usually on the elif line just above the
            # `return create_x_layout()` line — scan a small preceding window.
            window = txt[max(0, m.start() - 200):m.start()]
            paths = re.findall(r"""pathname\s*==\s*(['"])([^'"]+)\1""", window)
            if paths:
                return f"{paths[-1][1]}  ->  {fn}()"
    return f"(no route found for create_{page}_layout)"


def main() -> int:
    ap = argparse.ArgumentParser(description="Inventory a Dash GUI page.")
    ap.add_argument("page")
    ap.add_argument("--root", default=None)
    args = ap.parse_args()
    page = args.page.lower().strip().lstrip("/")

    root = find_app_root(Path.cwd(), args.root)
    layouts = collect_files(root, "layouts", page)

    # Layout ids first — they drive the id-usage callback discovery below.
    layout_ids: set[str] = set()
    has_dict_ids = False
    stateful: dict[str, str] = {}  # id -> kind
    for p in layouts:
        t = read(p)
        layout_ids.update(m.group(2) for m in RE_LAYOUT_ID.finditer(t))
        has_dict_ids = has_dict_ids or bool(RE_DICT_ID.search(t))
        for m in RE_STATEFUL.finditer(t):
            stateful[m.group(3)] = m.group(1)

    # Callbacks may span several modules — find them by sibling filename AND by id-usage,
    # so the must-survive set is complete (a single <page>_callbacks.py is NOT enough).
    callbacks_named = collect_files(root, "callbacks", page, always_glob=True)
    callbacks_byuse = callback_modules_using(root, layout_ids, exclude=set(callbacks_named))
    callbacks = sorted(set(callbacks_named) | set(callbacks_byuse))
    byuse = set(callbacks_byuse)

    if not layouts and not callbacks:
        avail = sorted(p.stem.replace("_layout", "")
                       for p in (root / "gui" / "layouts").glob("*_layout.py"))
        print(f"No files found for page '{page}'.\nKnown pages: {', '.join(avail)}")
        return 1

    callback_ids: set[str] = set()
    for p in callbacks:
        callback_ids.update(m.group(2) for m in RE_CALLBACK_ID.finditer(read(p)))

    must_survive = sorted(callback_ids)
    layout_only = sorted(layout_ids - callback_ids)
    rel = lambda p: p.relative_to(root).as_posix()

    def file_list(paths: list[Path]) -> str:
        return "".join(f"    - `{rel(p)}`\n" for p in paths) or "    - (none)\n"

    def cb_list(paths: list[Path]) -> str:
        if not paths:
            return "    - (none)\n"
        return "".join(
            f"    - `{rel(p)}`" + ("  <- matched by id-usage, not filename\n" if p in byuse else "\n")
            for p in paths)

    print(f"# Page inventory: {page}\n")
    print(f"- App root: `{root.as_posix()}`")
    print(f"- Route: `{find_route(root, page)}`")
    print("- Layout files:\n" + file_list(layouts))
    print(f"- Callback files ({len(callbacks)} — a page's callbacks often split across modules):\n"
          + cb_list(callbacks))

    print(f"\n## MUST-SURVIVE ids ({len(must_survive)}) -- referenced by callbacks; "
          "keep verbatim on merge")
    print("\n".join(f"- `{i}`" for i in must_survive) or "- (none found)")

    if stateful:
        print(f"\n## Stateful components — preserve id AND component type")
        print("\n".join(f"- `{i}`  ({k})" for i, k in sorted(stateful.items())))

    print(f"\n## Layout-only ids ({len(layout_only)}) -- present in layout, no callback ref "
          "(safe to restructure, but check)")
    print("\n".join(f"- `{i}`" for i in layout_only) or "- (none)")

    orphans = sorted(callback_ids - layout_ids)
    if orphans:
        print(f"\n## Callback ids NOT found in these layout files ({len(orphans)})")
        print("(these are STILL must-survive — they just aren't literal `id=\"...\"` in the layout: "
              "passed positionally via a layout helper, a shared/other-page component, or a dynamic id)")
        print("\n".join(f"- `{i}`" for i in orphans))

    if byuse:
        print(f"\n> NOTE: {len(byuse)} callback module(s) were matched by id-usage rather than "
              "filename (flagged above). Their ids are folded into MUST-SURVIVE — skim them to "
              "confirm they belong to this page.")
    if has_dict_ids:
        print("\n> NOTE: pattern-matching/dict `id={...}` present — not captured here. "
              "Inspect the layout manually for ALL/MATCH callbacks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
