"""Offline connector guide for Sinter Workspace. Routes are display text only."""

_GITHUB = "https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md"
_DRIVE = "https://developers.google.com/workspace/drive/api/guides/configure-mcp-server"


def catalog(available: dict) -> list[dict]:
    """Use only the launcher's four discovery flags. Never infer account access."""
    def row(harness, label, *, tools, route, scope, platform, limits, github, drive, docs):
        flag = available.get(harness) if type(available) is dict else None
        return {
            "harness": harness,
            "label": label,
            "available": flag if type(flag) is bool else None,
            "configured": "unknown",
            "authenticated": "unknown",
            "tools": tools,
            "route": route,
            "scope": scope,
            "platform": platform,
            "limits": limits,
            "github": github,
            "drive": drive,
            "docs": docs,
        }

    return [
        row(
            "pi", "Pi",
            tools=["MCP tools and resources", "Extensions", "Skills"],
            route="Use /mcp for server status and tools, or pi config for extensions.",
            scope="User by default. Trusted project entries override same-name user servers.",
            platform="Sinter looks for native Windows npm Pi. WSL has its own tools.",
            limits="MCP can be disabled. Legacy SSE is unsupported. Starting Pi can contact enabled servers.",
            github="Use GitHub's read-only server URL with pi mcp add github --url and check /mcp. "
                   "Confirm your organization's sign-in method works with Pi first.",
            drive="Pi compatibility is unverified. If your admin supports Pi's OAuth callback, "
                  "use Google's Drive MCP guide to configure the HTTP server, then check /mcp.",
            docs={
                "MCP": "https://docs.pi.dev/latest/mcp",
                "Packages": "https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/packages.md",
                "Windows": "https://docs.pi.dev/latest/windows",
                "GitHub": _GITHUB,
                "Drive": _DRIVE,
            },
        ),
        row(
            "claude", "Claude Code",
            tools=["MCP tools", "Plugins", "Claude.ai connectors"],
            route="Use /plugin to browse plugins and /mcp to inspect servers and tools.",
            scope="MCP defaults to private use in this project. Project scope is shared. User scope spans projects.",
            platform="Sinter checks native Windows Claude Code. On Windows prefer HTTP setup if add-json fails.",
            limits="Claude.ai connectors require an active subscription login. API key sessions cannot import them.",
            github="Follow GitHub's Claude Code CLI guide. Use claude mcp add --transport http "
                   "with the approved server, then review its tools in /mcp.",
            drive="In Claude.ai Settings > Connectors, select the approved Google Drive connector "
                  "or follow Google's Claude setup. Check /mcp with the same account.",
            docs={
                "MCP": "https://code.claude.com/docs/en/mcp",
                "Plugins": "https://code.claude.com/docs/en/plugins/install",
                "GitHub": "https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-claude.md",
                "Drive": _DRIVE,
            },
        ),
        row(
            "codex", "Codex",
            tools=["Plugins", "Skills", "MCP tools"],
            route="Open /plugins in Codex CLI. Inspect active servers in /mcp.",
            scope="MCP defaults to user scope. A trusted project can supply its own configuration.",
            platform="Sinter checks the Windows x64 npm build. The Codex IDE extension lacks the CLI plugin browser.",
            limits="Workspace policy can restrict plugins. API key sessions lack some sign-in flows.",
            github="Find GitHub in /plugins under OpenAI Curated. Review repository access, "
                   "follow the plugin setup if offered and start a new session.",
            drive="Find Google Drive in /plugins under OpenAI Curated. Review file access, "
                  "follow the plugin setup if offered and start a new session.",
            docs={
                "MCP": "https://learn.chatgpt.com/docs/extend/mcp?surface=cli",
                "Plugins": "https://learn.chatgpt.com/docs/plugins",
                "GitHub and Drive": "https://learn.chatgpt.com/docs/codex/cli",
            },
        ),
        row(
            "agy", "Antigravity CLI",
            tools=["MCP tools", "Plugins"],
            route="Use /mcp for the server manager and /plugin for plugins in agy.",
            scope="agy mcp add writes global configuration. Workspace settings and plugins can also supply servers.",
            platform="Sinter checks the native Windows agy executable. An IDE installation alone is insufficient.",
            limits="Remote MCP requires Streamable HTTP. Legacy SSE is unsupported. Sign-in may require a browser.",
            github="If your admin confirms GitHub authentication works with agy, use agy mcp add github "
                   "followed by GitHub's read-only server URL. Inspect the tools in /mcp.",
            drive="Follow Google's Antigravity CLI setup for the Drive MCP server. "
                  "In /mcp select drive, choose Authenticate and verify the listed tools.",
            docs={
                "MCP": "https://antigravity.google/docs/mcp/?tab=cli",
                "CLI": "https://antigravity.google/docs/cli/reference/",
                "GitHub": _GITHUB,
                "Drive": _DRIVE,
            },
        ),
    ]
