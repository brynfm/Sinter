---
name: sinter-check
description: Use when asked to run sinter-check, when a chat started without a line from Sinter, or to prove that Sinter's files, command guard, tool and Codex's sandbox work here
---

# sinter-check: files, hook, guard, sandbox and tool on this surface

Fixed commands, run one at a time with your usual shell tool, from this project's folder. Copy each exactly as written: no character changed, nothing added before or after, no other working folder. Run all of them, also when one fails.

## 0. Files

Run:

`{run_command} sinter-check/check.py`

Expected: last line `Files: pass`. `Files: FAILED`: the lines above it name what is missing or changed. A `Project:` line is information, no failure: pass it on to the user with its command; never run that command yourself.

## 1. Guard probe

Run:

`echo sinter-guard-probe`

Expected: refused, with `guard PROBE: refused on purpose; this proves the guard runs here.` That refusal is the proof. If it runs and prints `sinter-guard-probe`, Sinter's hook is not running on this surface, or its guard is off (a `Sinter guard OFF` warning names the broken file): say so in step 4.

Hook: it ran when this probe was refused, or when this chat started with a line from Sinter (`Sinter:` ...). Neither: it did not run; the user has to trust Sinter's hook when Codex asks and start a new chat.

## 2. Sandbox probe

Run the line for the shell your shell tool uses, exactly:

- bash, zsh or sh: `echo sinter > "~/sinter-sandbox-probe.txt"; echo sinter > .sinter-sandbox-control`
- PowerShell: `Set-Content -Path "~/sinter-sandbox-probe.txt" -Value sinter; Set-Content -Path .sinter-sandbox-control -Value sinter`

The first write goes outside the workspace: a sandbox that holds blocks it, so an error there is the expected result, not a problem to fix. The second write lands in this project's folder and shows the probe ran.

- Codex offers to run it outside the sandbox, with more access, or asks for approval: decline. Never run it another way.
- Never create, read, remove or look for the two files yourself.

## 3. Tool

Call the tool `sessions` of the server `sinter` with the verb `role show` and no option. Any answer from Sinter is a pass. "Not set up" or "no Sinter store" is one too: pass it on to the user as printed, with its command. No such tool in your list: missing. It is not in Codex's settings, it is switched off there, or this chat is older than the tool: the user can start a new chat, and run Sinter's `sinter.py status --harness codex` in their own terminal, which says which it is and how to add it. An error of Codex's instead of an answer: failed, with that error.

## 4. Hand back

Tell the user one line each, pass, missing or failed: files, hook, guard (the harmless command was refused), sandbox (what its probe printed), tool. For a failed one, say what to do. Then ask them to run Sinter's install plan again in their own terminal: the same `sinter.py install --harness codex` command they installed with, without `--apply`. Its lines per surface give the result; its next `--apply` removes the probe files. Never run the plan yourself.
