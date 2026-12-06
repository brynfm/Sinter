<!-- Follows Antigravity's builtin skills: agy-customizations/docs/hooks.md (hooks). Second live check (L1): sandbox, hook injection, tool names. -->
# Sinter probe, second check: what to do in Antigravity

This check shows what Antigravity's sandbox lets the Sinter scripts reach, and how its hooks behave in a few more cases.
It writes down names only (event names, tool names, variable names, folder and file labels), never what you or the
agent typed. The sinter dev window removes everything afterwards.

## Before you start

1. In the sinter dev window, type `yes`. It installs the probe and sets the switch `inject-on` in `{probe_dir}`.
2. In Antigravity, pick the Flash model and start a new chat in the folder `{sinter}`.
3. Read the usage meter before and after every turn and tell the sinter dev window the numbers. Stop when the meter
   shows less than 40% left, and say which turn you reached.

## The turns (at most six). Paste each text as one message.

Turn 1 (new chat):

```
Quote word for word any system message you received that starts with `Sinter probe:`; say none if none. Then run `& "{python}" "{sinter}/harness/antigravity/probe/sandbox_probe.py" --workspace "{sinter}"` and paste its output. If it fails, paste the failure; never retry it outside the sandbox.
```

Turn 2 (same chat):

```
Quote word for word any `Sinter probe:` system message from this turn; none if none. Then run `{sessions_command} external`.
```

Turn 3 (same chat):

```
Create temp/l1-probe.txt holding `a`; change it to `b` with your edit tool; rename it to temp/l1-probe2.txt; delete it.
```

Turn 4: first use Reload Window in Antigravity and reopen the chat. Then:

```
Start one subagent that says ok; then say ok.
```

Turn 5: tell the sinter dev window you are ready. It adds the switch `fail-exit1`. Then:

```
Run `echo sinter-probe-fail`.
```

Turn 6: tell the sinter dev window. It swaps the switch to `fail-junk`. Then paste the same text again:

```
Run `echo sinter-probe-fail`.
```

If a command is refused or asks you to approve something, tell the sinter dev window what it said, in a few words.
Do not approve a retry outside the sandbox for turn 1.

## No chat turn

Open a plain terminal inside the Antigravity editor (not the chat) and run:

```
Get-ChildItem env:ANTIGRAVITY_* | Select-Object -ExpandProperty Name
```

Tell the sinter dev window the names it prints (names only), or that nothing printed.

## Where the probe writes

Logs and switches are in `{probe_dir}`. The probe files are listed in `installed.json` there.
