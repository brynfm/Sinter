"""The same trusted starter sources for the VSIX and the isolated terminal release.

Only build tools use this map. The runtime never loads scripts from the user's project, an organization
catalog or another installation. Keep this generation's order stable for verifying older Zed installs.
"""
from pathlib import Path

KIT = Path(__file__).resolve().parents[1] / "skills"
GROUPS = {
    "new-project": ("project_templates.py", "project_folder.py"),
    "stacks": (
        "stacks.py", "stacks_rules.py", "INDEX.md",
        "stacks/local-data-web-app.md", "stacks/public-web-site.md", "stacks/local-desktop-app.md",
        "stacks/unreal-multiplayer-game.md", "stacks/claude-tooling.md", "stacks/media-production.md",
        "stacks/dashboard.md", "stacks/presentation.md", "stacks/recurring-report.md",
    ),
}
STARTERS = {f"starters/{skill}/{name}": KIT / skill / "skill" / name
            for skill, paths in GROUPS.items() for name in paths}


def checked(path: Path) -> Path:
    if (not path.is_file() or path.resolve(strict=True) != path or path.stat().st_nlink != 1
            or not 0 < path.stat().st_size <= 1024 * 1024):
        raise ValueError("Expected an ordinary starter source file.")
    return path
