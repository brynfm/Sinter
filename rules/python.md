# Python from a tool call

Never start Python without a script file, `-c` or `-m`: not a bare `python`, not `python -` + a PowerShell here-string
(`python - @"..."@`: the text goes as an argument, not stdin). With no console, Python 3.13's prompt prints an error
without end and fills the disk.

A line or two: `python -c "..."`; longer: a script file. A Bash heredoc (`python - <<'EOF'`) reaches stdin: safe.

