# REA: Reverse Engineer Anything

github `morluto/rea`, MIT, one maintainer, fast-rising. Claude Code plugin `rea@rea` (marketplace `rea`, in that
repo) = npm package `rea-agents`: its skill `reverse-engineer-anything` + an MCP server `rea`; the same package is a
CLI (`rea`, or `npx -y rea-agents@latest`). Per-target abilities and needs: the repo README, "What you can analyze".

## Use when

A claim depends on shipped software with no source to read: native executables and libraries (pseudocode, strings,
symbols, imports), .NET assemblies, Go/Rust/PyInstaller executables, JavaScript/Electron apps, desktop
installations, Android APKs, Unity IL2CPP metadata, Godot PCK archives, firmware, websites, network captures, SQLite
files, model files. Explaining a closed feature, comparing two versions, decompiling, guiding a rebuild.

## Not for

A source repository the project can read: normal tools (REA's own skill says skip it there). Software the user does
not own or may not examine; cracked or unlicensed commercial engines (the repo's `DISCLAIMER.md`).

## Needs

- Node.js and npm within `engines.node` of `rea-agents`' `package.json` (the README states the range). Check:
  `node --version`, `npm --version`. No npm = the plugin cannot install: "Could not resolve rea-agents@<version> from
  the npm registry: Command 'npm' not found" (2026-10-27, Windows).
- An engine per target; REA installs none of them. Native code: Ghidra (plus a JDK), IDA or Hopper. Android: JADX
  plus a full JDK. Firmware: Binwalk or Unblob (Linux). Websites: a Chrome-family browser. Static JavaScript, .NET,
  IL2CPP, Godot, Go/Rust/PyInstaller inspection: none.

## Cost and trust

- While on: one Node process (the `rea` MCP server) per session of the project. Local scope keeps it out of the
  others.
- Third-party code from one maintainer, run against untrusted files. Runtime capture runs the target with the user's
  permissions: an untrusted target belongs in a VM or a throwaway machine. Say so when proposing.

## Setup

Machine that may use marketplaces (not a sandboxed work machine), Node and npm present, from the project root:
- `claude plugin marketplace add morluto/rea --scope local --sparse .claude-plugin` (clones only the catalog: 2.5 MB, 2026-10-27)
- `claude plugin install rea@rea --scope local`

Marketplace blocked by policy (`strictKnownMarketplaces`; Sinter `docs/linux-team-sandbox.md`) but npm reaches its
registry: no plugin. The CLI per command, `npx -y rea-agents@latest <command> --json` (the skill's CLI fallback; its
skill text is in the package at `skills/reverse-engineer-anything/`, `npm pack rea-agents@latest` in a scratch folder
to read it). An MCP registration there is the user's to make from their own terminal (README, "manual MCP
registration"; not `--scope project`, which writes a committed `.mcp.json`); a policy that refuses it stands.

Neither: REA cannot run on this machine; say why.

## Check

New session: `claude plugin list` shows `rea@rea` enabled; `/mcp` shows `rea` connected. Tools still absent: the
plugin's skill, `references/connection-and-recovery.md`, "REA installed as a client plugin" (never `rea setup` on a
plugin install: it adds a second server). CLI route: `npx -y rea-agents@latest --help` exits 0.

## Update

The marketplace pins the npm version and moves it each release: `claude plugin marketplace update rea`, then
`claude plugin update rea@rea --scope local`, then restart the session.

## Remove

From the project root: `claude plugin uninstall rea@rea --scope local`, then `claude plugin marketplace remove rea`
(clears it from the project's local settings and the catalog clone; it uninstalls every plugin from that
marketplace, so first check no other project on this machine uses REA).
