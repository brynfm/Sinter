# Python from a tool call

Never start Python without a script file, `-c` or `-m`. That covers a bare `python`, and
`python -` followed by a PowerShell here-string (`python - @"..."@`): PowerShell passes the text as
an argument, not on stdin, so Python has no program and opens its interactive prompt. A tool call
has no console, and Python 3.13's prompt then prints the same error without end, about 5 MB a
second, for as long as the process lives. On 2026-09-30 one such call, moved to the background
after its timeout, wrote a 266 GB output file in 16 hours and filled the disk.

For a line or two use `python -c "..."`; for anything longer, write a script file and run it. In
the Bash tool a heredoc (`python - <<'EOF'`) does reach stdin and is safe.

`"PYTHON_BASIC_REPL": "1"` in the `env` block of `~/.claude/settings.json` makes that prompt exit
at once instead of looping. Keep it.

