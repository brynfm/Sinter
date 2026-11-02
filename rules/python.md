# Python from a tool call

Never start Python without a script file, `-c` or `-m`: not a bare `python`, not `python -` + a PowerShell here-string
(`python - @"..."@`: the text goes as an argument, not stdin). With no console, Python 3.13's prompt prints an error
without end, about 5 MB a second (2026-09-30: 266 GB, disk full).

A line or two: `python -c "..."`; longer: a script file. A Bash heredoc (`python - <<'EOF'`) reaches stdin: safe.

Keep `"PYTHON_BASIC_REPL": "1"` in the `env` of `~/.claude/settings.json`: the prompt then exits at once.

