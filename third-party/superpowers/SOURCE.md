# superpowers

Origin: plugin `superpowers@claude-plugins-official`, version 7.0.2, copied from an installed plugin on 2026-11-26 by
`sinter.py copy-plugins`: its skills and its licence only (no hooks, commands, agents or MCP servers).
Upstream commit 22f0b463e7a5e579904dd6211a520321035526f7
Licence: LICENSE beside this file.
For machines that cannot reach the marketplace (their `third_party` lists this pack); elsewhere the plugin itself
stays current. `superpowers:<skill>` references are rewritten to `<skill>`: a personal skill has no plugin prefix.
Skills: brainstorming, diagnosing-superpowers, dispatching-parallel-agents, executing-plans, finishing-a-development-branch, receiving-code-review, requesting-code-review, subagent-driven-development, systematic-debugging, test-driven-development, using-git-worktrees, using-superpowers, verification-before-completion, writing-plans, writing-skills.

## Local changes

- `test-driven-development/SKILL.md`, Verify RED: the rule "A bug that deletes, overwrites or writes outside the test: confine the test before its first run" (as `third-party/mattpocock/tdd`), marked `Sinter local change`. A fresh `sinter.py copy-plugins` overwrites it: re-apply by hand (tests/test_third_party.py fails until then). The chat pack strips the marker (chat/manifest.json).
- `writing-skills/references/anthropic-best-practices.md` deleted (2026-12-12): a copy of Anthropic's documentation page, with no licence
  for its text. `writing-skills/SKILL.md` ("Official guidance" line) links to
  https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices instead, marked `Sinter local change`.
  A fresh `sinter.py copy-plugins` brings the file back: delete it again and re-apply the link by hand.

Deleted: `writing-skills/references/anthropic-best-practices.md`
Replaced in `writing-skills/SKILL.md`: sha256 bd68691152572bd6e9559cb386e34275ba3c4cafcb83697113238e3b49ba9bc0
