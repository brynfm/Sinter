# The tracker profile (project-tracker step 2), with Asana as the example

The workspace's description of its tracker, at `<workspace>/.claude/templates/tracker.md`: the profile itself, or a
pointer file of one line `template: <path>`. Markdown, read by Claude; no script parses it. Its lines:

- `Tracker:` the tool, or `none` (Sinter alone; the skill then offers the paste-ready list).
- `Connector:` the MCP server (name and URL), the CLI, or the house script; then how the user connects it.
- `Project:` where a project goes (workspace, portfolio, team).
- `Phases:` how the four phases and "other" show: sections, labels or columns.
- `Assignee:` one person for every item, or `none`.
- `Order:` the tool's dependency feature and its limit, or `none` (then order is description text).
- `Dropped:` the tool's not-done close, `delete on the user's word`, `move to <section>`, or `none` (rename with the
  prefix `dropped: `). Never a close that reads as done.
- `Confirm:` `every push` or `removals only` (the first push always asks).
- `Status updates:` the tool's project status feature, if any (project-report posts there on the user's word).

Never in a profile: an estimate, an effort field, a task start or a task due date; the project's start and due are
the only dates pushed.

## Example: Asana (copy to the workspace, fill every `<...>`)

    Tracker: Asana
    Connector: Asana's MCP server, https://mcp.asana.com/v2/mcp (OAuth); its tools read from tools/list, never
      assumed. Connect it in Claude's connectors or the workspace's MCP settings, then reopen the session.
    Project: <your workspace>, portfolio <your portfolio>; one Asana project per Sinter project
    Phases: sections Analysis, Design, Build, Rollout, Other
    Assignee: <you, or none>
    Order: task dependencies; at most 30 dependencies and dependents per task: past that, description text
    Dropped: delete on the user's word (Asana has no not-done close)
    Confirm: removals only
    Status updates: the Asana project status (on track, at risk, off track) for a project-report headline
