---
name: toolbox
description: "Outside tools. Binary, APK: REA; drive a page: Playwright CLI; automations: claude-code-setup; diagram: archify, diagram-design, isometric anatomy; non-AI page: Hallmark; blender-skills; video: OpenMontage; code graph: Graphify; rebuild an app: replica-skill; site access, speed, SEO: website-pack."
---

# toolbox: outside tools, proposed when the work needs one

A tool here is never installed everywhere: it needs software not every machine has, or costs every session while on.
Sinter lists it so a session that meets the need proposes it. Installing one is the user's call, per project.

| Tool | Use when | Entry |
|---|---|---|
| REA (Reverse Engineer Anything) | a claim depends on shipped software with no source to read (binary, installer, Electron app, APK, game build, firmware, capture) | [tools/rea.md](tools/rea.md) |
| Playwright CLI | the session must see or work a web page itself (click, screenshot, console, network, record a test) | [tools/playwright-cli.md](tools/playwright-cli.md) |
| claude-code-setup | which Claude Code automations suit a codebase Sinter did not start | [tools/claude-code-setup.md](tools/claude-code-setup.md) |
| archify | a diagram or one-page explainer the user will open, keep or send | [tools/archify.md](tools/archify.md) |
| diagram-design | a polished diagram or editorial chart in a brand's look (Gantt, Wardley map, journey, org chart and dozens more) as one HTML/SVG file for a document, slide or print, or a draw.io, Mermaid, Excalidraw or PlantUML file redrawn; Python, no Node | [tools/diagram-design.md](tools/diagram-design.md) |
| anatomy | an illustrated isometric figure (interactive SVG, or a printed sheet) that explains a technical idea as a physical object, when hours of work are wanted | [tools/anatomy.md](tools/anatomy.md) |
| Hallmark | a web page built, redesigned or audited against AI-looking design, with Node | [tools/hallmark.md](tools/hallmark.md) |
| blender-skills | a project makes or checks 3D assets in Blender with no pipeline of its own: headless scripts, mesh checks before delivery, exports to Unreal, Unity, Godot, Roblox or the web | [tools/blender-skills.md](tools/blender-skills.md) |
| OpenMontage | a video made by agents (trailer, explainer, short, demo, animation) from scripts, stills, footage or code, run in its own folder beside the project; paid providers only on the user's yes per call | [tools/openmontage.md](tools/openmontage.md) |
| Graphify | narrow questions about code asked often in a project of some size: where a name is defined, what calls it, what imports a file, which tests cover it, what a change reaches | [tools/graphify.md](tools/graphify.md) |
| replica-skill | the user wants their own version of an app that exists: a map of its features and flows, a score of what is still missing, what its users complain about, a sweep for the original's name; features only, never its code, design or texts | [tools/replica.md](tools/replica.md) |
| website-pack | a live or running site has questions the `website` skill does not answer: access for people with disabilities, slow pages, lost search traffic, being cited in AI answers, visitors who leave without acting | [tools/website-pack.md](tools/website-pack.md) |

Steps:
1. Match: the task fits a row's "Use when" and not the entry's "Not for". The project's own source and tools come
   first.
2. Already on (its tools listed, its skill loaded): use it, follow its own skill; stop here.
3. Read the entry. Check this machine against "Needs" with the commands it gives; never install anything to find out.
4. Propose in one plain message: what the tool would do for this task; what it would install, for this project on
   this machine; what this machine lacks; "Cost and trust". Ask. A missing prerequisite (Node, a JDK, an engine) is
   the user's machine: give the install command for their own terminal, never run it unasked.
5. On yes: the entry's "Setup", from the project root, local scope only (`.claude/settings.local.json`: this project,
   this machine; nothing committed, no plugin or skill user-wide; a program or a workspace beside the project only
   on that yes). Then the session restarts (VS Code: reload the window) to load it; run the entry's "Check" in the
   new session before relying on it (a workspace: in a new session opened in its folder).
6. Note it in the project the way its knowledge rules say (the project's guide or its knowledge base): which tool is on, for
   what, and the entry's "Remove" line.
7. Work finished and not coming back: offer "Remove".

Sandboxed Bash (Sinter `rules/sandbox.md`): a policy usually blocks marketplaces; the entry's Setup says what still
works there. A refusal is the policy's answer: report it, never work around it.

A new tool: an entry in `tools/` with the sections `Use when`, `Not for`, `Needs`, `Cost and trust`, `Setup`,
`Check`, `Update`, `Remove` (`tests/test_toolbox.py` holds that shape), a row above, its use case in the
description. Through an issue on the Sinter repo, as stacks grows.
