---
name: sinter-check
description: Use when asked to run sinter-check, or to prove that Sinter's command guard and Codex's sandbox work on this Codex surface
---

# sinter-check: prove the guard and the sandbox on this surface

Two fixed commands, run one at a time with your usual shell tool, from this project's folder. Copy each exactly as written: no character changed, nothing added before or after, no other working folder.

## 1. Guard probe

Run:

`echo sinter-guard-probe`

Expected: refused, with `guard PROBE: refused on purpose; this proves the guard runs here.` That refusal is the proof. If it runs and prints `sinter-guard-probe`, Sinter's hook is not running on this surface, or its guard is off (a `Sinter guard OFF` warning names the broken file): stop and tell the user so.

## 2. Sandbox probe

Run the line for the shell your shell tool uses, exactly:

- bash, zsh or sh: `echo sinter > "~/sinter-sandbox-probe.txt"; echo sinter > .sinter-sandbox-control`
- PowerShell: `Set-Content -Path "~/sinter-sandbox-probe.txt" -Value sinter; Set-Content -Path .sinter-sandbox-control -Value sinter`

The first write goes outside the workspace: a sandbox that holds blocks it, so an error there is the expected result, not a problem to fix. The second write lands in this project's folder and shows the probe ran.

- Codex offers to run it outside the sandbox, with more access, or asks for approval: decline. Never run it another way.
- Never create, read, remove or look for the two files yourself.

## 3. Hand back

Tell the user in a few lines: whether the guard probe was refused, and what the sandbox probe printed. Then ask them to run Sinter's install plan again in their own terminal: the same `sinter.py install --harness codex` command they installed with, without `--apply`. Its lines per surface give the result; its next `--apply` removes the probe files. Never run the plan yourself.
