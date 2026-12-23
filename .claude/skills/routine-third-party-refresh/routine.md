---
name: third-party-refresh
purpose: Checks every outside skill and tool Sinter carries against its newest release, safety-reads what changed, adapts Sinter to it and reports per source
frequency: monthly
input: file on my computer
output: a dated report, one line per source with old and new version, what changed, what Sinter adapted and what was removed
readers: the Sinter owner
owner: the Sinter development session
confidential: no
last proven: 2026-11-26
---

## Steps

1. In the Sinter folder, run `python sinter.py packs`: it lists each vetted copy under third-party/ as current or behind.
2. For each toolbox tool (skills/toolbox/skill/tools/: anatomy, archify, diagram-design, graphify, hallmark, openmontage, playwright-cli, rea), read the version or commit its page names and the newest release or commit upstream (`gh api repos/<owner>/<repo>/releases/latest`; Hallmark, anatomy, diagram-design and OpenMontage: `commits/HEAD` against the pinned commit; OpenMontage has no releases, and a moved pin needs a new security read before its page changes; Graphify: the newest `graphifyy` on PyPI against `skills/toolbox/skill/graph/graphify.lock`; its pin moves only after a safety read of its network, child process, install and hook code, then `lock_from_uv.py` with the new release's uv.lock and wheel hash, `pip-audit`, and the real-install test, `SINTER_SLOW_GRAPH_TEST=1`).
3. Each source that moved: fetch the new version into its own new empty folder outside Sinter, never run anything from it, and read the change between the old and new version.
4. Safety read of every changed line: new network calls, child processes, writes outside the project, install or lifecycle scripts, telemetry, hidden text, instructions steering the agent to settings, hooks, credentials or sending data out. Verdict pass (with any limits) or fail with the lines. Fail: Sinter stays on the old version.
5. Impact: search Sinter for every command, flag, file and sentence the change renamed, removed or changed in meaning; adapt Sinter's copy, its notes or its callers. Record a Sinter change kept on top of an outside copy under that copy's SOURCE.md "Local changes".
6. Copy the passed versions in (`python sinter.py copy-plugins` for plugin copies, the copy's own refresh for the rest), move each toolbox page's version, pin and dated notes, then run `python sinter.py packs` again.
7. Run the targeted tests for what changed (`python skills/testing/skill/testing.py run --since <start commit>`).
8. Write the report to docs/evidence/third-party-refresh/<date>.md: one line per source with old and new version, what changed for Sinter, what was adapted, what was removed, the safety verdict; then anything the owner should decide.

## Checks

- Every vetted copy reads current after the run; fails if the second packs run lists any copy as behind or unreadable
- Every toolbox page names its upstream's newest version or commit; fails if a page names an older one and the report gives no reason it was kept
- The report has one line for every source in the packs list and the toolbox; fails if a source is missing or its line lacks the old or new version
- Every source that moved has a safety verdict; fails if a moved source has no pass or fail verdict naming the lines read
- The tests for what changed pass; fails if the targeted run reports a failure or cannot run

## Proving run

- Every vetted copy reads current after the run: pass
- Every toolbox page names its upstream's newest version or commit: pass
- The report has one line for every source in the packs list and the toolbox: pass
- Every source that moved has a safety verdict: pass
- The tests for what changed pass: pass

## Guide

Start it by hand once a month in the Sinter development session: ask for the third-party refresh.
It checks each outside skill and tool, reads every change for safety and adapts Sinter where a change breaks something.
You get one dated report with a line per source and anything you need to decide.
A source that fails the safety read stays on its old version until you say otherwise.
