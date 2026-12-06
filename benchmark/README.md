# Sinter benchmark

Compares one Claude Code session alone against one with Sinter: same model, effort and tasks. Runs on a Linux server with Docker, not on the development PC. Not part of a Sinter install or zip.

## On the server

1. Get the code, Harbor and Docker access:
   ```
   git clone <Sinter repo> && cd Sinter
   curl -LsSf https://astral.sh/uv/install.sh | sh
   uv tool install harbor
   docker info
   ```
2. Check the server: `python3 benchmark/run.py preflight`. It reports what is missing and spends nothing. A missing token is expected at this point.
3. Check the tasks without spending tokens: `python3 benchmark/run.py oracle`. Harbor's built-in solver should score 1 on every task.
4. Set the login in the same shell, typed by you and never pasted into a Claude session:
   ```
   claude setup-token
   read -rs CLAUDE_CODE_OAUTH_TOKEN && export CLAUDE_CODE_OAUTH_TOKEN
   export CLAUDE_FORCE_OAUTH=1
   ```
   Never pass the token with `--ae`: Harbor writes that to the job's `config.json`.
5. Run the smoke test: `python3 benchmark/run.py smoke`, read the commands it prints, then add `--go`.
6. Check no token reached the job files: `grep -rl "${CLAUDE_CODE_OAUTH_TOKEN:0:12}" ../sinter-benchmark-jobs` should print nothing.
7. Make the results: `python3 benchmark/run.py report > results.md`.

## Sending results back

Open an issue on the Sinter repository with `results.md` as its body. The report holds only task names, scores, token counts, costs, model names and exception types, so it carries no paths, host names or task text. Read it before posting.

Do not attach the jobs folder. It holds session logs and the server's details.

For the smoke test, also answer the plan's questions in the issue: whether Sinter's skills, hooks and guard mod loaded under `--print`, how long setup took, and whether token counts include subagents. A Claude session on the server can read the job's logs to answer them.

## Later stages

`short` runs 8 tasks with 3 attempts on each arm. It needs the owner's approval first.
