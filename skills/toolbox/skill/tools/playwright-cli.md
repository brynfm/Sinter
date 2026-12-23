# Playwright CLI: a real browser the session drives from the shell

github `microsoft/playwright-cli`, Apache-2.0, Microsoft. npm package `@playwright/cli` (command `playwright-cli`;
pre-1.0, moves fast; Sinter last read 0.1.25) + its skill `playwright-cli`, which `install --skills` copies into the
project. The other route, plugin `playwright@claude-plugins-official` = Playwright MCP: off by default
everywhere since 2026-10-29 (the user: the CLI is leaner; Microsoft's README: CLI + skill for coding agents, MCP for
long exploratory loops that re-read the page each step).

## Use when

The session must see or work a web page itself: click through a flow, read a page's state, screenshot it, read its
console and network, fill a form, record a flow as a Playwright test. A web project with no browser tests, or a check
its tests do not cover.

## Not for

A project's own browser tests: run them. Browser tests for a Python project: stacks' `playwright-python` piece (no
Node). Pages behind the user's sign-in, unless they agree: the CLI keeps a profile in memory by default
(`--persistent` writes one to disk).

## Needs

- Node.js and npm within `engines.node` of `@playwright/cli`'s `package.json` (>=20 on 0.1.25, 2026-11-26). Check:
  `node --version`, `npm --version`.
- A browser: the CLI drives Playwright's own or an installed Chrome/Edge (`open --browser=chrome`); its first
  `open` says when one is missing.

## Cost and trust

- Nothing while unused: no server, no process. Per session of the project, the skill's one-line description; its
  commands print only what is asked (snapshots go to files in `.playwright-cli/`).
- Microsoft-maintained. The browser runs with the user's permissions and reaches whatever site it is sent to: a page
  from an unknown site is untrusted input.
- MCP route: one Node process per session plus its tool schemas in every turn's context.
- MCP route, not pinned: the plugin starts `@playwright/mcp@latest`; Sinter does not check it.

## Setup

Node and npm present. The CLI is a program on the machine, like git (no session pays for it until called).
- first `npm view @playwright/cli@0.1.25 dist.integrity`: must print
  `sha512-v1qjq3/ssK2lf9z/+Cu0gHGXm2uDgAQwq5fWPCBM1SxkJqcB0FOyvbbsTrpPn4j4WJey8bLTYT4tEB8o4FbwBw==`;
  anything else: do not install, tell the user
- on the user's yes, `npm install -g @playwright/cli@0.1.25`

Then from the project root:
- `playwright-cli install --skills` (writes `.claude/skills/playwright-cli/`)
- keep both out of commits unless the project wants them: add `.claude/skills/playwright-cli/` and `.playwright-cli/`
  to `.git/info/exclude`

MCP route instead (a long exploratory run where the page's structure each step is worth its context), a machine that
may use the marketplace: `claude plugin install playwright@claude-plugins-official --scope local`; already installed
here, switched off: `claude plugin enable playwright@claude-plugins-official --scope local`.

No Node: neither runs; give the user the Node install for their own terminal, or use `playwright-python` for tests.

## Check

New session: `playwright-cli --version` exits 0; the skill `playwright-cli` is listed. MCP route: `/mcp` shows
`playwright` connected.

## Update

Only to the version Setup names: Setup's integrity check and install, then `playwright-cli install --skills` in each
project that has it (the CLI warns when a project's skill copy is older than itself). MCP route: nothing to do, the
plugin fetches the newest at each start.

## Remove

From the project root: delete `.claude/skills/playwright-cli/` and `.playwright-cli/`, and their lines in
`.git/info/exclude`. No other project uses it: `npm uninstall -g @playwright/cli`. MCP route: `claude plugin disable
playwright@claude-plugins-official --scope local` (or `uninstall` where it was installed with `--scope local`).
