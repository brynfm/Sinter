"""Website checker CLI. `design`: static design checks (render checks with --render). `seo`: light SEO check.
Exit 0 clean (WARN only), 1 an unwaived FAIL, 2 usage error, 3 the checker crashed (traceback on stderr)."""
from __future__ import annotations

import argparse
import os
import sys
import traceback

SKILL_FOLDER = os.path.dirname(os.path.abspath(__file__))
if SKILL_FOLDER not in sys.path:
    sys.path.insert(0, SKILL_FOLDER)

import website_core  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='check.py', description='Website design and SEO checker.')
    commands = parser.add_subparsers(dest='command', required=True)
    design = commands.add_parser('design', help='design checks on built HTML/CSS')
    design.add_argument('paths', nargs='+', help='HTML/CSS files or the built output folder')
    design.add_argument('--root', help='site root for root-relative links (default: first folder given)')
    design.add_argument('--render', action='store_true', help='also run the browser checks')
    design.add_argument('--render-url', help='base URL of a running preview server (implies --render)')
    design.add_argument('--shots', help='folder for 375 and 1280 px screenshots (implies --render)')
    design.add_argument('--waivers', help=f'waivers file (default: {website_core.WAIVERS_FILE_NAME} at --root)')
    design.add_argument('--exclude', action='append', default=[], help='glob of files to skip (repeatable)')
    design.add_argument('--scope', choices=website_core.SCOPES, help='force the scope of every file')
    design.add_argument('--landing', help='the landing page (default: <root>/index.html)')
    design.add_argument('--json', action='store_true', help='every finding as JSON, uncapped')
    seo = commands.add_parser('seo', help='SEO checks on a built site folder')
    seo.add_argument('folder')
    seo.add_argument('--base', help='path prefix the site is served under')
    seo.add_argument('--url', help='live base URL: adds network checks')
    seo.add_argument('--json', action='store_true')
    return parser


def run_render(result: website_core.Result, args: argparse.Namespace) -> list[str]:
    """Notes from the render pass; website_render.run adds its findings to result."""
    try:
        import website_render
    except ModuleNotFoundError as error:
        if error.name != 'website_render':
            raise
        return ['render: not built yet']
    return website_render.run(result, args) or []


def run_design(args: argparse.Namespace) -> int:
    options = website_core.DesignOptions(
        paths=args.paths, root=args.root, waivers=args.waivers, excludes=args.exclude,
        scope=args.scope, landing=args.landing)
    result = website_core.run_design(options)
    if args.render or args.render_url or args.shots:
        result.notes.extend(run_render(result, args))
    print(website_core.format_json(result) if args.json else website_core.format_text(result))
    return result.exit_code()


def run_seo(args: argparse.Namespace) -> int:
    try:
        import website_seo
    except ModuleNotFoundError as error:
        if error.name != 'website_seo':
            raise
        print('seo: not built yet')
        return 2
    return website_seo.run_cli(args)


def _utf8_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            try:
                stream.reconfigure(encoding='utf-8', errors='replace')
            except (ValueError, OSError):
                pass


def main(argv: list[str] | None = None) -> int:
    _utf8_output()
    args = build_parser().parse_args(argv)  # usage errors exit 2 here
    try:
        if args.command == 'design':
            return run_design(args)
        return run_seo(args)
    except website_core.UsageError as error:
        print(f'check.py: error: {error}', file=sys.stderr)
        return 2
    except Exception:  # a crash is exit 3, never read as a FAIL
        traceback.print_exc()
        return 3


if __name__ == '__main__':
    sys.exit(main())
