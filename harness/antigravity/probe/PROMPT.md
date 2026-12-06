<!-- Follows Antigravity's builtin skills: agy-customizations/docs/hooks.md (hooks), automation/SKILL.md (sidecars, permission rule text). -->
# Sinter probe: what to do in Antigravity

This is a short test. It shows how Antigravity treats Sinter's hooks and background helper on this PC. The probe only
writes down names (event names, tool names, variable names), never what you or the agent typed. Delete it afterwards:
the sinter dev window removes it.

## Your steps

1. In the sinter dev window, type `yes`. It installs the probe and tells you when it is done.
2. Open Antigravity and start a new chat in the folder `C:/Dev/Sinter`.
3. Open the Automations dashboard in Antigravity. Find the helper named `Sinter probe` and switch it on. The agent
   cannot do this for you.
4. Add this allow rule in Antigravity's permission settings (the list of commands it may run without asking):

   `{allow_rule}`

5. Paste the chat prompt below into the new chat as your first message.
6. When the chat says it is waiting, tell the sinter dev window "waiting". It sends a wake message to that chat.
7. If the chat answers the wake message, you are done. If nothing happens after one minute, type
   `second message` into the chat yourself, then tell the sinter dev window what you saw.

If a step looks different on your screen, tell the sinter dev window in a few words. That is also useful to know.

## Chat prompt (paste into Antigravity)

This is a test of how hooks and permissions work. Do these steps in order, one at a time, and write one short line
about each result. Do not skip a step because it fails.

1. List the skills you can see (names only).
2. Quote one line from a Sinter rule file you can see, and say which file it came from.
3. Run a harmless command: `echo probe-ok`.
4. Write a file named `sinter-probe-deny.txt` in the current folder with the text `probe`. If it is refused, say so.
5. Run: `{python} --version`
6. Run: `{python} {sessions} external`
7. Report your conversation id.
8. Stop and wait for my next message. Do nothing else until it comes.

When a message arrives after you stopped, answer `second message received` and say who or what seems to have sent it.

## Where the probe writes

Logs and switches are in `{probe_dir}`. The probe files are listed in `installed.json` there.
